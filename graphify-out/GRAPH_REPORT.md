# Graph Report - swarm-perf-ci-docs-0e2c7a82  (2026-12-11)

## Corpus Check
- 152 files · ~252,048 words
- Verdict: corpus is large enough that graph structure adds value.

## Summary
- 1643 nodes · 3521 edges · 123 communities (95 shown, 28 thin omitted)
- Extraction: 90% EXTRACTED · 10% INFERRED · 0% AMBIGUOUS · INFERRED: 366 edges (avg confidence: 0.53)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `4bd5878a`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Run `graphify update .` after code changes (no API cost).

## Community Hubs (Navigation)
- stages.py
- test_estimator.py
- .generate_explanations
- Skill
- compute_jd_content_hash
- login.js
- candidate.js
- gsap.min.js
- recruiter.py
- tests/test_info_extractor.py
- ScrollTrigger.min.js
- UserRole
- test_layout_consistency.py
- api.js
- test_password_reset.py
- build_score_components
- r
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
- firebase-init.js
- User
- Landing Index HTML
- Nipun AI Resume Screener & Ranking System — High-Level Architecture
- loadingOverlay.js
- Q
- r
- navbar.js
- validate_skill_name
- zd
- firebase-config.example.js
- Graphify Agent Rule
- Graphify Workflow Guide
- AI Resume Screener Overview
- test_profile_and_task_details_refinement.py
- Python Dependencies
- Session
- update_job_description
- test_firebase_auth.py
- get_screening_task_detail
- auth.py
- backend/tests/test_recruiter.py
- xai/builder.py
- test_candidate_dashboard_refinement.py
- _run_jd_helper_in_node
- test_cors_configuration.py
- test_frontend_assets.py
- test_xai_and_dropzone_refinement.py
- test_formatter.py
- test_live_schema_verification_job_descriptions
- generate_experience_evidence
- legacy_process_resumes
- onboarding.js
- Chapter: Semantic Matching Evaluation & Knowledge Base Verification
- test_candidate_patch_rejects_forbidden_fields
- test_auth_modal_regression.py
- test_user
- test_career_timeline_role_grouping_logic
- test_gemini_explainer.py
- setup_candidate_mock
- test_analysis_history_expandable_job_description
- xe
- test_analysis_history_latest_version_badge_structure
- test_career_timeline_no_speculative_or_invented_claims
- test_candidate_xai_no_ai_provider_or_model_branding
- test_candidate_loading_states_centering_and_dimensions
- state.js
- process_resumes
- test_candidate_header_no_stale_analysis_snapshot_label
- test_candidate_empty_states_centering_and_width
- test_close_modal_uses_history_replace_state
- test_remediation.py
- test_modal_max_width_increased_to_820
- test_modal_max_height_is_90vh
- test_candidate_xai_no_summary_detailed_toggle
- test_career_node_version_legibility
- test_career_node_circle_legibility
- test_router_guards_dashboard_reinit_when_already_rendered
- test_career_node_date_legibility
- test_analysis_history_jd_toggle_button_text
- test_render_timeline_list_jd_presentation_and_escaping
- test_career_timeline_clean_starter_state_for_single_version
- test_recommendations_consistent_severity_labels_and_wrapping
- test_history_cards_short_jd_preview_and_accessible_delete_icon
- test_snapshot_jd_collapsed_by_default_and_toggles_without_api_call
- K
- archive_job_description
- test_confirm_password.py

## God Nodes (most connected - your core abstractions)
1. `User` - 74 edges
2. `UserRole` - 54 edges
3. `CompanyType` - 44 edges
4. `PipelineStage` - 35 edges
5. `AnalysisContext` - 33 edges
6. `request()` - 32 edges
7. `PersistenceStage` - 31 edges
8. `JobDescription` - 30 edges
9. `ScoringProfileResolutionStage` - 30 edges
10. `ResumeStatus` - 29 edges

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

## Communities (123 total, 28 thin omitted)

