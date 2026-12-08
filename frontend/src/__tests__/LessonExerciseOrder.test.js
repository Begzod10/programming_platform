// Moving an exercise inside an exercise block must stick for students: the
// student page sorts a block's exercises by `order`, and the editor save only
// sends what changed. So a move must change `order`, and only for the
// exercises whose position changed. Also: only the ⠿ handle drags a block.
import React from 'react';
import { render, screen, fireEvent, within } from '@testing-library/react';
import '@testing-library/jest-dom';

import { apiToLesson } from '../views/teacher/courses/TeacherCourses/helpers';
import { hydrateEditorLesson, saveLessonFlow } from '../views/teacher/courses/TeacherCourses/lessonSave';
import { moveExerciseInList, nextExerciseOrder } from '../views/teacher/courses/LessonEditor/exerciseOrder';
import { SectionBlock } from '../views/teacher/courses/LessonEditor/SectionBlock';

const BASE = '/api/v1/courses/7/lessons';
const row = (id, order, title) => ({
  id, lesson_id: 5, title, description: 'd', exercise_type: 'text_input', options: null, correct_answers: null,
  is_multiple_select: false, drag_items: null, correct_order: null, expected_answer: 'x', hint: null,
  explanation: null, difficulty_level: 'Easy', points: 10, order,
});
const rows = [row(101, 0, 'Birinchi'), row(102, 1, 'Ikkinchi'), row(103, 2, 'Uchinchi')];
const apiLesson = {
  id: 5, title: 'Selektorlar', chapter: '', order: 4, is_published: true,
  sections_json: JSON.stringify([
    { id: 'e1', type: 'exercise', label: 'Mashqlar', exercises: rows.map(r => ({ id: r.id })), order: 0 },
  ]),
};
const load = () => hydrateEditorLesson(apiToLesson(apiLesson), rows);
const fakeSend = () => {
  const calls = [];
  const send = jest.fn(async (url, method, body) => { calls.push({ url, method, body }); return method === 'POST' ? { id: 900 } : {}; });
  return { send, calls };
};
const withExercises = (lesson, exercises) => ({
  ...lesson,
  sections: lesson.sections.map(s => (s.type === 'exercise' ? { ...s, exercises } : s)),
});
const exercisesOf = (lesson) => lesson.sections.find(s => s.type === 'exercise').exercises;

describe('moveExerciseInList', () => {
  test('swaps the two exercises and their order values only', () => {
    const list = exercisesOf(load());
    const moved = moveExerciseInList(list, 1, -1);
    expect(moved.map(e => e.id)).toEqual([102, 101, 103]);
    expect(moved.map(e => e.order)).toEqual([0, 1, 2]);
    expect(moved[2]).toBe(list[2]); // untouched exercise is the same object
  });

  test('renumbers when the stored orders cannot express the list order (all 0)', () => {
    const list = [{ id: 1, order: 0 }, { id: 2, order: 0 }, { id: 3, order: 0 }];
    const moved = moveExerciseInList(list, 2, -1);
    expect(moved.map(e => e.id)).toEqual([1, 3, 2]);
    expect(moved.map(e => e.order)).toEqual([0, 1, 2]);
  });

  test('a move past either end changes nothing', () => {
    const list = exercisesOf(load());
    expect(moveExerciseInList(list, 0, -1)).toBe(list);
    expect(moveExerciseInList(list, 2, 1)).toBe(list);
  });

  test('a new exercise goes after the last one', () => {
    expect(nextExerciseOrder([{ order: 3 }, { order: 7 }])).toBe(8);
    expect(nextExerciseOrder([])).toBe(0);
  });
});

describe('saving after an exercise move', () => {
  test('moving exercise 2 above exercise 1 PUTs {order} for exactly those two', async () => {
    const original = load();
    const form = withExercises(original, moveExerciseInList(exercisesOf(original), 1, -1));
    const { send, calls } = fakeSend();
    await saveLessonFlow(send, { lessonsUrl: BASE, original, form });
    const exPuts = calls.filter(c => c.method === 'PUT' && c.url.includes('/exercises/'));
    expect(exPuts).toEqual([
      { url: `${BASE}/5/exercises/102`, method: 'PUT', body: { order: 0 } },
      { url: `${BASE}/5/exercises/101`, method: 'PUT', body: { order: 1 } },
    ]);
    expect(calls.filter(c => c.method === 'POST' || c.method === 'DELETE')).toHaveLength(0);
  });

  test('a no-op save still sends nothing', async () => {
    const original = load();
    const { send, calls } = fakeSend();
    await saveLessonFlow(send, { lessonsUrl: BASE, original, form: load() });
    expect(calls).toHaveLength(0);
  });
});

describe('SectionBlock exercise moves and dragging', () => {
  const section = () => ({ id: 'e1', type: 'exercise', label: 'Mashqlar', exercises: exercisesOf(load()) });
  const renderBlock = (onUpdate = jest.fn(), dragHandleProps = { draggable: true, onDragStart: jest.fn() }) => {
    const utils = render(
      <SectionBlock section={section()} index={0} total={1} onUpdate={onUpdate} onDelete={jest.fn()}
                    onMoveUp={jest.fn()} onMoveDown={jest.fn()} dragHandleProps={dragHandleProps} />,
    );
    return { ...utils, onUpdate };
  };

  test('the ↑ button on exercise 2 sends the new order values', () => {
    const { onUpdate } = renderBlock();
    fireEvent.click(screen.getAllByTitle('Вверх')[1]);
    const sent = onUpdate.mock.calls[0][0].exercises;
    expect(sent.map(e => [e.id, e.order])).toEqual([[102, 0], [101, 1], [103, 2]]);
  });

  test('a new exercise gets an order after the existing ones', () => {
    const { onUpdate } = renderBlock();
    fireEvent.click(screen.getByRole('button', { name: '+ Добавить задание' }));
    const sent = onUpdate.mock.calls[0][0].exercises;
    expect(sent[3].order).toBe(3);
  });

  test('only the ⠿ handle is draggable, not the whole block', () => {
    const { container } = renderBlock();
    const block = container.firstChild;
    expect(block).not.toHaveAttribute('draggable');
    const handle = within(block).getByTitle('Перетащить для сортировки');
    expect(handle).toHaveAttribute('draggable', 'true');
    expect(container.querySelectorAll('[draggable="true"]')).toHaveLength(1);
  });
});
