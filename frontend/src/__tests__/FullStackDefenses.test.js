import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';

const mockRequest = jest.fn();
jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  useHttp: () => ({ request: mockRequest }),
  headers: () => ({}),
}));

import FullStackDefenses from '../views/teacher/teamprojects/FullStackDefenses';

const defense = (o = {}) => ({
  id: 7, student_full_name: 'Aziz Aliyev', status: 'requested',
  requested_at: '2026-12-01T10:00:00Z', decided_at: null,
  random_file: { path: 'server/app.py', repo_url: 'https://github.com/x/y', task_title: 'API' },
  requirements: [{ key: 'frontend', title_uz: 'Frontend', title_ru: 'Фронтенд', done: true, progress: '2/2',
    evidence: [{ task_title: 'Cart page', github_url: 'https://github.com/x/cart' }] }],
  checks: null, teacher_note: null, ...o,
});
const cert = (o = {}) => ({
  id: 3, code: 'ABCDEFGH23', student_full_name: 'Vali Valiyev', issued_at: '2026-12-02T10:00:00Z',
  revoked: false, revoked_at: null, revoked_reason: null, ...o,
});

let defenses, certs;
beforeEach(() => {
  mockRequest.mockReset();
  defenses = [defense()];
  certs = [cert()];
  mockRequest.mockImplementation(async (url, method) => {
    if (method === 'POST') return {};
    if (url.endsWith('teacher/defenses')) return defenses;
    if (url.endsWith('teacher/certificates')) return certs;
    return null;
  });
});

const posts = () => mockRequest.mock.calls.filter(c => c[1] === 'POST');

test('lists open defense with random file link', async () => {
  render(<FullStackDefenses />);
  expect(await screen.findByText('Aziz Aliyev')).toBeInTheDocument();
  expect(screen.getByText('server/app.py')).toBeInTheDocument();
  const link = screen.getByRole('link', { name: /github.com\/x\/y|API/ });
  expect(link).toHaveAttribute('href', 'https://github.com/x/y');
  expect(screen.getByText('Frontend')).toBeInTheDocument();
  expect(screen.getByLabelText('Kodini tushuntirish')).toBeInTheDocument();
  expect(screen.getByLabelText("Jonli o'zgartirish")).toBeInTheDocument();
  expect(screen.getByLabelText('Algoritmlar')).toBeInTheDocument();
  expect(screen.getByLabelText('Accessibility')).toBeInTheDocument();
  expect(screen.getByLabelText('Userbot ishlaydi (Telethon)')).toBeInTheDocument();
  expect(screen.getByLabelText('Userbot ishlaydi (Pyrogram)')).toBeInTheDocument();
});

test('approve sends all four checks true', async () => {
  render(<FullStackDefenses />);
  await screen.findByText('Aziz Aliyev');
  ['Kodini tushuntirish', "Jonli o'zgartirish", 'Algoritmlar', 'Accessibility', 'Userbot ishlaydi (Telethon)',
    'Userbot ishlaydi (Pyrogram)', "Capstone jonli ko'rsatildi"].forEach(l => fireEvent.click(screen.getByLabelText(l)));
  fireEvent.click(screen.getByRole('button', { name: 'Tasdiqlash' }));
  await waitFor(() => expect(posts()).toHaveLength(1));
  const [url, , body] = posts()[0];
  expect(url).toBe('http://test/api/v1/fullstack/teacher/defenses/7/decide');
  expect(JSON.parse(body)).toEqual(expect.objectContaining({
    decision: 'approve',
    checks: { explain_code: true, live_change: true, algorithms: true, accessibility: true,
      userbot_telethon: true, userbot_pyrogram: true, capstone_live: true },
    notes: {},
  }));
});

const LABELS = ['Kodini tushuntirish', "Jonli o'zgartirish", 'Algoritmlar', 'Accessibility',
  'Userbot ishlaydi (Telethon)', 'Userbot ishlaydi (Pyrogram)', "Capstone jonli ko'rsatildi"];

test('approve stays disabled until both userbot checks are ticked', async () => {
  render(<FullStackDefenses />);
  await screen.findByText('Aziz Aliyev');
  LABELS.slice(0, 4).forEach(l => fireEvent.click(screen.getByLabelText(l)));
  expect(screen.getByRole('button', { name: 'Tasdiqlash' })).toBeDisabled();
  fireEvent.click(screen.getByLabelText('Userbot ishlaydi (Telethon)'));
  expect(screen.getByRole('button', { name: 'Tasdiqlash' })).toBeDisabled();
  fireEvent.click(screen.getByLabelText('Userbot ishlaydi (Pyrogram)'));
  expect(screen.getByRole('button', { name: 'Tasdiqlash' })).toBeDisabled();
  fireEvent.click(screen.getByLabelText("Capstone jonli ko'rsatildi"));
  expect(screen.getByRole('button', { name: 'Tasdiqlash' })).not.toBeDisabled();
});

test('all four ticked: Rad etish is disabled and does not post', async () => {
  render(<FullStackDefenses />);
  await screen.findByText('Aziz Aliyev');
  LABELS.forEach(l => fireEvent.click(screen.getByLabelText(l)));
  const btn = screen.getByRole('button', { name: 'Rad etish' });
  expect(btn).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Izoh'), { target: { value: 'x' } });
  fireEvent.click(btn);
  expect(posts()).toHaveLength(0);
});

