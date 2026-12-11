import pytest
from backend.services.skill_extractor import extract_raw_skill_strings

def test_extract_raw_skill_strings():
    text = "We need someone with React and JavaScript experience, plus AWS."
    skills = extract_raw_skill_strings(text)
    assert "react" in skills
    assert "javascript" in skills
    assert "aws" in skills

    text_partial = "I have a reactor and a javascripted application."
    skills_partial = extract_raw_skill_strings(text_partial)
    assert "react" not in skills_partial
    assert "javascript" not in skills_partial

    # Test edge cases where skill is at the beginning or end
    skills_edge = extract_raw_skill_strings("React is great.")
    assert "react" in skills_edge

    skills_edge2 = extract_raw_skill_strings("I love React")
    assert "react" in skills_edge2

def test_extract_acronyms():
    text = "Familiar with REST and SOAP APIs."
    skills = extract_raw_skill_strings(text)
    assert "rest" in skills
    assert "soap" in skills


def test_tech_skills_aligned_with_skills_kb():
    import json
    from backend.services.skills.normalizer import SkillNormalizer
    from backend.services.skills.loader import reset_skills_loader_cache

    reset_skills_loader_cache()
    with open("knowledge_base/tech_skills.json", "r", encoding="utf-8") as f:
        tech_skills = json.load(f)

    normalizer = SkillNormalizer()
    unknowns = []
    for raw in tech_skills:
        res = normalizer.normalize(raw)
        if res.match_type == "unknown" or res.skill.category == "Unknown" or res.skill.technology_family == "Unknown":
            unknowns.append(raw)
    assert unknowns == []
    # Existing domain entries preserved
    assert normalizer.normalize("Radiology").skill.id == "future.medical.radiology"
    assert normalizer.normalize("Derivatives").skill.id == "future.finance.derivatives"
