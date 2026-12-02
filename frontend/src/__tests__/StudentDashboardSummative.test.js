jest.mock('lucide-react', () => new Proxy({ __esModule: true }, {
    get: (t, p) => (p in t || typeof p === 'symbol' ? t[p] : () => null),
}));
jest.mock('react-router-dom', () => ({ useNavigate: () => jest.fn() }), { virtual: true });
jest.mock('../components/appheader/AppHeader', () => () => null);

import React from 'react';
import { render, screen } from '@testing-library/react';
import StudentDashboard from '../views/student/dashboard/StudentDashboard';

const mockFetch = (me) => {
    global.fetch = jest.fn((url) => {
        let body = null;
        if (url.endsWith('v1/student/me')) body = me;
        else if (url.includes('course-stats')) body = { profile: { level: 'Beginner', total_points: 0 }, overall: {}, courses: [] };
        return Promise.resolve({ ok: body !== null, json: () => Promise.resolve(body) });
    });
};

beforeEach(() => localStorage.setItem('lang', 'uz'));

test('the summative card shows for a Turon student', async () => {
    mockFetch({ id: 1, full_name: 'A', is_turon: true, is_demo: false });
    render(<StudentDashboard />);
    expect(await screen.findByText(/Chorak yakuniy testi/)).toBeInTheDocument();
});

test('the summative card is hidden for everyone else', async () => {
    mockFetch({ id: 2, full_name: 'B', is_turon: false, is_demo: false });
    render(<StudentDashboard />);
    await screen.findByText('Loyihadan ball');
    expect(screen.queryByText(/Chorak yakuniy testi/)).not.toBeInTheDocument();
});
