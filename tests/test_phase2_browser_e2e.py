import pytest
from tests.test_candidate_dashboard_refinement import setup_candidate_mock, MOCK_CANDIDATE_RESUMES_SAME_ROLE
from tests.test_screening_xai_refinement import setup_page_mock


@pytest.mark.browser
def test_browser_candidate_resume_comparison_modal():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page_errors = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        setup_candidate_mock(page, MOCK_CANDIDATE_RESUMES_SAME_ROLE)
        page.route("**/api/candidate/resumes/compare*", lambda r: r.fulfill(
            status=200,
            content_type="application/json",
            body='''{
                "baseline": {"id": 101, "version": 1, "label": "Full Stack V1", "created_at": "2026-11-09T10:00:00Z", "ats_score": 74.0, "jd_title": "Backend Engineer", "matched_skills": ["React"], "missing_skills": ["Node.js", "Docker"], "extracted_skills": ["React"], "xai_components": [{"name": "Technical Skills", "raw_score": 70.0, "weight": 0.5, "weighted_score": 35.0}]},
                "target": {"id": 102, "version": 2, "label": "Full Stack V2", "created_at": "2026-11-11T10:00:00Z", "ats_score": 88.0, "jd_title": "Senior Full Stack Engineer", "matched_skills": ["React", "Node.js"], "missing_skills": ["Docker"], "extracted_skills": ["React", "Node.js"], "xai_components": [{"name": "Technical Skills", "raw_score": 88.0, "weight": 0.5, "weighted_score": 44.0}]},
                "score_delta": 14.0,
                "component_deltas": [{"name": "Technical Skills", "baseline_raw_score": 70.0, "target_raw_score": 88.0, "raw_delta": 18.0, "baseline_weighted_score": 35.0, "target_weighted_score": 44.0, "weighted_delta": 9.0}],
                "gained_skills": ["Node.js"],
                "lost_skills": [],
                "resolved_missing_skills": ["Node.js"],
                "remaining_missing_skills": ["Docker"],
                "same_jd": false
            }'''
        ))

        page.goto("http://localhost:8085/candidate.html#/candidate/dashboard", wait_until="domcontentloaded")
        page.wait_for_selector("#cand-compare-btn:not([disabled])", state="visible", timeout=10000)

        page.locator("#cand-compare-btn").click()

        modal = page.locator("#cand-compare-modal")
        modal.wait_for(state="visible", timeout=5000)
        modal.get_by_text("+14.0").wait_for(state="visible", timeout=5000)
        modal_text = modal.inner_text()
        assert "+14.0" in modal_text
        assert "Node.js" in modal_text
        assert "different" in modal_text.lower()

        page.keyboard.press("Escape")
        page.wait_for_timeout(200)
        assert modal.is_hidden()
        assert not page_errors, f"Page errors occurred: {page_errors}"
        browser.close()


@pytest.mark.browser
def test_browser_recruiter_archived_jd_controls():
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1280, "height": 800})
        page_errors = []
        page.on("pageerror", lambda err: page_errors.append(str(err)))

        setup_page_mock(page)
        page.route("**/api/recruiter/jobs*", lambda r: r.fulfill(
            status=200,
            content_type="application/json",
            body='[{"id": 10, "title": "Archived JD", "name": "Archived JD", "description": "Python FastAPI", "is_archived": true}]'
            if "include_archived=true" in r.request.url
            else '[{"id": 11, "title": "Active JD", "name": "Active JD", "description": "React TS", "is_archived": false}]'
        ))

        page.goto("http://localhost:8085/recruiter.html#/recruiter/screen", wait_until="domcontentloaded")
        page.wait_for_selector("#rec-jd-include-archived", state="visible", timeout=10000)

        page.locator("#rec-jd-include-archived").check()
        page.wait_for_timeout(400)

        page.locator("#rec-jd-select").select_option("10")
        page.wait_for_timeout(200)

        assert page.locator("#btn-restore-jd").is_visible()
        assert page.locator("#btn-delete-jd-permanent").is_visible()
        assert not page_errors, f"Page errors occurred: {page_errors}"
        browser.close()
