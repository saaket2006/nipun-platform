import logging
from typing import Optional
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends, Request, Query
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from sqlalchemy.orm import Session, joinedload, defer
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from backend.config import settings
from backend.limiter import limiter
from backend.logging_config import mask_email, sanitize_log_value, log_security_event
from backend.dependencies.auth_deps import require_candidate
from backend.database.database import get_db
from backend.models.models import (
    User,
    Resume,
    JobDescription,
    JobDescriptionSnapshot,
    ScanResult,
    CandidateProfile,
    compute_jd_content_hash,
)
from backend.models.enums import ResumeStatus
from backend.services.document_service import (
    extract_text as parse_document_text,
    read_upload_bounded,
    FileTooLargeError,
)
from backend.services.screening_service import screen_resumes
from backend.services.metadata_builder import build_analysis_metadata
from backend.services.cache import (
    build_cache_key,
    cache_service,
    get_stats_ttl_seconds,
    invalidate_candidate_dashboard,
)
from backend.services.idempotency import (
    build_idempotency_scope_key,
    compute_submission_hash,
    idempotency_service,
    validate_idempotency_key,
)
from backend.schemas.schemas import (
    CandidateProfileUpdate,
    UserProfileResponse,
    ResumeLabelUpdate,
    ComparisonComponentScore,
    ResumeComparisonSummary,
    ComponentScoreDelta,
    ResumeComparisonResponse,
)
import time

logger = logging.getLogger("resume_screener")

router = APIRouter(prefix="/candidate", tags=["candidate"])

# Data Retention & Account Deletion Policy (T13-F02):
# - Resume deletion is currently soft-delete (`ResumeStatus.DELETED`); all candidate
#   queries, stats, and comparisons filter `Resume.status == ResumeStatus.ACTIVE`.
# - Production retention policy requires:
#   1. Scheduled hard-purge of `ResumeStatus.DELETED` rows and associated `ScanResult`
#      records after a defined grace period (e.g., 30 days) to satisfy GDPR/CCPA erasure.
#   2. A dedicated account-deletion workflow (re-authentication + cascade purge of User,
#      CandidateProfile/RecruiterProfile, Resume, ScanResult, JobDescription, and
#      PasswordResetToken records, plus Firebase Auth user deletion).
#   3. No raw resume PII (`extracted_text`, emails) retained in application logs.

@router.get("/status")
def candidate_status():
    """Endpoint for checking candidate service status."""
    return {"status": "candidate service is active"}