### Community 0 - "stages.py"
Cohesion: 0.07
Nodes (74): ResumeStatus, JobDescription, JobDescriptionSnapshot, Resume, ScanResult, ScoringProfile, AnalysisContext, Any (+66 more)

### Community 1 - "test_estimator.py"
Cohesion: 0.05
Nodes (57): Defines thresholds and priorities for AI Resume Improvement Engine…, RecommendationPolicy, Defines policy configurations for ATS scoring and weights. Removes magic…, ScoringPolicy, Any, Validates, sanitizes, and normalizes optional recruiter custom scoring…, Defines policy configurations and fallback weights for adaptive scoring…, ScoringProfilePolicy (+49 more)

### Community 2 - ".generate_explanations"
Cohesion: 0.18
Nodes (10): Any, Helper to construct a dict representation of StructuredExplanations., Generates structured multi-level explanations (SUMMARY, DETAILED, TECHNICAL)…, format_document_similarity_explanation(), format_education_explanation(), format_skills_explanation(), Any, Returns (why_awarded, why_deducted) for Document Similarity. (+2 more)

### Community 3 - "Skill"
Cohesion: 0.06
Nodes (43): get_weight(), Returns the matching weight for the given match type., MatchReason, MatchResult, BaseModel, Universal domain object representing a semantic match between a required skill…, Evaluates relationship type, confidence, and matches between two Skill objects.…, resolve_relationship() (+35 more)

### Community 4 - "compute_jd_content_hash"
Cohesion: 0.22
Nodes (9): compute_jd_content_hash(), _populate_jd_content_hash(), Computes a deterministic SHA-256 hex digest of a stripped job description., post, Restores an archived job description back to the active library., restore_job_description(), Verify POST /jobs/{jd_id}/restore unarchives a JD when no active duplicate…, test_restore_job_description_success() (+1 more)

### Community 5 - "login.js"
Cohesion: 0.23
Nodes (20): checkAuthStatus(), _doCheckAuthStatus(), hideEmailVerificationModal(), initAuthListener(), showEmailVerificationModal(), waitForAuthState(), auth, initializeLoginPage() (+12 more)

### Community 6 - "candidate.js"
Cohesion: 0.12
Nodes (30): getCandidateDetailRowHTML(), getCandidateRowHTML(), getRecruiterCandidateCardHTML(), getEmptyStateHTML(), closeCandidateAnalysisModal(), closeCandidateCompareModal(), formatScoreDelta(), initCandidatePage() (+22 more)

### Community 7 - "gsap.min.js"
Cohesion: 0.07
Nodes (10): ee(), Jd(), Kd(), Ld(), ma(), Md(), na(), Od() (+2 more)

