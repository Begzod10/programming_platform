// Saving a lesson from the teacher editor must not corrupt it.
// Script-built lessons keep their exercises as `{"id": N}` stubs in
// sections_json; the lesson GET only fills stubs with render fields (no answer
// keys). A no-op Save used to null the answer keys, double-encode options,
// reset `order` to 0, freeze stubs into snapshots, force is_active and
// duplicate new exercises. See audit 2026-12-08.
import fs from 'fs';
import path from 'path';
import {
  apiToLesson, commaToJsonArray, lessonToApi,
} from '../views/teacher/courses/TeacherCourses/helpers';
import {
  hydrateEditorLesson, saveLessonFlow,
} from '../views/teacher/courses/TeacherCourses/lessonSave';

const BASE = '/api/v1/courses/7/lessons';

// DB rows as the teacher-only editor endpoint returns them (answer keys included).
const rows = [
  {
    id: 101, lesson_id: 5, title: 'Savol 1', description: 'Teg nomi?', exercise_type: 'multiple_choice',
    options: '["div","span","p"]', correct_answers: 'div', is_multiple_select: false,
    drag_items: null, correct_order: null, expected_answer: null,
    hint: 'blok', explanation: 'div blok element', difficulty_level: 'Easy', points: 10, order: 0,
  },
  {
    id: 102, lesson_id: 5, title: 'Savol 2', description: 'Tartibla', exercise_type: 'drag_and_drop',
    drag_items: '["b","a"]', correct_order: '["a","b"]', options: null, correct_answers: null,
    is_multiple_select: false, expected_answer: null, hint: null, explanation: 'alifbo',
    difficulty_level: 'Medium', points: 15, order: 1,
  },
];

// The lesson as the lesson GET returns it: stubs hydrated with render fields only.
const renderOnly = (r) => ({
  id: r.id, title: r.title, description: r.description, exercise_type: r.exercise_type,
  options: r.options, drag_items: r.drag_items, is_multiple_select: r.is_multiple_select,
  hint: r.hint, difficulty_level: r.difficulty_level, points: r.points, order: r.order,
});
const apiLesson = {
  id: 5, title: 'Selektorlar', chapter: '', order: 4, is_published: true,
  text_content: 'old flat text', task_title: 'Sayt', task_description: 'Sahifa yasang',
  sections_json: JSON.stringify([
    { id: 't4', type: 'text', label: 'Matn', html: '<p>Salom</p>', order: 0 },
    { id: 'e4', type: 'exercise', label: 'Mashqlar', exercises: rows.map(renderOnly), order: 3 },
  ]),
};

const fakeRequest = (responses = {}) => {
  const calls = [];
  let nextId = 900;
  const send = jest.fn(async (url, method, body) => {
    calls.push({ url, method, body });
    if (method === 'POST' && url.endsWith('/exercises')) return { id: nextId++ };
    if (method === 'POST') return { id: 55 };
    return responses[`${method} ${url}`] || {};
  });
  return { send, calls };
};

const loadForEditor = () => hydrateEditorLesson(apiToLesson(apiLesson), rows);
const clone = (x) => JSON.parse(JSON.stringify(x));

describe('helpers', () => {
  test('commaToJsonArray never double-encodes and accepts arrays', () => {
    expect(commaToJsonArray('a,b')).toBe('["a","b"]');
    expect(commaToJsonArray(['a', 'b'])).toBe('["a","b"]');
    expect(commaToJsonArray('["a","b"]')).toBe('["a","b"]');
  });

  test('lessonToApi does not send order or is_active', () => {
    const body = lessonToApi(apiToLesson(apiLesson));
    expect(body).not.toHaveProperty('order');
    expect(body).not.toHaveProperty('is_active');
  });

  test('the project block made up from task_* fields is marked, not real', () => {
    const lesson = apiToLesson(apiLesson);
    expect(lesson.sections.find(s => s.type === 'project')._injected).toBe(true);
  });
});

describe('hydrateEditorLesson', () => {
  test('fills every exercise from the DB row, answer keys included, in editor form', () => {
    const lesson = loadForEditor();
    const exs = lesson.sections.find(s => s.type === 'exercise').exercises;
    expect(exs[0]).toMatchObject({ id: 101, correct_answers: 'div', explanation: 'div blok element', options: 'div,span,p' });
    expect(exs[1]).toMatchObject({ id: 102, correct_order: 'a,b', drag_items: 'b,a', explanation: 'alifbo' });
  });
});

