import React from 'react';
import { render, screen, fireEvent, act, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';

const mockRequest = jest.fn();
let mockLang = 'uz';
let mockEditor = null;
jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  useHttp: () => ({ request: mockRequest }),
  headers: () => ({}),
}));
jest.mock('../i18n/useTranslation', () => ({ useTranslation: () => ({ lang: mockLang }) }));
jest.mock('../components/CodeEditor/LazyCodeEditor', () => ({
  __esModule: true,
  default: (props) => {
    mockEditor = props;
    return <textarea data-testid="editor" data-language={props.language} value={props.value}
                     onChange={(e) => props.onChange(e.target.value)} />;
  },
}));

import ProjectEditor, { buildPreview } from '../views/student/courses/LessonPage/ProjectEditor';

const FILES = [
  { name: 'index.html', content: '<html><head><link rel="stylesheet" href="style.css"></head>'
      + '<body><h1>Salom</h1><script src="script.js"></script></body></html>' },
  { name: 'style.css', content: 'h1 { color: red; }' },
  { name: 'script.js', content: 'console.log(1)' },
];
const DRAFT_URL = 'GET v1/project/editor-draft?lesson_id=9';

const serve = (routes) => mockRequest.mockImplementation((url, method = 'GET', body) => {
  const key = `${method} ${url.replace('http://test/api/', '')}`;
  if (!(key in routes)) return Promise.reject(new Error(`unrouted ${key}`));
  const v = routes[key];
  if (typeof v === 'function') return v(body ? JSON.parse(body) : null);
  return Promise.resolve(v);
});

const renderEditor = (props = {}) => render(
  <ProjectEditor lessonId={9} onClose={jest.fn()} onSubmit={jest.fn()} submitting={false} error="" {...props} />);

beforeEach(() => { mockRequest.mockReset(); localStorage.clear(); mockLang = 'uz'; mockEditor = null; });
afterEach(() => { jest.useRealTimers(); });

test('buildPreview inlines the project css and js into index.html', () => {
  const doc = buildPreview(FILES);
  expect(doc).toContain('<style>h1 { color: red; }</style>');
  expect(doc).toContain('<script>console.log(1)</script>');
  expect(doc).not.toContain('href="style.css"');
  expect(buildPreview([{ name: 'index.html', content: '<script src="script.js"></script>' },
    { name: 'script.js', content: 'let s = "</script>";' }])).toContain('<\\/script>');
});

