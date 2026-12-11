import React from 'react';
import { render, screen, fireEvent, within, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';

const mockRequest = jest.fn();
jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  useHttp: () => ({ request: mockRequest }),
  headers: () => ({}),
}));

import FullStackRating from '../views/teacher/teamprojects/FullStackRating';
import FullStackPanel from '../views/teacher/teamprojects/FullStackPanel';

const req = (key, done, progress = '0/2', teacher_check = false) => ({
  key, title_uz: `T ${key}`, title_ru: `R ${key}`, done, progress, teacher_check,
});
const row = (o = {}) => ({
  student_id: 1, full_name: 'Ixtyor Baxromov', groups: ['Python-3'], done: 6, total: 14,
  requirements: [req('frontend', true, '2/2'), req('backend', false, '1/2'), req('userbot_telethon', false, '', true)],
  projects: { joined: 4, submitted: 3, accepted: 2 }, qualifying: 3, avg_score: 88,
  next_step: req('backend', false, '1/2'), certificate: null, open_defense: false, ...o,
});
const rating = () => ({
  computed_at: '2026-12-11T10:00:00Z',
  groups: [{ id: 5, name: 'Python-3' }, { id: 6, name: 'JS-2' }],
  students: [
    row(),
    row({ student_id: 2, full_name: 'Sunnat Abdusamatov', done: 4, qualifying: 2, avg_score: 81,
      projects: { joined: 3, submitted: 3, accepted: 1 }, next_step: req('frontend', false, '1/2') }),
    row({ student_id: 3, full_name: 'Durdona Axmedova', groups: ['JS-2'], done: 1, qualifying: 0, avg_score: null,
      projects: { joined: 0, submitted: 0, accepted: 0 }, next_step: req('frontend', false, '0/2'),
      certificate: { code: 'ABCDEFGH23', revoked: false } }),
  ],
});
const roadmap = {
  student_id: 1, full_name: 'Ixtyor Baxromov', can_request: false,
  requirements: [{ ...req('frontend', true, '2/2'), locked: false, evidence: [], items: [] }],
  open_defense: null, last_failed: null, retry_after: null, certificate: null,
  github_username: null, git_checked_at: null,
};

beforeEach(() => {
  mockRequest.mockReset();
  mockRequest.mockImplementation(async (url) => {
    if (url.includes('teacher/rating')) return rating();
    if (url.includes('teacher/students/')) return roadmap;
    if (url.endsWith('teacher/defenses')) return [];
    if (url.endsWith('teacher/certificates')) return [];
    return null;
  });
});

const names = () => screen.getAllByTestId('fsrt-name').map(n => n.textContent);

test('ranks students with counts, avg score and the next step', async () => {
  render(<FullStackRating />);
  expect(await screen.findByText('Ixtyor Baxromov')).toBeInTheDocument();
  // only students in team projects by default
  expect(names()).toEqual(['Ixtyor Baxromov', 'Sunnat Abdusamatov']);
  const first = screen.getAllByRole('row')[1];
  expect(within(first).getByText('6/14')).toBeInTheDocument();
  expect(within(first).getByText('4 / 3 / 2')).toBeInTheDocument();
  expect(within(first).getByText('88')).toBeInTheDocument();
  expect(within(first).getByText(/T backend/)).toBeInTheDocument();
  expect(within(first).getByTitle('T frontend ✓')).toBeInTheDocument();
  expect(within(first).getByTitle('T userbot_telethon — himoyada')).toBeInTheDocument();
});

test('show everyone, search, sort and group filter', async () => {
  render(<FullStackRating />);
  await screen.findByText('Ixtyor Baxromov');
  fireEvent.click(screen.getByLabelText(/Faqat jamoaviy loyihadagilar/));
  expect(names()).toHaveLength(3);
  expect(screen.getByText('ABCDEFGH23')).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText('Saralash'), { target: { value: 'avg' } });
  expect(names()).toEqual(['Ixtyor Baxromov', 'Sunnat Abdusamatov', 'Durdona Axmedova']);
  fireEvent.change(screen.getByLabelText('Saralash'), { target: { value: 'name' } });
  expect(names()).toEqual(['Durdona Axmedova', 'Ixtyor Baxromov', 'Sunnat Abdusamatov']);

  fireEvent.change(screen.getByPlaceholderText('Ism'), { target: { value: 'sunn' } });
  expect(names()).toEqual(['Sunnat Abdusamatov']);

  fireEvent.change(screen.getByLabelText('Guruh'), { target: { value: '6' } });
  await waitFor(() => expect(mockRequest).toHaveBeenCalledWith(
    'http://test/api/v1/fullstack/teacher/rating?group_id=6', 'GET', null, {}));
});

test('refresh asks the server to recompute', async () => {
  render(<FullStackRating />);
  await screen.findByText('Ixtyor Baxromov');
  fireEvent.click(screen.getByRole('button', { name: /Yangilash/ }));
  await waitFor(() => expect(mockRequest).toHaveBeenCalledWith(
    'http://test/api/v1/fullstack/teacher/rating?refresh=1', 'GET', null, {}));
});

test('clicking a student opens the read-only roadmap', async () => {
  render(<FullStackRating />);
  fireEvent.click(await screen.findByText('Ixtyor Baxromov'));
  const drawer = await screen.findByRole('dialog');
  expect(await within(drawer).findByText('T frontend')).toBeInTheDocument();
  expect(mockRequest).toHaveBeenCalledWith('http://test/api/v1/fullstack/teacher/students/1', 'GET', null, {});
  expect(within(drawer).queryByRole('button', { name: /Himoyaga so'rash/ })).not.toBeInTheDocument();
  fireEvent.click(within(drawer).getByRole('button', { name: 'Yopish' }));
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
});

test('panel switches between rating, defenses and certificates', async () => {
  render(<FullStackPanel />);
  expect(await screen.findByText('Ixtyor Baxromov')).toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: /Sertifikatlar/ }));
  expect(await screen.findByText("Hali sertifikat yo'q.")).toBeInTheDocument();
  expect(screen.queryByText("Kutayotgan himoyalar yo'q.")).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('tab', { name: /Himoyalar/ }));
  expect(await screen.findByText("Kutayotgan himoyalar yo'q.")).toBeInTheDocument();
});

test('capstone column shows each student\'s capstone state', async () => {
  mockRequest.mockImplementation(async (url) => {
    if (url.includes('teacher/rating')) {
      const r = rating();
      r.students[0].capstone = { title: 'Kutubxona', topic_status: 'approved', status: 'passed', ai_score: 91,
        attempts: 1, max_attempts: 5 };
      r.students[1].capstone = { title: 'Navbat', topic_status: 'proposed', status: 'none', ai_score: null,
        attempts: 0, max_attempts: 5 };
      return r;
    }
    return null;
  });
  render(<FullStackRating />);
  await screen.findByText('Ixtyor Baxromov');
  expect(screen.getAllByTestId('fsrt-capstone').map(c => c.textContent)).toEqual(['91 ✓', 'mavzu kutilmoqda']);
});

test('panel has a Capstone sub-tab', async () => {
  mockRequest.mockImplementation(async (url) => (url.includes('teacher/capstones') ? [] : rating()));
  render(<FullStackPanel />);
  fireEvent.click(screen.getByRole('tab', { name: 'Capstone' }));
  expect(await screen.findByText(/hali mavzu taklif qilmagan/)).toBeInTheDocument();
});