describe('saveLessonFlow — editing an existing lesson', () => {
  test('a no-op save sends nothing at all', async () => {
    const original = loadForEditor();
    const { send, calls } = fakeRequest();
    await saveLessonFlow(send, { lessonsUrl: BASE, original, form: clone(original) });
    expect(calls).toEqual([]);
  });

  test('editing one exercise field PUTs only that field of that exercise', async () => {
    const original = loadForEditor();
    const form = clone(original);
    form.sections.find(s => s.type === 'exercise').exercises[1].hint = 'yangi';
    const { send, calls } = fakeRequest();
    await saveLessonFlow(send, { lessonsUrl: BASE, original, form });
    expect(calls).toEqual([{ url: `${BASE}/5/exercises/102`, method: 'PUT', body: { hint: 'yangi' } }]);
  });

  test('editing the text sends only the changed lesson fields, keeping stubs', async () => {
    const original = loadForEditor();
    const form = clone(original);
    form.sections.find(s => s.type === 'text').html = '<p>Yangi</p>';
    const { send, calls } = fakeRequest();
    await saveLessonFlow(send, { lessonsUrl: BASE, original, form });
    expect(calls).toHaveLength(1);
    const { url, method, body } = calls[0];
    expect([url, method]).toEqual([`${BASE}/5`, 'PUT']);
    expect(Object.keys(body).sort()).toEqual(['sections_json', 'text_content']);
    const sections = JSON.parse(body.sections_json);
    expect(sections.find(s => s.type === 'exercise').exercises).toEqual([{ id: 101 }, { id: 102 }]);
    expect(sections.find(s => s.type === 'project')).toBeUndefined(); // made-up block not persisted
    expect(sections.find(s => s.type === 'text')).toEqual({ id: 't4', type: 'text', label: 'Matn', html: '<p>Yangi</p>', order: 0 });
  });

  test('a new exercise is POSTed first, then the lesson gets its id as a stub', async () => {
    const original = loadForEditor();
    const form = clone(original);
    form.sections.find(s => s.type === 'exercise').exercises.push({
      _localId: 0.5, title: 'Yangi', description: 'Savol?', exercise_type: 'text_input',
      expected_answer: 'ha', correct_answers: '', options: '', drag_items: '', correct_order: '',
    });
    const { send, calls } = fakeRequest();
    await saveLessonFlow(send, { lessonsUrl: BASE, original, form });
    expect(calls.map(c => `${c.method} ${c.url}`)).toEqual([`POST ${BASE}/5/exercises`, `PUT ${BASE}/5`]);
    expect(calls[0].body).toMatchObject({ title: 'Yangi', expected_answer: 'ha' });
    expect(Object.keys(calls[1].body)).toEqual(['sections_json']);
    const exs = JSON.parse(calls[1].body.sections_json).find(s => s.type === 'exercise').exercises;
    expect(exs).toEqual([{ id: 101 }, { id: 102 }, { id: 900 }]);
  });

  test('a removed exercise is deleted after the lesson is saved without it', async () => {
    const original = loadForEditor();
    const form = clone(original);
    const sec = form.sections.find(s => s.type === 'exercise');
    sec.exercises = sec.exercises.filter(e => e.id !== 101);
    const { send, calls } = fakeRequest();
    await saveLessonFlow(send, { lessonsUrl: BASE, original, form });
    expect(calls.map(c => `${c.method} ${c.url}`)).toEqual([`PUT ${BASE}/5`, `DELETE ${BASE}/5/exercises/101`]);
  });

  test('a failed exercise POST stops the save before the lesson is touched', async () => {
    const original = loadForEditor();
    const form = clone(original);
    form.sections.find(s => s.type === 'exercise').exercises.push({ _localId: 1.5, title: 'x', description: 'y' });
    form.sections.find(s => s.type === 'text').html = '<p>Yangi</p>';
    const send = jest.fn(async () => { throw new Error('500'); });
    await expect(saveLessonFlow(send, { lessonsUrl: BASE, original, form })).rejects.toThrow();
    expect(send).toHaveBeenCalledTimes(1);
  });
});

describe('saveLessonFlow — a new lesson', () => {
  test('creates the lesson at the given order, then exercises, then writes the stubs', async () => {
    const form = {
      title: 'Yangi dars', chapter: '', image: '',
      sections: [{ id: 's1', type: 'exercise', label: 'Mashqlar', exercises: [
        { _localId: 0.1, title: 'A', description: 'B', exercise_type: 'text_input', expected_answer: 'c' },
      ] }],
    };
    const { send, calls } = fakeRequest();
    const id = await saveLessonFlow(send, { lessonsUrl: BASE, original: null, form, newOrder: 6 });
    expect(id).toBe(55);
    expect(calls.map(c => `${c.method} ${c.url}`)).toEqual([
      `POST ${BASE}`, `POST ${BASE}/55/exercises`, `PUT ${BASE}/55`,
    ]);
    expect(calls[0].body.order).toBe(6);
    expect(calls[0].body).not.toHaveProperty('is_active');
    expect(JSON.parse(calls[2].body.sections_json)[0].exercises).toEqual([{ id: 900 }]);
  });
});

describe('TeacherCourses wiring', () => {
  const source = fs.readFileSync(
    path.join(__dirname, '../views/teacher/courses/TeacherCourses/TeacherCourses.js'), 'utf8');

  test('saveLesson goes through saveLessonFlow and no longer forces is_active', () => {
    expect(source).toMatch(/saveLessonFlow\(/);
    expect(source).not.toMatch(/is_active: true \}\), headers\(\)/);
    expect(source).not.toMatch(/const syncExercises/);
  });

  test('the editor loads exercises from the teacher-only editor endpoint', () => {
    expect(source).toMatch(/exercises\/editor`/);
    expect(source).toMatch(/hydrateEditorLesson\(/);
  });
});