test('loads the draft, shows a tab per file and edits the chosen one', async () => {
  serve({ [DRAFT_URL]: { lesson_id: 9, files: FILES, updated_at: null } });
  renderEditor();
  expect(await screen.findByRole('tab', { name: 'index.html' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.getByTestId('editor')).toHaveAttribute('data-language', 'html');
  fireEvent.click(screen.getByRole('tab', { name: 'style.css' }));
  expect(screen.getByTestId('editor')).toHaveValue('h1 { color: red; }');
  expect(screen.getByTestId('editor')).toHaveAttribute('data-language', 'css');
});

test('a change is autosaved to the server after a pause', async () => {
  jest.useFakeTimers();
  const put = jest.fn(() => ({ lesson_id: 9, updated_at: '2026-12-11T10:00:00Z' }));
  serve({ [DRAFT_URL]: { lesson_id: 9, files: FILES, updated_at: null }, 'PUT v1/project/editor-draft': put });
  renderEditor();
  await screen.findByRole('tab', { name: 'style.css' });
  fireEvent.click(screen.getByRole('tab', { name: 'style.css' }));
  fireEvent.change(screen.getByTestId('editor'), { target: { value: 'h1 { color: blue; }' } });
  expect(put).not.toHaveBeenCalled();
  await act(async () => { jest.advanceTimersByTime(2500); });
  expect(put).toHaveBeenCalledTimes(1);
  expect(put.mock.calls[0][0].files[1]).toEqual({ name: 'style.css', content: 'h1 { color: blue; }' });
  expect(await screen.findByText(/Saqlandi/)).toBeInTheDocument();
  // a local copy survives a dead network
  expect(JSON.parse(localStorage.getItem('slp-editor-draft-9')).files[1].content).toBe('h1 { color: blue; }');
});

test('an unsaved local copy wins over an older server draft', async () => {
  const local = FILES.map((f) => (f.name === 'script.js' ? { ...f, content: 'offline()' } : f));
  localStorage.setItem('slp-editor-draft-9', JSON.stringify({ files: local, at: Date.parse('2026-12-11T12:00:00Z') }));
  serve({ [DRAFT_URL]: { lesson_id: 9, files: FILES, updated_at: '2026-12-11T09:00:00Z' } });
  renderEditor();
  fireEvent.click(await screen.findByRole('tab', { name: 'script.js' }));
  expect(screen.getByTestId('editor')).toHaveValue('offline()');
});

test('a file can be added and a bad name is refused', async () => {
  serve({ [DRAFT_URL]: { lesson_id: 9, files: FILES, updated_at: null } });
  renderEditor();
  await screen.findByRole('tab', { name: 'index.html' });
  fireEvent.click(screen.getByRole('button', { name: /Fayl qo'shish/ }));
  const input = screen.getByPlaceholderText('about.html');
  fireEvent.change(input, { target: { value: 'app.py' } });
  fireEvent.click(screen.getByRole('button', { name: 'OK' }));
  expect(screen.getByText(/faqat .html, .css, .js/)).toBeInTheDocument();
  fireEvent.change(input, { target: { value: 'about.html' } });
  fireEvent.click(screen.getByRole('button', { name: 'OK' }));
  expect(screen.getByRole('tab', { name: 'about.html' })).toHaveAttribute('aria-selected', 'true');
  expect(screen.getByTestId('editor')).toHaveValue('');
});

test('the preview toggle shows a sandboxed iframe of the page', async () => {
  serve({ [DRAFT_URL]: { lesson_id: 9, files: FILES, updated_at: null } });
  renderEditor();
  await screen.findByRole('tab', { name: 'index.html' });
  fireEvent.click(screen.getByRole('button', { name: 'Natija' }));
  const frame = await screen.findByTitle('preview');
  expect(frame).toHaveAttribute('sandbox', 'allow-scripts allow-modals');
  await waitFor(() => expect(frame.getAttribute('srcdoc')).toContain('<style>h1 { color: red; }</style>'));
});

test('submit sends the files and how much was typed vs pasted', async () => {
  serve({ [DRAFT_URL]: { lesson_id: 9, files: FILES, updated_at: null }, 'PUT v1/project/editor-draft': {} });
  const onSubmit = jest.fn();
  renderEditor({ onSubmit });
  await screen.findByRole('tab', { name: 'index.html' });
  act(() => { mockEditor.onInsert('typed', 5); mockEditor.onInsert('pasted', 40); mockEditor.onInsert('typed', 1); });
  fireEvent.click(screen.getByRole('button', { name: /Yuborish/ }));
  expect(onSubmit).toHaveBeenCalledWith({ files: FILES, telemetry: { typed: 6, pasted: 40, pasteEvents: 1 } });
});

test('Russian strings and the size limit', async () => {
  mockLang = 'ru';
  const big = [{ name: 'index.html', content: 'x'.repeat(100 * 1024 + 1) }];
  serve({ [DRAFT_URL]: { lesson_id: 9, files: big, updated_at: null } });
  renderEditor({ error: 'Код пустой' });
  await screen.findByRole('tab', { name: 'index.html' });
  expect(screen.getByRole('button', { name: 'Результат' })).toBeInTheDocument();
  expect(screen.getByText('Код пустой')).toBeInTheDocument();
  expect(screen.getByText(/больше 100 KB/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /Отправить/ })).toBeDisabled();
});
