jest.mock('lucide-react', () => new Proxy({ __esModule: true }, {
    get: (t, p) => (p in t || typeof p === 'symbol' ? t[p] : () => null),
}));

const mockRequest = jest.fn();
const mockNavigate = jest.fn();
jest.mock('../api/search/base', () => ({
    API_URL: 'http://test/api/',
    headers: () => ({}),
    useHttp: () => ({ request: mockRequest }),
    getCurrentUser: () => ({}),
}));
jest.mock('react-router-dom', () => ({
    useNavigate: () => mockNavigate,
}), { virtual: true });

import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import Summative from '../views/student/summative/Summative';
import TeacherSummative from '../views/teacher/summative/TeacherSummative';
import { canTakeSummative } from '../views/student/summative/summativeAccess';

const test_ = (kind, state, extra = {}) => ({
    kind, state, start: '2026-12-03', end: '2026-12-09', questions: kind === 'final' ? 40 : 30,
    minutes: kind === 'final' ? 45 : 30, score: null, attempt_id: null, reopen_until: null,
    can_start: ['open', 'reopened', 'in_progress'].includes(state), planned: 30, available_questions: 50, ...extra,
});

const AVAILABLE = {
    eligible: true,
    quarter: { key: '2026-27-Q2', number: 2, start: '2026-11-10', end: '2026-12-27' },
    tests: [
        test_('summative_1', 'done', { score: 87, attempt_id: 5 }),
        test_('summative_2', 'open', { start: '2026-12-13', end: '2026-12-19' }),
        test_('final', 'upcoming', { start: '2026-12-21', end: '2026-12-27' }),
    ],
    in_progress: null, min_questions: 10, max_hints: 3,
};

const respond = (available, history = []) => mockRequest.mockImplementation((url) => {
    if (url.includes('/available')) return Promise.resolve(available);
    if (url.includes('/history')) return Promise.resolve(history);
    if (url.includes('/start')) return Promise.resolve({ id: 9, total: 30, remaining_seconds: 1800, questions: [{ text: 'Q1?', options: ['a', 'b'] }], answers: null, hinted: [], hints_left: 3, violations: 0, max_violations: 3 });
    return Promise.resolve({});
});

beforeEach(() => {
    localStorage.setItem('lang', 'uz');
    mockRequest.mockReset();
    mockNavigate.mockReset();
});

describe('who may take summatives', () => {
    test('only Turon, non-demo users', () => {
        expect(canTakeSummative({ is_turon: true })).toBe(true);
        expect(canTakeSummative({ is_turon: true, is_demo: true })).toBe(false);
        expect(canTakeSummative({ is_turon: false })).toBe(false);
        expect(canTakeSummative({})).toBe(false);
        expect(canTakeSummative(null)).toBe(false);
    });
});

