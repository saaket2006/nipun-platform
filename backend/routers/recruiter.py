from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Request, Depends, Query
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from typing import List, Optional
import logging
import datetime
from sqlalchemy.orm import Session, load_only
from sqlalchemy import func

from backend.services.screening_service import screen_resumes
from backend.services.document_service import (
    extract_text as parse_document_text,
    read_upload_bounded,
    FileTooLargeError,
)
from backend.services.cache import (
    build_cache_key,
    cache_service,
    get_stats_ttl_seconds,
    invalidate_recruiter_dashboard,
)
from backend.services.idempotency import (
    build_idempotency_scope_key,
    compute_submission_hash,
    idempotency_service,
    validate_idempotency_key,
)
from backend.services.task_queue import (
    VALID_TASK_STATUSES,
    enqueue_screening_task,
    get_task_for_recruiter,
    resolve_correlation_id,
    sanitize_ranked_results_for_recruiter,
    serialize_task_status,
)
from backend.limiter import limiter
from backend.dependencies.auth_deps import require_recruiter
from backend.database.database import get_db
from backend.models.models import (
    User,
    JobDescription,
    JobDescriptionSnapshot,
    Resume,
    ScanResult,
    RecruiterProfile,
    ScreeningTask,
    compute_jd_content_hash,
)
from backend.models.enums import CompanyType
from backend.schemas.schemas import (
    RecruiterProfileUpdate,
    UserProfileResponse,
    ScreeningTaskSummaryResponse,
    ScreeningTaskDetailResponse
)

logger = logging.getLogger("resume_screener")

router = APIRouter(prefix="/recruiter", tags=["recruiter"])

