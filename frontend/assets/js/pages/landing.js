/**
 * Nipun Landing Page Interactions (Screening Ledger)
 * - Strictly predefined illustrative sample data (zero anonymous live backend calls).
 * - Preserves separate verified examples without merging into a fabricated candidate.
 * - Real default scoring profile weights sourced from backend/services/policy/default_profiles.py.
 * - Accessible ARIA tablist, FAQ accordion, mobile drawer, and contact modal controls.
 */

const VERIFIED_SCORING_PROFILES = {
    general: {
        name: 'General Software Engineer',
        summary: 'Balanced scoring profile for general software engineering positions (Mid).',
        weights: { skills: 50, experience: 25, education: 15, projects: 10 }
    },
    backend: {
        name: 'Backend Developer',
        summary: 'Biased toward language/architecture skills and solid experience (Mid-Senior).',
        weights: { skills: 45, experience: 30, education: 10, projects: 15 }
    },
    devops: {
        name: 'DevOps Engineer',
        summary: 'Highlights deployment projects and cloud infrastructure experience (Senior).',
        weights: { skills: 45, experience: 30, education: 5, projects: 20 }
    },
    frontend: {
        name: 'Frontend Developer',
        summary: 'Prioritizes project counts, UI design, and core front-end skills (Mid).',
        weights: { skills: 40, experience: 20, education: 10, projects: 30 }
    },
    fresher: {
        name: 'Fresh Graduate',
        summary: 'Adjusted for early career focus on education and academic projects (Entry).',
        weights: { skills: 30, experience: 10, education: 30, projects: 30 }
    }
};

function initDemoTabs() {
    const tablist = document.getElementById('ledger-demo-tablist');
    if (!tablist) return;

    const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
    const panels = tabs
        .map((tab) => document.getElementById(tab.getAttribute('aria-controls')))
        .filter(Boolean);

    function activateTab(nextTab, shouldFocus = false) {
        tabs.forEach((tab) => {
            const selected = tab === nextTab;
            tab.setAttribute('aria-selected', selected ? 'true' : 'false');
            tab.setAttribute('tabindex', selected ? '0' : '-1');
        });
        panels.forEach((panel) => {
            const active = panel.id === nextTab.getAttribute('aria-controls');
            panel.classList.toggle('hidden', !active);
            panel.hidden = !active;
        });
        if (shouldFocus) {
            nextTab.focus();
        }
    }

    tabs.forEach((tab, index) => {
        tab.addEventListener('click', () => activateTab(tab, false));
        tab.addEventListener('keydown', (event) => {
            if (event.key === 'ArrowRight') {
                event.preventDefault();
                activateTab(tabs[(index + 1) % tabs.length], true);
            } else if (event.key === 'ArrowLeft') {
                event.preventDefault();
                activateTab(tabs[(index - 1 + tabs.length) % tabs.length], true);
            } else if (event.key === 'Home') {
                event.preventDefault();
                activateTab(tabs[0], true);
            } else if (event.key === 'End') {
                event.preventDefault();
                activateTab(tabs[tabs.length - 1], true);
            }
        });
    });
}

function initWeightProfiles() {
    const container = document.getElementById('ledger-profile-pills');
    if (!container) return;

    const buttons = Array.from(container.querySelectorAll('[data-profile-key]'));
    const summaryEl = document.getElementById('ledger-profile-summary');
    const barMap = {
        skills: {
            fill: document.getElementById('weight-bar-skills'),
            value: document.getElementById('weight-val-skills')
        },
        experience: {
            fill: document.getElementById('weight-bar-experience'),
            value: document.getElementById('weight-val-experience')
        },
        projects: {
            fill: document.getElementById('weight-bar-projects'),
            value: document.getElementById('weight-val-projects')
        },
        education: {
            fill: document.getElementById('weight-bar-education'),
            value: document.getElementById('weight-val-education')
        }
    };

    function applyProfile(key) {
        const profile = VERIFIED_SCORING_PROFILES[key];
        if (!profile) return;

        buttons.forEach((btn) => {
            btn.setAttribute('aria-pressed', btn.getAttribute('data-profile-key') === key ? 'true' : 'false');
        });

        if (summaryEl) {
            summaryEl.textContent = `${profile.name}: ${profile.summary}`;
        }

        Object.entries(profile.weights).forEach(([component, pct]) => {
            const target = barMap[component];
            if (!target) return;
            if (target.fill) {
                target.fill.style.width = `${pct}%`;
            }
            if (target.value) {
                target.value.textContent = `${pct}%`;
            }
        });
    }

    buttons.forEach((btn) => {
        btn.addEventListener('click', () => {
            applyProfile(btn.getAttribute('data-profile-key'));
        });
    });
}

