import { initAuthListener } from './auth.js?v=35';
import { initRouter, handleRouting } from './router.js?v=35';
import { initModals, openAuthModal } from './components/modal.js?v=35';
import { initNavbar } from './components/navbar.js?v=35';
import { initSidebar } from './components/sidebar.js?v=35';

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
            import('./pages/login.js?v=35'),
            import('./pages/signup.js?v=35'),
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
        const { initOnboarding, showOnboardingWizard } = await import('./pages/onboarding.js?v=35');
        initOnboarding();
        showOnboardingWizard();
    } else if (isRecruiterPage) {
        const { initRecruiterPage } = await import('./pages/recruiter.js?v=35');
        initRecruiterPage();
        initRouter();
        initNavbar();
        initSidebar();
        await handleRouting();
    } else if (isCandidatePage) {
        const { initCandidatePage } = await import('./pages/candidate.js?v=35');
        initCandidatePage();
        initRouter();
        initNavbar();
        initSidebar();
        await handleRouting();
    }

    // Kick off auth state listening (onAuthStateChanged triggers checkAuthStatus when ready)
    initAuthListener();
});
