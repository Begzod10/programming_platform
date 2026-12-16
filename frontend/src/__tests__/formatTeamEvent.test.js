import { formatTeamEvent } from '../views/teacher/teamprojects/formatTeamEvent';

describe('formatTeamEvent', () => {
  test('team_formed has no payload-driven detail', () => {
    expect(formatTeamEvent({ event_type: 'team_formed', payload: {} }))
      .toEqual({ label: 'Jamoa tuzildi', detail: '' });
  });

  test('plan_generated includes task count and provider', () => {
    expect(formatTeamEvent({ event_type: 'plan_generated', payload: { task_count: 3, provider: 'openai' } }))
      .toEqual({ label: 'AI reja yaratdi', detail: '3 ta vazifa (openai)' });
  });

  test('plan_requirements_added lists the requirements code appended', () => {
    const e = formatTeamEvent({ event_type: 'plan_requirements_added', payload: { requirements: ['Statistika sahifasi', 'Mavzu'] } });
    expect(e.label).toMatch(/Talablar/);
    expect(e.detail).toBe('Statistika sahifasi; Mavzu');
  });

  test('plan_generation_failed surfaces the error text', () => {
    expect(formatTeamEvent({ event_type: 'plan_generation_failed', payload: { error: 'timeout' } }))
      .toEqual({ label: "AI reja yarata olmadi", detail: 'timeout' });
  });

  test('plan_generated_fallback says code wrote the plan and why', () => {
    const e = formatTeamEvent({ event_type: 'plan_generated_fallback', payload: { task_count: 5, error: 'timeout' } });
    expect(e.label).toMatch(/avtomatik/);
    expect(e.detail).toBe('5 ta vazifa — timeout');
  });

  test('task_reassigned includes the task id', () => {
    expect(formatTeamEvent({ event_type: 'task_reassigned', payload: { task_id: 7, to_student_id: 12 } }))
      .toEqual({ label: 'Vazifa qayta tayinlandi', detail: 'Vazifa #7' });
  });

  test('points_awarded includes the grade', () => {
    expect(formatTeamEvent({ event_type: 'points_awarded', payload: { grade: 'B' } }))
      .toEqual({ label: 'Ballar berildi', detail: 'Baho: B' });
  });

  test('task_reviewed shows score and approved/rejected wording', () => {
    expect(formatTeamEvent({ event_type: 'task_reviewed', payload: { score: 85, approved: true } }))
      .toEqual({ label: 'Vazifa AI tomonidan tekshirildi', detail: '85/100 — tasdiqlandi' });
    expect(formatTeamEvent({ event_type: 'task_reviewed', payload: { score: 40, approved: false } }))
      .toEqual({ label: 'Vazifa AI tomonidan tekshirildi', detail: '40/100 — rad etildi' });
  });

  test('unknown event_type falls back to the raw type as the label', () => {
    expect(formatTeamEvent({ event_type: 'some_future_event', payload: {} }))
      .toEqual({ label: 'some_future_event', detail: '' });
  });

  test('missing payload does not throw', () => {
    expect(() => formatTeamEvent({ event_type: 'team_finalized' })).not.toThrow();
  });

  test('teacher-side and new events have readable labels and details', () => {
    expect(formatTeamEvent({ event_type: 'task_reviewed_by_teacher', payload: { task_id: 4, decision: 'approve' } }))
      .toEqual({ label: "Vazifa o'qituvchi tomonidan baholandi", detail: 'Vazifa #4 — tasdiqlandi' });
    expect(formatTeamEvent({ event_type: 'task_reviewed_by_teacher', payload: { task_id: 4, decision: 'request_changes' } }).detail)
      .toBe("Vazifa #4 — o'zgartirish so'raldi");
    expect(formatTeamEvent({ event_type: 'deadline_extended', payload: { days: 3, tasks: 2 } }))
      .toEqual({ label: 'Muddat uzaytirildi', detail: '+3 kun, 2 ta vazifa' });
    expect(formatTeamEvent({ event_type: 'task_submitted', payload: { task_id: 9, kind: 'zip' } }).detail)
      .toBe('Vazifa #9 (ZIP)');
    expect(formatTeamEvent({ event_type: 'task_deleted', payload: { task_id: 1, title: 'Login' } }))
      .toEqual({ label: "Vazifa o'chirildi", detail: 'Login' });
  });

  test('stack and task edits are labelled', () => {
    expect(formatTeamEvent({ event_type: 'stack_changed', payload: { from: 'next', to: 'vanilla' } }))
      .toEqual({ label: "Texnologiya o'zgartirildi", detail: 'next → vanilla' });
    expect(formatTeamEvent({ event_type: 'task_edited', payload: { task_id: 64 } }))
      .toEqual({ label: 'Vazifa tahrirlandi', detail: 'Vazifa #64' });
  });

  test('the teacher closing the team is labelled', () => {
    expect(formatTeamEvent({ event_type: 'team_closed', payload: {} }))
      .toEqual({ label: "O'qituvchi jamoani yopdi", detail: '' });
  });
});