test('one unticked: Tasdiqlash is disabled', async () => {
  render(<FullStackDefenses />);
  await screen.findByText('Aziz Aliyev');
  LABELS.slice(0, 3).forEach(l => fireEvent.click(screen.getByLabelText(l)));
  const btn = screen.getByRole('button', { name: 'Tasdiqlash' });
  expect(btn).toBeDisabled();
  fireEvent.click(btn);
  expect(posts()).toHaveLength(0);
});

test('reject without note shows error and does not post', async () => {
  render(<FullStackDefenses />);
  await screen.findByText('Aziz Aliyev');
  fireEvent.click(screen.getByRole('button', { name: 'Rad etish' }));
  expect(await screen.findByRole('alert')).toBeInTheDocument();
  expect(posts()).toHaveLength(0);
});

test('reject with note posts and refetches both lists', async () => {
  render(<FullStackDefenses />);
  await screen.findByText('Aziz Aliyev');
  fireEvent.change(screen.getByLabelText('Izoh'), { target: { value: 'Yaxshi emas' } });
  fireEvent.click(screen.getByRole('button', { name: 'Rad etish' }));
  await waitFor(() => expect(posts()).toHaveLength(1));
  const body = JSON.parse(posts()[0][2]);
  expect(body.teacher_note).toBe('Yaxshi emas');
  expect(body.decision).toBe('reject');
  expect(body.checks.explain_code).toBe(false);
  await waitFor(() => expect(
    mockRequest.mock.calls.filter(c => c[1] === 'GET' && c[0].endsWith('teacher/certificates')).length).toBe(2));
});

test('revoke sends reason', async () => {
  render(<FullStackDefenses />);
  await screen.findByText('ABCDEFGH23');
  fireEvent.click(screen.getByRole('button', { name: 'Bekor qilish' }));
  fireEvent.change(screen.getByLabelText('Sabab'), { target: { value: 'Firibgarlik' } });
  fireEvent.click(screen.getByRole('button', { name: 'Bekor qilishni tasdiqlash' }));
  await waitFor(() => expect(posts()).toHaveLength(1));
  expect(posts()[0][0]).toBe('http://test/api/v1/fullstack/certificates/3/revoke');
  expect(JSON.parse(posts()[0][2])).toEqual({ reason: 'Firibgarlik' });
});

test('revoke with a too short reason shows error and does not post', async () => {
  render(<FullStackDefenses />);
  await screen.findByText('ABCDEFGH23');
  fireEvent.click(screen.getByRole('button', { name: 'Bekor qilish' }));
  fireEvent.change(screen.getByLabelText('Sabab'), { target: { value: 'ab' } });
  fireEvent.click(screen.getByRole('button', { name: 'Bekor qilishni tasdiqlash' }));
  expect(await screen.findByRole('alert')).toBeInTheDocument();
  expect(posts()).toHaveLength(0);
});

test('does not link non-http urls', async () => {
  defenses = [defense({
    random_file: { path: 'a.py', repo_url: 'javascript:alert(1)', task_title: 'API' },
    requirements: [{ key: 'frontend', title_uz: 'Frontend', title_ru: 'Фронтенд', done: true, progress: '2/2',
      evidence: [{ task_title: 'Cart page', github_url: 'javascript:alert(1)' }] }],
  })];
  render(<FullStackDefenses />);
  expect(await screen.findByText('Aziz Aliyev')).toBeInTheDocument();
  expect(screen.queryByRole('link', { name: /Cart page|API/ })).not.toBeInTheDocument();
});

test('certificate row links the PDF (uz/ru) and the public verify page', async () => {
  render(<FullStackDefenses show="certificates" />);
  await screen.findByText('Vali Valiyev');
  expect(screen.getByRole('link', { name: /^PDF$/ })).toHaveAttribute(
    'href', 'http://test/api/v1/fullstack/verify/ABCDEFGH23/pdf');
  expect(screen.getByRole('link', { name: /PDF RU/ })).toHaveAttribute(
    'href', 'http://test/api/v1/fullstack/verify/ABCDEFGH23/pdf?lang=ru');
  expect(screen.getByRole('link', { name: /Verify/ })).toHaveAttribute('href', '/verify/ABCDEFGH23');
  expect(screen.queryByText('Aziz Aliyev')).not.toBeInTheDocument();
});

test('capstone evidence shows its live link', async () => {
  defenses = [defense({ requirements: [{ key: 'capstone', title_uz: 'Capstone', title_ru: 'Capstone', done: true,
    progress: '12/12', evidence: [{ project_title: 'Kutubxona', task_title: 'Capstone',
      github_url: 'https://github.com/ali/lib', live_url: 'https://lib.example.com' }] }] })];
  render(<FullStackDefenses />);
  await screen.findByText('Aziz Aliyev');
  expect(screen.getByRole('link', { name: 'jonli' })).toHaveAttribute('href', 'https://lib.example.com');
  expect(screen.getByRole('link', { name: 'Capstone' })).toHaveAttribute('href', 'https://github.com/ali/lib');
});
