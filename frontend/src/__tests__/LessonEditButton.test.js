// The lesson "edit" entry points (the "✏️ Редактировать" button on the teacher
// lesson page and the pencil on each lesson card) were removed in 038b2194 and
// are back, but only for teachers who may edit lessons (canEditLessons).
import fs from 'fs';
import path from 'path';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';

jest.mock('mermaid', () => ({
  initialize: jest.fn(),
  run: jest.fn(() => Promise.resolve()),
}));

/* eslint-disable import/first */
import LessonPage from '../views/teacher/courses/LessonPage/LessonPage';
import CourseModal from '../views/teacher/courses/CourseModal/CourseModal';
import { lessonEditPath } from '../views/teacher/courses/lessonEditAccess';
/* eslint-enable import/first */

const lessons = [
  { id: 11, title: 'Dars 1', is_published: true, sections: [] },
  { id: 12, title: 'Dars 2', is_published: false, sections: [] },
];
const course = { id: 7, title: 'Python', description: 'd', image: '', lessons };
const noop = () => {};

describe('teacher lesson page — Редактировать', () => {
  const renderPage = (props) => render(
    <LessonPage lesson={lessons[0]} course={course} allLessons={lessons}
                onBack={noop} onNavigate={noop} {...props} />,
  );

  test('an editing teacher sees the button and clicking it calls onEdit', () => {
    const onEdit = jest.fn();
    renderPage({ canEdit: true, onEdit });
    fireEvent.click(screen.getByRole('button', { name: /Редактировать/ }));
    expect(onEdit).toHaveBeenCalledTimes(1);
  });

  test('any other teacher does not see it', () => {
    renderPage({ canEdit: false, onEdit: jest.fn() });
    expect(screen.queryByRole('button', { name: /Редактировать/ })).toBeNull();
  });

  test('hidden when canEdit is not passed', () => {
    renderPage({ onEdit: jest.fn() });
    expect(screen.queryByRole('button', { name: /Редактировать/ })).toBeNull();
  });

  test('no delete button comes back', () => {
    renderPage({ canEdit: true, onEdit: jest.fn() });
    expect(screen.queryByRole('button', { name: /Удалить/ })).toBeNull();
  });
});

describe('course lessons page — pencil on each lesson card', () => {
  const renderModal = (canEdit, extra = {}) => render(
    <CourseModal course={course} onBack={noop} onOpenLesson={noop} onAddLesson={noop}
                 onToggleLessonPublish={noop} onReorderLessons={noop}
                 canEdit={canEdit} {...extra} />,
  );

  test('an editing teacher sees a pencil per lesson; it edits that lesson, not opens it', () => {
    const onEditLesson = jest.fn();
    const onOpenLesson = jest.fn();
    renderModal(true, { onEditLesson, onOpenLesson });
    const pencils = screen.getAllByRole('button', { name: 'Редактировать урок' });
    expect(pencils).toHaveLength(2);
    fireEvent.click(pencils[1]);
    expect(onEditLesson).toHaveBeenCalledWith(lessons[1]);
    expect(onOpenLesson).not.toHaveBeenCalled();
  });

  test('any other teacher sees no pencil', () => {
    renderModal(false, { onEditLesson: jest.fn() });
    expect(screen.queryAllByRole('button', { name: 'Редактировать урок' })).toHaveLength(0);
  });

  test('no delete button comes back', () => {
    renderModal(true, { onEditLesson: jest.fn() });
    expect(screen.queryAllByRole('button', { name: 'Удалить урок' })).toHaveLength(0);
  });
});

describe('edit route', () => {
  test('lessonEditPath builds the editor URL', () => {
    expect(lessonEditPath(7, 12)).toBe('/teacher/courses/7/lessons/12/edit');
  });

  // TeacherCourses.js imports react-router-dom v7 (ESM-only), which CRA's Jest
  // cannot load (see TeacherCoursesRequests.test.js), so the wiring is checked
  // against its source.
  test('TeacherCourses wires both entry points to the editor route, gated by canEdit', () => {
    const source = fs.readFileSync(
      path.join(__dirname, '../views/teacher/courses/TeacherCourses/TeacherCourses.js'), 'utf8');
    const lessonView = source.match(/<LessonPage[\s\S]*?\/>/)[0];
    expect(lessonView).toMatch(/canEdit=\{canEdit\}/);
    expect(lessonView).toMatch(/onEdit=\{\(\) => navigate\(lessonEditPath\(activeCourse\.id, activeLesson\.id\)\)\}/);
    const courseView = source.match(/<CourseDetailPage[\s\S]*?\/>/)[0];
    expect(courseView).toMatch(/canEdit=\{canEdit\}/);
    expect(courseView).toMatch(/onEditLesson=\{\(lesson\) => navigate\(lessonEditPath\(activeCourse\.id, lesson\.id\)\)\}/);
  });
});
