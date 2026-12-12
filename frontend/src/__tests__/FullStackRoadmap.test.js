import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';

const mockRequest = jest.fn();
jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  useHttp: () => ({ request: mockRequest }),
  headers: () => ({}),
}));

import FullStackRoadmap from '../components/fullstack/FullStackRoadmap';

const req = (o = {}) => ({
  key: 'frontend', title_uz: 'Frontend', title_ru: 'Фронтенд',
  locked: false, done: true, progress: '2/2', evidence: [], ...o,
});

const me = (o = {}) => ({
  requirements: [
    req({ key: 'frontend', title_uz: 'Frontend (Advanced, >=85)', evidence: [{
      project_title: 'Shop', task_title: 'Cart page', stack: 'flask', ai_score: 90,
      grade: 'Advanced', github_url: 'https://github.com/x/y', date: '2026-12-01',
    }] }),
    req({ key: 'backend', title_uz: 'Backend' }),
    req({ key: 'integrator', title_uz: 'Integrator', done: false, progress: '0/1' }),
    req({ key: 'stacks', title_uz: 'Stek', done: true, progress: 'Flask, Express' }),
    req({ key: 'peers', title_uz: 'Jamoa bahosi', done: false, progress: '3.0' }),
    req({ key: 'base', title_uz: 'Asos kurslari', done: true, progress: 'ok' }),
    req({ key: 'react_ts', title_uz: 'React + TypeScript', locked: true, done: false, progress: '' }),
    req({ key: 'tests', title_uz: 'Testlar', locked: true, done: false, progress: '' }),
  ],
  can_request: false, open_defense: null, last_failed: null, retry_after: null, certificate: null,
  ...o,
});

beforeEach(() => mockRequest.mockReset());

