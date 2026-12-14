// The backend never issues refresh tokens (login/register/sso/demo return
// only a 30-minute access_token) and has no /auth/refresh route. The old
// interceptor still POSTed a leftover `refresh_token` to /auth/refresh on
// every 401, which always 404'd before logging the user out anyway.
// An expired/invalid session must now go straight to a clean logout.

import axios from 'axios';
import axiosInstance from '../api/axiosInstance';

const KEYS = ['token', 'refresh_token', 'user'];

function seedStorage() {
    for (const s of [localStorage, sessionStorage]) {
        s.setItem('token', 'expired-access');
        s.setItem('refresh_token', 'stale-refresh');
        s.setItem('user', JSON.stringify({id: 1}));
    }
}

function respondWith(status) {
    axiosInstance.defaults.adapter = (config) =>
        Promise.reject({config, response: {status, data: {}}, isAxiosError: true});
}

describe('axiosInstance 401 handling (no refresh flow)', () => {
    let postSpy;
    let onLogout;

    beforeEach(() => {
        localStorage.clear();
        sessionStorage.clear();
        seedStorage();
        postSpy = jest.spyOn(axios, 'post').mockResolvedValue({data: {access_token: 'new'}});
        onLogout = jest.fn();
        window.addEventListener('auth:logout', onLogout);
    });

    afterEach(() => {
        postSpy.mockRestore();
        window.removeEventListener('auth:logout', onLogout);
    });

    test('a 401 never calls the missing /auth/refresh route, clears auth storage and logs out', async () => {
        respondWith(401);
        await expect(axiosInstance.get('v1/students/me')).rejects.toMatchObject({response: {status: 401}});

        expect(postSpy).not.toHaveBeenCalled();
        for (const s of [localStorage, sessionStorage]) {
            for (const k of KEYS) expect(s.getItem(k)).toBeNull();
        }
        expect(onLogout).toHaveBeenCalledTimes(1);
    });

    test('a 401 from the login endpoint (wrong password) does not log out', async () => {
        respondWith(401);
        await expect(axiosInstance.post('v1/auth/login', {})).rejects.toMatchObject({response: {status: 401}});

        expect(onLogout).not.toHaveBeenCalled();
        expect(localStorage.getItem('token')).toBe('expired-access');
    });

    test('other errors (500) leave the session alone', async () => {
        respondWith(500);
        await expect(axiosInstance.get('v1/students/me')).rejects.toMatchObject({response: {status: 500}});

        expect(onLogout).not.toHaveBeenCalled();
        expect(localStorage.getItem('token')).toBe('expired-access');
    });
});
