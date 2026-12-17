# Graph Report - nipun-platform  (2026-12-15)

## Corpus Check
- 154 files · ~253,301 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 1658 nodes · 3606 edges · 109 communities (88 shown, 21 thin omitted)
- Extraction: 90% EXTRACTED · 10% INFERRED · 0% AMBIGUOUS · INFERRED: 365 edges (avg confidence: 0.53)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `88a5457d`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- stages.py
- test_estimator.py
- .generate_explanations
- Skill
- initializeRecruiterDashboard
- login.js
- candidate.js
- gsap.min.js
- candidate.py
- tests/test_info_extractor.py
- ScrollTrigger.min.js
- UserRole
- test_layout_consistency.py
- api.js
- test_password_reset.py
- build_score_components
- s
- recruiter.js
- Tween
- devDependencies
- test_password_visibility_duplication.py
- test_screening_xai_refinement.py
- _d
- 3f8a9c1d4e20_jd_snapshots_dedup_indexes_and_constraints.py
- yc
- ja
- jc
- landing.js
- _resolve_status
- cb
- test_profile_editing.py
- Oa
- bf
- seed_default_profiles
- User
- Landing Index HTML
- Nipun AI Resume Screener & Ranking System — High-Level Architecture
- loadingOverlay.js
- Q
- r
- constants.js
- validate_skill_name
- zd
- firebase-config.example.js
- Graphify Agent Rule
- Graphify Workflow Guide
- AI Resume Screener Overview
- test_profile_and_task_details_refinement.py
- Python Dependencies
- test_candidate_xai_modal_scrolling
- test_analysis_history_newest_indicator_is_green_dot
- test_firebase_auth.py
- routers/test_auth.py
- backend/tests/test_recruiter.py
- xai/builder.py
- test_candidate_dashboard_refinement.py
- _run_jd_helper_in_node
- test_cors_configuration.py
- test_frontend_assets.py
- test_xai_and_dropzone_refinement.py
- test_formatter.py
- generate_experience_evidence
- legacy_process_resumes
- Chapter: Semantic Matching Evaluation & Knowledge Base Verification
- test_candidate_patch_rejects_forbidden_fields
- test_auth_modal_regression.py
- test_user
- test_career_timeline_role_grouping_logic
- test_gemini_explainer.py
- setup_candidate_mock
- xe
- test_career_timeline_no_speculative_or_invented_claims
- test_candidate_xai_no_ai_provider_or_model_branding
- state.js
- test_close_modal_uses_history_replace_state
- test_remediation.py
- test_modal_max_width_increased_to_820
- test_career_node_circle_legibility
- test_router_guards_dashboard_reinit_when_already_rendered
- test_career_node_date_legibility
- test_analysis_history_jd_toggle_button_text
- test_render_timeline_list_jd_presentation_and_escaping
- test_career_timeline_clean_starter_state_for_single_version
- test_recommendations_consistent_severity_labels_and_wrapping
- test_snapshot_jd_collapsed_by_default_and_toggles_without_api_call
- K
- test_confirm_password.py

## God Nodes (most connected - your core abstractions)
1. `User` - 80 edges
2. `UserRole` - 55 edges
3. `CompanyType` - 44 edges
4. `PipelineStage` - 35 edges
5. `JobDescription` - 33 edges
6. `AnalysisContext` - 33 edges
7. `PersistenceStage` - 33 edges
8. `request()` - 32 edges
9. `Resume` - 31 edges
10. `ResumeStatus` - 30 edges

## Surprising Connections (you probably didn't know these)
- `test_actual_authenticated_request_cors_headers_on_localhost_3000()` --indirect_call--> `get_current_user()`  [INFERRED]
  tests/test_cors_configuration.py → backend/dependencies/auth_deps.py
- `test_get_recruiter_stats_empty_scans()` --calls--> `User`  [EXTRACTED]
  tests/test_recruiter.py → backend/models/models.py
- `test_backend_xai_engine_suppresses_skills_supporting_evidence()` --calls--> `XaiEngine`  [EXTRACTED]
  tests/test_xai_and_dropzone_refinement.py → backend/services/xai/engine.py
