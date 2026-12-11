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

test('integrator evidence without task_title renders no empty separator span', async () => {
  const c = cert({ evidence: [{ key: 'integrator', title_uz: 'Integrator', title_ru: 'Интегратор', progress: '1/1',
    evidence: [{ project_title: 'Shop', task_title: null, github_url: null }] }] });
  fetch.mockResolvedValue({ ok: true, status: 200, json: async () => c });
  const { container } = renderVerify();
  expect(await screen.findByText('Integrator')).toBeInTheDocument();
  expect(container.querySelector('.fsv-ev li').textContent).toBe('Shop');
});

test('a javascript: github_url is never rendered as a link', async () => {
  const c = cert({ evidence: [{ key: 'frontend', title_uz: 'Frontend', title_ru: 'Фронтенд', progress: '1/1',
    evidence: [{ project_title: 'Shop', task_title: 'Cart page', github_url: 'javascript:alert(1)' }] }] });
  fetch.mockResolvedValue({ ok: true, status: 200, json: async () => c });
  renderVerify();
  expect(await screen.findByText('Cart page')).toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /Cart page/ })).not.toBeInTheDocument();
});

test('verify page offers the PDF download', async () => {
  fetch.mockResolvedValue({ ok: true, status: 200, json: async () => cert() });
  renderVerify();
  const link = await screen.findByRole('link', { name: /PDF/ });
  expect(link).toHaveAttribute('href', 'http://test/api/v1/fullstack/verify/ABCD234567/pdf');
});

test('verify page PDF link is russian when lang is ru', async () => {
  localStorage.setItem('lang', 'ru');
  fetch.mockResolvedValue({ ok: true, status: 200, json: async () => cert() });
  renderVerify();
  const link = await screen.findByRole('link', { name: /PDF/ });
  expect(link).toHaveAttribute('href', 'http://test/api/v1/fullstack/verify/ABCD234567/pdf?lang=ru');
});

test('public profile offers the certificate PDF', async () => {
  fetch.mockResolvedValue({ ok: true, status: 200, json: async () => ({
    username: 'ali', full_name: 'Ali Valiyev', avatar_url: null, current_level: 'Advanced',
    current_streak: 0, longest_streak: 0, total_points: 10, projects_approved: 1,
    joined_at: '2026-01-01T00:00:00', certificates: [], achievements: [], team_projects: [],
    fullstack_certificate: { code: 'ABCD234567', issued_at: '2026-12-01T00:00:00' },
  }) });
  mockParams = { username: 'ali' };
  render(<PublicProfile />);
  const link = await screen.findByRole('link', { name: /PDF/ });
  expect(link).toHaveAttribute('href', 'http://test/api/v1/fullstack/verify/ABCD234567/pdf?lang=ru');
});

test('capstone evidence links the live app', async () => {
  fetch.mockResolvedValue({ ok: true, status: 200, json: async () => cert({ evidence: [{
    key: 'capstone', title_uz: 'Shaxsiy capstone', title_ru: 'Личный capstone', progress: '12/12',
    evidence: [{ project_title: 'Kutubxona', task_title: 'Capstone', ai_score: 91,
      github_url: 'https://github.com/ali/lib', live_url: 'https://lib.example.com' }],
  }] }) });
  renderVerify();
  expect(await screen.findByText('Kutubxona')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'Jonli ilova' })).toHaveAttribute('href', 'https://lib.example.com');
  expect(screen.getByText(/sertifikat berilgan paytdagi havola/)).toBeInTheDocument();
});
