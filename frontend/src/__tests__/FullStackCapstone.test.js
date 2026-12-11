import React from 'react';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';

const mockRequest = jest.fn();
jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  useHttp: () => ({ request: mockRequest }),
  headers: () => ({}),
}));

import CapstonePanel from '../components/fullstack/CapstonePanel';
import FullStackCapstones from '../views/teacher/teamprojects/FullStackCapstones';
import FullStackRoadmap from '../components/fullstack/FullStackRoadmap';

const IDEAS = [{ uz: 'Kutubxona: kitob band qilish', ru: 'Библиотека' }, { uz: 'Ombor hisobi', ru: 'Склад' }];
const cap = (o = {}) => ({
  id: null, title: null, description: null, topic_status: null, topic_note: null, repo_url: null, live_url: null,
  status: 'none', ai_score: null, attempts: 0, max_attempts: 5, unlocked: false, can_submit: false,
  block: { code: 'locked' }, items: [], result: {}, history: [], ideas: IDEAS, ...o,
});
const calls = (method) => mockRequest.mock.calls.filter(c => c[1] === method);

beforeEach(() => mockRequest.mockReset());

test('student proposes a topic (an idea fills the title)', async () => {
  mockRequest.mockResolvedValueOnce(cap());
  render(<CapstonePanel />);
  fireEvent.click(await screen.findByRole('button', { name: 'Ombor hisobi' }));
  expect(screen.getByLabelText('Mavzu nomi')).toHaveValue('Ombor hisobi');
  fireEvent.change(screen.getByLabelText("Ilovada nimalar bo'ladi"), { target: { value: 'Mahsulot, kirim, chiqim, hisobot' } });
  mockRequest.mockResolvedValueOnce(cap({ id: 1, title: 'Ombor hisobi', description: 'x', topic_status: 'proposed' }));
  fireEvent.click(screen.getByRole('button', { name: "O'qituvchiga yuborish" }));
  expect(await screen.findByText('kutilmoqda')).toBeInTheDocument();
  const [url, , body] = calls('PUT')[0];
  expect(url).toBe('http://test/api/v1/fullstack/capstone/topic');
  expect(JSON.parse(body)).toEqual({ title: 'Ombor hisobi', description: 'Mahsulot, kirim, chiqim, hisobot' });
});

test('short topic is refused without a request', async () => {
  mockRequest.mockResolvedValueOnce(cap());
  render(<CapstonePanel />);
  fireEvent.click(await screen.findByRole('button', { name: "O'qituvchiga yuborish" }));
  expect(screen.getByRole('alert')).toHaveTextContent(/kamida 3/);
  expect(calls('PUT')).toHaveLength(0);
});

test('rejected topic shows the teacher note and the form again', async () => {
  mockRequest.mockResolvedValueOnce(cap({ id: 1, title: 'Todo', description: 'oddiy', topic_status: 'rejected',
    topic_note: 'Juda oddiy, auth qo\'shing' }));
  render(<CapstonePanel />);
  expect(await screen.findByText(/Juda oddiy/)).toBeInTheDocument();
  expect(screen.getByLabelText('Mavzu nomi')).toHaveValue('Todo');
});

test('approved but locked: no submit form', async () => {
  mockRequest.mockResolvedValueOnce(cap({ id: 1, title: 'Kutubxona', topic_status: 'approved' }));
  render(<CapstonePanel />);
  expect(await screen.findByText(/jamoa loyihalari talablari bajarilgandan keyin/)).toBeInTheDocument();
  expect(screen.queryByLabelText(/GitHub repo/)).not.toBeInTheDocument();
});