- `test_explicit_env_override_allowed_origins()` --calls--> `Settings`  [EXTRACTED]
  tests/test_cors_configuration.py → backend/config.py
- `test_settings_allowed_origins_dev_mode()` --calls--> `Settings`  [EXTRACTED]
  tests/test_cors_configuration.py → backend/config.py

## Import Cycles
- None detected.

## Communities (109 total, 21 thin omitted)

### Community 0 - "stages.py"
Cohesion: 0.07
Nodes (78): ResumeStatus, JobDescription, JobDescriptionSnapshot, Resume, ScanResult, ScoringProfile, AnalysisContext, Any (+70 more)

### Community 1 - "test_estimator.py"
Cohesion: 0.05
Nodes (57): Defines thresholds and priorities for AI Resume Improvement Engine…, RecommendationPolicy, Defines policy configurations for ATS scoring and weights. Removes magic…, ScoringPolicy, Any, Validates, sanitizes, and normalizes optional recruiter custom scoring…, Defines policy configurations and fallback weights for adaptive scoring…, ScoringProfilePolicy (+49 more)

### Community 2 - ".generate_explanations"
Cohesion: 0.18
Nodes (10): Any, Helper to construct a dict representation of StructuredExplanations., Generates structured multi-level explanations (SUMMARY, DETAILED, TECHNICAL)…, format_document_similarity_explanation(), format_education_explanation(), format_skills_explanation(), Any, Returns (why_awarded, why_deducted) for Document Similarity. (+2 more)

### Community 3 - "Skill"
Cohesion: 0.06
Nodes (43): get_weight(), Returns the matching weight for the given match type., MatchReason, MatchResult, BaseModel, Universal domain object representing a semantic match between a required skill…, Evaluates relationship type, confidence, and matches between two Skill objects.…, resolve_relationship() (+35 more)

### Community 4 - "initializeRecruiterDashboard"
Cohesion: 0.19
Nodes (12): populateCandidateProfileUI(), populateRecruiterProfileUI(), updateStatisticCard(), initializeCandidateProfile(), showCandidateProfileFeedback(), initializeRecruiterDashboard(), initializeRecruiterProfile(), showRecruiterProfileFeedback() (+4 more)

### Community 5 - "login.js"
Cohesion: 0.17
Nodes (23): checkAuthStatus(), _doCheckAuthStatus(), hideEmailVerificationModal(), initAuthListener(), showEmailVerificationModal(), waitForAuthState(), app, auth (+15 more)

### Community 6 - "candidate.js"
Cohesion: 0.16
Nodes (17): clearCandidateWorkspaceState(), closeCandidateAnalysisModal(), closeCandidateCompareModal(), formatScoreDelta(), initCandidatePage(), initCompareModalEvents(), isDuplicateJobDescription(), normalizeJobDescriptionText() (+9 more)

### Community 7 - "gsap.min.js"
Cohesion: 0.06
Nodes (14): Ec(), ee(), Fc(), Jd(), Kd(), Ld(), ma(), Md() (+6 more)

