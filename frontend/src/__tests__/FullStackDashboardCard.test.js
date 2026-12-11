import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';

jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  headers: () => ({}),
}));

import FullStackDashboardCard from '../components/fullstack/FullStackDashboardCard';

const req = (key, done, o = {}) => ({ key, title_uz: `T ${key}`, title_ru: `R ${key}`, locked: false, done,
  progress: done ? 'ok' : '0/1', teacher_check: false, ...o });

const me = (o = {}) => ({
  requirements: [
    req('frontend', true), req('backend', true), req('stacks', false, { progress: '2/4' }),
    req('ai', false, { progress: '2/4' }), req('userbot_telethon', false, { teacher_check: true }),
  ],
  can_request: false, open_defense: null, last_failed: null, retry_after: null, certificate: null,
  stats: {
    projects: { joined: 5, submitted: 4, accepted: 3 }, qualifying: 6, avg_score: 88.4,
    next_step: req('ai', false, { title_uz: 'AI provayderlar', progress: '2/4' }),
    capstone: { title: 'Ombor hisobi', topic_status: 'approved', status: 'none', ai_score: null, attempts: 0, max_attempts: 5 },
  },
  ...o,
});

const mockMe = (body, ok = true) => {
  global.fetch = jest.fn(() => Promise.resolve({ ok, json: () => Promise.resolve(body) }));
};

test('shows requirement count, project stats, next step, capstone and the roadmap link', async () => {
  mockMe(me());
  render(<FullStackDashboardCard ru={false} />);
  expect(await screen.findByTestId('fsd-ring')).toHaveTextContent('2/4');   // automatic: 2 of 4 done
  expect(screen.getByTestId('fsd-stacks')).toHaveTextContent('2/4');
  expect(screen.getByText('5 / 4 / 3')).toBeInTheDocument();
  expect(screen.getByText('6')).toBeInTheDocument();
  expect(screen.getByText('88.4')).toBeInTheDocument();
  expect(screen.getByText(/AI provayderlar — 2\/4/)).toBeInTheDocument();
  expect(screen.getByText(/Ombor hisobi/)).toBeInTheDocument();
  expect(screen.getByText('mavzu tasdiqlangan')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /Yo'l xaritasi/ })).toHaveAttribute('href', '/student/team-projects');
  expect(fetch).toHaveBeenCalledWith('http://test/api/v1/fullstack/me', expect.anything());
});

test('issued certificate shows the code, PDF and verify links', async () => {
  mockMe(me({ certificate: { code: 'FS7K2M9QXA', issued_at: '2026-12-11T10:00:00Z', revoked: false } }));
  render(<FullStackDashboardCard ru={false} />);
  expect(await screen.findByRole('link', { name: /FS7K2M9QXA/ })).toHaveAttribute('href', '/verify/FS7K2M9QXA');
  expect(screen.getByRole('link', { name: /PDF/ }).getAttribute('href')).toContain('FS7K2M9QXA');
  expect(screen.queryByText(/Keyingi qadam/)).not.toBeInTheDocument();
});

test('hidden for a student with no team project, no capstone and no certificate', async () => {
  mockMe(me({ stats: { projects: { joined: 0, submitted: 0, accepted: 0 }, qualifying: 0, avg_score: null,
    next_step: null, capstone: null } }));
  const { container } = render(<FullStackDashboardCard ru={false} />);
  await new Promise(r => setTimeout(r, 0));
  expect(container).toBeEmptyDOMElement();
});

test('hidden when the request fails', async () => {
  mockMe(null, false);
  const { container } = render(<FullStackDashboardCard ru={false} />);
  await new Promise(r => setTimeout(r, 0));
  expect(container).toBeEmptyDOMElement();
});

test('russian strings', async () => {
  mockMe(me());
  render(<FullStackDashboardCard ru />);
  expect(await screen.findByText(/Сертификат Full Stack/)).toBeInTheDocument();
  expect(screen.getByText('тема одобрена')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /Дорожная карта/ })).toBeInTheDocument();
});
