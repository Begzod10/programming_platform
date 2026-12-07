// Regression test for a live bug (project 12224, 2026-11-30): a student's
// Event Loop project was graded 20/100 because it was sent with the PREVIOUS
// lesson's (Symbol) description. The AI read that description and said
// "this project is about Symbol, not Event Loop".
//
// Root cause: StudentLessonPage is not remounted between lessons. On lesson A
// (already submitted) the submission fetch fills projectForm with A's
// github_url / description. On lesson B (not submitted) nothing cleared it,
// so submitting B sent A's description (and A's GitHub link).
jest.mock('mermaid', () => ({
  initialize: jest.fn(),
  run: jest.fn(() => Promise.resolve()),
}));
jest.mock('lucide-react', () => ({ Lock: () => null, Trophy: () => null }));
jest.mock('../views/student/courses/LessonPage/Dictselectionpopup', () => () => null);
jest.mock('../views/student/courses/LessonPage/LessonDictionaryDrawer', () => () => null);
jest.mock('../views/student/courses/LessonPage/LessonVocabCard', () => () => null);
jest.mock('../views/student/courses/LessonPage/LessonFeedback', () => ({
  LessonFeedbackWidget: () => null,
}));
jest.mock('../views/student/courses/LessonPage/CelebrationOverlay', () => () => null);
jest.mock('../views/student/courses/LessonPage/LessonContentBlocks', () => ({
  LessonContentBlocks: () => null,
}));
const mockModalProps = [];
jest.mock('../views/student/courses/LessonPage/LessonProjectModal', () => ({
  LessonProjectModal: (props) => {
    mockModalProps.push(props);
    return null;
  },
}));
jest.mock('../api/axiosInstance', () => ({
  __esModule: true,
  default: { request: jest.fn() },
}));

import React from 'react';
import {render, waitFor} from '@testing-library/react';
import '@testing-library/jest-dom';
import axiosInstance from '../api/axiosInstance';
import StudentLessonPage from '../views/student/courses/LessonPage/StudentLessonPage';

const PROJECT_SECTION = [{type: 'project', title: 'Loyiha'}];
const lessonA = {id: 544, title: 'Symbol', sections: PROJECT_SECTION, completed: true, course_id: 67};
const lessonB = {id: 545, title: 'Event Loop', sections: PROJECT_SECTION, completed: false, course_id: 67};
const course = {id: 67, title: 'Course'};

const lastForm = () => mockModalProps[mockModalProps.length - 1].projectForm;

describe('StudentLessonPage — project form does not leak across lessons', () => {
  beforeEach(() => {
    mockModalProps.length = 0;
    axiosInstance.request.mockReset();
    axiosInstance.request.mockImplementation(({url}) => {
      if (url.includes('/lessons/544/submission')) {
        return Promise.resolve({
          data: {
            submitted: true, reviewed: true, passed: true, points_earned: 95, pass_threshold: 90,
            github_url: 'https://github.com/student/symbol-task',
            description: 'Symbol yordamida noyob identifikatorlar tizimi',
          },
        });
      }
      if (url.includes('/lessons/545/submission')) {
        return Promise.resolve({data: {submitted: false, pass_threshold: 90}});
      }
      return Promise.resolve({data: {}});
    });
  });

  test("lesson A's submitted description and link are cleared on lesson B", async () => {
    const {rerender} = render(
      <StudentLessonPage
        lesson={lessonA} course={course} allLessons={[lessonA, lessonB]}
        onBack={jest.fn()} onNavigate={jest.fn()} onComplete={jest.fn()}
      />
    );
    await waitFor(() => {
      expect(lastForm().description).toBe('Symbol yordamida noyob identifikatorlar tizimi');
    });

    rerender(
      <StudentLessonPage
        lesson={lessonB} course={course} allLessons={[lessonA, lessonB]}
        onBack={jest.fn()} onNavigate={jest.fn()} onComplete={jest.fn()}
      />
    );
    await waitFor(() => {
      expect(axiosInstance.request.mock.calls.some(([c]) => c.url.includes('/lessons/545/submission'))).toBe(true);
    });
    await waitFor(() => {
      expect(lastForm()).toEqual({github_url: '', live_demo_url: '', description: ''});
    });
  });
});
