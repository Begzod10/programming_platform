/**
 * PR 2, Task 2.4: once the teacher closed the team («Jamoani yopish», closed_at set) the student sees a
 * notice, the task submit and finalize controls are gone, and peer ratings open.
 */
import React from 'react';
import { render, screen, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';

const mockRequest = jest.fn();
jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  useHttp: () => ({ request: mockRequest }),
  headers: () => ({}),
  resolveImageUrl: (src) => src,
}));
jest.mock('../hooks/useSessionSocket', () => ({ useSessionSocket: () => {} }));
jest.mock('../components/fullstack/FullStackRoadmap', () => () => null);

import StudentTeamProject from '../views/student/teamprojects/StudentTeamProject';

const CLOSED_AT = '2026-12-10T08:00:00Z';

const entry = (teamOver = {}) => ({
  my_role: 'lead',
  my_team: {
    id: 5, name: 'Jamoa A', status: 'working', closed_at: null, lead_student_id: 1,
    members: [
      { student_id: 1, full_name: 'Aziz Aliyev', role: 'lead' },
      { student_id: 2, full_name: 'Bobur Karimov', role: 'member' },
    ],
    tasks: [
      { id: 100, title: 'Login', description: 'D', status: 'assigned', assigned_student_id: 1,
        assigned_student_name: 'Aziz Aliyev', acceptance_criteria: [], deadline_at: null },
      { id: 101, title: 'API', description: 'D', status: 'approved', assigned_student_id: 2,
        assigned_student_name: 'Bobur Karimov', acceptance_criteria: [], deadline_at: null },
    ],
    ...teamOver,
  },
  team_project: { id: 3, status: 'active', teams: [] },
});

function route(teamOver) {
  mockRequest.mockImplementation((url) => {
    if (url.endsWith('/peer-ratings/mine')) return Promise.resolve([]);
    if (url.includes('/team-projects/my')) return Promise.resolve([entry(teamOver)]);
    return Promise.resolve([]);
  });
}

beforeEach(() => {
  mockRequest.mockReset();
  localStorage.setItem('user', JSON.stringify({ id: 1 }));
});

afterEach(() => localStorage.clear());

test('a closed team shows the notice, hides submit and finalize, and opens peer ratings', async () => {
  route({ closed_at: CLOSED_AT });
  render(<StudentTeamProject />);

  const notice = await screen.findByText(/^Jamoa o'qituvchi tomonidan yopilgan \(/);
  expect(notice).toHaveTextContent(
    /Jamoa o'qituvchi tomonidan yopilgan \(.+\) — topshirish yopiq\. Tasdiqlangan vazifalaringiz sertifikatga hisoblanadi\./);
  expect(notice).toHaveTextContent(new Date(CLOSED_AT).toLocaleDateString('uz-UZ'));
  expect(screen.queryByLabelText('GitHub havolasi')).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Topshirish' })).not.toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /Yakuniy loyihani topshirish/ })).not.toBeInTheDocument();
  await waitFor(() => expect(mockRequest).toHaveBeenCalledWith(
    'http://test/api/v1/team-projects/teams/5/peer-ratings/mine', 'GET', null, {}));
  expect(await screen.findByRole('heading', { name: 'Jamoadoshlarni baholash' })).toBeInTheDocument();
});

test('the notice is in Russian when the language is ru', async () => {
  localStorage.setItem('lang', 'ru');
  route({ closed_at: CLOSED_AT });
  render(<StudentTeamProject />);
  expect(await screen.findByText(
    /^Команда закрыта учителем \(.+\) — сдача закрыта\. Ваши одобренные задачи засчитываются в сертификат\.$/,
  )).toBeInTheDocument();
  await waitFor(() => expect(mockRequest).toHaveBeenCalledWith(
    'http://test/api/v1/team-projects/teams/5/peer-ratings/mine', 'GET', null, {}));
});

test('an open team has no notice and keeps its submit and finalize controls', async () => {
  route({});
  render(<StudentTeamProject />);
  expect(await screen.findByLabelText('GitHub havolasi')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Yakuniy loyihani topshirish/ })).toBeInTheDocument();
  expect(screen.queryByText(/o'qituvchi tomonidan yopilgan/)).not.toBeInTheDocument();
  expect(screen.queryByRole('heading', { name: 'Jamoadoshlarni baholash' })).not.toBeInTheDocument();
});
