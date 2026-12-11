/**
 * PR 2, Task 2.4: the teacher's «Jamoani yopish» button on the team card. A confirm step, then
 * POST /teams/{id}/close; once closed the button is gone and «Yopilgan: {date}» shows instead.
 */
import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';

const mockRequest = jest.fn();
let mockLang = 'uz';
// react-router-dom v7 ships only ESM, which CRA's Jest cannot load: mocked, as the other page tests do.
jest.mock('react-router-dom', () => ({
  useNavigate: () => jest.fn(),
  useParams: () => ({ id: '3' }),
  useSearchParams: () => [new URLSearchParams(), jest.fn()],
}), { virtual: true });
jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  useHttp: () => ({ request: mockRequest }),
  headers: () => ({}),
}));
jest.mock('../hooks/useSessionSocket', () => ({ useSessionSocket: () => {} }));
jest.mock('../i18n/useTranslation', () => ({ useTranslation: () => ({ lang: mockLang }) }));

import TeacherTeamProjectDetail from '../views/teacher/teamprojects/TeacherTeamProjectDetail';

const CONFIRM_UZ = "Jamoa yopilsinmi? Advanced darajadagi, 85+ ball bilan tasdiqlangan vazifalar sertifikatga hisoblanadi, qolganlari topshirilmaydi.";
const CONFIRM_RU = 'Закрыть команду? Одобренные задачи уровня Advanced с оценкой 85+ засчитаются в сертификат, остальные сдать будет нельзя.';

const team = (over = {}) => ({
  id: 11, name: 'Jamoa A', status: 'working', generation_attempts: 1, closed_at: null, finished: false,
  members: [{ student_id: 1, full_name: 'Aziz', role: 'lead', level_at_assignment: 'Advanced' }],
  tasks: [], unmet_lessons: [],
  ...over,
});

const project = (teamOver = {}) => ({ id: 3, status: 'active', teams: [team(teamOver)] });

function routeRequests(state) {
  mockRequest.mockImplementation((url, method) => {
    if (url.endsWith('/v1/team-projects/3') && method === 'GET') return Promise.resolve(project(state.team));
    if (url.endsWith('/teams/11/close') && method === 'POST') {
      state.team = { closed_at: '2026-12-11T10:00:00Z', finished: true };
      return Promise.resolve(team(state.team));
    }
    return Promise.resolve([]);
  });
}

beforeEach(() => {
  mockRequest.mockReset();
  mockLang = 'uz';
  window.confirm = jest.fn(() => true);
});

test('confirm then POST /close, after which the button is replaced by the closed date', async () => {
  const state = { team: {} };
  routeRequests(state);
  render(<TeacherTeamProjectDetail />);

  const btn = await screen.findByRole('button', { name: 'Jamoani yopish' });
  fireEvent.click(btn);

  expect(window.confirm).toHaveBeenCalledWith(CONFIRM_UZ);
  await waitFor(() => expect(mockRequest).toHaveBeenCalledWith(
    'http://test/api/v1/team-projects/teams/11/close', 'POST', null, {},
  ));
  await waitFor(() => expect(screen.queryByRole('button', { name: 'Jamoani yopish' })).not.toBeInTheDocument());
  expect(screen.getByText(/^Yopilgan:/)).toBeInTheDocument();
});

test('a declined confirm sends nothing', async () => {
  window.confirm = jest.fn(() => false);
  routeRequests({ team: {} });
  render(<TeacherTeamProjectDetail />);
  fireEvent.click(await screen.findByRole('button', { name: 'Jamoani yopish' }));
  expect(mockRequest.mock.calls.some(([url]) => url.endsWith('/close'))).toBe(false);
});

test('Russian labels and confirm text', async () => {
  mockLang = 'ru';
  routeRequests({ team: {} });
  render(<TeacherTeamProjectDetail />);
  fireEvent.click(await screen.findByRole('button', { name: 'Закрыть команду' }));
  expect(window.confirm).toHaveBeenCalledWith(CONFIRM_RU);
  expect(await screen.findByText(/^Закрыта:/)).toBeInTheDocument();
});

const peerRatingsShown = () => screen.findByRole('heading', { name: 'Jamoadoshlar bahosi' });

test('a closed team shows the date instead of the button, and its peer ratings', async () => {
  routeRequests({ team: { closed_at: '2026-12-10T08:00:00Z', finished: true } });
  render(<TeacherTeamProjectDetail />);
  expect(await screen.findByText(/^Yopilgan:/)).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Jamoani yopish' })).not.toBeInTheDocument();
  await waitFor(() => expect(mockRequest).toHaveBeenCalledWith(
    'http://test/api/v1/team-projects/teams/11/peer-ratings', 'GET', null, {}));
  expect(await peerRatingsShown()).toBeInTheDocument();
});

test('a finalized team shows no close button', async () => {
  routeRequests({ team: { status: 'submitted', finished: true } });
  render(<TeacherTeamProjectDetail />);
  await screen.findByText('Jamoa A');
  expect(screen.queryByRole('button', { name: 'Jamoani yopish' })).not.toBeInTheDocument();
  expect(await peerRatingsShown()).toBeInTheDocument();
});

test('a late open team (server says finished) shows its peer ratings and keeps the close button', async () => {
  routeRequests({ team: { finished: true } });
  render(<TeacherTeamProjectDetail />);
  expect(await screen.findByRole('button', { name: 'Jamoani yopish' })).toBeInTheDocument();
  await waitFor(() => expect(mockRequest).toHaveBeenCalledWith(
    'http://test/api/v1/team-projects/teams/11/peer-ratings', 'GET', null, {}));
  expect(await peerRatingsShown()).toBeInTheDocument();
});

test('an open team before its deadline loads no peer ratings', async () => {
  routeRequests({ team: {} });
  render(<TeacherTeamProjectDetail />);
  await screen.findByRole('button', { name: 'Jamoani yopish' });
  expect(mockRequest.mock.calls.some(([url]) => url.endsWith('/peer-ratings'))).toBe(false);
  expect(screen.queryByRole('heading', { name: 'Jamoadoshlar bahosi' })).not.toBeInTheDocument();
});

const TASK = {
  id: 7, title: 'Login', description: 'D', status: 'approved', assigned_student_id: 1,
  assigned_student_name: 'Aziz', acceptance_criteria: [], deadline_at: null,
};

test('«Muddatni uzaytirish» is hidden on a closed team and shown on an open one', async () => {
  routeRequests({ team: { tasks: [TASK] } });
  const { unmount } = render(<TeacherTeamProjectDetail />);
  expect(await screen.findByRole('button', { name: 'Muddatni uzaytirish' })).toBeInTheDocument();
  unmount();

  routeRequests({ team: { tasks: [TASK], closed_at: '2026-12-10T08:00:00Z', finished: true } });
  render(<TeacherTeamProjectDetail />);
  await screen.findByText(/^Yopilgan:/);
  expect(screen.queryByRole('button', { name: 'Muddatni uzaytirish' })).not.toBeInTheDocument();
});
