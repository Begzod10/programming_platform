// The teacher lesson editor has parts that save differently: the lesson content
// (sidebar + blocks) is saved only by the header "Сохранить" button, while the
// lesson terms and the team-game questions save immediately through their own
// API calls. The page must say so, section by section.
import React from 'react';
import { render, screen, fireEvent, within } from '@testing-library/react';
import '@testing-library/jest-dom';

import LessonEditorPage from '../views/teacher/courses/LessonEditor/LessonEditor';
import LessonVocabEditor from '../views/teacher/courses/LessonEditor/LessonVocabEditor';

const VOCAB = '/api/v1/courses/3/lessons/7/vocabulary';
const json = (body, ok = true, status = 200) => Promise.resolve({ ok, status, json: () => Promise.resolve(body) });

let calls;
const mockFetch = (routes = {}) => {
  calls = [];
  global.fetch = jest.fn((url, opts = {}) => {
    const method = opts.method || 'GET';
    calls.push({ url, method });
    const hit = routes[`${method} ${url}`];
    return hit ? hit() : json([]);
  });
};

const course = { id: 3, title: 'HTML & CSS' };
const lesson = { id: 7, title: 'Selektorlar', chapter: '', image: '', sections: [] };

const renderEditor = (props = {}) => render(
  <LessonEditorPage course={course} lesson={lesson} chapters={[]} onSave={jest.fn()} onClose={jest.fn()} {...props} />,
);

const NOW_HINT = 'Изменения сохраняются сразу (кнопки «Сохранить» и «Отмена» на них не влияют)';

describe('LessonEditor page sections', () => {
  beforeEach(() => mockFetch());

  test('shows the three numbered sections', async () => {
    renderEditor();
    expect(await screen.findByRole('heading', { name: '1. Содержание урока' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '2. Термины урока' })).toBeInTheDocument();
    expect(screen.getByRole('heading', { name: '3. Вопросы для командных игр' })).toBeInTheDocument();
  });

  test('each section says how it is saved', async () => {
    renderEditor();
    const content = await screen.findByRole('region', { name: '1. Содержание урока' });
    expect(within(content).getByText('Сохраняется кнопкой «Сохранить»')).toBeInTheDocument();
    expect(within(content).getByText(/Порядок блоков можно менять через ⠿ или ↑ ↓/)).toBeInTheDocument();
    const vocab = screen.getByRole('region', { name: '2. Термины урока' });
    expect(within(vocab).getByText(NOW_HINT)).toBeInTheDocument();
    const quiz = screen.getByRole('region', { name: '3. Вопросы для командных игр' });
    expect(within(quiz).getByText(NOW_HINT)).toBeInTheDocument();
  });

  test('the header save buttons say they cover only the lesson content', async () => {
    renderEditor();
    expect(await screen.findByText('Сохраняет только содержание урока')).toBeInTheDocument();
  });

  test('a top nav links to the three sections', async () => {
    renderEditor();
    const nav = await screen.findByRole('navigation', { name: 'Разделы редактора' });
    ['Содержание урока', 'Термины урока', 'Вопросы для командных игр'].forEach((name) => {
      expect(within(nav).getByRole('button', { name: new RegExp(name) })).toBeInTheDocument();
    });
  });

  test('a new lesson explains that terms and questions come after the first save', () => {
    renderEditor({ lesson: null });
    expect(screen.getByRole('heading', { name: '2. Термины урока' })).toBeInTheDocument();
    expect(screen.getAllByText(/Сначала сохраните урок/)).toHaveLength(2);
    expect(global.fetch).not.toHaveBeenCalled();
  });
});

describe('LessonVocabEditor delete and generate', () => {
  const words = [{ id: 1, word: 'selector', definition: 'tanlagich', definition_ru: 'селектор', source: 'manual', order: 0 }];
  const open = async () => {
    mockFetch({ [`GET ${VOCAB}`]: () => json(words), [`DELETE ${VOCAB}/1`]: () => json({}) });
    render(<LessonVocabEditor courseId={3} lessonId={7} />);
    await screen.findByText('selector');
  };
  afterEach(() => jest.restoreAllMocks());

  test('delete asks first and keeps the term when cancelled', async () => {
    const confirm = jest.spyOn(window, 'confirm').mockReturnValue(false);
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Удалить термин' }));
    expect(confirm).toHaveBeenCalledTimes(1);
    expect(confirm.mock.calls[0][0]).toMatch(/selector/);
    expect(calls.filter(c => c.method === 'DELETE')).toHaveLength(0);
    expect(screen.getByText('selector')).toBeInTheDocument();
  });

  test('delete removes the term after confirmation', async () => {
    jest.spyOn(window, 'confirm').mockReturnValue(true);
    await open();
    fireEvent.click(screen.getByRole('button', { name: 'Удалить термин' }));
    expect(await screen.findByText('Термины ещё не добавлены')).toBeInTheDocument();
    expect(calls.filter(c => c.method === 'DELETE' && c.url === `${VOCAB}/1`)).toHaveLength(1);
  });

  test('the generate button explains it only adds new terms', async () => {
    await open();
    expect(screen.getByRole('button', { name: /Сгенерировать автоматически/ })).toBeInTheDocument();
    expect(screen.getByText('ИИ добавит только новые термины урока; уже существующие не изменяются.')).toBeInTheDocument();
  });

  test('definition fields are labelled per language', async () => {
    await open();
    expect(screen.getByLabelText('Термин')).toBeInTheDocument();
    expect(screen.getByLabelText('Определение (узб.)')).toBeInTheDocument();
    expect(screen.getByLabelText('Определение (рус.)')).toBeInTheDocument();
  });
});
