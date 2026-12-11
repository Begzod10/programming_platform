// The third submit method, «Brauzerda yozish»: the modal opens the in-browser
// editor, and the editor's files go to POST /project/ then
// POST /project/{id}/submit-editor (the server zips them into the ZIP pipeline).
jest.mock('mermaid', () => ({ initialize: jest.fn(), run: jest.fn(() => Promise.resolve()) }));
jest.mock('lucide-react', () => ({ Lock: () => null, Trophy: () => null }));
jest.mock('../views/student/courses/LessonPage/Dictselectionpopup', () => () => null);
jest.mock('../views/student/courses/LessonPage/LessonDictionaryDrawer', () => () => null);
jest.mock('../views/student/courses/LessonPage/LessonVocabCard', () => () => null);
jest.mock('../views/student/courses/LessonPage/LessonFeedback', () => ({ LessonFeedbackWidget: () => null }));
jest.mock('../views/student/courses/LessonPage/CelebrationOverlay', () => () => null);
jest.mock('../views/student/courses/LessonPage/LessonContentBlocks', () => ({ LessonContentBlocks: () => null }));
const mockModalProps = [];
jest.mock('../views/student/courses/LessonPage/LessonProjectModal', () => ({
  LessonProjectModal: (props) => { mockModalProps.push(props); return null; },
}));
const mockEditorProps = [];
jest.mock('../views/student/courses/LessonPage/ProjectEditor', () => ({
  __esModule: true,
  default: (props) => { mockEditorProps.push(props); return <div data-testid="project-editor" />; },
}));
jest.mock('../api/axiosInstance', () => ({ __esModule: true, default: { request: jest.fn() } }));

import React from 'react';
import { render, screen, act, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom';
import axiosInstance from '../api/axiosInstance';
import StudentLessonPage from '../views/student/courses/LessonPage/StudentLessonPage';

const lesson = { id: 545, title: 'Event Loop', sections: [{ type: 'project', title: 'Loyiha' }], completed: false, course_id: 67 };
const course = { id: 67, title: 'Course' };
const FILES = [{ name: 'index.html', content: '<h1>Salom</h1>' }];
const lastModal = () => mockModalProps[mockModalProps.length - 1];
const lastEditor = () => mockEditorProps[mockEditorProps.length - 1];
const calls = (method, part) => axiosInstance.request.mock.calls
  .map(([c]) => c).filter((c) => c.method === method && c.url.includes(part));

const body = (c) => (typeof c.data === 'string' ? JSON.parse(c.data) : c.data);

const mount = () => render(
  <StudentLessonPage lesson={lesson} course={course} allLessons={[lesson]}
                     onBack={jest.fn()} onNavigate={jest.fn()} onComplete={jest.fn()} />);

beforeEach(() => {
  mockModalProps.length = 0;
  mockEditorProps.length = 0;
  axiosInstance.request.mockReset();
});

test('editor files are created as a project and sent to submit-editor', async () => {
  axiosInstance.request.mockImplementation(({ url, method }) => {
    if (method === 'POST' && url.endsWith('v1/project/')) return Promise.resolve({ data: { id: 77 } });
    if (url.includes('/lessons/545/submission')) return Promise.resolve({ data: { submitted: false, pass_threshold: 90 } });
    return Promise.resolve({ data: {} });
  });
  mount();
  await waitFor(() => expect(lastModal()).toBeTruthy());
  act(() => lastModal().onMethodChange('editor'));
  expect(lastModal().uploadMethod).toBe('editor');
  expect(lastModal().isSubmitDisabled()).toBe(false);
  act(() => lastModal().onOpenEditor());
  expect(screen.getByTestId('project-editor')).toBeInTheDocument();
  expect(lastEditor().lessonId).toBe(545);

  await act(async () => { await lastEditor().onSubmit({ files: FILES, telemetry: { typed: 300, pasted: 50, pasteEvents: 2 } }); });

  const created = body(calls('POST', 'v1/project/').find((c) => c.url.endsWith('v1/project/')));
  expect(created.github_url).toBe('');
  expect(created.lesson_id).toBe(545);
  expect(created.keystroke_count).toBe(300);
  expect(created.paste_count).toBe(2);
  const sent = calls('POST', 'v1/project/77/submit-editor');
  expect(sent).toHaveLength(1);
  expect(body(sent[0])).toEqual({ files: FILES });
  expect(calls('POST', '/77/submit')).toHaveLength(1);           // only submit-editor, no plain /submit
  await waitFor(() => expect(screen.queryByTestId('project-editor')).not.toBeInTheDocument());
});

test("a refused submit keeps the editor open and shows the server's reason", async () => {
  axiosInstance.request.mockImplementation(({ url, method }) => {
    if (method === 'POST' && url.endsWith('v1/project/')) return Promise.resolve({ data: { id: 78 } });
    if (url.includes('/submit-editor')) {
      const e = new Error('bad'); e.response = { status: 400, data: { detail: "Kod bo'sh — avval kod yozing" } };
      return Promise.reject(e);
    }
    return Promise.resolve({ data: {} });
  });
  mount();
  await waitFor(() => expect(lastModal()).toBeTruthy());
  act(() => lastModal().onMethodChange('editor'));
  act(() => lastModal().onOpenEditor());
  await act(async () => { await lastEditor().onSubmit({ files: FILES, telemetry: { typed: 0, pasted: 0, pasteEvents: 0 } }); });
  expect(screen.getByTestId('project-editor')).toBeInTheDocument();
  expect(lastEditor().error).toContain("Kod bo'sh");
});
