import React from 'react';
import { render, screen } from '@testing-library/react';
import '@testing-library/jest-dom';

let mockParams = { code: 'ABCD234567' };
jest.mock('react-router-dom', () => ({
  useParams: () => mockParams,
  useNavigate: () => jest.fn(),
}), { virtual: true });
jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  resolveImageUrl: (u) => u,
}));

import FullStackVerify from '../views/public/FullStackVerify/FullStackVerify';
import PublicProfile from '../views/public/PublicProfile/PublicProfile';

const cert = (o = {}) => ({
  code: 'ABCD234567', full_name: 'Ali Valiyev', issued_at: '2026-12-01T10:00:00',
  teacher_full_name: 'Teacher Bek', revoked: false, revoked_at: null,
  evidence: [{
    key: 'frontend', title_uz: 'Frontend', title_ru: 'Фронтенд', progress: '2/2',
    evidence: [{ project_title: 'Shop', task_title: 'Cart page', stack: 'flask', ai_score: 90,
      grade: 'Advanced', github_url: 'https://github.com/x/y', date: '2026-12-01' }],
  }],
  ...o,
});

const renderVerify = () => render(<FullStackVerify />);

beforeEach(() => { mockParams = { code: 'ABCD234567' }; localStorage.clear(); global.fetch = jest.fn(); });

test('shows certificate details', async () => {
  fetch.mockResolvedValue({ ok: true, status: 200, json: async () => cert() });
  renderVerify();
  expect(await screen.findByText('Ali Valiyev')).toBeInTheDocument();
  expect(screen.getByText(/Teacher Bek/)).toBeInTheDocument();
  expect(screen.getByText('ABCD234567')).toBeInTheDocument();
  expect(screen.getByText('Frontend')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /Cart page/ })).toHaveAttribute('href', 'https://github.com/x/y');
  expect(screen.queryByText('Bekor qilingan')).not.toBeInTheDocument();
  expect(fetch).toHaveBeenCalledWith('http://test/api/v1/fullstack/verify/ABCD234567');
});

test('shows revoked banner', async () => {
  fetch.mockResolvedValue({ ok: true, status: 200, json: async () => cert({ revoked: true, revoked_at: '2026-12-05T00:00:00' }) });
  renderVerify();
  expect(await screen.findByText('Bekor qilingan')).toBeInTheDocument();
});

test('shows not found on 404', async () => {
  fetch.mockResolvedValue({ ok: false, status: 404, json: async () => ({}) });
  renderVerify();
  expect(await screen.findByText('Sertifikat topilmadi')).toBeInTheDocument();
});

test('russian strings when lang is ru', async () => {
  localStorage.setItem('lang', 'ru');
  fetch.mockResolvedValue({ ok: false, status: 404, json: async () => ({}) });
  renderVerify();
  expect(await screen.findByText('Сертификат не найден')).toBeInTheDocument();
});

test('public profile shows Full Stack badge', async () => {
  fetch.mockResolvedValue({ ok: true, status: 200, json: async () => ({
    username: 'ali', full_name: 'Ali Valiyev', avatar_url: null, current_level: 'Advanced',
    current_streak: 0, longest_streak: 0, total_points: 10, projects_approved: 1,
    joined_at: '2026-01-01T00:00:00', certificates: [], achievements: [], team_projects: [],
    fullstack_certificate: { code: 'ABCD234567', issued_at: '2026-12-01T00:00:00' },
  }) });
  mockParams = { username: 'ali' };
  render(<PublicProfile />);
  const link = await screen.findByRole('link', { name: /Full Stack/ });
  expect(link).toHaveAttribute('href', '/verify/ABCD234567');
});
