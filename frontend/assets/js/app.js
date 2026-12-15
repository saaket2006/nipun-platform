import { initAuthListener } from './auth.js';
import { initRouter, handleRouting } from './router.js';
import { initModals, openAuthModal } from './components/modal.js';
import { initNavbar } from './components/navbar.js';
import { initSidebar } from './components/sidebar.js';

function onReady(fn) {
    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', fn);
    } else {
        fn();
    }
}

onReady(async () => {
    const pathname = window.location.pathname.toLowerCase();

    const isOnboardingPage = pathname.includes('onboarding');
    const isRecruiterPage = pathname.includes('recruiter');
    const isCandidatePage = pathname.includes('candidate');
    const isLandingPage = Boolean(document.getElementById('landing-hero') || document.getElementById('signup-form') || (!isOnboardingPage && !isRecruiterPage && !isCandidatePage));

    // Always initialize resilient modal handlers and event delegation first
    initModals();

    // Lazy-load and initialize route-specific modules only when needed
    if (isLandingPage) {
        const [{ initLoginPage }, { initSignupPage }] = await Promise.all([
            import('./pages/login.js'),
            import('./pages/signup.js'),
        ]);
        initLoginPage();
        initSignupPage();
        initRouter();
        initNavbar();
        await handleRouting();

        // Direct and resilient auth modal opening for landing buttons
        const loginBtns = document.querySelectorAll('.nav-login-btn');
        loginBtns.forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                openAuthModal('login');
            });
        });

        const signupBtns = document.querySelectorAll('.nav-signup-btn');
        signupBtns.forEach(btn => {
            btn.addEventListener('click', (e) => {
                e.preventDefault();
                openAuthModal('signup');
            });
        });
    } else if (isOnboardingPage) {
        const { initOnboarding, showOnboardingWizard } = await import('./pages/onboarding.js');
        initOnboarding();
        showOnboardingWizard();
    } else if (isRecruiterPage) {
        const { initRecruiterPage } = await import('./pages/recruiter.js');
        initRecruiterPage();
        initRouter();
        initNavbar();
        initSidebar();
        await handleRouting();
    } else if (isCandidatePage) {
        const { initCandidatePage } = await import('./pages/candidate.js');
        initCandidatePage();
        initRouter();
        initNavbar();
        initSidebar();
        await handleRouting();
    }

    // Kick off auth state listening (onAuthStateChanged triggers checkAuthStatus when ready)
    initAuthListener();
});