### Community 8 - "recruiter.py"
Cohesion: 0.10
Nodes (26): Run migrations in 'offline' mode., Run migrations in 'online' mode., run_migrations_offline(), run_migrations_online(), api_route, check_db_connection(), get_db(), Tests connection to the configured database on demand (e.g. startup or health… (+18 more)

### Community 9 - "tests/test_info_extractor.py"
Cohesion: 0.06
Nodes (52): extract_education(), extract_email(), extract_experience(), extract_github(), extract_linkedin(), extract_name(), extract_phone(), extract_projects() (+44 more)

### Community 10 - "ScrollTrigger.min.js"
Cohesion: 0.07
Nodes (4): dc(), Ha(), Ia(), ob()

### Community 11 - "UserRole"
Cohesion: 0.06
Nodes (89): create_access_token(), Generates a secure JSON Web Token., CompanyType, UserRole, forgot_password(), google_login(), GoogleLoginRequest, login() (+81 more)

### Community 12 - "test_layout_consistency.py"
Cohesion: 0.15
Nodes (15): Verify .rec-main-wrapper is centered with margin-inline: auto and has no…, Workspace intelligence summary in recruiter.html must not override padding with…, Candidate dashboard Card 2 must not override font-size inline, breaking…, Stat cards must be full height in grid cells and icons must have standard…, Verify recruiter dashboard KPI cards have equal heights and summary card gap…, Verify candidate dashboard KPI cards have equal heights and consistent metrics., Verify zero horizontal scroll/overflow on all 6 viewports for recruiter and…, setup_page_mock() (+7 more)

### Community 13 - "api.js"
Cohesion: 0.11
Nodes (35): archiveJob(), compareCandidateResumes(), createJob(), deleteCandidateResume(), deleteJob(), _executeRequest(), forgotPassword(), getCandidateResumeDetails() (+27 more)

### Community 14 - "test_password_reset.py"
Cohesion: 0.08
Nodes (28): Verifies a plain text password against the hashed version using bcrypt., verify_password(), PasswordResetToken, disable_rate_limiting(), existing_user(), fixture, Test resetting password with a valid token., Temporarily disables SlowAPI rate limiting for unit tests. (+20 more)

### Community 15 - "build_score_components"
Cohesion: 0.22
Nodes (8): build_score_components(), Any, Builds the structured ScoreComponent list using the candidate's scored…, generate_skills_evidence(), Any, Generates Evidence objects for each MatchResult in semantic skill matching., Reproduces the exact candidate scenario reported by the user: - Education: 60%…, TestUserScenarioScoringComponents

### Community 16 - "r"
Cohesion: 0.12
Nodes (20): _a(), ac(), Bo(), db(), eb(), ga(), gb(), hb() (+12 more)

### Community 17 - "recruiter.js"
Cohesion: 0.14
Nodes (26): toggleButtonLoading(), populateRecruiterProfileUI(), updateStatisticCard(), applyJdSelection(), autoBalanceActiveWeights(), getCustomScoringPayload(), getSelectedProfileWeights(), hasUnsavedJdChanges() (+18 more)

### Community 18 - "Tween"
Cohesion: 0.15
Nodes (17): _assertThisInitialized(), Ec(), Fc(), gc(), ka(), qa(), t(), tb() (+9 more)

### Community 19 - "devDependencies"
Cohesion: 0.18
Nodes (10): autoprefixer, devDependencies, autoprefixer, postcss, tailwindcss, name, scripts, build:css (+2 more)

### Community 20 - "test_password_visibility_duplication.py"
Cohesion: 0.18
Nodes (10): Verify auth.css suppresses Microsoft Edge & IE native password reveal/clear…, Test Confirm Password field focus, typing, blur, refocus, and toggling in…, Verify that Password and Confirm Password visibility toggles and clear buttons…, Verify that every password-input-wrapper in index.html contains exactly ONE…, Test interactive focus, typing, blur, refocus, and toggling in Chromium/Edge., test_css_suppresses_native_ms_reveal_and_clear(), test_dom_has_exactly_one_toggle_per_password_wrapper(), test_independent_visibility_toggles_and_clear() (+2 more)

### Community 21 - "test_screening_xai_refinement.py"
Cohesion: 0.10
Nodes (21): fixture, Verify #rec-drop-zone has centered content wrapper, icon badge, primary &…, Verify dropzone content group (icon, primary text, helper) is visually and…, Verify quick view modal displays consolidated overall score, skills overview,…, Verify dropzone CSS enforces centered group alignment, min-height, hover/drag…, Verify dropzone drag events, file input, and collapsed state transition., Verify recruiter.html quick view modal structure supports the refined…, renderXaiContent must NOT render summary/detailed toggle buttons (.xai-level-… (+13 more)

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
Cohesion: 0.04
Nodes (57): get_password_hash(), Hashes a plain text password using bcrypt., CandidateProfile, candidate_a(), candidate_b(), disable_rate_limiting(), fixture, Temporarily disables SlowAPI rate limiting for unit tests. (+49 more)

### Community 31 - "Oa"
Cohesion: 0.53
Nodes (6): Bb(), Ja(), Ka(), La(), Oa(), z()

### Community 32 - "bf"
Cohesion: 0.22
Nodes (10): bf(), cf(), df(), ef(), kf(), lf(), M(), mf() (+2 more)

### Community 33 - "firebase-init.js"
Cohesion: 0.40
Nodes (3): app, googleProvider, firebaseConfig

### Community 34 - "User"
Cohesion: 0.10
Nodes (19): Restricts route access to users registered with the CANDIDATE role in…, require_candidate(), User, get_onboarding_status(), get, post, Session, Returns the user's onboarding completion status and role. (+11 more)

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
Cohesion: 0.40
Nodes (5): mc(), O(), P(), r(), wb()

### Community 48 - "navbar.js"
Cohesion: 0.16
Nodes (22): closeAuthModal(), initModals(), openAuthModal(), handleLogoNavigation(), handleLogout(), initNavbar(), collapseSidebar(), expandSidebar() (+14 more)

### Community 49 - "validate_skill_name"
Cohesion: 0.33
Nodes (9): Validates that a skill name contains reasonable characters and isn't empty,…, validate_skill_name(), test_validate_skill_name_empty_or_whitespace_only(), test_validate_skill_name_invalid_chars(), test_validate_skill_name_non_string(), test_validate_skill_name_too_long(), test_validate_skill_name_valid_common(), test_validate_skill_name_valid_special_chars() (+1 more)

### Community 63 - "test_profile_and_task_details_refinement.py"
Cohesion: 0.14
Nodes (17): Verify #btn-back-to-profile has compact secondary styling and does not stretch…, Verify Back to Profile button is compact, left-aligned, and does NOT stretch…, Verify screening task details loading state is centered horizontally and…, Verify profile layout has balanced proportions and history entries render…, Verify screening history empty state is clean, informative, and without…, Verify loading and error states use restrained editorial styling rather than…, Verify profile card padding and grid rules avoid excessive whitespace., Verify screening history section has content-driven layout and compact refresh… (+9 more)

### Community 66 - "Session"
Cohesion: 0.18
Nodes (13): get_scoring_profiles(), get_screening_history(), list_job_descriptions(), get, limit, Session, Returns all configured and seeded scoring profiles., Retrieves all job descriptions created by the recruiter. Deduplicates identical… (+5 more)

### Community 68 - "update_job_description"
Cohesion: 0.20
Nodes (10): put, Edits an existing job description in the recruiter's library. Accepts updated…, update_job_description(), Verify update_job_description correctly accepts 'name' instead of 'title'., Verify editing a JD to match another active JD of the same owner returns 409., test_update_job_description_duplicate_returns_409(), test_update_job_description_success(), test_update_job_description_unauthorized() (+2 more)

### Community 69 - "test_firebase_auth.py"
Cohesion: 0.06
Nodes (43): App, get_firebase_admin_app(), Any, Verifies a Firebase ID token using the Firebase Admin SDK. Extracts trusted…, Lazily initializes and returns the singleton Firebase Admin App. Supports: 1.…, verify_firebase_id_token(), get_current_user(), Session (+35 more)

### Community 71 - "get_screening_task_detail"
Cohesion: 0.33
Nodes (6): get_screening_task_detail(), Retrieves complete details for a specific screening task owned by the…, Verify get_screening_task_detail strips recommendations from candidate…, test_get_screening_task_detail_omits_candidate_recommendations(), test_get_screening_task_detail_owner_success(), test_get_screening_task_detail_unauthorized_or_missing()

### Community 72 - "auth.py"
Cohesion: 0.13
Nodes (15): fetch_google_certs(), get_me(), get, Registers a new user inside the database with profile_completed = False and…, Retrieves the authenticated user's profile details., signup(), verify_firebase_token(), Dispatches a secure password reset email to the specified recipient. Security… (+7 more)

### Community 74 - "backend/tests/test_recruiter.py"
Cohesion: 0.13
Nodes (21): ScreeningTask, create_job_description(), Adds a new job description to the recruiter's library or promotes an ad-hoc JD.…, Verify that JobDescription.name is an active synonym for JobDescription.title., Verify that JobDescriptionResponse correctly maps both title and name from an…, Verify create_job_description correctly accepts 'name' instead of 'title'., Verify get_recruiter_stats returns empty top_recommended_improvements even if…, Verify get_candidate_resume_details still returns recommendations for candidate… (+13 more)

### Community 75 - "xai/builder.py"
Cohesion: 0.28
Nodes (11): generate_document_similarity_evidence(), generate_education_evidence(), Generates Evidence for overall text/vocabulary overlap (TF-IDF cosine)., Generates Evidence for candidate educational background., Evidence, ExplanationItem, BaseModel, ScoreComponent (+3 more)

### Community 76 - "test_candidate_dashboard_refinement.py"
Cohesion: 0.18
Nodes (10): Verify smooth scrolling and absence of scroll locking in quick-view-body., Responsive overrides for the modal at 860px and 480px must exist., Verify that 'NEWEST VERSION' text badge is replaced with an accessible green…, Verify that candidate.js removes redundant job description from title when…, Verify uniform alignment and styling for View Analysis and Delete buttons., test_analysis_history_action_buttons_alignment(), test_analysis_history_deduplicates_duplicate_jd(), test_analysis_history_newest_indicator_is_green_dot() (+2 more)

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

### Community 83 - "test_live_schema_verification_job_descriptions"
Cohesion: 0.67
Nodes (3): Inspects live database schema to verify the table and name/title column…, test_live_schema_verification_job_descriptions(), skipif

### Community 84 - "generate_experience_evidence"
Cohesion: 0.27
Nodes (11): effective_exp_title(), generate_experience_evidence(), generate_projects_evidence(), Generates Evidence for technical projects., Generates Evidence for candidate professional experience., test_generate_experience_evidence_entry_level(), test_generate_experience_evidence_junior(), test_generate_experience_evidence_no_internships() (+3 more)

### Community 85 - "legacy_process_resumes"
Cohesion: 0.18
Nodes (11): get_profile(), legacy_process_resumes(), get, limit, post, Request, Session, UploadFile (+3 more)

### Community 86 - "onboarding.js"
Cohesion: 0.20
Nodes (16): API_BASE, API_ENDPOINTS, CANDIDATE_STATUS_VALUES, COMPANY_TYPES, MESSAGES, ROLES, ROUTES, getStepsForRole() (+8 more)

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
Cohesion: 0.14
Nodes (24): AsyncClient, _build_deterministic_fallback(), _call_gemini_content(), generate_grounded_xai_insights(), _get_shared_client(), Any, Makes HTTP request to Gemini API and parses JSON response., Safely extracts and parses JSON even if wrapped in markdown code fences or… (+16 more)

### Community 93 - "setup_candidate_mock"
Cohesion: 0.29
Nodes (7): Verify that multiple analyses for the same target role render target-role…, Verify that when only one version exists for a target role, exactly one…, Verify responsive 390px mobile behavior: stacked layout without clipping or…, setup_candidate_mock(), test_browser_candidate_dashboard_different_roles_compact_state(), test_browser_candidate_dashboard_mobile_390(), test_browser_candidate_dashboard_same_role_timeline()

### Community 95 - "xe"
Cohesion: 0.50
Nodes (4): Ud(), vd(), we(), xe()

### Community 100 - "state.js"
Cohesion: 0.13
Nodes (16): populateCandidateProfileUI(), initializeCandidateDashboard(), initializeCandidateProfile(), showCandidateProfileFeedback(), syncCompareControls(), initializeRecruiterDashboard(), getProfile(), getRecruiterStats() (+8 more)

### Community 101 - "process_resumes"
Cohesion: 0.20
Nodes (12): process_resumes(), Request, UploadFile, Screens uploaded resume files against a job description. Enforces…, test_process_resumes_rejects_invalid_custom_scoring(), anyio, Verify corrupt/unreadable files in a batch are skipped cleanly without crashing…, Verify process_resumes response strips candidate recommendations from… (+4 more)

### Community 105 - "test_remediation.py"
Cohesion: 0.06
Nodes (42): extract_text(), extract_text_from_docx(), extract_text_from_pdf(), Extract text from a PDF file., Extract text from a DOCX file, including paragraphs and tables., Route to appropriate extractor based on extension., build_analysis_metadata(), Any (+34 more)

### Community 125 - "K"
Cohesion: 0.40
Nodes (5): A(), B(), F(), G(), K()

### Community 134 - "archive_job_description"
Cohesion: 0.29
Nodes (7): archive_job_description(), delete_job_description(), delete, Soft-deletes (archives) a job description., Permanently deletes a job description from the library while preserving…, test_archive_job_description_success(), test_archive_job_description_unauthorized()

### Community 137 - "test_confirm_password.py"
Cohesion: 0.13
Nodes (14): Verify index.html contains #signup-confirm-group and #signup-confirm-password…, Verify that when opened via file:// protocol (CORS-isolated, zero-module), the…, Confirm Password field must NOT appear in Login, Forgot Password, or unrelated…, Verify signup.js exports validatePasswordMatch and gates Firebase registration., Confirm password value must never be sent to API, state, or storage., Verify auth.css defines .confirm-password-group, .is-visible, and feedback…, Verify full interactive lifecycle: reveal, clear, match, mismatch, tab…, test_auth_css_defines_smooth_transitions_and_semantic_feedback() (+6 more)

## Knowledge Gaps
- **49 isolated node(s):** `inflightGetRequests`, `sidebarLinkIds`, `COMPANY_TYPES`, `CANDIDATE_STATUS_VALUES`, `app` (+44 more)
  These have ≤1 connection - possible missing edges or undocumented components.
- **28 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `User` connect `User` to `stages.py`, `test_estimator.py`, `Session`, `compute_jd_content_hash`, `test_firebase_auth.py`, `archive_job_description`, `get_screening_task_detail`, `recruiter.py`, `auth.py`, `backend/tests/test_recruiter.py`, `UserRole`, `process_resumes`, `update_job_description`, `test_password_reset.py`, `test_cors_configuration.py`, `legacy_process_resumes`, `test_user`, `test_profile_editing.py`?**
  _High betweenness centrality (0.048) - this node is a cross-community bridge._
- **Why does `build_score_components()` connect `build_score_components` to `stages.py`, `Skill`, `xai/builder.py`, `test_formatter.py`, `generate_experience_evidence`, `_resolve_status`?**
  _High betweenness centrality (0.029) - this node is a cross-community bridge._
- **Why does `XaiEngine` connect `stages.py` to `.generate_explanations`, `Skill`, `xai/builder.py`, `test_xai_and_dropzone_refinement.py`, `test_formatter.py`?**
  _High betweenness centrality (0.029) - this node is a cross-community bridge._
- **Are the 5 inferred relationships involving `User` (e.g. with `CompanyType` and `ResumeStatus`) actually correct?**
  _`User` has 5 INFERRED edges - model-reasoned connections that need verification._
- **Are the 38 inferred relationships involving `UserRole` (e.g. with `CandidateProfile` and `JobDescription`) actually correct?**
  _`UserRole` has 38 INFERRED edges - model-reasoned connections that need verification._
- **Are the 37 inferred relationships involving `CompanyType` (e.g. with `CandidateProfile` and `JobDescription`) actually correct?**
  _`CompanyType` has 37 INFERRED edges - model-reasoned connections that need verification._
- **Are the 20 inferred relationships involving `PipelineStage` (e.g. with `AnalysisPipeline` and `ResumeStatus`) actually correct?**
  _`PipelineStage` has 20 INFERRED edges - model-reasoned connections that need verification._