test('renders active and locked requirements with counts', async () => {
  mockRequest.mockResolvedValue(me());
  render(<FullStackRoadmap />);
  expect(await screen.findByText('4 / 6')).toBeInTheDocument();
  expect(screen.getAllByText(/tez orada/i)).toHaveLength(2);
  expect(screen.getByRole('button', { name: /Himoyaga so'rash/ })).toBeDisabled();
  expect(screen.getByText(/2 talab bajarilmagan, 2 talab hali qo'shilmagan/)).toBeInTheDocument();
  fireEvent.click(screen.getAllByRole('button', { name: /isbot/i })[0]);
  expect(screen.getByRole('link', { name: /Cart page/ })).toHaveAttribute('href', 'https://github.com/x/y');
});

test('request button posts and shows pending', async () => {
  mockRequest.mockResolvedValueOnce(me({ can_request: true }));
  render(<FullStackRoadmap />);
  const btn = await screen.findByRole('button', { name: /Himoyaga so'rash/ });
  expect(btn).toBeEnabled();
  mockRequest.mockResolvedValueOnce({});
  mockRequest.mockResolvedValueOnce(me({ open_defense: { id: 1, status: 'requested' } }));
  fireEvent.click(btn);
  expect(await screen.findByText('Himoya kutilmoqda')).toBeInTheDocument();
  expect(mockRequest).toHaveBeenCalledWith('http://test/api/v1/fullstack/defense', 'POST', expect.anything(), expect.anything());
});

test('shows an error line when the request fails', async () => {
  mockRequest.mockResolvedValueOnce(me({ can_request: true }));
  render(<FullStackRoadmap />);
  const btn = await screen.findByRole('button', { name: /Himoyaga so'rash/ });
  mockRequest.mockRejectedValueOnce(new Error('409'));
  mockRequest.mockResolvedValueOnce(me({ can_request: true }));
  fireEvent.click(btn);
  expect(await screen.findByRole('alert')).toBeInTheDocument();
});

test('shows failed note and retry date', async () => {
  mockRequest.mockResolvedValue(me({
    last_failed: { teacher_note: 'Algoritmlarni takrorlang', checks: {}, decided_at: '2026-12-01T10:00:00Z' },
    retry_after: '2026-12-15T10:00:00Z',
  }));
  render(<FullStackRoadmap />);
  expect(await screen.findByText(/Algoritmlarni takrorlang/)).toBeInTheDocument();
  expect(screen.getAllByText(/2026/).length).toBeGreaterThan(0);
});

test('shows certificate link', async () => {
  mockRequest.mockResolvedValue(me({ certificate: { code: 'ABCDEFGH23', issued_at: '2026-12-01T10:00:00Z', revoked: false } }));
  render(<FullStackRoadmap />);
  const link = await screen.findByRole('link', { name: /ABCDEFGH23/ });
  expect(link).toHaveAttribute('href', '/verify/ABCDEFGH23');
});

test('shows certificate PDF link for an active certificate', async () => {
  mockRequest.mockResolvedValue(me({ certificate: { code: 'ABCDEFGH23', issued_at: '2026-12-01T10:00:00Z', revoked: false } }));
  render(<FullStackRoadmap />);
  const link = await screen.findByRole('link', { name: /PDF/ });
  expect(link).toHaveAttribute('href', 'http://test/api/v1/fullstack/verify/ABCDEFGH23/pdf');
});

test('no PDF link for a revoked certificate', async () => {
  mockRequest.mockResolvedValue(me({ certificate: { code: 'ABCDEFGH23', issued_at: '2026-12-01T10:00:00Z', revoked: true } }));
  render(<FullStackRoadmap />);
  await screen.findByRole('link', { name: /ABCDEFGH23/ });
  expect(screen.queryByRole('link', { name: /PDF/ })).not.toBeInTheDocument();
});

test('button is disabled during the retry window even when can_request is true', async () => {
  mockRequest.mockResolvedValue(me({
    can_request: true,
    last_failed: { teacher_note: 'x', checks: {}, decided_at: '2026-12-01T10:00:00Z' },
    retry_after: '2026-12-15T10:00:00Z',
  }));
  render(<FullStackRoadmap />);
  const btn = await screen.findByRole('button', { name: /Himoyaga so'rash/ });
  expect(btn).toBeDisabled();
  expect(screen.getAllByText(/Qayta so'rash/).length).toBeGreaterThan(0);
  expect(screen.queryByText(/talab bajarilmagan/)).not.toBeInTheDocument();
});

test('hides the last-failed box while a newer defense is open', async () => {
  mockRequest.mockResolvedValue(me({
    open_defense: { id: 2, status: 'requested' },
    last_failed: { teacher_note: 'Eski izoh', checks: {}, decided_at: '2026-12-01T10:00:00Z' },
  }));
  render(<FullStackRoadmap />);
  expect(await screen.findByText('Himoya kutilmoqda')).toBeInTheDocument();
  expect(screen.queryByText(/Eski izoh/)).not.toBeInTheDocument();
  expect(screen.queryByText(/Oxirgi himoya/)).not.toBeInTheDocument();
});

test('does not link a non-http github_url', async () => {
  mockRequest.mockResolvedValue(me({ requirements: [req({ evidence: [{
    project_title: 'Shop', task_title: 'Cart page', github_url: 'javascript:alert(1)' }] })] }));
  render(<FullStackRoadmap />);
  fireEvent.click(await screen.findByRole('button', { name: /isbot/i }));
  expect(screen.getByText('Cart page')).toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /Cart page/ })).not.toBeInTheDocument();
});

describe('Git workflow check', () => {
  const gitReq = req({ key: 'git_workflow', title_uz: 'Git workflow', done: false, progress: '0/2' });

  test('asks for a GitHub login on the profile when there is none', async () => {
    mockRequest.mockResolvedValue(me({ requirements: [gitReq], github_username: null }));
    render(<FullStackRoadmap />);
    const link = await screen.findByRole('link', { name: /GitHub login/i });
    expect(link).toHaveAttribute('href', '/student/profile');
    expect(screen.queryByRole('button', { name: /GitHub'ni tekshirish/ })).not.toBeInTheDocument();
  });

  test('runs the check, shows per-team problems and reloads', async () => {
    mockRequest.mockImplementation((url, method) => {
      if (method === 'POST') {
        return Promise.resolve({ checked_at: '2026-12-10T10:00:00Z', teams: [
          { team_id: 1, project_title: 'Shop', repo: 'https://github.com/x/y', error: 'Repo yopiq', prs: [] },
        ] });
      }
      return Promise.resolve(me({ requirements: [gitReq], github_username: 'octo', git_checked_at: null }));
    });
    render(<FullStackRoadmap />);
    fireEvent.click(await screen.findByRole('button', { name: /GitHub'ni tekshirish/ }));
    expect(await screen.findByText(/Repo yopiq/)).toBeInTheDocument();
    expect(mockRequest).toHaveBeenCalledWith('http://test/api/v1/fullstack/git-check', 'POST', '{}', {});
    await waitFor(() => expect(mockRequest.mock.calls.filter(([, m]) => m === 'GET').length).toBe(2));
  });

  test('shows the server message when the check is refused (too soon)', async () => {
    mockRequest.mockImplementation((url, method) => method === 'POST'
      ? Promise.reject({ response: { data: { detail: '10 daqiqada bir marta' } } })
      : Promise.resolve(me({ requirements: [gitReq], github_username: 'octo' })));
    render(<FullStackRoadmap />);
    fireEvent.click(await screen.findByRole('button', { name: /GitHub'ni tekshirish/ }));
    expect(await screen.findByText(/10 daqiqada bir marta/)).toBeInTheDocument();
  });

  test('no panel when the requirement is already done', async () => {
    mockRequest.mockResolvedValue(me({ requirements: [{ ...gitReq, done: true, progress: '2/2' }], github_username: 'octo' }));
    render(<FullStackRoadmap />);
    await screen.findByText('Git workflow');
    expect(screen.queryByRole('button', { name: /GitHub'ni tekshirish/ })).not.toBeInTheDocument();
  });
});

describe('teacher-checked requirement (userbot)', () => {
  const withUserbot = (o = {}) => me({
    requirements: [
      req({ key: 'frontend', title_uz: 'Frontend' }),
      req({ key: 'ai', title_uz: 'AI', done: false, progress: '0/1' }),
      req({ key: 'userbot', title_uz: 'Userbot', done: false, progress: '', teacher_check: true }),
    ],
    ...o,
  });

  test('shows the teacher badge and is not counted as an unmet requirement', async () => {
    mockRequest.mockResolvedValue(withUserbot());
    render(<FullStackRoadmap />);
    expect(await screen.findByText('1 / 2')).toBeInTheDocument();
    expect(screen.getByText("Himoyada o'qituvchi tekshiradi")).toBeInTheDocument();
    expect(screen.getByText('1 talab bajarilmagan')).toBeInTheDocument();
    expect(screen.queryByText(/hali qo'shilmagan/)).not.toBeInTheDocument();
  });

  test('the request button is enabled when only the teacher check remains', async () => {
    mockRequest.mockResolvedValue(withUserbot({
      requirements: [req({ key: 'frontend' }), req({ key: 'userbot', title_uz: 'Userbot', done: false, progress: '',
        teacher_check: true })],
      can_request: true,
    }));
    render(<FullStackRoadmap />);
    expect(await screen.findByRole('button', { name: /Himoyaga so'rash/ })).not.toBeDisabled();
    expect(screen.getByText('1 / 1')).toBeInTheDocument();
  });
});

describe('requirements that need every option (items)', () => {
  test('each option is a chip marked done or missing', async () => {
    mockRequest.mockResolvedValue(me({ requirements: [
      req({ key: 'stacks', title_uz: '4 ta backend', done: false, progress: '2/4', items: [
        { key: 'fastapi', label: 'FastAPI', done: true }, { key: 'django', label: 'Django', done: false },
        { key: 'flask', label: 'Flask', done: true }, { key: 'express', label: 'Node/Express', done: false },
      ] }),
    ] }));
    render(<FullStackRoadmap />);
    expect(await screen.findByText('2/4')).toBeInTheDocument();
    const fastapi = screen.getByText('FastAPI');
    expect(fastapi).toHaveClass('fsr-chip', 'fsr-chip-done');
    expect(screen.getByText('Django')).toHaveClass('fsr-chip');
    expect(screen.getByText('Django')).not.toHaveClass('fsr-chip-done');
    expect(screen.getByText('Django')).toHaveAttribute('title', "Hali yo'q");
  });
});

test('explains under a not-done requirement why a skill tag did not count', async () => {
  mockRequest.mockResolvedValue(me({ requirements: [
    req({ key: 'tests', title_uz: 'Testlar', done: false, progress: '0/1', dropped: [
      { tag: 'tests', reason: 'teammate_file', task_title: 'API routes', project_title: 'Shop' },
      { tag: 'tests', reason: 'no_own_evidence', task_title: 'Cart page', project_title: 'Shop' },
      { tag: 'ai_groq', reason: 'no_own_evidence', task_title: 'AI', project_title: 'Shop' },
      { tag: 'mystery_tag', reason: 'no_own_evidence', task_title: 'Other', project_title: 'Shop' },
    ] }),
    req({ key: 'openapi', title_uz: 'OpenAPI', done: true, progress: '1/1', dropped: [
      { tag: 'openapi', reason: 'teammate_file', task_title: 'Hidden', project_title: 'Shop' },
    ] }),
  ] }));
  render(<FullStackRoadmap />);
  expect(await screen.findByText("API routes: testlar fayli jamoadoshingizniki — o'z vazifangizda yozing")).toBeInTheDocument();
  expect(screen.getByText("Cart page: testlar o'z fayllaringizda topilmadi")).toBeInTheDocument();
  expect(screen.getByText("AI: Groq o'z fayllaringizda topilmadi")).toBeInTheDocument();
  expect(screen.getByText("Other: mystery_tag o'z fayllaringizda topilmadi")).toBeInTheDocument();
  expect(screen.queryByText(/Hidden/)).not.toBeInTheDocument();
});

test('drop explanations are in Russian when the language is ru', async () => {
  localStorage.setItem('lang', 'ru');
  try {
    mockRequest.mockResolvedValue(me({ requirements: [
      req({ key: 'docker_ci', title_ru: 'Docker + CI', done: false, progress: '0/1', dropped: [
        { tag: 'ci', reason: 'teammate_file', task_title: 'API routes', project_title: 'Shop' },
        { tag: 'docker', reason: 'no_own_evidence', task_title: 'API routes', project_title: 'Shop' },
        { tag: 'tests', reason: 'no_own_evidence', task_title: 'Cart', project_title: 'Shop' },
      ] }),
    ] }));
    render(<FullStackRoadmap />);
    expect(await screen.findByText('API routes: файл CI принадлежит товарищу — напишите его в своей задаче')).toBeInTheDocument();
    expect(screen.getByText('API routes: Docker — не найдено в ваших файлах')).toBeInTheDocument();
    expect(screen.getByText('Cart: тесты — не найдено в ваших файлах')).toBeInTheDocument();
  } finally {
    localStorage.removeItem('lang');
  }
});

const courses = [
  { area: 'fastapi', label: 'FastAPI', percent: 80, has_project: true, level: 'Advanced', advanced: true },
  { area: 'django', label: 'Django', percent: 90, has_project: false, level: 'Intermediate', advanced: false },
];

test('«Kerakli kurslar» shows one chip per course with percent, project and level', async () => {
  mockRequest.mockResolvedValue(me({ required_courses: courses }));
  render(<FullStackRoadmap />);
  expect(await screen.findByText('Kerakli kurslar')).toBeInTheDocument();
  const fastapi = screen.getByTestId('fsr-course-fastapi');
  expect(fastapi).toHaveTextContent('FastAPI 80% · ✓ loyiha · Advanced');
  expect(fastapi).toHaveClass('fsr-course-adv');
  const django = screen.getByTestId('fsr-course-django');
  expect(django).toHaveTextContent("Django 90% · loyiha yo'q · Intermediate");
  expect(django).not.toHaveClass('fsr-course-adv');
  expect(screen.getByText('Advanced = kurs 80% + 1 tasdiqlangan loyiha')).toBeInTheDocument();
});

test('«Нужные курсы» in Russian', async () => {
  localStorage.setItem('lang', 'ru');
  try {
    mockRequest.mockResolvedValue(me({ required_courses: courses }));
    render(<FullStackRoadmap />);
    expect(await screen.findByText('Нужные курсы')).toBeInTheDocument();
    expect(screen.getByTestId('fsr-course-fastapi')).toHaveTextContent('FastAPI 80% · ✓ проект · Advanced');
    expect(screen.getByTestId('fsr-course-django')).toHaveTextContent('Django 90% · нет проекта · Intermediate');
    expect(screen.getByText('Advanced = курс 80% + 1 одобренный проект')).toBeInTheDocument();
  } finally {
    localStorage.removeItem('lang');
  }
});

test('no «Kerakli kurslar» section without data', async () => {
  mockRequest.mockResolvedValue(me());
  render(<FullStackRoadmap />);
  await screen.findByText('4 / 6');
  expect(screen.queryByText('Kerakli kurslar')).not.toBeInTheDocument();
});

test('teacher drawer (studentId) shows the same «Kerakli kurslar» row', async () => {
  mockRequest.mockResolvedValue(me({ required_courses: courses }));
  render(<FullStackRoadmap studentId={7} />);
  expect(await screen.findByText('Kerakli kurslar')).toBeInTheDocument();
  expect(screen.getByTestId('fsr-course-fastapi')).toHaveTextContent('FastAPI 80%');
  expect(mockRequest).toHaveBeenCalledWith('http://test/api/v1/fullstack/teacher/students/7', 'GET', null, expect.anything());
});

const gitPending = req({ key: 'git_workflow', title_uz: 'Git workflow', done: false, progress: '0/2' });
const noLogin = [{ project_title: 'Shop', names: ['Ali Valiyev', 'Vali'] }];

test('warns about teammates without a GitHub login', async () => {
  mockRequest.mockResolvedValue(me({ requirements: [gitPending], github_username: 'me',
    teammates_without_github: noLogin }));
  render(<FullStackRoadmap />);
  expect(await screen.findByText("Jamoadoshda GitHub login yo'q: Ali Valiyev, Vali — ular approve qila olmaydi"))
    .toBeInTheDocument();
  expect(screen.getByText('Shop:')).toBeInTheDocument();
});

test('teammate warning in Russian and on the teacher drawer', async () => {
  localStorage.setItem('lang', 'ru');
  try {
    mockRequest.mockResolvedValue(me({ requirements: [gitPending], teammates_without_github: noLogin }));
    render(<FullStackRoadmap studentId={7} />);
    expect(await screen.findByText('У товарищей нет логина GitHub: Ali Valiyev, Vali — они не смогут сделать approve'))
      .toBeInTheDocument();
  } finally {
    localStorage.removeItem('lang');
  }
});

test('no teammate warning once git workflow is done', async () => {
  mockRequest.mockResolvedValue(me({ requirements: [{ ...gitPending, done: true, progress: '2/2' }],
    teammates_without_github: noLogin }));
  render(<FullStackRoadmap />);
  await screen.findByText('Git workflow');
  expect(screen.queryByText(/Jamoadoshda GitHub login/)).not.toBeInTheDocument();
});

test('teammate warning in Russian is singular for one name', async () => {
  localStorage.setItem('lang', 'ru');
  try {
    mockRequest.mockResolvedValue(me({ requirements: [gitPending],
      teammates_without_github: [{ project_title: 'Shop', names: ['Vali'] }] }));
    render(<FullStackRoadmap />);
    expect(await screen.findByText('У товарища нет логина GitHub: Vali — он не сможет сделать approve'))
      .toBeInTheDocument();
  } finally {
    localStorage.removeItem('lang');
  }
});