### Community 8 - "candidate.py"
Cohesion: 0.07
Nodes (40): Run migrations in 'offline' mode., Run migrations in 'online' mode., run_migrations_offline(), run_migrations_online(), api_route, check_db_connection(), get_db(), Tests connection to the configured database on demand (e.g. startup or health… (+32 more)

### Community 9 - "tests/test_info_extractor.py"
Cohesion: 0.06
Nodes (53): extract_education(), extract_email(), extract_experience(), extract_github(), extract_linkedin(), extract_name(), extract_phone(), extract_projects() (+45 more)

### Community 10 - "ScrollTrigger.min.js"
Cohesion: 0.07
Nodes (4): dc(), Ha(), Ia(), ob()

### Community 11 - "UserRole"
Cohesion: 0.08
Nodes (67): create_access_token(), Generates a secure JSON Web Token., CompanyType, UserRole, forgot_password(), get_me(), google_login(), GoogleLoginRequest (+59 more)

### Community 12 - "test_layout_consistency.py"
Cohesion: 0.15
Nodes (15): Verify .rec-main-wrapper is centered with margin-inline: auto and has no…, Workspace intelligence summary in recruiter.html must not override padding with…, Candidate dashboard Card 2 must not override font-size inline, breaking…, Stat cards must be full height in grid cells and icons must have standard…, Verify recruiter dashboard KPI cards have equal heights and summary card gap…, Verify candidate dashboard KPI cards have equal heights and consistent metrics., Verify zero horizontal scroll/overflow on all 6 viewports for recruiter and…, setup_page_mock() (+7 more)

### Community 13 - "api.js"
Cohesion: 0.11
Nodes (36): archiveJob(), compareCandidateResumes(), createJob(), deleteCandidateResume(), deleteJob(), _executeRequest(), forgotPassword(), getCandidateResumeDetails() (+28 more)

### Community 14 - "test_password_reset.py"
Cohesion: 0.08
Nodes (28): Verifies a plain text password against the hashed version using bcrypt., verify_password(), PasswordResetToken, disable_rate_limiting(), existing_user(), fixture, Test resetting password with a valid token., Temporarily disables SlowAPI rate limiting for unit tests. (+20 more)

### Community 15 - "build_score_components"
Cohesion: 0.22
Nodes (8): build_score_components(), Any, Builds the structured ScoreComponent list using the candidate's scored…, generate_skills_evidence(), Any, Generates Evidence objects for each MatchResult in semantic skill matching., Reproduces the exact candidate scenario reported by the user: - Education: 60%…, TestUserScenarioScoringComponents

### Community 16 - "s"
Cohesion: 0.13
Nodes (22): renderCandidateAnalysisResults(), renderRecommendations(), renderXaiContent(), _a(), ac(), Bo(), db(), eb() (+14 more)

### Community 17 - "recruiter.js"
Cohesion: 0.12
Nodes (35): getCandidateDetailRowHTML(), getCandidateRowHTML(), getRecruiterCandidateCardHTML(), getEmptyStateHTML(), toggleButtonLoading(), applyJdSelection(), autoBalanceActiveWeights(), clearRecruiterWorkspaceState() (+27 more)

### Community 18 - "Tween"
Cohesion: 0.17
Nodes (16): _assertThisInitialized(), gc(), ka(), qa(), t(), tb(), Timeline(), Tween() (+8 more)

### Community 19 - "devDependencies"
Cohesion: 0.18
Nodes (10): autoprefixer, devDependencies, autoprefixer, postcss, tailwindcss, name, scripts, build:css (+2 more)

### Community 20 - "test_password_visibility_duplication.py"
Cohesion: 0.18
Nodes (10): Verify auth.css suppresses Microsoft Edge & IE native password reveal/clear…, Test Confirm Password field focus, typing, blur, refocus, and toggling in…, Verify that Password and Confirm Password visibility toggles and clear buttons…, Verify that every password-input-wrapper in index.html contains exactly ONE…, Test interactive focus, typing, blur, refocus, and toggling in Chromium/Edge., test_css_suppresses_native_ms_reveal_and_clear(), test_dom_has_exactly_one_toggle_per_password_wrapper(), test_independent_visibility_toggles_and_clear() (+2 more)

### Community 21 - "test_screening_xai_refinement.py"
Cohesion: 0.10
Nodes (22): test_browser_recruiter_archived_jd_controls(), fixture, Verify #rec-drop-zone has centered content wrapper, icon badge, primary &…, Verify dropzone content group (icon, primary text, helper) is visually and…, Verify quick view modal displays consolidated overall score, skills overview,…, Verify dropzone CSS enforces centered group alignment, min-height, hover/drag…, Verify dropzone drag events, file input, and collapsed state transition., Verify recruiter.html quick view modal structure supports the refined… (+14 more)

### Community 22 - "_d"
Cohesion: 0.25
Nodes (11): be(), _d(), ea(), fa(), ia(), ie(), je(), ke() (+3 more)

### Community 23 - "3f8a9c1d4e20_jd_snapshots_dedup_indexes_and_constraints.py"
Cohesion: 0.47
Nodes (4): _compute_hash(), _create_index_if_missing(), Upgrade schema: snapshots, content_hash, backfills, FK updates, indexes, unique…, upgrade()

### Community 24 - "yc"
Cohesion: 0.22
Nodes (11): Fa(), Ga(), mb(), oc(), qc(), rc(), Ta(), ub() (+3 more)

### Community 25 - "ja"
Cohesion: 0.28
Nodes (9): Aa(), Animation(), ha(), ja(), Jc(), Lc(), Ra(), Sa() (+1 more)

### Community 26 - "jc"
Cohesion: 0.22
Nodes (9): Ab(), J(), jc(), kb(), lc(), Ra(), rb(), Sa() (+1 more)

### Community 27 - "landing.js"
Cohesion: 0.44
Nodes (9): initCounters(), initFeatureStack(), initHeroAnimation(), initNavbarEffects(), initStoryAnimation(), initWalkthrough(), initAllLandingAnimations(), initLandingMobileNav() (+1 more)

### Community 28 - "_resolve_status"
Cohesion: 0.22
Nodes (7): _resolve_status(), parametrize, Unit and boundary tests for candidate scoring status logic. Audits the existing…, Demonstrates the mathematical anomalies under current hardcoded thresholds: 1.…, Tests the status resolution function with exact boundaries., TestCurrentThresholdDisparities, TestResolveStatusBoundaries

### Community 29 - "cb"
Cohesion: 0.29
Nodes (7): Ab(), Bb(), cb(), Context(), Ew(), fb(), zb()

### Community 30 - "test_profile_editing.py"
Cohesion: 0.05
Nodes (39): candidate_user(), disable_rate_limiting(), fixture, Temporarily disables SlowAPI rate limiting for unit tests., Candidate partial update changes only provided field, preserving others., Recruiter can update display_name., Recruiter can update company_name, company_type, and hiring_domain., Recruiter partial update changes only provided field, preserving others. (+31 more)

### Community 31 - "Oa"
Cohesion: 0.53
Nodes (6): Bb(), Ja(), Ka(), La(), Oa(), z()

### Community 32 - "bf"
Cohesion: 0.22
Nodes (10): bf(), cf(), df(), ef(), kf(), lf(), M(), mf() (+2 more)

### Community 33 - "seed_default_profiles"
Cohesion: 0.29
Nodes (6): Startup event handler: verify database connectivity and seed default profiles., startup_event(), Session, Checks if scoring profiles exist in the database; if not, seeds missing default…, seed_default_profiles(), on_event

### Community 34 - "User"
Cohesion: 0.08
Nodes (30): User, candidate_status(), delete_candidate_resume(), get_candidate_resume_details(), get_candidate_resumes(), get_candidate_stats(), delete, get (+22 more)

### Community 35 - "Landing Index HTML"
Cohesion: 0.40
Nodes (5): Nipun Main Branding Image, Candidate Portal HTML, Landing Index HTML, Onboarding Portal HTML, Recruiter Dashboard HTML

### Community 36 - "Nipun AI Resume Screener & Ranking System — High-Level Architecture"
Cohesion: 0.29
Nodes (6): Authentication & Authorization Boundaries, Deployment Boundaries, Major Components & Services, Nipun AI Resume Screener & Ranking System — High-Level Architecture, Primary Data Stores, System Overview

### Community 37 - "loadingOverlay.js"
Cohesion: 0.50
Nodes (3): loadingOverlay, STAGES, STATUS_MESSAGES

### Community 38 - "Q"
Cohesion: 0.50
Nodes (4): la(), Q(), Gb(), Hb()

### Community 39 - "r"
Cohesion: 0.50
Nodes (4): mc(), O(), P(), r()

### Community 48 - "constants.js"
Cohesion: 0.13
Nodes (27): closeAuthModal(), initModals(), openAuthModal(), handleLogoNavigation(), handleLogout(), initNavbar(), collapseSidebar(), expandSidebar() (+19 more)

### Community 49 - "validate_skill_name"
Cohesion: 0.33
Nodes (9): Validates that a skill name contains reasonable characters and isn't empty,…, validate_skill_name(), test_validate_skill_name_empty_or_whitespace_only(), test_validate_skill_name_invalid_chars(), test_validate_skill_name_non_string(), test_validate_skill_name_too_long(), test_validate_skill_name_valid_common(), test_validate_skill_name_valid_special_chars() (+1 more)

### Community 63 - "test_profile_and_task_details_refinement.py"
Cohesion: 0.14
Nodes (17): Verify #btn-back-to-profile has compact secondary styling and does not stretch…, Verify Back to Profile button is compact, left-aligned, and does NOT stretch…, Verify screening task details loading state is centered horizontally and…, Verify profile layout has balanced proportions and history entries render…, Verify screening history empty state is clean, informative, and without…, Verify loading and error states use restrained editorial styling rather than…, Verify profile card padding and grid rules avoid excessive whitespace., Verify screening history section has content-driven layout and compact refresh… (+9 more)

### Community 69 - "test_firebase_auth.py"
Cohesion: 0.05
Nodes (47): App, get_firebase_admin_app(), Any, Verifies a Firebase ID token using the Firebase Admin SDK. Extracts trusted…, Lazily initializes and returns the singleton Firebase Admin App. Supports: 1.…, verify_firebase_id_token(), get_current_user(), Session (+39 more)

### Community 72 - "routers/test_auth.py"
Cohesion: 0.24
Nodes (7): fetch_google_certs(), test_fetch_google_certs_error(), test_fetch_google_certs_success(), test_fetch_google_certs_timeout(), Verifies that after screening, stats and history return fresh authoritative…, test_candidate_dashboard_stats_and_history_lifecycle(), Exception

### Community 74 - "backend/tests/test_recruiter.py"
Cohesion: 0.04
Nodes (86): compute_jd_content_hash(), _populate_jd_content_hash(), Computes a deterministic SHA-256 hex digest of a stripped job description., archive_job_description(), create_job_description(), delete_job_description(), get_recruiter_stats(), get_scoring_profiles() (+78 more)

### Community 75 - "xai/builder.py"
Cohesion: 0.28
Nodes (11): generate_document_similarity_evidence(), generate_education_evidence(), Generates Evidence for overall text/vocabulary overlap (TF-IDF cosine)., Generates Evidence for candidate educational background., Evidence, ExplanationItem, BaseModel, ScoreComponent (+3 more)

### Community 76 - "test_candidate_dashboard_refinement.py"
Cohesion: 0.08
Nodes (24): Verify handleCandidateRouting never injects 'Analysis Snapshot' into #cand-…, Verify History cards use a fixed JD preview without Show more/less toggle,…, Verify that latest version badge contains independent green dot and accessible…, Verify that Summary/Detailed toggle buttons and handler are completely removed., Verify that both dashboard and timeline loading containers are compact and…, Verify that empty states have centered icons and Analysis History uses full…, quick-view-card max-height must be 90vh., Responsive overrides for the modal at 860px and 480px must exist. (+16 more)

### Community 77 - "_run_jd_helper_in_node"
Cohesion: 0.50
Nodes (4): Execute the actual normalizeJobDescriptionText / isDuplicateJobDescription…, Verify isDuplicateJobDescription distinguishes genuine duplicates from distinct…, _run_jd_helper_in_node(), test_duplicate_jd_detection_behavior_cases()

### Community 78 - "test_cors_configuration.py"
Cohesion: 0.13
Nodes (15): Return configured JWT_SECRET or fail loudly if empty., Settings, parametrize, Verify that untrusted origins do not receive CORS permission., Verify that an unauthenticated GET request from http://localhost:3000 includes…, Verify that in development mode (DEBUG=True), allowed origins include both dev…, Verify that in production mode (DEBUG=False), dev origins are excluded and prod…, Verify that when ALLOWED_ORIGINS env var is provided, it is parsed and honored… (+7 more)

### Community 79 - "test_frontend_assets.py"
Cohesion: 0.05
Nodes (38): Verify frontend/firebase-config.js exists and is valid JavaScript exporting…, Verify recruiter.html contains the full quick view modal and candidate.html…, Verify candidate card renders quick view button with data attributes and…, Verify recruiter profile has horizontal side-by-side layout, pencil icon…, Verify recruiter screening history has a compact icon-only refresh button with…, Verify that frontend/firebase-config.js is not ignored by .gitignore., Verify recruiter pages hide candidate recommendations while candidate views…, Verify recruiter screening has explicit reset controls and state reset… (+30 more)

### Community 80 - "test_xai_and_dropzone_refinement.py"
Cohesion: 0.20
Nodes (11): Verify Quick View modal displays consolidated Skills Overview and NO per-skill…, Verify dropzone and action button have matching widths and perfectly centered…, Verify that recruiter.js explicitly suppresses per-skill Supporting Evidence…, Verify that candidate.js also suppresses per-skill Supporting Evidence cards in…, Verify dropzones in recruiter and candidate have unified .drop-zone-content and…, setup_page_mock(), test_browser_dropzone_and_action_button_alignment(), test_browser_quick_view_no_redundant_skills_evidence() (+3 more)

### Community 81 - "test_formatter.py"
Cohesion: 0.26
Nodes (12): format_experience_explanation(), format_overall_explanation(), format_projects_explanation(), Returns (why_awarded, why_deducted) for Projects component., Returns (why_awarded, why_deducted) for Overall Score., Returns (why_awarded, why_deducted) for Experience component., test_format_dynamic_weights_and_thresholds(), test_format_overall_explanation_detailed() (+4 more)

### Community 84 - "generate_experience_evidence"
Cohesion: 0.27
Nodes (11): effective_exp_title(), generate_experience_evidence(), generate_projects_evidence(), Generates Evidence for technical projects., Generates Evidence for candidate professional experience., test_generate_experience_evidence_entry_level(), test_generate_experience_evidence_junior(), test_generate_experience_evidence_no_internships() (+3 more)

### Community 85 - "legacy_process_resumes"
Cohesion: 0.18
Nodes (11): get_profile(), legacy_process_resumes(), get, limit, post, Request, Session, UploadFile (+3 more)

### Community 87 - "Chapter: Semantic Matching Evaluation & Knowledge Base Verification"
Cohesion: 0.07
Nodes (26): 1. Executive Summary & Evaluation Scope, 2.1 Canonical Knowledge Base & Taxonomy Structure, 2.2 Relationship Categories & Deterministic Policy Weights, 2.3 Rule Precedence Cascade, 2.4 Multi-Skill Scoring Formula, 2. Methodology & Mathematical Formulation, 3.1 Total Evaluation Case Construction (Total $N = 317$), 3.2 Match Type Distribution (Experiment A) (+18 more)

### Community 88 - "test_candidate_patch_rejects_forbidden_fields"
Cohesion: 0.40
Nodes (5): parametrize, PATCH endpoint rejects unknown/forbidden fields with 422 Unprocessable Entity., PATCH endpoint rejects unknown/forbidden fields with 422 Unprocessable Entity., test_candidate_patch_rejects_forbidden_fields(), test_recruiter_patch_rejects_forbidden_fields()

### Community 89 - "test_auth_modal_regression.py"
Cohesion: 0.12
Nodes (16): Verify app.js handles readyState interactive/complete so module execution never…, Verify router.js integrates with modal.js for auth routing., Verify index.html contains exactly one #auth-modal element., Verify #auth-modal has login and signup tabs and planes., Verify all key CTA buttons in index.html possess resilient data-auth-modal…, Verify modal.js exports explicit openAuthModal and closeAuthModal functions., Verify modal.js attaches event delegation on document to handle auth triggers…, Verify app.js actively calls initModals() during page initialization. (+8 more)

### Community 90 - "test_user"
Cohesion: 0.25
Nodes (8): anyio_backend(), client(), db_session(), fixture, Create a new database session for a test., Create a test client using the test database., Creates a test user in the database., test_user()

### Community 92 - "test_gemini_explainer.py"
Cohesion: 0.13
Nodes (25): AsyncClient, _build_deterministic_fallback(), _call_gemini_content(), generate_grounded_xai_insights(), _get_shared_client(), Any, Makes HTTP request to Gemini API and parses JSON response., Safely extracts and parses JSON even if wrapped in markdown code fences or… (+17 more)

### Community 93 - "setup_candidate_mock"
Cohesion: 0.25
Nodes (8): Verify that multiple analyses for the same target role render target-role…, Verify that when only one version exists for a target role, exactly one…, Verify responsive 390px mobile behavior: stacked layout without clipping or…, setup_candidate_mock(), test_browser_candidate_dashboard_different_roles_compact_state(), test_browser_candidate_dashboard_mobile_390(), test_browser_candidate_dashboard_same_role_timeline(), test_browser_candidate_resume_comparison_modal()

### Community 95 - "xe"
Cohesion: 0.50
Nodes (4): Ud(), vd(), we(), xe()

### Community 100 - "state.js"
Cohesion: 0.16
Nodes (14): getStepsForRole(), hideObError(), initializeOnboardingPage, initOnboarding(), showObError(), showOnboardingWizard(), submitOnboarding(), updateOnboardingUI() (+6 more)

### Community 105 - "test_remediation.py"
Cohesion: 0.05
Nodes (54): process_candidate_resume(), limit, post, Request, UploadFile, Evaluates a candidate's resume against a pasted job description using the…, extract_text(), extract_text_from_docx() (+46 more)

### Community 125 - "K"
Cohesion: 0.40
Nodes (5): A(), B(), F(), G(), K()

### Community 137 - "test_confirm_password.py"
Cohesion: 0.13
Nodes (14): Verify index.html contains #signup-confirm-group and #signup-confirm-password…, Verify that when opened via file:// protocol (CORS-isolated, zero-module), the…, Confirm Password field must NOT appear in Login, Forgot Password, or unrelated…, Verify signup.js exports validatePasswordMatch and gates Firebase registration., Confirm password value must never be sent to API, state, or storage., Verify auth.css defines .confirm-password-group, .is-visible, and feedback…, Verify full interactive lifecycle: reveal, clear, match, mismatch, tab…, test_auth_css_defines_smooth_transitions_and_semantic_feedback() (+6 more)

## Knowledge Gaps
- **49 isolated node(s):** `inflightGetRequests`, `sidebarLinkIds`, `COMPANY_TYPES`, `CANDIDATE_STATUS_VALUES`, `app` (+44 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **21 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `User` connect `User` to `stages.py`, `test_estimator.py`, `test_firebase_auth.py`, `candidate.py`, `test_remediation.py`, `backend/tests/test_recruiter.py`, `UserRole`, `routers/test_auth.py`, `test_password_reset.py`, `test_cors_configuration.py`, `legacy_process_resumes`, `test_user`, `test_profile_editing.py`?**
  _High betweenness centrality (0.065) - this node is a cross-community bridge._
- **Why does `XaiEngine` connect `stages.py` to `.generate_explanations`, `Skill`, `xai/builder.py`, `test_xai_and_dropzone_refinement.py`, `test_formatter.py`?**
  _High betweenness centrality (0.030) - this node is a cross-community bridge._
- **Why does `s()` connect `s` to `bf`, `gsap.min.js`, `recruiter.js`, `Tween`, `_d`, `cb`?**
  _High betweenness centrality (0.026) - this node is a cross-community bridge._
- **Are the 5 inferred relationships involving `User` (e.g. with `CompanyType` and `ResumeStatus`) actually correct?**
  _`User` has 5 INFERRED edges - model-reasoned connections that need verification._
- **Are the 38 inferred relationships involving `UserRole` (e.g. with `CandidateProfile` and `JobDescription`) actually correct?**
  _`UserRole` has 38 INFERRED edges - model-reasoned connections that need verification._
- **Are the 37 inferred relationships involving `CompanyType` (e.g. with `CandidateProfile` and `JobDescription`) actually correct?**
  _`CompanyType` has 37 INFERRED edges - model-reasoned connections that need verification._
- **Are the 20 inferred relationships involving `PipelineStage` (e.g. with `AnalysisPipeline` and `ResumeStatus`) actually correct?**
  _`PipelineStage` has 20 INFERRED edges - model-reasoned connections that need verification._