test('submit posts repo and live URL, validates them first', async () => {
  mockRequest.mockResolvedValueOnce(cap({ id: 1, title: 'Kutubxona', topic_status: 'approved', unlocked: true,
    can_submit: true, block: null }));
  render(<CapstonePanel />);
  fireEvent.change(await screen.findByLabelText(/GitHub repo/), { target: { value: 'https://github.com/ali/lib' } });
  fireEvent.change(screen.getByLabelText(/Jonli manzil/), { target: { value: 'http://lib.example.com' } });
  fireEvent.click(screen.getByRole('button', { name: 'Capstoneni topshirish' }));
  expect(screen.getByRole('alert')).toHaveTextContent(/https:\/\//);
  expect(calls('POST')).toHaveLength(0);
  fireEvent.change(screen.getByLabelText(/Jonli manzil/), { target: { value: 'https://lib.example.com' } });
  mockRequest.mockResolvedValueOnce(cap({ id: 1, title: 'Kutubxona', topic_status: 'approved', unlocked: true,
    status: 'checking', attempts: 1, block: { code: 'checking' } }));
  fireEvent.click(screen.getByRole('button', { name: 'Capstoneni topshirish' }));
  expect(await screen.findByText('tekshirilmoqda…')).toBeInTheDocument();
  const [url, , body] = calls('POST')[0];
  expect(url).toBe('http://test/api/v1/fullstack/capstone/submit');
  expect(JSON.parse(body)).toEqual({ repo_url: 'https://github.com/ali/lib', live_url: 'https://lib.example.com' });
});

test('failed attempt shows score, rubric, feedback and the wait', async () => {
  mockRequest.mockResolvedValueOnce(cap({
    id: 1, title: 'Kutubxona', topic_status: 'approved', unlocked: true, status: 'failed', ai_score: 72, attempts: 2,
    repo_url: 'https://github.com/ali/lib', live_url: 'https://lib.example.com',
    block: { code: 'wait', retry_after: '2026-12-12T10:00:00Z' },
    result: { review: { score: 72, rubric: { functionality: 20, auth_security: 2 }, feedback_uz: 'Parollar hash qilinmagan' },
      live: { ok: true }, author: { ok: false, owner_ok: true, others: ['vali'] } },
  }));
  render(<CapstonePanel />);
  expect(await screen.findByText('72 ✗')).toBeInTheDocument();
  expect(screen.getByText(/Parollar hash qilinmagan/)).toBeInTheDocument();
  expect(screen.getByText('2/10')).toBeInTheDocument();
  expect(screen.getByText(/boshqa mualliflar: vali/)).toBeInTheDocument();
  expect(screen.getByText(/Urinishlar: 2\/5/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Qayta topshirish' })).toBeDisabled();
});

test('roadmap shows the capstone panel only when the requirement exists', async () => {
  const me = (reqs) => ({ requirements: reqs, can_request: false, open_defense: null, last_failed: null,
    retry_after: null, certificate: null });
  const capReq = { key: 'capstone', title_uz: 'Shaxsiy capstone', title_ru: 'Личный capstone', locked: false,
    done: false, progress: '1/12', evidence: [],
    items: [{ key: 'topic', label: 'Mavzu', label_ru: 'Тема', done: true }] };
  mockRequest.mockImplementation(async (url) => (url.endsWith('/capstone') ? cap() : me([capReq])));
  render(<FullStackRoadmap />);
  expect(await screen.findByTestId('capstone-panel')).toBeInTheDocument();
  expect(screen.getByText('Mavzu')).toBeInTheDocument();
});

// ---- teacher --------------------------------------------------------------------------------

const tcap = (o = {}) => ({
  id: 4, student_id: 9, student_full_name: 'Ali Valiyev', title: 'Navbat', description: 'Klinika navbati',
  topic_status: 'proposed', topic_note: null, repo_url: null, live_url: null, status: 'none', ai_score: null,
  attempts: 0, max_attempts: 5, ...o,
});

test('teacher approves a topic', async () => {
  mockRequest.mockImplementation(async (url, method) => (method === 'POST' ? {} : [tcap()]));
  render(<FullStackCapstones />);
  fireEvent.click(await screen.findByRole('button', { name: 'Tasdiqlash' }));
  await waitFor(() => expect(calls('POST')).toHaveLength(1));
  const [url, , body] = calls('POST')[0];
  expect(url).toBe('http://test/api/v1/fullstack/teacher/capstones/4/topic');
  expect(JSON.parse(body)).toEqual({ decision: 'approve' });
});

test('teacher reject needs a reason', async () => {
  mockRequest.mockImplementation(async (url, method) => (method === 'POST' ? {} : [tcap()]));
  render(<FullStackCapstones />);
  fireEvent.click(await screen.findByRole('button', { name: 'Rad etish' }));
  fireEvent.click(screen.getByRole('button', { name: 'Rad etishni tasdiqlash' }));
  expect(screen.getByRole('alert')).toHaveTextContent(/sababini/);
  fireEvent.change(screen.getByLabelText('Sabab'), { target: { value: 'auth yo\'q' } });
  fireEvent.click(screen.getByRole('button', { name: 'Rad etishni tasdiqlash' }));
  await waitFor(() => expect(calls('POST')).toHaveLength(1));
  expect(JSON.parse(calls('POST')[0][2])).toEqual({ decision: 'reject', note: "auth yo'q" });
});

test('teacher reopens attempts and sees links', async () => {
  mockRequest.mockImplementation(async (url, method) => (method === 'POST' ? {} : [tcap({
    topic_status: 'approved', status: 'failed', ai_score: 70, attempts: 5,
    repo_url: 'https://github.com/ali/q', live_url: 'https://q.example.com' })]));
  render(<FullStackCapstones />);
  expect(await screen.findByText('70 ✗ 5/5')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'jonli' })).toHaveAttribute('href', 'https://q.example.com');
  fireEvent.click(screen.getByRole('button', { name: 'Urinishlarni ochish' }));
  await waitFor(() => expect(calls('POST')).toHaveLength(1));
  expect(calls('POST')[0][0]).toBe('http://test/api/v1/fullstack/teacher/capstones/4/reset-attempts');
});
