import React from 'react';
import { render, screen, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';

let mockLang = 'uz';
jest.mock('../i18n/useTranslation', () => ({ useTranslation: () => ({ lang: mockLang }) }));
jest.mock('lucide-react', () => ({ Link: () => null }));

import { LessonProjectModal } from '../views/student/courses/LessonPage/LessonProjectModal';

const props = (o) => ({
  isOpen: true, onClose: jest.fn(), projectSection: { label: 'Loyiha' }, uploadMethod: 'github',
  onMethodChange: jest.fn(), projectForm: { github_url: '', live_demo_url: '', description: '' },
  setProjectForm: jest.fn(), formErrors: {}, setFormErrors: jest.fn(), zipFile: null, setZipFile: jest.fn(),
  zipUploading: false, zipMsg: '', projectError: '', projectSaving: false, isSubmitDisabled: () => false,
  onSubmit: jest.fn(), quotaExhausted: false, quotaMessage: '', keystrokeCountRef: { current: 0 },
  pasteCountRef: { current: 0 }, onOpenEditor: jest.fn(), ...o,
});

beforeEach(() => { mockLang = 'uz'; });

test('«Brauzerda yozish» is the third method next to GitHub and ZIP', () => {
  const p = props();
  render(<LessonProjectModal {...p} />);
  fireEvent.click(screen.getByText('Brauzerda yozish'));
  expect(p.onMethodChange).toHaveBeenCalledWith('editor');
});

test('with the editor method chosen, both buttons open the editor', () => {
  const p = props({ uploadMethod: 'editor' });
  render(<LessonProjectModal {...p} />);
  const buttons = screen.getAllByRole('button', { name: /Muharrirni ochish/ });
  expect(buttons).toHaveLength(2);
  fireEvent.click(buttons[0]);
  expect(p.onOpenEditor).toHaveBeenCalled();
  fireEvent.click(buttons[1]);                 // the footer button goes through onSubmit, which opens the editor
  expect(p.onSubmit).toHaveBeenCalled();
});

test('Russian strings', () => {
  mockLang = 'ru';
  render(<LessonProjectModal {...props({ uploadMethod: 'editor' })} />);
  expect(screen.getByText('Писать в браузере')).toBeInTheDocument();
  expect(screen.getAllByRole('button', { name: /Открыть редактор/ })).toHaveLength(2);
});
