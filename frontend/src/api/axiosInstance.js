import axios from 'axios';

// API_URL is computed inline here to break the circular import with
// ./search/base.js (base.js now uses axiosInstance for useHttp). Keep this
// in sync with API_URL_DOC / API_URL in base.js.
const API_URL_DOC = process.env.REACT_APP_API_URL || 'https://tech.gennis.uz/';
const API_URL = `${API_URL_DOC}api/`;

// Centralized Axios instance with interceptors for auth token management
const axiosInstance = axios.create({
    baseURL: API_URL,
    headers: { 'Content-Type': 'application/json' },
});

// ── Request interceptor: attach access token ──
// Endpoints whose responses carry teacher-authored natural-language
// content. We auto-append ?lang=ru|uz so the backend can lazily translate
// + cache. Adding it to unrelated endpoints is harmless (FastAPI ignores
// unknown query params) but scoping keeps server logs readable.
const TRANSLATABLE_PATTERNS = [
    /\/v1\/courses\/?(\?|$)/,
    /\/v1\/courses\/\d+($|\?)/,
    /\/v1\/courses\/\d+\/lessons(\?|$)/,
    /\/v1\/courses\/\d+\/lessons\/\d+($|\?)/,
    /\/v1\/courses\/\d+\/lessons\/\d+\/exercises(\?|$)/,
    /\/v1\/lessons\/\d+\/exercises(\?|$)/,
    /\/v1\/lessons\/\d+\/sample(\?|$)/,
];

axiosInstance.interceptors.request.use(
    (config) => {
        const token = localStorage.getItem('token') || sessionStorage.getItem('token');
        if (token) {
            config.headers['Authorization'] = `Bearer ${token}`;
        }
        const method = (config.method || 'get').toLowerCase();
        if (method === 'get') {
            const url = config.url || '';
            if (TRANSLATABLE_PATTERNS.some((re) => re.test(url))) {
                const lang = localStorage.getItem('lang') || 'uz';
                config.params = { ...(config.params || {}), lang };
            }
        }
        return config;
    },
    (error) => Promise.reject(error)
);

// ── Response interceptor: an expired/invalid session logs out cleanly ──
// The backend issues only a short-lived access token (no refresh token, no
// /auth/refresh route), so a 401 means the session is over: clear auth data
// from both storages (including any `refresh_token` left by older builds)
// and let AuthContext log out, which sends the user to /login.
// Auth endpoints are excluded — a 401 there is a wrong password / bad SSO
// token that the form itself reports.
const AUTH_ENDPOINTS = ['/auth/login', '/auth/register', '/auth/sso', '/auth/demo'];
const AUTH_KEYS = ['token', 'refresh_token', 'user'];

axiosInstance.interceptors.response.use(
    (response) => response,
    (error) => {
        const url = error.config?.url || '';
        if (error.response?.status === 401 && !AUTH_ENDPOINTS.some((p) => url.includes(p))) {
            for (const storage of [localStorage, sessionStorage]) {
                AUTH_KEYS.forEach((k) => storage.removeItem(k));
            }
            window.dispatchEvent(new Event('auth:logout'));
        }
        return Promise.reject(error);
    }
);

export default axiosInstance;
