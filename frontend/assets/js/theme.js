/**
 * Nipun Shared Theme Switcher (Light / Dark / System)
 *
 * Zero-FOUC inline bootstrap snippet (place at top of <head> BEFORE stylesheets):
 *
 *   <script>
 *   (function(){try{var k='nipun-theme',p=localStorage.getItem(k);if(p!=='light'&&p!=='dark'&&p!=='system'){p='system';}var d=p==='dark'||(p==='system'&&window.matchMedia&&window.matchMedia('(prefers-color-scheme: dark)').matches);var r=document.documentElement;r.classList.toggle('dark',d);r.setAttribute('data-theme',d?'dark':'light');r.setAttribute('data-theme-preference',p);}catch(e){}})();
 *   </script>
 */

const STORAGE_KEY = 'nipun-theme';
const VALID_PREFERENCES = new Set(['light', 'dark', 'system']);

const darkMediaQuery = typeof window !== 'undefined' && window.matchMedia
    ? window.matchMedia('(prefers-color-scheme: dark)')
    : null;

export function getThemePreference() {
    try {
        const stored = window.localStorage.getItem(STORAGE_KEY);
        if (stored && VALID_PREFERENCES.has(stored)) {
            return stored;
        }
    } catch (_err) {
        // Ignore storage errors (private mode / blocked storage)
    }
    return 'system';
}

export function resolveTheme(preference = getThemePreference()) {
    if (preference === 'dark') return 'dark';
    if (preference === 'light') return 'light';
    return darkMediaQuery && darkMediaQuery.matches ? 'dark' : 'light';
}

function updateThemeColorMeta(resolved) {
    const color = resolved === 'dark' ? '#0b1410' : '#eaedf0';
    let meta = document.querySelector('meta[name="theme-color"]');
    if (!meta) {
        meta = document.createElement('meta');
        meta.setAttribute('name', 'theme-color');
        document.head.appendChild(meta);
    }
    meta.setAttribute('content', color);
}

function syncSwitcherControls(preference) {
    const buttons = document.querySelectorAll('[data-theme-set]');
    buttons.forEach((btn) => {
        const value = btn.getAttribute('data-theme-set');
        const isActive = value === preference;
        btn.setAttribute('aria-pressed', isActive ? 'true' : 'false');
    });
}

export function applyTheme(preference = getThemePreference()) {
    const safePref = VALID_PREFERENCES.has(preference) ? preference : 'system';
    const resolved = resolveTheme(safePref);
    const root = document.documentElement;

    root.classList.toggle('dark', resolved === 'dark');
    root.setAttribute('data-theme', resolved);
    root.setAttribute('data-theme-preference', safePref);

    updateThemeColorMeta(resolved);
    syncSwitcherControls(safePref);

    return { preference: safePref, resolved };
}

export function setThemePreference(preference) {
    const safePref = VALID_PREFERENCES.has(preference) ? preference : 'system';
    try {
        window.localStorage.setItem(STORAGE_KEY, safePref);
    } catch (_err) {
        // Ignore storage errors
    }
    return applyTheme(safePref);
}

let initialized = false;

export function initThemeSwitcher() {
    applyTheme(getThemePreference());

    if (initialized) return;
    initialized = true;

    document.addEventListener('click', (event) => {
        const btn = event.target.closest('[data-theme-set]');
        if (!btn) return;
        const nextPref = btn.getAttribute('data-theme-set');
        if (!nextPref || !VALID_PREFERENCES.has(nextPref)) return;
        setThemePreference(nextPref);
    });

    if (darkMediaQuery) {
        const onSystemChange = () => {
            if (getThemePreference() === 'system') {
                applyTheme('system');
            }
        };
        if (typeof darkMediaQuery.addEventListener === 'function') {
            darkMediaQuery.addEventListener('change', onSystemChange);
        } else if (typeof darkMediaQuery.addListener === 'function') {
            darkMediaQuery.addListener(onSystemChange);
        }
    }

    window.addEventListener('storage', (event) => {
        if (event.key === STORAGE_KEY) {
            applyTheme(getThemePreference());
        }
    });
}

// Expose safely for non-module inspection if needed
if (typeof window !== 'undefined') {
    window.NipunTheme = {
        getThemePreference,
        setThemePreference,
        resolveTheme,
        applyTheme,
        initThemeSwitcher
    };

    if (document.readyState === 'loading') {
        document.addEventListener('DOMContentLoaded', initThemeSwitcher);
    } else {
        initThemeSwitcher();
    }
}