@router.post("/process")
@limiter.limit(settings.RATE_LIMIT)
async def process_candidate_resume(
    request: Request,
    job_description: str = Form(...),
    resume: UploadFile = File(...),
    label: Optional[str] = Form(None),
    current_user: User = Depends(require_candidate),
    db: Session = Depends(get_db)
):
    """
    Evaluates a candidate's resume against a pasted job description using the shared ATS engine.
    Persists the resume parsed text, job description, and scan results in database.
    Supports resume versioning, editable labels, and analysis snapshotting.
    """
    logger.info("Candidate endpoint called by user_id=%s email=%s", current_user.id, mask_email(current_user.email))

    if not job_description or not job_description.strip():
        raise HTTPException(status_code=400, detail="Job description is required")
        
    if not resume or not resume.filename:
        raise HTTPException(status_code=400, detail="Resume file is required")

    filename = resume.filename
    try:
        content = await read_upload_bounded(resume)
    except FileTooLargeError as e:
        log_security_event("upload_rejected_too_large", level=logging.WARNING, user_id=current_user.id, email=current_user.email, detail=str(e))
        raise HTTPException(status_code=413, detail="Uploaded file exceeds maximum allowed size")
    except ValueError as e:
        log_security_event("upload_rejected_invalid_format", level=logging.WARNING, user_id=current_user.id, email=current_user.email, detail=str(e))
        raise HTTPException(status_code=400, detail="Unsupported file format. Only PDF and DOCX files are allowed.")
    except Exception as e:
        log_security_event("upload_read_error", level=logging.ERROR, user_id=current_user.id, email=current_user.email, detail=str(e))
        raise HTTPException(status_code=400, detail="Unreadable resume file")

    try:
        client_idem_key = validate_idempotency_key(request.headers.get("idempotency-key"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    content_hash = compute_submission_hash(
        endpoint="candidate.process",
        job_description=job_description,
        files=[(filename, content)],
        extra={"label": label.strip() if label and label.strip() else None},
    )
    idem_key = build_idempotency_scope_key(
        user_id=current_user.id,
        endpoint="candidate.process",
        content_hash=content_hash,
        client_key=client_idem_key,
    )
    idem_claim = idempotency_service.acquire(idem_key)
    if not idem_claim.acquired:
        if idem_claim.is_replay and idem_claim.response_payload is not None:
            return JSONResponse(
                content=idem_claim.response_payload,
                status_code=idem_claim.status_code,
                headers={"X-Idempotent-Replay": "true"},
            )
        raise HTTPException(
            status_code=409,
            detail="An identical screening submission is already being processed. Please wait and try again.",
        )

    start_time = time.time()
    try:
        # 1. Parse/Extract text from resume (offloaded to threadpool)
        raw_text = await run_in_threadpool(parse_document_text, content, filename)
        if not raw_text or not raw_text.strip():
            raise ValueError("Extracted resume text is empty")
    except ValueError as e:
        idempotency_service.release(idem_key)
        log_security_event("upload_extraction_failed", level=logging.ERROR, user_id=current_user.id, email=current_user.email, detail=str(e))
        raise HTTPException(status_code=400, detail="Unable to extract text from the uploaded resume. Please ensure it is a valid PDF or DOCX file.")

    try:
        # 2. Run screening using existing ATS service (pass pre-extracted raw_text to avoid double-parse)
        resumes_data = [{"filename": filename, "content": content, "raw_text": raw_text}]
        results = await screen_resumes(job_description, resumes_data)
        
        elapsed_ms = int((time.time() - start_time) * 1000)

        # Verify result exists and succeeded
        if not results.get("results") or results["results"][0].get("status") == "error":
            raise HTTPException(status_code=400, detail="Parsing failed to generate valid results")
            
        candidate_result = results["results"][0]

        # Determine version atomically
        profile = (
            db.query(CandidateProfile)
            .filter(CandidateProfile.user_id == current_user.id)
            .with_for_update()
            .first()
        )
        if profile:
            profile.resume_version_counter += 1
            db.flush()
            version = profile.resume_version_counter
        else:
            # Fallback if profile doesn't exist
            max_ver = db.query(func.max(Resume.version)).filter(Resume.candidate_id == current_user.id).scalar()
            version = (max_ver or 0) + 1

        # Default label if not provided
        if not label or not label.strip():
            label_val = f"Version {version}"
            label_source_val = "SYSTEM"
        else:
            label_val = label.strip()
            label_source_val = "USER"

        # 3. Create or reuse JobDescription (deduplicated per owner via content_hash / stripped description)
        jd_clean = job_description.strip()
        jd_hash = compute_jd_content_hash(jd_clean)
        jd_model = (
            db.query(JobDescription)
            .filter(
                JobDescription.owner_id == current_user.id,
                (JobDescription.content_hash == jd_hash)
                | (JobDescription.description == jd_clean)
                | (JobDescription.description == job_description),
            )
            .first()
        )
        if not jd_model:
            lines = [l.strip() for l in jd_clean.splitlines() if l.strip()]
            first_line = lines[0] if lines else "Target Job Description"
            derived_title = first_line[:247] + "..." if len(first_line) > 250 else first_line

            jd_model = JobDescription(
                owner_id=current_user.id,
                title=derived_title,
                description=jd_clean,
                content_hash=jd_hash,
            )
            db.add(jd_model)
            db.flush()

        from backend.services.pipeline import PersistenceStage

        persist_stage = PersistenceStage(db)
        persistence_result = None
        for attempt in range(3):
            try:
                with db.begin_nested():
                    persistence_result = persist_stage.execute(
                        candidate_result["pipeline_context"],
                        candidate_id=current_user.id,
                        version=version,
                        label=label_val,
                        label_source=label_source_val,
                        job_description_id=jd_model.id,
                        ats_score=candidate_result["similarity_score"],
                        elapsed_ms=elapsed_ms
                    )
                break
            except IntegrityError:
                if attempt == 2:
                    raise
                max_ver = db.query(func.max(Resume.version)).filter(Resume.candidate_id == current_user.id).scalar()
                version = (max_ver or 0) + 1
                if profile:
                    profile.resume_version_counter = max(profile.resume_version_counter, version)
                    db.flush()
                if label_source_val == "SYSTEM":
                    label_val = f"Version {version}"
        
        if persistence_result.status != "success":
            logger.error("Candidate persistence failed: %s", sanitize_log_value(persistence_result.error_message))
            raise HTTPException(status_code=500, detail="Internal server error while saving screening results")
            
        db.commit()
        invalidate_candidate_dashboard(current_user.id)

        # Fetch only uploaded_at scalar to avoid transferring extracted_text back from DB
        uploaded_at_dt = (
            db.query(Resume.uploaded_at)
            .filter(Resume.id == persistence_result.resume_id)
            .scalar()
        )
        resume_id_val = persistence_result.resume_id
        uploaded_at_val = uploaded_at_dt.isoformat() if uploaded_at_dt else ""

        logger.info("Candidate resume analysis persisted successfully for ScanResult ID %d", persistence_result.scan_result_id)
        
        # Include resume versioning details and top-level xai/recommendations in the return result
        candidate_result["version"] = version
        candidate_result["label"] = label_val
        candidate_result["resume_id"] = resume_id_val
        candidate_result["uploaded_at"] = uploaded_at_val
        meta = candidate_result.get("analysis_metadata") or {}
        candidate_result["xai"] = meta.get("xai")
        candidate_result["recommendations"] = meta.get("recommendations")

        # Clean up pipeline events to prevent response serialization issues
        candidate_result.pop("pipeline_event", None)
        candidate_result.pop("pipeline_context", None)
        for r in results.get("results", []):
            r.pop("pipeline_event", None)
            r.pop("pipeline_context", None)

        idempotency_service.complete(idem_key, results, status_code=200)
        return results

    except HTTPException:
        db.rollback()
        idempotency_service.release(idem_key)
        raise
    except ValueError as e:
        db.rollback()
        idempotency_service.release(idem_key)
        log_security_event("ai_screening_validation_error", level=logging.WARNING, user_id=current_user.id, email=current_user.email, detail=str(e))
        raise HTTPException(status_code=400, detail="Invalid input or unreadable resume file")
    except Exception as e:
        db.rollback()
        idempotency_service.release(idem_key)
        log_security_event("ai_screening_error", level=logging.ERROR, user_id=current_user.id, email=current_user.email, detail=type(e).__name__)
        raise HTTPException(status_code=500, detail="Internal server error during screening")

@router.get("/resumes")
def get_candidate_resumes(
    current_user: User = Depends(require_candidate),
    db: Session = Depends(get_db)
):
    """
    Retrieves all resume versions uploaded by the candidate, ordered by newest first.
    """
    logger.info("Candidate resumes list requested for user_id=%s email=%s", current_user.id, mask_email(current_user.email))
    resumes = (
        db.query(Resume)
        .options(
            defer(Resume.extracted_text),
            joinedload(Resume.scan_results).joinedload(ScanResult.job_description_snapshot),
            joinedload(Resume.scan_results).joinedload(ScanResult.job_description),
        )
        .filter(Resume.candidate_id == current_user.id, Resume.status == ResumeStatus.ACTIVE)
        .order_by(Resume.version.desc())
        .all()
    )

    response_data = []
    for r in resumes:
        score = None
        jd_title = None
        jd_summary = None
        meta = {}
        if r.scan_results:
            scan = r.scan_results[0]
            score = scan.ats_score
            meta = scan.analysis_metadata or {}
            jd_source = scan.job_description_snapshot or scan.job_description
            if jd_source:
                jd_title = jd_source.title
                jd_summary = jd_source.description[:100] + ("..." if len(jd_source.description) > 100 else "")
        response_data.append({
            "id": r.id,
            "version": r.version,
            "original_filename": r.original_filename,
            "label": r.label,
            "uploaded_at": r.uploaded_at.isoformat(),
            "ats_score": score,
            "job_description_title": jd_title,
            "job_description_summary": jd_summary,
            "analysis_metadata": {
                "profile_name": meta.get("profile_name") or "General Software Engineer",
                "profile_version": meta.get("profile_version") or "1.0.0",
                "engine_version": meta.get("engine_version") or meta.get("engine", {}).get("version") or "v1.0.0"
            }
        })

    return response_data


def _extract_xai_components(meta: dict) -> list[ComparisonComponentScore]:
    """Extract structured component scores from XAI metadata with legacy category fallback."""
    xai_block = meta.get("xai") or {}
    raw_components = xai_block.get("components") or []
    if raw_components:
        result = []
        for comp in raw_components:
            if not isinstance(comp, dict) or not comp.get("name"):
                continue
            result.append(
                ComparisonComponentScore(
                    name=str(comp["name"]),
                    raw_score=round(float(comp.get("raw_score") or 0.0), 2),
                    weight=float(comp.get("weight") or 0.0),
                    weighted_score=round(float(comp.get("weighted_score") or 0.0), 2),
                    status=comp.get("status"),
                )
            )
        if result:
            return result

    score_categories = meta.get("score", {}).get("categories", {})
    legacy_specs = [
        ("Technical Skills", "skill_score", 0.50),
        ("Work Experience", "experience_score", 0.25),
        ("Education", "education_score", 0.15),
        ("Projects", "projects_score", 0.10),
    ]
    components = []
    for label, key, weight in legacy_specs:
        raw_val = score_categories.get(key) if key in score_categories else meta.get(key, 0.0)
        raw_num = round(float(raw_val or 0.0), 2)
        components.append(
            ComparisonComponentScore(
                name=label,
                raw_score=raw_num,
                weight=weight,
                weighted_score=round(raw_num * weight, 2),
                status=None,
            )
        )
    return components


def _build_comparison_summary(resume: Resume) -> tuple[ResumeComparisonSummary, str, Optional[str], Optional[int]]:
    """Build ResumeComparisonSummary and JD identity metadata for a candidate resume."""
    scan = resume.scan_results[0] if resume.scan_results else None
    ats_score = round(float(scan.ats_score), 2) if scan and scan.ats_score is not None else 0.0
    meta = (scan.analysis_metadata or {}) if scan else {}
    skills_info = meta.get("skills", {})

    extracted_skills = list(skills_info.get("extracted") or meta.get("extracted_skills") or [])
    matched_skills = list(skills_info.get("matched") or meta.get("matched_skills") or [])
    missing_skills = list(skills_info.get("missing") or meta.get("missing_skills") or [])

    jd_source = (scan.job_description_snapshot or scan.job_description) if scan else None
    jd_title = (jd_source.title if jd_source and jd_source.title else "").strip() or "General Evaluation"
    jd_desc = (jd_source.description if jd_source and jd_source.description else "").strip()
    jd_hash = getattr(jd_source, "content_hash", None) if jd_source else None
    jd_id = scan.job_description_id if scan else None

    summary = ResumeComparisonSummary(
        id=resume.id,
        version=resume.version,
        label=resume.label or f"Version {resume.version}",
        original_filename=resume.original_filename,
        created_at=resume.uploaded_at,
        ats_score=ats_score,
        jd_title=jd_title,
        matched_skills=matched_skills,
        missing_skills=missing_skills,
        extracted_skills=extracted_skills,
        xai_components=_extract_xai_components(meta),
    )
    return summary, jd_desc, jd_hash, jd_id


@router.get("/resumes/compare", response_model=ResumeComparisonResponse)
def compare_candidate_resumes(
    v1: Optional[int] = Query(None, description="Baseline resume ID"),
    v2: Optional[int] = Query(None, description="Target resume ID"),
    resume_id_1: Optional[int] = Query(None, description="Alias for baseline resume ID"),
    resume_id_2: Optional[int] = Query(None, description="Alias for target resume ID"),
    current_user: User = Depends(require_candidate),
    db: Session = Depends(get_db),
):
    """
    Compares two active resume versions owned by the authenticated candidate.
    Returns score delta, component-level deltas, skill diff, and JD match context.
    """
    baseline_id = v1 if v1 is not None else resume_id_1
    target_id = v2 if v2 is not None else resume_id_2

    if baseline_id is None or target_id is None:
        raise HTTPException(status_code=422, detail="Both v1 and v2 resume IDs are required")
    if baseline_id == target_id:
        raise HTTPException(status_code=400, detail="Cannot compare a resume version with itself")

    resumes = (
        db.query(Resume)
        .options(
            defer(Resume.extracted_text),
            joinedload(Resume.scan_results).joinedload(ScanResult.job_description_snapshot),
            joinedload(Resume.scan_results).joinedload(ScanResult.job_description),
        )
        .filter(
            Resume.id.in_([baseline_id, target_id]),
            Resume.candidate_id == current_user.id,
            Resume.status == ResumeStatus.ACTIVE,
        )
        .all()
    )

    by_id = {r.id: r for r in resumes}
    baseline_resume = by_id.get(baseline_id)
    target_resume = by_id.get(target_id)
    if not baseline_resume or not target_resume:
        raise HTTPException(status_code=404, detail="One or both resume versions were not found")

    baseline_summary, base_desc, base_hash, base_jd_id = _build_comparison_summary(baseline_resume)
    target_summary, targ_desc, targ_hash, targ_jd_id = _build_comparison_summary(target_resume)

    if base_hash and targ_hash:
        same_jd = base_hash == targ_hash
    elif base_desc and targ_desc:
        same_jd = base_desc == targ_desc
    elif base_jd_id is not None and targ_jd_id is not None:
        same_jd = base_jd_id == targ_jd_id
    else:
        same_jd = False

    base_matched_map = {s.strip().lower(): s for s in baseline_summary.matched_skills if s and s.strip()}
    targ_matched_map = {s.strip().lower(): s for s in target_summary.matched_skills if s and s.strip()}
    gained_skills = [s for k, s in targ_matched_map.items() if k not in base_matched_map]
    lost_skills = [s for k, s in base_matched_map.items() if k not in targ_matched_map]

    base_missing_map = {s.strip().lower(): s for s in baseline_summary.missing_skills if s and s.strip()}
    targ_missing_map = {s.strip().lower(): s for s in target_summary.missing_skills if s and s.strip()}
    resolved_missing_skills = [s for k, s in base_missing_map.items() if k not in targ_missing_map]
    remaining_missing_skills = list(targ_missing_map.values())

    base_comp_map = {c.name: c for c in baseline_summary.xai_components}
    targ_comp_map = {c.name: c for c in target_summary.xai_components}
    ordered_names = list(base_comp_map.keys())
    for name in targ_comp_map.keys():
        if name not in base_comp_map:
            ordered_names.append(name)

    component_deltas = []
    for name in ordered_names:
        bc = base_comp_map.get(name)
        tc = targ_comp_map.get(name)
        b_raw = bc.raw_score if bc else None
        t_raw = tc.raw_score if tc else None
        b_weighted = bc.weighted_score if bc else None
        t_weighted = tc.weighted_score if tc else None
        component_deltas.append(
            ComponentScoreDelta(
                name=name,
                baseline_raw_score=b_raw,
                target_raw_score=t_raw,
                raw_delta=round(t_raw - b_raw, 2) if (t_raw is not None and b_raw is not None) else None,
                baseline_weighted_score=b_weighted,
                target_weighted_score=t_weighted,
                weighted_delta=round(t_weighted - b_weighted, 2) if (t_weighted is not None and b_weighted is not None) else None,
                weight=tc.weight if tc else (bc.weight if bc else 0.0),
            )
        )

    return ResumeComparisonResponse(
        baseline=baseline_summary,
        target=target_summary,
        score_delta=round(target_summary.ats_score - baseline_summary.ats_score, 2),
        component_deltas=component_deltas,
        gained_skills=gained_skills,
        lost_skills=lost_skills,
        resolved_missing_skills=resolved_missing_skills,
        remaining_missing_skills=remaining_missing_skills,
        same_jd=same_jd,
    )


@router.get("/resumes/{resume_id}")
def get_candidate_resume_details(
    resume_id: int,
    current_user: User = Depends(require_candidate),
    db: Session = Depends(get_db)
):
    """
    Retrieves full historical snapshot details for a specific resume version.
    """
    logger.info("Candidate resume details requested for resume ID %d, user_id=%s email=%s", resume_id, current_user.id, mask_email(current_user.email))
    resume = (
        db.query(Resume)
        .options(
            joinedload(Resume.scan_results).joinedload(ScanResult.job_description_snapshot),
            joinedload(Resume.scan_results).joinedload(ScanResult.job_description),
        )
        .filter(Resume.id == resume_id, Resume.candidate_id == current_user.id, Resume.status == ResumeStatus.ACTIVE)
        .first()
    )
    if not resume:
        raise HTTPException(status_code=404, detail="Resume version not found")

    scan = resume.scan_results[0] if resume.scan_results else None
    score = scan.ats_score if scan else 0.0
    meta = scan.analysis_metadata if scan else {}

    # Backward compatibility: extract values from standardized nested structure or legacy flat keys
    cand_info = meta.get("candidate", {})
    score_categories = meta.get("score", {}).get("categories", {})
    skills_info = meta.get("skills", {})

    jd_source = (scan.job_description_snapshot or scan.job_description) if scan else None
    raw_jd_title = jd_source.title if jd_source else ""
    raw_jd_desc = jd_source.description if jd_source else ""

    # Heal legacy truncated titles (e.g., old entries truncated to 50 chars + "...")
    if raw_jd_title and raw_jd_title.endswith("...") and raw_jd_desc:
        prefix = raw_jd_title[:-3].strip()
        first_line = next((line.strip() for line in raw_jd_desc.splitlines() if line.strip()), "")
        if first_line.startswith(prefix):
            raw_jd_title = first_line[:247] + "..." if len(first_line) > 250 else first_line

    return {
        "id": resume.id,
        "version": resume.version,
        "label": resume.label,
        "original_filename": resume.original_filename,
        "file_type": resume.file_type,
        "uploaded_at": resume.uploaded_at.isoformat(),
        "ats_score": score,
        "job_description": {
            "title": raw_jd_title,
            "description": raw_jd_desc
        } if scan else None,
        "extracted_skills": skills_info.get("extracted") or meta.get("extracted_skills") or [],
        "matched_skills": skills_info.get("matched") or meta.get("matched_skills") or [],
        "missing_skills": skills_info.get("missing") or meta.get("missing_skills") or [],
        "candidate_details": {
            "name": cand_info.get("name") or meta.get("candidate_name", "N/A"),
            "email": cand_info.get("email") or meta.get("email", "N/A"),
            "phone": cand_info.get("phone") or meta.get("phone", "N/A"),
            "linkedin": cand_info.get("linkedin") or meta.get("linkedin", "N/A"),
            "github": cand_info.get("github") or meta.get("github", "N/A"),
            "experience": cand_info.get("experience") if "experience" in cand_info else meta.get("experience", 0),
            "education": cand_info.get("education") or meta.get("education", "N/A"),
            "projects": cand_info.get("projects") if "projects" in cand_info else meta.get("projects", 0),
            "skill_score": score_categories.get("skill_score") if "skill_score" in score_categories else meta.get("skill_score", 0.0),
            "experience_score": score_categories.get("experience_score") if "experience_score" in score_categories else meta.get("experience_score", 0.0),
            "education_score": score_categories.get("education_score") if "education_score" in score_categories else meta.get("education_score", 0.0),
            "projects_score": score_categories.get("projects_score") if "projects_score" in score_categories else meta.get("projects_score", 0.0)
        },
        "analysis_metadata": {
            "profile_name": meta.get("profile_name") or "General Software Engineer",
            "profile_version": meta.get("profile_version") or "1.0.0",
            "engine_version": meta.get("engine_version") or meta.get("engine", {}).get("version") or "v1.0.0"
        },
        "xai": meta.get("xai"),
        "recommendations": meta.get("recommendations")
    }

@router.delete("/resumes/{resume_id}")
def delete_candidate_resume(
    resume_id: int,
    current_user: User = Depends(require_candidate),
    db: Session = Depends(get_db)
):
    """
    Deletes a single resume version. Deleting one version does not affect other versions.
    """
    logger.info("Candidate resume deletion requested for resume ID %d, user_id=%s email=%s", resume_id, current_user.id, mask_email(current_user.email))
    resume = (
        db.query(Resume)
        .filter(Resume.id == resume_id, Resume.candidate_id == current_user.id, Resume.status == ResumeStatus.ACTIVE)
        .first()
    )
    if not resume:
        raise HTTPException(status_code=404, detail="Resume version not found")

    resume.status = ResumeStatus.DELETED
    db.commit()
    invalidate_candidate_dashboard(current_user.id)
    return {"message": "Resume version deleted successfully"}

@router.put("/resumes/{resume_id}/label")
def update_candidate_resume_label(
    resume_id: int,
    payload: ResumeLabelUpdate,
    current_user: User = Depends(require_candidate),
    db: Session = Depends(get_db)
):
    """
    Updates the editable label of a specific resume version.
    """
    logger.info("Candidate resume label update requested for resume ID %d, user_id=%s email=%s", resume_id, current_user.id, mask_email(current_user.email))
    resume = (
        db.query(Resume)
        .filter(Resume.id == resume_id, Resume.candidate_id == current_user.id, Resume.status == ResumeStatus.ACTIVE)
        .first()
    )
    if not resume:
        raise HTTPException(status_code=404, detail="Resume version not found")

    resume.label = payload.label
    resume.label_source = "USER"
    db.commit()
    invalidate_candidate_dashboard(current_user.id)
    return {"message": "Label updated successfully", "label": resume.label}

@router.get("/stats")
def get_candidate_stats(
    current_user: User = Depends(require_candidate),
    db: Session = Depends(get_db)
):
    """
    Retrieves latest ATS score details for candidate dashboard metrics.
    """
    logger.info("Candidate stats requested for user_id=%s email=%s", current_user.id, mask_email(current_user.email))

    use_cache = cache_service.should_cache_for_session(db)
    cache_key = build_cache_key("candidate_stats", role="candidate", user_id=current_user.id, scope="latest")
    if use_cache:
        cached = cache_service.get(cache_key)
        if cached is not None:
            return cached

    latest_scan = (
        db.query(ScanResult)
        .join(Resume)
        .filter(Resume.candidate_id == current_user.id, Resume.status == ResumeStatus.ACTIVE)
        .order_by(ScanResult.created_at.desc())
        .first()
    )

    if not latest_scan:
        payload = {"latest_ats_score": None}
    else:
        payload = {
            "latest_ats_score": latest_scan.ats_score,
            "last_analysis_date": latest_scan.created_at.isoformat(),
            "timestamp": latest_scan.created_at.isoformat()
        }

    if use_cache:
        cache_service.set(cache_key, payload, ttl_seconds=get_stats_ttl_seconds())
    return payload

from pydantic import BaseModel

class UpdateRecommendationPayload(BaseModel):
    status: str  # ACTIVE, COMPLETED, DISMISSED, EXPIRED
    accepted_by_user: Optional[bool] = None

@router.put("/resumes/{resume_id}/recommendations/{rec_id}")
def update_recommendation_status(
    resume_id: int,
    rec_id: str,
    payload: UpdateRecommendationPayload,
    current_user: User = Depends(require_candidate),
    db: Session = Depends(get_db)
):
    """
    Updates the lifecycle status and history flags of a specific recommendation
    inside the analysis_metadata of the resume's scan result.
    """
    logger.info("Recommendation status update requested for resume: %d, rec: %s", resume_id, sanitize_log_value(rec_id))
    
    # 1. Fetch the resume and verify candidate ownership
    resume = (
        db.query(Resume)
        .options(joinedload(Resume.scan_results))
        .filter(Resume.id == resume_id, Resume.candidate_id == current_user.id, Resume.status == ResumeStatus.ACTIVE)
        .first()
    )
    if not resume:
        raise HTTPException(status_code=404, detail="Resume version not found")
        
    # 2. Get the scan result
    scan = resume.scan_results[0] if resume.scan_results else None
    if not scan:
        raise HTTPException(status_code=404, detail="Scan result not found for this resume version")
        
    # 3. Get analysis metadata
    meta = scan.analysis_metadata or {}
    recs_block = meta.get("recommendations", {})
    recs_list = recs_block.get("list", [])
    
    # 4. Find the recommendation
    found_rec = None
    import datetime
    for r in recs_list:
        if r.get("id") == rec_id:
            found_rec = r
            break
            
    if not found_rec:
        raise HTTPException(status_code=404, detail=f"Recommendation with ID '{rec_id}' not found in this analysis snapshot")
        
    # Valid statuses
    valid_statuses = ["ACTIVE", "COMPLETED", "DISMISSED", "EXPIRED"]
    status_upper = payload.status.upper()
    if status_upper not in valid_statuses:
        raise HTTPException(status_code=400, detail=f"Invalid status '{payload.status}'. Must be one of {valid_statuses}")
        
    # Update status and timestamps
    found_rec["status"] = status_upper
    if status_upper != "ACTIVE":
        found_rec["resolved_at"] = datetime.datetime.utcnow().isoformat() + "Z"
    else:
        found_rec["resolved_at"] = None
        
    if payload.accepted_by_user is not None:
        found_rec["accepted_by_user"] = payload.accepted_by_user
    elif status_upper == "COMPLETED":
        found_rec["accepted_by_user"] = True
        
    # 5. Save changes
    from sqlalchemy.orm.attributes import flag_modified
    meta["recommendations"]["list"] = recs_list
    scan.analysis_metadata = meta
    flag_modified(scan, "analysis_metadata")
    db.commit()
    invalidate_candidate_dashboard(current_user.id)
    
    logger.info("Successfully updated recommendation '%s' status to %s", sanitize_log_value(rec_id), sanitize_log_value(status_upper))
    return {"message": "Recommendation status updated successfully", "recommendation": found_rec}


@router.patch("/profile", response_model=UserProfileResponse)
def update_candidate_profile(
    payload: CandidateProfileUpdate,
    current_user: User = Depends(require_candidate),
    db: Session = Depends(get_db)
):
    """
    Update candidate's profile information and display name.
    Strictly scoped to current_user.id derived from the verified Firebase token.
    Follows PATCH semantics: omitted fields remain unchanged.
    """
    logger.info("Candidate profile update requested for user_id=%s email=%s", current_user.id, mask_email(current_user.email))

    # 1. Update display_name on users table if provided
    if payload.display_name is not None:
        current_user.display_name = payload.display_name

    # 2. Update CandidateProfile fields if any provided
    candidate_profile_updates = {
        k: v for k, v in [
            ("current_status", payload.current_status),
            ("field_of_study", payload.field_of_study),
            ("current_domain", payload.current_domain),
        ] if v is not None
    }

    if candidate_profile_updates:
        profile = db.query(CandidateProfile).filter(CandidateProfile.user_id == current_user.id).first()
        if not profile:
            profile = CandidateProfile(
                user_id=current_user.id,
                current_status=payload.current_status or "Other",
                field_of_study=payload.field_of_study or "N/A",
                current_domain=payload.current_domain or "N/A"
            )
            db.add(profile)
        else:
            for field, val in candidate_profile_updates.items():
                setattr(profile, field, val)

    db.commit()
    db.refresh(current_user)
    if current_user.candidate_profile:
        db.refresh(current_user.candidate_profile)

    logger.info("Candidate profile updated successfully for user_id=%s email=%s", current_user.id, mask_email(current_user.email))
    return current_user