function initFaqAccordion() {
    const triggers = Array.from(document.querySelectorAll('.faq-trigger'));
    triggers.forEach((trigger) => {
        trigger.addEventListener('click', () => {
            const panelId = trigger.getAttribute('aria-controls');
            const panel = panelId ? document.getElementById(panelId) : null;
            if (!panel) return;

            const isExpanded = trigger.getAttribute('aria-expanded') === 'true';
            triggers.forEach((other) => {
                const otherPanelId = other.getAttribute('aria-controls');
                const otherPanel = otherPanelId ? document.getElementById(otherPanelId) : null;
                other.setAttribute('aria-expanded', 'false');
                if (otherPanel) {
                    otherPanel.classList.add('hidden');
                }
            });

            if (!isExpanded) {
                trigger.setAttribute('aria-expanded', 'true');
                panel.classList.remove('hidden');
            }
        });
    });
}

function initLandingMobileNav() {
    const menuBtn = document.getElementById('landing-mobile-menu-btn');
    const drawer = document.getElementById('landing-mobile-drawer');
    const closeBtn = document.getElementById('landing-mobile-close-btn');
    const backdrop = document.getElementById('landing-mobile-backdrop');

    if (!menuBtn || !drawer) return;

    function openDrawer() {
        drawer.classList.remove('hidden');
        drawer.setAttribute('aria-hidden', 'false');
        menuBtn.setAttribute('aria-expanded', 'true');
    }

    function closeDrawer() {
        drawer.classList.add('hidden');
        drawer.setAttribute('aria-hidden', 'true');
        menuBtn.setAttribute('aria-expanded', 'false');
    }

    menuBtn.addEventListener('click', (event) => {
        event.stopPropagation();
        const isOpen = !drawer.classList.contains('hidden');
        if (isOpen) {
            closeDrawer();
        } else {
            openDrawer();
        }
    });

    if (closeBtn) closeBtn.addEventListener('click', closeDrawer);
    if (backdrop) backdrop.addEventListener('click', closeDrawer);

    drawer.querySelectorAll('.landing-drawer-link, [data-auth-modal]').forEach((el) => {
        el.addEventListener('click', closeDrawer);
    });

    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && !drawer.classList.contains('hidden')) {
            closeDrawer();
            menuBtn.focus();
        }
    });
}

function initContactDialog() {
    const contactModal = document.getElementById('contact-modal');
    const closeBtn = document.getElementById('close-contact-btn');
    const triggers = document.querySelectorAll('.contact-trigger-btn');

    if (!contactModal) return;

    function openContact() {
        contactModal.classList.remove('hidden');
        contactModal.setAttribute('aria-hidden', 'false');
    }

    function closeContact() {
        contactModal.classList.add('hidden');
        contactModal.setAttribute('aria-hidden', 'true');
    }

    triggers.forEach((btn) => btn.addEventListener('click', openContact));
    if (closeBtn) closeBtn.addEventListener('click', closeContact);

    contactModal.addEventListener('click', (event) => {
        if (event.target === contactModal) {
            closeContact();
        }
    });

    document.addEventListener('keydown', (event) => {
        if (event.key === 'Escape' && !contactModal.classList.contains('hidden')) {
            closeContact();
        }
    });
}

function initLandingPage() {
    const landingContainer = document.getElementById('landing-container');
    if (!landingContainer) return;

    landingContainer.classList.remove('hidden');
    initDemoTabs();
    initWeightProfiles();
    initFaqAccordion();
    initLandingMobileNav();
    initContactDialog();
}

// Keep safe global hook for router compatibility
window.initAllLandingAnimations = function () {};

if (document.readyState === 'loading') {
    document.addEventListener('DOMContentLoaded', initLandingPage);
} else {
    initLandingPage();
}