@router.post("/process")
@limiter.limit("5/minute")
async def process_resumes(
    request: Request,
    job_description: Optional[str] = Form(None),
    role: Optional[str] = Form(None),
    jd_id: Optional[int] = Form(None),
    profile_id: Optional[int] = Form(None),
    custom_scoring_config: Optional[str] = Form(None),
    resumes: List[UploadFile] = File(...),
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Screens uploaded resume files against a job description.
    Enforces authentication and recruiter role verification.
    Persists screening results inside the database for dashboard statistics.
    Supports optional per-run custom scoring criteria configuration.
    """
    logger.info("Recruiter endpoint called by user: %s", current_user.email)
    
    # Resolve Form default objects if called directly
    clean_role = role.strip() if isinstance(role, str) else ""

    if not isinstance(jd_id, int):
        try:
            jd_id = int(jd_id)
        except (TypeError, ValueError):
            jd_id = None

    if not isinstance(profile_id, int):
        try:
            profile_id = int(profile_id)
        except (TypeError, ValueError):
            profile_id = None

    # Resolve base profile weights if profile_id provided
    base_weights = None
    if profile_id:
        from backend.models.models import ScoringProfile
        p_obj = db.query(ScoringProfile).filter(ScoringProfile.id == profile_id).first()
        if p_obj and p_obj.weights:
            w = p_obj.weights
            if isinstance(w, str):
                import json
                w = json.loads(w)
            base_weights = {k: float(v) for k, v in w.items()}

    # Validate and normalize per-run custom scoring configuration
    from backend.services.policy.scoring_profile_policy import validate_and_normalize_scoring_config
    try:
        validated_custom_config = validate_and_normalize_scoring_config(custom_scoring_config, base_weights=base_weights)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))
    if jd_id:
        jd_model = db.query(JobDescription).filter(
            JobDescription.id == jd_id,
            JobDescription.owner_id == current_user.id
        ).first()
        if not jd_model:
            raise HTTPException(status_code=404, detail="Job description not found in your library")
        if job_description and job_description.strip():
            jd_text = job_description
        else:
            jd_text = jd_model.description
        clean_text = jd_text.strip()
    else:
        if not job_description or not job_description.strip():
            raise HTTPException(status_code=400, detail="Job description text is required when no jd_id is provided")
        jd_text = job_description
        clean_text = job_description.strip()
        jd_hash = compute_jd_content_hash(clean_text)

        # 1. Check if an active library JD already exists with the exact same description
        existing_library_jd = db.query(JobDescription).filter(
            JobDescription.owner_id == current_user.id,
            JobDescription.is_archived == False,
            (JobDescription.content_hash == jd_hash) | (JobDescription.description == clean_text)
        ).first()

        if existing_library_jd:
            jd_model = existing_library_jd
        else:
            # 2. Check if an ad-hoc unsaved screening JD already exists for this exact text
            existing_adhoc_jd = db.query(JobDescription).filter(
                JobDescription.owner_id == current_user.id,
                JobDescription.is_archived == True,
                (JobDescription.content_hash == jd_hash) | (JobDescription.description == clean_text)
            ).first()

            if existing_adhoc_jd:
                jd_model = existing_adhoc_jd
            else:
                # 3. Ad-hoc screening JD (not saved to library) - mark is_archived=True so it is excluded from library
                jd_model = JobDescription(
                    owner_id=current_user.id,
                    title=clean_text[:50] + ("..." if len(clean_text) > 50 else ""),
                    description=clean_text,
                    content_hash=jd_hash,
                    is_archived=True
                )
                db.add(jd_model)
                db.flush()  # Obtain jd_model.id
        
    if not resumes:
        raise HTTPException(status_code=400, detail="At least one resume must be uploaded")
        
    resumes_data = []
    for resume in resumes:
        filename = resume.filename
        if not filename:
            continue
        try:
            content = await read_upload_bounded(resume)
            resumes_data.append({
                "filename": filename,
                "content": content
            })
        except FileTooLargeError as e:
            logger.warning("Recruiter upload rejected (file too large) '%s': %s", filename, e)
            raise HTTPException(status_code=413, detail="Uploaded file exceeds maximum allowed size")
        except ValueError as e:
            logger.warning("Recruiter upload rejected (invalid format) '%s': %s", filename, e)
            raise HTTPException(status_code=400, detail="Unsupported file format. Only PDF and DOCX files are allowed.")
        except Exception as e:
            logger.error("Failed to read uploaded resume file '%s': %s", filename, e)
            raise HTTPException(status_code=400, detail="Unreadable resume file")

    try:
        client_idem_key = validate_idempotency_key(request.headers.get("idempotency-key"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    content_hash = compute_submission_hash(
        endpoint="recruiter.process",
        job_description=clean_text,
        files=[(r["filename"], r["content"]) for r in resumes_data],
        extra={
            "role": clean_role,
            "jd_id": jd_id,
            "profile_id": profile_id,
            "custom_scoring_config": validated_custom_config,
        },
    )
    idem_key = build_idempotency_scope_key(
        user_id=current_user.id,
        endpoint="recruiter.process",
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

    correlation_id = resolve_correlation_id(request.headers.get("x-request-id"))

    try:
        results = await screen_resumes(
            jd_text,
            resumes_data,
            db=db,
            profile_id=profile_id,
            custom_scoring_config=validated_custom_config,
            include_recommendations=False,
        )
        
        # Save each parsed candidate resume and scan result
        from backend.services.pipeline import PersistenceStage
        persist_stage = PersistenceStage(db)

        batch_args = []
        skipped_files = list(results.get("skipped_files") or [])
        for cand in results.get("results", []):
            # Skip invalid/error files from saving
            pipeline_ctx = cand.get("pipeline_context")
            is_error_cand = (
                cand.get("status") == "error"
                or not pipeline_ctx
                or (
                    cand.get("email") == "N/A"
                    and cand.get("name") in ("Unsupported/Invalid File", "File Too Large (>5MB)", "Unreadable File")
                )
            )
            if is_error_cand:
                if not any(s.get("filename") == cand.get("filename") for s in skipped_files):
                    skipped_files.append({
                        "filename": cand.get("filename", "unknown_file"),
                        "error": cand.get("error") or cand.get("name") or "Processing Failed",
                    })
                continue
            
            batch_args.append({
                "arg": pipeline_ctx,
                "kwargs": {
                    "candidate_id": None,
                    "version": 1,
                    "label": None,
                    "label_source": "SYSTEM",
                    "job_description_id": jd_model.id,
                    "jd_text_override": clean_text if (jd_id and job_description and job_description.strip()) else None,
                    "ats_score": cand["similarity_score"],
                    "elapsed_ms": 0
                }
            })
            
        if batch_args:
            batch_results = persist_stage.execute_batch(batch_args)
            for res in batch_results:
                # If it's a context, the event is nested
                event = res.event if hasattr(res, 'event') else res
                if event.status != "success":
                    logger.error("Recruiter persistence failed: %s", event.error_message)
                    raise HTTPException(status_code=500, detail="Internal server error while saving screening results")

        db.commit()
        logger.info("Screening persisted successfully for job description ID %s", getattr(jd_model, "id", None))

        # Determine screening role title
        if clean_role:
            task_role = clean_role
        elif jd_model and jd_model.title and not jd_model.title.endswith("..."):
            task_role = jd_model.title
        else:
            first_line = clean_text.splitlines()[0].strip() if clean_text.splitlines() else clean_text[:50]
            task_role = first_line[:100] if first_line else "General Screening"

        # Sanitize candidate results for history and recruiter response (strictly without candidate recommendations or raw text or file payloads)
        clean_ranked_results = []
        for cand in results.get("results", []):
            meta = cand.get("analysis_metadata")
            if isinstance(meta, dict):
                meta = {k: v for k, v in meta.items() if k != "recommendations"}
                cand["analysis_metadata"] = meta

            clean_cand = {
                "rank": cand.get("rank"),
                "name": cand.get("name"),
                "email": cand.get("email"),
                "phone": cand.get("phone"),
                "linkedin": cand.get("linkedin"),
                "github": cand.get("github"),
                "experience": cand.get("experience", 0),
                "education": cand.get("education", "None"),
                "projects": cand.get("projects", 0),
                "similarity_score": cand.get("similarity_score", 0),
                "skill_score": cand.get("skill_score", 0),
                "experience_score": cand.get("experience_score", 0),
                "education_score": cand.get("education_score", 0),
                "projects_score": cand.get("projects_score", 0),
                "matched_skills": cand.get("matched_skills", []),
                "missing_skills": cand.get("missing_skills", []),
                "extracted_skills": cand.get("extracted_skills", []),
                "semantic_score": cand.get("semantic_score", 0.0),
                "semantic_data": cand.get("semantic_data"),
                "xai_explanations": cand.get("xai_explanations"),
                "analysis_metadata": meta
            }
            clean_ranked_results.append(clean_cand)

        # Guard against duplicate records caused by rapid retries or repeated requests
        recent_cutoff = datetime.datetime.utcnow() - datetime.timedelta(seconds=20)
        recent_duplicate = db.query(ScreeningTask).filter(
            ScreeningTask.recruiter_id == current_user.id,
            ScreeningTask.job_description == jd_text,
            ScreeningTask.resume_count == len(resumes_data),
            ScreeningTask.created_at >= recent_cutoff
        ).first()

        if not recent_duplicate:
            now = datetime.datetime.utcnow()
            screening_task = ScreeningTask(
                recruiter_id=current_user.id,
                role=task_role,
                job_description=jd_text,
                resume_count=len(resumes_data),
                ranked_results=clean_ranked_results,
                status="completed",
                attempts=1,
                max_attempts=1,
                correlation_id=correlation_id,
                jd_id=getattr(jd_model, "id", None) if isinstance(getattr(jd_model, "id", None), int) else None,
                profile_id=profile_id,
                custom_scoring_config=validated_custom_config,
                completed_at=now,
                updated_at=now,
                created_at=now,
            )
            db.add(screening_task)
            db.commit()
            logger.info("Screening task saved with ID %d for recruiter ID %d", screening_task.id, current_user.id)
        else:
            logger.info("Duplicate screening task detected within retry window; skipping history duplicate.")

        invalidate_recruiter_dashboard(current_user.id)
        
        for cand in results.get("results", []):
            cand.pop("pipeline_event", None)
            cand.pop("pipeline_context", None)
            if isinstance(cand.get("analysis_metadata"), dict):
                cand["analysis_metadata"] = {k: v for k, v in cand["analysis_metadata"].items() if k != "recommendations"}
            
        if skipped_files:
            results["skipped_files"] = skipped_files

        idempotency_service.complete(idem_key, results, status_code=200)
        return results
    except HTTPException:
        db.rollback()
        idempotency_service.release(idem_key)
        raise
    except ValueError as e:
        db.rollback()
        idempotency_service.release(idem_key)
        logger.warning("Recruiter screening validation error: %s", e)
        raise HTTPException(status_code=400, detail="Invalid screening request or unreadable file")
    except Exception as e:
        db.rollback()
        idempotency_service.release(idem_key)
        logger.exception("Error during screening:")
        raise HTTPException(status_code=500, detail="Internal server error during screening")


@router.post("/tasks", status_code=202)
@limiter.limit("5/minute")
async def enqueue_recruiter_screening_task(
    request: Request,
    job_description: Optional[str] = Form(None),
    role: Optional[str] = Form(None),
    jd_id: Optional[int] = Form(None),
    profile_id: Optional[int] = Form(None),
    custom_scoring_config: Optional[str] = Form(None),
    resumes: List[UploadFile] = File(...),
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    """Queue a durable background screening task and return HTTP 202 with task_id."""
    clean_role = role.strip() if isinstance(role, str) else ""

    if not isinstance(jd_id, int):
        try:
            jd_id = int(jd_id)
        except (TypeError, ValueError):
            jd_id = None

    if not isinstance(profile_id, int):
        try:
            profile_id = int(profile_id)
        except (TypeError, ValueError):
            profile_id = None

    base_weights = None
    if profile_id:
        from backend.models.models import ScoringProfile

        p_obj = db.query(ScoringProfile).filter(ScoringProfile.id == profile_id).first()
        if p_obj and p_obj.weights:
            w = p_obj.weights
            if isinstance(w, str):
                import json

                w = json.loads(w)
            base_weights = {k: float(v) for k, v in w.items()}

    from backend.services.policy.scoring_profile_policy import validate_and_normalize_scoring_config

    try:
        validated_custom_config = validate_and_normalize_scoring_config(custom_scoring_config, base_weights=base_weights)
    except ValueError as ve:
        raise HTTPException(status_code=400, detail=str(ve))

    if jd_id:
        jd_model = db.query(JobDescription).filter(
            JobDescription.id == jd_id,
            JobDescription.owner_id == current_user.id,
        ).first()
        if not jd_model:
            raise HTTPException(status_code=404, detail="Job description not found in your library")
        jd_text = job_description if (job_description and job_description.strip()) else jd_model.description
        clean_text = jd_text.strip()
    else:
        if not job_description or not job_description.strip():
            raise HTTPException(status_code=400, detail="Job description text is required when no jd_id is provided")
        jd_text = job_description
        clean_text = job_description.strip()
        jd_hash = compute_jd_content_hash(clean_text)
        jd_model = db.query(JobDescription).filter(
            JobDescription.owner_id == current_user.id,
            JobDescription.is_archived == False,
            (JobDescription.content_hash == jd_hash) | (JobDescription.description == clean_text),
        ).first()
        if not jd_model:
            jd_model = db.query(JobDescription).filter(
                JobDescription.owner_id == current_user.id,
                JobDescription.is_archived == True,
                (JobDescription.content_hash == jd_hash) | (JobDescription.description == clean_text),
            ).first()
        if not jd_model:
            jd_model = JobDescription(
                owner_id=current_user.id,
                title=clean_text[:50] + ("..." if len(clean_text) > 50 else ""),
                description=clean_text,
                content_hash=jd_hash,
                is_archived=True,
            )
            db.add(jd_model)
            db.flush()

    if not resumes:
        raise HTTPException(status_code=400, detail="At least one resume must be uploaded")

    uploaded_files = []
    for resume in resumes:
        filename = resume.filename
        if not filename:
            continue
        try:
            content = await read_upload_bounded(resume)
            uploaded_files.append((filename, content))
        except FileTooLargeError:
            raise HTTPException(status_code=413, detail="Uploaded file exceeds maximum allowed size")
        except ValueError:
            raise HTTPException(status_code=400, detail="Unsupported file format. Only PDF and DOCX files are allowed.")
        except Exception:
            raise HTTPException(status_code=400, detail="Unreadable resume file")

    if not uploaded_files:
        raise HTTPException(status_code=400, detail="At least one valid resume must be uploaded")

    try:
        client_idem_key = validate_idempotency_key(request.headers.get("idempotency-key"))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))

    content_hash = compute_submission_hash(
        endpoint="recruiter.tasks",
        job_description=clean_text,
        files=uploaded_files,
        extra={
            "role": clean_role,
            "jd_id": jd_id,
            "profile_id": profile_id,
            "custom_scoring_config": validated_custom_config,
        },
    )
    idem_key = build_idempotency_scope_key(
        user_id=current_user.id,
        endpoint="recruiter.tasks",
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
            detail="An identical background screening task is already being submitted.",
        )

    try:
        extracted_payload = []
        for filename, content in uploaded_files:
            raw_text = await run_in_threadpool(parse_document_text, content, filename)
            if not raw_text or not raw_text.strip():
                raise ValueError(f"Empty text extracted from '{filename}'")
            extracted_payload.append({"filename": filename, "raw_text": raw_text})

        if clean_role:
            task_role = clean_role
        elif jd_model and jd_model.title and not jd_model.title.endswith("..."):
            task_role = jd_model.title
        else:
            first_line = clean_text.splitlines()[0].strip() if clean_text.splitlines() else clean_text[:50]
            task_role = first_line[:100] if first_line else "General Screening"

        task = enqueue_screening_task(
            db,
            recruiter_id=current_user.id,
            role=task_role,
            job_description=jd_text,
            resumes_payload=extracted_payload,
            jd_id=jd_model.id if jd_model else None,
            profile_id=profile_id,
            custom_scoring_config=validated_custom_config,
            correlation_id=request.headers.get("x-request-id"),
        )
        invalidate_recruiter_dashboard(current_user.id)
        response_payload = {
            "task_id": task.id,
            "status": task.status,
            "role": task.role,
            "resume_count": task.resume_count,
            "correlation_id": task.correlation_id,
            "created_at": task.created_at.isoformat() if task.created_at else None,
        }
        idempotency_service.complete(idem_key, response_payload, status_code=202)
        return response_payload
    except HTTPException:
        db.rollback()
        idempotency_service.release(idem_key)
        raise
    except ValueError:
        db.rollback()
        idempotency_service.release(idem_key)
        raise HTTPException(status_code=400, detail="Unable to extract text from one or more uploaded resumes.")
    except Exception:
        db.rollback()
        idempotency_service.release(idem_key)
        logger.exception("Error enqueueing background screening task:")
        raise HTTPException(status_code=500, detail="Internal server error while queueing screening task")


@router.get("/tasks")
def list_recruiter_tasks(
    status: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    """List background screening tasks owned by the authenticated recruiter."""
    query = (
        db.query(ScreeningTask)
        .options(
            load_only(
                ScreeningTask.id,
                ScreeningTask.role,
                ScreeningTask.resume_count,
                ScreeningTask.status,
                ScreeningTask.attempts,
                ScreeningTask.max_attempts,
                ScreeningTask.error_message,
                ScreeningTask.correlation_id,
                ScreeningTask.created_at,
                ScreeningTask.started_at,
                ScreeningTask.completed_at,
            )
        )
        .filter(ScreeningTask.recruiter_id == current_user.id)
    )
    if status is not None and status.strip():
        normalized = status.strip().lower()
        if normalized not in VALID_TASK_STATUSES:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid task status filter. Must be one of: {', '.join(sorted(VALID_TASK_STATUSES))}",
            )
        query = query.filter(ScreeningTask.status == normalized)

    tasks = (
        query.order_by(ScreeningTask.created_at.desc(), ScreeningTask.id.desc())
        .offset(offset)
        .limit(limit)
        .all()
    )
    return [
        {
            "task_id": t.id,
            "status": t.status or "completed",
            "role": t.role,
            "resume_count": t.resume_count,
            "attempts": t.attempts,
            "max_attempts": t.max_attempts,
            "error_message": t.error_message,
            "correlation_id": t.correlation_id,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "started_at": t.started_at.isoformat() if t.started_at else None,
            "completed_at": t.completed_at.isoformat() if t.completed_at else None,
        }
        for t in tasks
    ]


@router.get("/tasks/{task_id}")
def get_recruiter_task_status(
    task_id: int,
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db),
):
    """Retrieve status and results (when completed) for a recruiter-owned screening task."""
    task = get_task_for_recruiter(db, task_id=task_id, recruiter_id=current_user.id)
    if not task:
        raise HTTPException(status_code=404, detail="Screening task not found")
    return serialize_task_status(task)

@router.get("/profiles")
def get_scoring_profiles(
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Returns all configured and seeded scoring profiles.
    """
    use_cache = cache_service.should_cache_for_session(db)
    cache_key = build_cache_key("recruiter_profiles", role="recruiter", user_id=current_user.id, scope="catalog")
    if use_cache:
        cached = cache_service.get(cache_key)
        if cached is not None:
            return cached

    from backend.models.models import ScoringProfile
    profiles = db.query(ScoringProfile).order_by(ScoringProfile.name).all()
    payload = [
        {
            "id": p.id,
            "name": p.name,
            "description": p.description,
            "target_role": p.target_role,
            "experience_level": p.experience_level,
            "domain": p.domain,
            "weights": p.weights,
            "is_default": p.is_default
        }
        for p in profiles
    ]
    if use_cache:
        cache_service.set(cache_key, payload, ttl_seconds=300)
    return payload

# ==========================================
# JD Library CRUD Endpoints
# ==========================================

@router.get("/jobs")
def list_job_descriptions(
    include_archived: bool = False,
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Retrieves all job descriptions created by the recruiter.
    Deduplicates identical descriptions in the read response without mutating database state.
    """
    use_cache = cache_service.should_cache_for_session(db)
    cache_key = build_cache_key(
        "recruiter_jobs",
        role="recruiter",
        user_id=current_user.id,
        scope="list",
        params={"include_archived": bool(include_archived)},
    )
    if use_cache:
        cached = cache_service.get(cache_key)
        if cached is not None:
            return cached

    query = db.query(JobDescription).filter(JobDescription.owner_id == current_user.id)
    if not include_archived:
        query = query.filter(JobDescription.is_archived == False)
    jds = query.order_by(
        JobDescription.is_archived.asc(),
        JobDescription.created_at.desc(),
        JobDescription.id.desc(),
    ).all()

    seen_hashes = set()
    unique_jds = []

    for j in jds:
        norm_desc = (j.description or "").strip()
        jd_hash = getattr(j, "content_hash", None)
        dedup_key = jd_hash if isinstance(jd_hash, str) and jd_hash else (compute_jd_content_hash(norm_desc) if norm_desc else None)
        if dedup_key and dedup_key in seen_hashes:
            continue
        if dedup_key:
            seen_hashes.add(dedup_key)
        unique_jds.append(j)

    payload = [
        {
            "id": j.id,
            "title": j.title,
            "name": j.title,
            "subtitle": j.subtitle,
            "description": j.description,
            "company": j.company,
            "optional_notes": j.optional_notes,
            "is_archived": j.is_archived,
            "created_at": j.created_at.isoformat() if j.created_at else None,
            "updated_at": j.updated_at.isoformat() if j.updated_at else None
        }
        for j in unique_jds
    ]
    if use_cache:
        cache_service.set(cache_key, payload, ttl_seconds=get_stats_ttl_seconds())
    return payload

@router.post("/jobs")
def create_job_description(
    title: Optional[str] = Form(None),
    name: Optional[str] = Form(None),
    subtitle: Optional[str] = Form(None),
    description: str = Form(...),
    company: Optional[str] = Form(None),
    optional_notes: Optional[str] = Form(None),
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Adds a new job description to the recruiter's library or promotes an ad-hoc JD.
    Accepts recruiter-provided JD name via either 'name' or 'title'.
    """
    # Safely extract string values to support both HTTP Form bodies and direct function calls in unit tests
    name_str = name if isinstance(name, str) else None
    title_str = title if isinstance(title, str) else None
    raw_name = name_str if name_str is not None else title_str
    clean_title = raw_name.strip() if raw_name else ""
    if not clean_title:
        raise HTTPException(status_code=400, detail="Job description name cannot be empty")
        
    clean_desc = description.strip() if isinstance(description, str) else ""
    if not clean_desc:
        raise HTTPException(status_code=400, detail="Job description text cannot be empty")

    clean_sub = subtitle if isinstance(subtitle, str) else None
    clean_comp = company if isinstance(company, str) else None
    clean_notes = optional_notes if isinstance(optional_notes, str) else None
    jd_hash = compute_jd_content_hash(clean_desc)

    # 1. If an active library JD already exists with the same description, update and return it
    existing_active = db.query(JobDescription).filter(
        JobDescription.owner_id == current_user.id,
        JobDescription.is_archived == False,
        (JobDescription.content_hash == jd_hash) | (JobDescription.description == clean_desc)
    ).first()
    if existing_active:
        existing_active.title = clean_title
        existing_active.content_hash = jd_hash
        if clean_sub is not None:
            existing_active.subtitle = clean_sub
        if clean_comp is not None:
            existing_active.company = clean_comp
        if clean_notes is not None:
            existing_active.optional_notes = clean_notes
        existing_active.updated_at = datetime.datetime.utcnow()
        db.commit()
        invalidate_recruiter_dashboard(current_user.id)
        return {
            "message": "Job description updated in library successfully",
            "id": existing_active.id,
            "title": existing_active.title,
            "name": existing_active.title
        }

    # 2. If an unsaved/ad-hoc JD exists with the same description, promote it into library
    existing_adhoc = db.query(JobDescription).filter(
        JobDescription.owner_id == current_user.id,
        JobDescription.is_archived == True,
        (JobDescription.content_hash == jd_hash) | (JobDescription.description == clean_desc)
    ).first()
    if existing_adhoc:
        existing_adhoc.is_archived = False
        existing_adhoc.title = clean_title
        existing_adhoc.content_hash = jd_hash
        if clean_sub is not None:
            existing_adhoc.subtitle = clean_sub
        if clean_comp is not None:
            existing_adhoc.company = clean_comp
        if clean_notes is not None:
            existing_adhoc.optional_notes = clean_notes
        existing_adhoc.updated_at = datetime.datetime.utcnow()
        db.commit()
        invalidate_recruiter_dashboard(current_user.id)
        return {
            "message": "Job description saved to library successfully",
            "id": existing_adhoc.id,
            "title": existing_adhoc.title,
            "name": existing_adhoc.title
        }

    # 3. Otherwise create brand new library JD
    jd = JobDescription(
        owner_id=current_user.id,
        title=clean_title,
        subtitle=clean_sub,
        description=clean_desc,
        company=clean_comp,
        optional_notes=clean_notes,
        content_hash=jd_hash,
        is_archived=False,
        created_at=datetime.datetime.utcnow(),
        updated_at=datetime.datetime.utcnow()
    )
    db.add(jd)
    db.commit()
    db.refresh(jd)
    invalidate_recruiter_dashboard(current_user.id)
    return {
        "message": "Job description created successfully",
        "id": jd.id,
        "title": jd.title,
        "name": jd.title
    }

@router.put("/jobs/{jd_id}")
def update_job_description(
    jd_id: int,
    title: Optional[str] = Form(None),
    name: Optional[str] = Form(None),
    subtitle: Optional[str] = Form(None),
    description: str = Form(...),
    company: Optional[str] = Form(None),
    optional_notes: Optional[str] = Form(None),
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Edits an existing job description in the recruiter's library.
    Accepts updated JD name via either 'name' or 'title'.
    """
    name_str = name if isinstance(name, str) else None
    title_str = title if isinstance(title, str) else None
    raw_name = name_str if name_str is not None else title_str
    clean_title = raw_name.strip() if raw_name else ""
    if not clean_title:
        raise HTTPException(status_code=400, detail="Job description name cannot be empty")
        
    clean_desc = description.strip() if isinstance(description, str) else ""
    if not clean_desc:
        raise HTTPException(status_code=400, detail="Job description text cannot be empty")

    clean_sub = subtitle if isinstance(subtitle, str) else None
    clean_comp = company if isinstance(company, str) else None
    clean_notes = optional_notes if isinstance(optional_notes, str) else None

    jd = db.query(JobDescription).filter(JobDescription.id == jd_id, JobDescription.owner_id == current_user.id).first()
    if not jd:
        raise HTTPException(status_code=404, detail="Job description not found")

    jd_hash = compute_jd_content_hash(clean_desc)
    duplicate_active = db.query(JobDescription).filter(
        JobDescription.owner_id == current_user.id,
        JobDescription.id != jd_id,
        JobDescription.is_archived == False,
        (JobDescription.content_hash == jd_hash) | (JobDescription.description == clean_desc)
    ).first()
    if duplicate_active:
        raise HTTPException(
            status_code=409,
            detail="Another active job description in your library already has the same content"
        )

    jd.title = clean_title
    if clean_sub is not None:
        jd.subtitle = clean_sub
    jd.description = clean_desc
    jd.content_hash = jd_hash
    if clean_comp is not None:
        jd.company = clean_comp
    if clean_notes is not None:
        jd.optional_notes = clean_notes
    jd.updated_at = datetime.datetime.utcnow()
    db.commit()
    db.refresh(jd)
    invalidate_recruiter_dashboard(current_user.id)
    return {
        "message": "Job description updated successfully",
        "id": jd.id,
        "title": jd.title,
        "name": jd.title
    }


@router.post("/jobs/{jd_id}/restore")
def restore_job_description(
    jd_id: int,
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Restores an archived job description back to the active library.
    """
    jd = db.query(JobDescription).filter(JobDescription.id == jd_id, JobDescription.owner_id == current_user.id).first()
    if not jd:
        raise HTTPException(status_code=404, detail="Job description not found")

    jd_hash = jd.content_hash or compute_jd_content_hash(jd.description)
    duplicate_active = db.query(JobDescription).filter(
        JobDescription.owner_id == current_user.id,
        JobDescription.id != jd_id,
        JobDescription.is_archived == False,
        (JobDescription.content_hash == jd_hash) | (JobDescription.description == (jd.description or "").strip())
    ).first()
    if duplicate_active:
        raise HTTPException(
            status_code=409,
            detail="An active job description with the same content already exists in your library"
        )

    jd.is_archived = False
    jd.updated_at = datetime.datetime.utcnow()
    db.commit()
    db.refresh(jd)
    invalidate_recruiter_dashboard(current_user.id)
    return {
        "message": "Job description restored to library successfully",
        "id": jd.id,
        "title": jd.title,
        "name": jd.title,
        "is_archived": jd.is_archived
    }

@router.delete("/jobs/{jd_id}")
def archive_job_description(
    jd_id: int,
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Soft-deletes (archives) a job description.
    """
    jd = db.query(JobDescription).filter(JobDescription.id == jd_id, JobDescription.owner_id == current_user.id).first()
    if not jd:
        raise HTTPException(status_code=404, detail="Job description not found")
        
    jd.is_archived = True
    db.commit()
    invalidate_recruiter_dashboard(current_user.id)
    return {"message": "Job description archived successfully"}

@router.delete("/jobs/{jd_id}/delete")
def delete_job_description(
    jd_id: int,
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Permanently deletes a job description from the library while preserving historical scan results and snapshots.
    """
    jd = db.query(JobDescription).filter(JobDescription.id == jd_id, JobDescription.owner_id == current_user.id).first()
    if not jd:
        raise HTTPException(status_code=404, detail="Job description not found")
        
    db.delete(jd)
    db.commit()
    invalidate_recruiter_dashboard(current_user.id)
    return {"message": "Job description deleted permanently; historical scan results preserved"}

# ==========================================
# Dashboard & Recruiter Stats Route
# ==========================================

@router.get("/stats")
def get_recruiter_stats(
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Retrieves dashboard statistics and aggregates recruiter intelligence statistics.
    """
    logger.info("Recruiter stats requested for user: %s", current_user.email)

    use_cache = cache_service.should_cache_for_session(db)
    cache_key = build_cache_key("recruiter_stats", role="recruiter", user_id=current_user.id, scope="summary")
    if use_cache:
        cached = cache_service.get(cache_key)
        if cached is not None:
            return cached

    from sqlalchemy import func
    
    # 1. Calculate aggregates directly in the database (via JobDescriptionSnapshot to preserve deleted JD history)
    stats = db.query(
        func.count(ScanResult.id),
        func.avg(ScanResult.ats_score)
    ).join(JobDescriptionSnapshot).filter(JobDescriptionSnapshot.owner_id == current_user.id).first()

    total_candidates = stats[0] or 0
    avg_score = round(stats[1], 1) if stats[1] is not None else 0.0
        
    # Intelligence statistics
    experience_sum = 0.0
    experience_count = 0
    education_counts = {}
    missing_skills_counts = {}
    matched_skills_counts = {}
    
    # 2. Fetch only the required JSON column for intelligence stats when scans exist
    metadata_records = []
    if total_candidates > 0:
        metadata_records = db.query(ScanResult.analysis_metadata).join(
            JobDescriptionSnapshot
        ).filter(JobDescriptionSnapshot.owner_id == current_user.id).all()

    for row in metadata_records:
        meta = row[0] or {}
        candidate_info = meta.get("candidate", {})
        
        # 1. Experience
        exp = candidate_info.get("experience")
        if exp is not None:
            try:
                experience_sum += float(exp)
                experience_count += 1
            except (ValueError, TypeError):
                pass
                
        # 2. Education
        edu = candidate_info.get("education")
        if edu:
            education_counts[edu] = education_counts.get(edu, 0) + 1
            
        # 3. Missing Skills
        skills_info = meta.get("skills", {})
        missing = skills_info.get("missing", [])
        for skill in missing:
            skill_lower = skill.strip().lower()
            if skill_lower:
                missing_skills_counts[skill_lower] = missing_skills_counts.get(skill_lower, 0) + 1
                
        # 4. Matched Skills
        matched = skills_info.get("matched", [])
        for skill in matched:
            skill_lower = skill.strip().lower()
            if skill_lower:
                matched_skills_counts[skill_lower] = matched_skills_counts.get(skill_lower, 0) + 1
                
    # Format and sort aggregates
    avg_experience = round(experience_sum / experience_count, 1) if experience_count > 0 else 0.0
    
    common_missing = sorted(
        [{"skill": k, "count": v} for k, v in missing_skills_counts.items()],
        key=lambda x: x["count"],
        reverse=True
    )[:5]
    
    common_matched = sorted(
        [{"skill": k, "count": v} for k, v in matched_skills_counts.items()],
        key=lambda x: x["count"],
        reverse=True
    )[:5]
    
    most_common_edu = "None"
    if education_counts:
        most_common_edu = max(education_counts, key=education_counts.get)
        
    payload = {
        "total_candidates_screened": total_candidates,
        "average_ats_score": avg_score,
        "average_experience_tenure": avg_experience,
        "most_common_education_level": most_common_edu,
        "most_common_missing_skills": common_missing,
        "most_common_matched_skills": common_matched,
        "top_recommended_improvements": [],  # Candidate resume improvements are strictly candidate-only
        "education_breakdown": [{"level": k, "count": v} for k, v in education_counts.items()]
    }
    if use_cache:
        cache_service.set(cache_key, payload, ttl_seconds=get_stats_ttl_seconds())
    return payload


@router.patch("/profile", response_model=UserProfileResponse)
def update_recruiter_profile(
    payload: RecruiterProfileUpdate,
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Update recruiter's profile information and display name.
    Strictly scoped to current_user.id derived from the verified Firebase token.
    Follows PATCH semantics: omitted fields remain unchanged.
    """
    logger.info("Recruiter profile update requested for user: %s (id: %s)", current_user.email, current_user.id)

    # 1. Update display_name on users table if provided
    if payload.display_name is not None:
        current_user.display_name = payload.display_name

    # 2. Update RecruiterProfile fields if any provided
    recruiter_profile_updates = {
        k: v for k, v in [
            ("company_name", payload.company_name),
            ("company_type", payload.company_type),
            ("hiring_domain", payload.hiring_domain),
        ] if v is not None
    }

    if recruiter_profile_updates:
        profile = db.query(RecruiterProfile).filter(RecruiterProfile.user_id == current_user.id).first()
        if not profile:
            profile = RecruiterProfile(
                user_id=current_user.id,
                company_name=payload.company_name or "N/A",
                company_type=payload.company_type or CompanyType.OTHER,
                hiring_domain=payload.hiring_domain or "N/A"
            )
            db.add(profile)
        else:
            for field, val in recruiter_profile_updates.items():
                setattr(profile, field, val)

    db.commit()
    db.refresh(current_user)
    if current_user.recruiter_profile:
        db.refresh(current_user.recruiter_profile)

    logger.info("Recruiter profile updated successfully for user: %s", current_user.email)
    return current_user

# ==========================================
# Screening History Endpoints
# ==========================================

@router.get("/history", response_model=List[ScreeningTaskSummaryResponse])
def get_screening_history(
    limit: int = 50,
    offset: int = 0,
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Retrieves the screening history runs for the authenticated recruiter,
    ordered by most recent first.
    """
    safe_limit = max(1, min(limit, 200))
    safe_offset = max(0, offset)
    tasks = (
        db.query(ScreeningTask)
        .options(
            load_only(
                ScreeningTask.id,
                ScreeningTask.role,
                ScreeningTask.resume_count,
                ScreeningTask.created_at,
            )
        )
        .filter(
            ScreeningTask.recruiter_id == current_user.id,
            ScreeningTask.status == "completed",
        )
        .order_by(ScreeningTask.created_at.desc())
        .offset(safe_offset)
        .limit(safe_limit)
        .all()
    )

    return tasks


@router.get("/history/{task_id}", response_model=ScreeningTaskDetailResponse)
def get_screening_task_detail(
    task_id: int,
    current_user: User = Depends(require_recruiter),
    db: Session = Depends(get_db)
):
    """
    Retrieves complete details for a specific screening task owned by the authenticated recruiter.
    Returns 404 if the task doesn't exist or doesn't belong to the recruiter.
    """
    task = db.query(ScreeningTask).filter(
        ScreeningTask.id == task_id,
        ScreeningTask.recruiter_id == current_user.id,
        ScreeningTask.status == "completed",
    ).first()
    
    if not task:
        raise HTTPException(status_code=404, detail="Screening task not found")
        
    sanitized_results = []
    for cand in (task.ranked_results or []):
        cand_copy = dict(cand) if isinstance(cand, dict) else cand
        if isinstance(cand_copy, dict):
            meta = cand_copy.get("analysis_metadata")
            if isinstance(meta, dict) and "recommendations" in meta:
                cand_copy["analysis_metadata"] = {k: v for k, v in meta.items() if k != "recommendations"}
        sanitized_results.append(cand_copy)

    task.ranked_results = sanitized_results
    return task
