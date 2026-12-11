import json
import os
import spacy
from typing import List
import re
import logging

logger = logging.getLogger("resume_screener")

from backend.services.nlp_service import nlp

# A comprehensive list of real-world technical skills to ensure accuracy
# Extracted into a JSON file for better maintainability

def load_tech_skills() -> set:
    """Loads the raw tech skills from a JSON file."""
    base_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    kb_path = os.path.join(base_dir, "knowledge_base", "tech_skills.json")
    try:
        with open(kb_path, "r", encoding="utf-8") as f:
            return set(json.load(f))
    except Exception as e:
        logger.error("Failed to load tech_skills.json: %s", e)
        return set()

TECH_SKILLS = load_tech_skills()

# Pre-compile the regex pattern for all TECH_SKILLS to optimize performance.
# We sort the skills by length descending to ensure that longer skills (e.g. "C++")
# match before shorter overlapping skills (e.g. "C"). We only care about the existence
# though, so the order is mostly for correctness if using single regex group match.
_sorted_tech_skills = sorted(TECH_SKILLS, key=len, reverse=True)
if _sorted_tech_skills:
    # Pattern explanation:
    # (?<![a-zA-Z0-9\-]) : negative lookbehind to ensure the match isn't preceded by an alphanumeric or hyphen character
    # (skill1|skill2|...) : match any of the skills
    # (?![a-zA-Z0-9\-])  : negative lookahead to ensure the match isn't followed by an alphanumeric or hyphen character
    _TECH_SKILLS_PATTERN = re.compile(
        r'(?<![a-zA-Z0-9\-])(' + '|'.join(map(re.escape, _sorted_tech_skills)) + r')(?![a-zA-Z0-9\-])'
    )
else:
    _TECH_SKILLS_PATTERN = re.compile(r'(?!)') # matches nothing if the list is empty

def extract_raw_skill_strings(text: str) -> List[str]:
    """
    Extracts key skills and technical terms as raw strings using a robust hybrid approach.
    """
    doc = nlp.make_doc(text)
    skills = set()
    text_lower = text.lower()
    
    # 1. Exact match from predefined comprehensive dictionary (optimized with single compiled regex)
    for match in _TECH_SKILLS_PATTERN.finditer(text_lower):
        skills.add(match.group(1))
    
    logger.debug("Dictionary skills found: %d", len(skills))
                
    # 2. Extract Acronyms dynamically using Regex (e.g., API, HTTP)
    # Filter out common non-skill acronyms and overly long acronyms
    NON_SKILL_ACRONYMS = {"CEO", "CTO", "CFO", "COO", "GPA", "LLC", "INC", "USA", "UK", "PDF", "CV", "ROI", "KPI", "B2B", "B2C", "PMP", "MBA", "PHD", "MS", "BS", "BA", "MA", "HR", "PR", "HTTP", "HTTPS", "QA", "VP", "SME"}
    
    for token in doc:
        is_acronym = bool(re.match(r'^[A-Z]{2,}(/[A-Z]{2,})?$', token.text))
        if is_acronym and token.text not in NON_SKILL_ACRONYMS and len(token.text) <= 6:
            skills.add(token.text.lower())
    
    logger.debug("Total skills extracted after acronym check: %d", len(skills))
            
    return sorted(list(skills))

def extract_skills(text: str):
    """
    Extracts key skills and technical terms and returns them as structured Skill domain objects.
    """
    from backend.services.skills.extractor import SkillExtractor
    extractor = SkillExtractor()
    return extractor.extract(text)
