import pytest
from backend.services.xai.formatter import format_overall_explanation

def test_format_overall_explanation_summary():
    awarded, deducted = format_overall_explanation(85.5, "SUMMARY")
    assert "85.5%" in awarded
    assert "weighted average" in deducted

def test_format_overall_explanation_detailed():
    awarded, deducted = format_overall_explanation(90.2, "DETAILED")
    assert "90.2%" in awarded
    assert "constituent components" in awarded
    assert "Component gaps" in deducted

def test_format_overall_explanation_technical():
    awarded, deducted = format_overall_explanation(77.7, "TECHNICAL")
    assert "77.7%" in awarded
    assert "skill_score * 0.50" in awarded
    assert "linear combination" in deducted

def test_format_overall_explanation_other():
    awarded, deducted = format_overall_explanation(65.0, "UNKNOWN")
    assert "65.0%" in awarded
    assert "skill_score * 0.50" in awarded
    assert "linear combination" in deducted

def test_format_projects_explanation():
    from backend.services.xai.formatter import format_projects_explanation
    # Below target
    awarded, deducted = format_projects_explanation(66.7, 2, "SUMMARY")
    assert "below the preferred target of 3 projects" in deducted
    # At target
    awarded, deducted = format_projects_explanation(100.0, 3, "SUMMARY")
    assert "Satisfies project experience standards." in deducted


def test_format_dynamic_weights_and_thresholds():
    from backend.services.xai.formatter import format_experience_explanation, format_projects_explanation
    _, deducted_exp = format_experience_explanation(60.0, 3, 0, "SUMMARY", max_experience_years=5.0)
    assert "5 years" in deducted_exp
    awarded_tech, _ = format_experience_explanation(60.0, 3, 0, "TECHNICAL", max_experience_years=5.0)
    assert "/ 5.0" in awarded_tech

    _, deducted_proj = format_projects_explanation(60.0, 3, "SUMMARY", target=5)
    assert "5 projects" in deducted_proj

    custom_weights = {"skills": 0.60, "experience": 0.20, "education": 0.10, "projects": 0.10}
    _, deducted_overall = format_overall_explanation(80.0, "SUMMARY", weights=custom_weights)
    assert "skills (60%)" in deducted_overall
    assert "experience (20%)" in deducted_overall
    awarded_overall_tech, _ = format_overall_explanation(80.0, "TECHNICAL", weights=custom_weights)
    assert "skill_score * 0.60" in awarded_overall_tech


def test_xai_builder_and_engine_skills_evidence_and_custom_profile():
    from types import SimpleNamespace
    from backend.services.skills.models import Skill
    from backend.services.semantic.models import MatchResult
    from backend.services.xai.builder import build_score_components
    from backend.services.xai.engine import XaiEngine

    py = Skill(id="python", canonical_name="Python", category="Programming Languages", subcategory="General Purpose", technology_family="Backend Development")
    k8s = Skill(id="kubernetes", canonical_name="Kubernetes", category="DevOps Tools", subcategory="Container Orchestration", technology_family="DevOps")
    empty = Skill(id="unknown", canonical_name="None", category="Unknown", subcategory="Unknown", technology_family="Unknown")

    match_results = [
        MatchResult(required_skill=py, candidate_skill=py, match_type="EXACT", confidence=1.0, weight=1.0, reason="Exact"),
        MatchResult(required_skill=k8s, candidate_skill=empty, match_type="UNKNOWN", confidence=0.0, weight=0.0, reason="Missing"),
    ]
    profile = SimpleNamespace(
        weights={"skills": 0.60, "experience": 0.20, "education": 0.10, "projects": 0.10},
        max_experience_years=5.0,
        project_target_count=4,
    )
    scoring_event = SimpleNamespace(
        skill_score=50.0,
        experience_score=60.0,
        education_score=80.0,
        projects_score=50.0,
        similarity_score=57.0,
        candidate_experience=3,
        candidate_internships=0,
        candidate_education="Master",
        candidate_projects=2,
        profile_resolved=profile,
    )

    components = build_score_components(scoring_event, match_results, doc_similarity_percentage=40.0)
    skills_comp = next(c for c in components if c.name == "Technical Skills")
    assert len(skills_comp.evidence) == 2

    explanations = XaiEngine().generate_explanations(components)
    assert "Python" in explanations["skills"]["summary"]["why_awarded"]
    assert "Kubernetes" in explanations["skills"]["summary"]["why_deducted"]
    assert "5 years" in explanations["experience"]["summary"]["why_deducted"]
    assert "4 projects" in explanations["projects"]["summary"]["why_deducted"]
    assert "skills (60%)" in explanations["overall"]["summary"]["why_deducted"]
