import React from 'react';
import { render, screen, fireEvent, within } from '@testing-library/react';
import MyStudents from '../views/teacher/mystudents/MyStudents';
import { lastSeenLabel, lastSeenOf } from '../views/teacher/mystudents/lastSeen';

jest.mock('react-router-dom', () => ({ useNavigate: () => jest.fn() }));
jest.mock('../api/search/base', () => {
    const request = jest.fn();
    return { useHttp: () => ({ request }), API_URL: '/api/', headers: () => ({}) };
});
const { useHttp } = require('../api/search/base');

// Local noon, so "today" and "yesterday" never straddle midnight in any test timezone.
const NOW = new Date(2026, 11, 14, 12, 0, 0);
const daysAgo = (n) => new Date(2026, 11, 14 - n, 9, 0, 0).toISOString();

describe('lastSeenLabel', () => {
    it('reads as bugun / kecha / N kun oldin / hech qachon', () => {
        expect(lastSeenLabel(daysAgo(0), NOW)).toBe('bugun');
        expect(lastSeenLabel(daysAgo(1), NOW)).toBe('kecha');
        expect(lastSeenLabel(daysAgo(5), NOW)).toBe('5 kun oldin');
        expect(lastSeenLabel(null, NOW)).toBe('hech qachon');
    });

    it('reads a timestamp without an offset as UTC', () => {
        const naive = new Date(Date.UTC(2026, 11, 14 - 3, 6, 0, 0)).toISOString().replace('Z', '');
        expect(lastSeenLabel(naive, NOW)).toBe('3 kun oldin');
    });

    it('prefers last_seen_at and falls back to last_login_at', () => {
        expect(lastSeenOf({ last_seen_at: daysAgo(1), last_login_at: daysAgo(4) })).toBe(daysAgo(1));
        expect(lastSeenOf({ last_seen_at: null, last_login_at: daysAgo(4) })).toBe(daysAgo(4));
        expect(lastSeenOf({})).toBe(null);
    });
});

describe('MyStudents «Oxirgi kirish» column', () => {
    const GROUPS = [{
        id: 1, name: '7-blue', students: [
            { id: 1, full_name: 'Ali', username: 'ali', last_seen_at: daysAgo(0), last_login_at: daysAgo(2) },
            { id: 2, full_name: 'Bobur', username: 'bobur', last_seen_at: null, last_login_at: null },
            { id: 3, full_name: 'Vali', username: 'vali', last_seen_at: null, last_login_at: daysAgo(6) },
        ],
    }];

    beforeEach(() => {
        jest.useFakeTimers();
        jest.setSystemTime(NOW);
        const { request } = useHttp();
        request.mockReset();
        request.mockImplementation((url) => Promise.resolve(url.includes('/groups/') ? GROUPS : []));
    });
    afterEach(() => jest.useRealTimers());

    const names = () => screen.getAllByTestId('ms-student-row').map(r => within(r).getByTestId('ms-name').textContent);

    it('shows each student\'s relative last visit', async () => {
        render(<MyStudents />);
        const row = (await screen.findByText('Bobur')).closest('[data-testid="ms-student-row"]');
        expect(within(row).getByText('hech qachon')).toBeInTheDocument();
        expect(screen.getByText('bugun')).toBeInTheDocument();
        expect(screen.getByText('6 kun oldin')).toBeInTheDocument();
    });

    it('sorts never / oldest first, then flips to most recent first', async () => {
        render(<MyStudents />);
        await screen.findByText('Bobur');
        fireEvent.click(screen.getByRole('button', { name: /Oxirgi kirish/ }));
        expect(names()).toEqual(['Bobur', 'Vali', 'Ali']);
        fireEvent.click(screen.getByRole('button', { name: /Oxirgi kirish/ }));
        expect(names()).toEqual(['Ali', 'Vali', 'Bobur']);
    });
});
