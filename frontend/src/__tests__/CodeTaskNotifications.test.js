import { present } from '../views/student/notifications/Notifications';

jest.mock('../api/search/base', () => ({ useHttp: () => ({ request: jest.fn() }), API_URL: '/api/', headers: () => ({}), resolveImageUrl: (u) => u }));
jest.mock('../components/appheader/AppHeader', () => () => null);
jest.mock('../api/notificationsSocket', () => ({ subscribeNotifications: () => () => {} }));

const note = (o) => ({ id: 1, tone: 'wait', title: 'Bubble sort', body: null, extra: null, points: 0, ...o });

test('assigned: a new code task, in uz and ru, with the task title', () => {
    const n = note({ type: 'code_task_assigned' });
    expect(present(n, false).heading).toBe('Yangi kod vazifasi');
    expect(present(n, true).heading).toBe('Новое задание по коду');
    expect(present(n, false).text).toContain('Bubble sort');
});

test('graded: shows the points out of the maximum and the teacher note', () => {
    const n = note({ type: 'code_task_graded', tone: 'ok', points: 12, extra: '20', body: 'Barakalla' });
    expect(present(n, false).heading).toBe('Vazifa baholandi');
    expect(present(n, true).heading).toBe('Задание оценено');
    expect(present(n, false).text).toContain('12/20');
    expect(present(n, false).text).toContain('Barakalla');
});

test('returned: carries the teacher feedback', () => {
    const n = note({ type: 'code_task_returned', tone: 'bad', body: 'Funksiyaga ajrating' });
    expect(present(n, false).heading).toBe('Vazifa qaytarildi');
    expect(present(n, true).heading).toBe('Задание возвращено');
    expect(present(n, false).text).toContain('Funksiyaga ajrating');
});

test('fullstack_result: bilingual heading and passed/failed body', () => {
  const ok = note({ type: 'fullstack_result', title: 'Full Stack', extra: 'passed' });
  const bad = note({ type: 'fullstack_result', title: 'Full Stack', extra: 'failed' });
  expect(present(ok, false).heading).toBe('Full Stack himoyasi');
  expect(present(ok, true).heading).toBe('Защита Full Stack');
  expect(present(ok, false).text).toBe("Himoyadan o'tdingiz — sertifikat berildi");
  expect(present(ok, true).text).toBe('Вы прошли защиту — сертификат выдан');
  expect(present(bad, false).text).toBe("Himoya o'tmadi — o'qituvchi izohini ko'ring");
  expect(present(bad, true).text).toBe('Защита не пройдена — смотрите комментарий учителя');
});

test('fullstack_defense: bilingual heading naming the student', () => {
  const n = note({ type: 'fullstack_defense', title: 'Ali Valiyev' });
  expect(present(n, false).heading).toBe('Full Stack himoyasi');
  expect(present(n, true).heading).toBe('Защита Full Stack');
  expect(present(n, false).text).toBe("Full Stack himoyasiga so'rov: Ali Valiyev");
  expect(present(n, true).text).toBe('Запрос на защиту Full Stack: Ali Valiyev');
});

test('team_task_review_failed: bilingual, names the task', () => {
  const n = note({ type: 'team_task_review_failed', title: 'Login API', body: "AI vazifani tekshira olmadi — qo'lda tekshiring" });
  expect(present(n, false).heading).toBe('AI vazifani tekshira olmadi');
  expect(present(n, true).heading).toBe('ИИ не смог проверить задание');
  expect(present(n, true).text).toContain('Login API');
  expect(present(n, true).text).toContain('проверьте вручную');
});