describe('student summative page', () => {
    test('shows the quarter\'s three tests with their state', async () => {
        respond(AVAILABLE);
        render(<Summative />);
        expect(await screen.findByText('2-chorak')).toBeInTheDocument();
        const s1 = screen.getByTestId('sm-slot-summative_1');
        expect(s1).toHaveTextContent('Summativ 1');
        expect(s1).toHaveTextContent('Topshirildi');
        expect(s1).toHaveTextContent('87%');
        const s2 = screen.getByTestId('sm-slot-summative_2');
        expect(s2).toHaveTextContent('Ochiq');
        expect(s2).toHaveTextContent('13.12 – 19.12');
        const fin = screen.getByTestId('sm-slot-final');
        expect(fin).toHaveTextContent('Yakuniy');
        expect(fin).toHaveTextContent('40 ta savol · 45 daqiqa');
        expect(fin).toHaveTextContent('Hali ochilmagan');
        // only the open one can be started; no retake-penalty text anywhere
        expect(screen.getAllByRole('button', { name: 'Testni boshlash' })).toHaveLength(1);
        expect(screen.queryByText(/ayriladi/)).not.toBeInTheDocument();
    });

    test('starting sends the test kind', async () => {
        respond(AVAILABLE);
        render(<Summative />);
        fireEvent.click(await screen.findByRole('button', { name: 'Testni boshlash' }));
        await screen.findByText('Q1?');
        const call = mockRequest.mock.calls.find(([u]) => u.includes('/start'));
        expect(JSON.parse(call[2])).toEqual({ kind: 'summative_2', lang: 'uz' });
    });

    test('missed shows 0 and that the teacher can reopen; reopened can be started', async () => {
        respond({
            ...AVAILABLE,
            tests: [
                test_('summative_1', 'missed', { score: 0 }),
                test_('summative_2', 'reopened', { reopen_until: '2026-12-17T08:00:00+00:00' }),
                test_('final', 'upcoming'),
            ],
        });
        render(<Summative />);
        const s1 = await screen.findByTestId('sm-slot-summative_1');
        expect(s1).toHaveTextContent('Topshirilmagan');
        expect(s1).toHaveTextContent('0 ball');
        expect(s1).toHaveTextContent("O'qituvchi qayta ochishi mumkin");
        const s2 = screen.getByTestId('sm-slot-summative_2');
        expect(s2).toHaveTextContent('Qayta ochildi');
        expect(s2).toHaveTextContent('17.12');
        expect(screen.getAllByRole('button', { name: 'Testni boshlash' })).toHaveLength(1);
    });

    test('history lists a missed window as 0', async () => {
        respond(AVAILABLE, [
            { id: null, status: 'missed', score: 0, total: 0, kind: 'summative_1', quarter_key: '2026-27-Q2', finished_at: '2026-12-09T19:00:00Z' },
        ]);
        render(<Summative />);
        const row = await screen.findByTestId('sm-hist-missed-2026-27-Q2-summative_1');
        expect(row).toHaveTextContent('Summativ 1');
        expect(row).toHaveTextContent('Topshirilmagan');
        expect(row).toHaveTextContent('0');
    });

    test('a non-Turon student sees no tests and no start button', async () => {
        respond({ eligible: false, tests: [] });
        render(<Summative />);
        expect(await screen.findByText(/faqat Turon maktabi o'quvchilari uchun/)).toBeInTheDocument();
        expect(screen.queryByRole('button', { name: 'Testni boshlash' })).not.toBeInTheDocument();
        expect(mockRequest.mock.calls.some(([u]) => u.includes('/history'))).toBe(false);
    });

    test('Russian texts', async () => {
        localStorage.setItem('lang', 'ru');
        respond(AVAILABLE);
        render(<Summative />);
        expect(await screen.findByText('2 четверть')).toBeInTheDocument();
        expect(screen.getByTestId('sm-slot-final')).toHaveTextContent('Итоговый');
        expect(screen.getByRole('button', { name: 'Начать тест' })).toBeInTheDocument();
    });
});

describe('teacher summative overview', () => {
    const OVERVIEW = {
        quarter: { key: '2026-27-Q2', number: 2, start: '2026-11-10', end: '2026-12-27' },
        kinds: ['summative_1', 'summative_2', 'final'],
        reopen_days: 7,
        groups: [{
            id: 3, name: '7-A', students: [
                { id: 11, name: 'Ali Valiyev', tests: {
                    summative_1: test_('summative_1', 'missed', { score: 0, can_reopen: true }),
                    summative_2: test_('summative_2', 'open', { can_reopen: false }),
                    final: test_('final', 'upcoming', { can_reopen: false }),
                } },
                { id: 12, name: 'Vali Aliyev', tests: {
                    summative_1: test_('summative_1', 'done', { score: 72, can_reopen: true }),
                    summative_2: test_('summative_2', 'open', { can_reopen: false }),
                    final: test_('final', 'upcoming', { can_reopen: false }),
                } },
            ],
        }],
    };

    test('lists students per group with status and reopens one test', async () => {
        mockRequest.mockImplementation((url) => Promise.resolve(url.includes('/overview') ? OVERVIEW : { ok: true }));
        render(<TeacherSummative />);
        expect(await screen.findByText('7-A')).toBeInTheDocument();
        const ali = screen.getByTestId('ts-row-11');
        expect(ali).toHaveTextContent('Ali Valiyev');
        expect(ali).toHaveTextContent('0 (topshirmagan)');
        expect(screen.getByTestId('ts-row-12')).toHaveTextContent('72%');
        const buttons = screen.getAllByRole('button', { name: 'Qayta ochish' });
        expect(buttons).toHaveLength(2);
        fireEvent.click(buttons[0]);
        await waitFor(() => expect(mockRequest.mock.calls.some(([u]) => u.includes('/teacher/reopen'))).toBe(true));
        const call = mockRequest.mock.calls.find(([u]) => u.includes('/teacher/reopen'));
        expect(call[1]).toBe('POST');
        expect(JSON.parse(call[2])).toEqual({ student_id: 11, kind: 'summative_1', quarter_key: '2026-27-Q2' });
    });
});
