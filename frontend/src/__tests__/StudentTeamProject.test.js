/**
 * Regression tests for StudentTeamProject.js (student "Jamoaviy loyiha" page):
 *
 *  - submitTask/finalize/submitRatings/reload used to end in a bare
 *    `catch {}`, leaving the student staring at a button that silently
 *    reverts to idle with zero feedback on failure. Now each sets a visible
 *    `.stp-error-banner` message.
 *  - Task completion had no at-a-glance summary — a `.stp-progress` bar +
 *    label now shows "<approved>/<total> vazifa tasdiqlandi".
 *  - Tasks carry `deadline_at` but nothing surfaced it proactively — a
 *    `.stp-deadline` chip now warns when a task's deadline is close, but
 *    only while the task is still actionable (not approved/blocked).
 *  - The lead crown was conveyed only via an emoji with no text
 *    alternative — screen-reader-only text "(jamoa boshlig'i)" was added.
 */
import React from 'react';
import { render, screen, waitFor, fireEvent } from '@testing-library/react';
import '@testing-library/jest-dom';

const mockRequest = jest.fn();
jest.mock('../api/search/base', () => ({
  API_URL: 'http://test/api/',
  useHttp: () => ({ request: mockRequest }),
  headers: () => ({}),
  resolveImageUrl: (src) => (/^https?:/.test(src) ? src : `http://test/${src.replace(/^\//, '')}`),
}));

jest.mock('../hooks/useSessionSocket', () => ({
  useSessionSocket: () => {},
}));

jest.mock('../components/fullstack/FullStackRoadmap', () => () => null);

import StudentTeamProject from '../views/student/teamprojects/StudentTeamProject';

const baseMember = (overrides = {}) => ({
  student_id: 1,
  full_name: 'Aziz Aliyev',
  role: 'member',
  ...overrides,
});

const baseTask = (overrides = {}) => ({
  id: 100,
  title: 'Login sahifasi',
  description: 'Login formasini yasang',
  status: 'assigned',
  assigned_student_id: 1,
  assigned_student_name: 'Aziz Aliyev',
  acceptance_criteria: [],
  ai_feedback: null,
  ai_score: null,
  deadline_at: null,
  ...overrides,
});

const baseEntry = (teamOverrides = {}) => ({
  my_role: 'member',
  my_team: {
    id: 5,
    name: 'Jamoa A',
    theme_label: null,
    tech_stack_label: null,
    project_title: null,
    project_description: null,
    status: 'active',
    members: [baseMember()],
    tasks: [baseTask()],
    ...teamOverrides,
  },
});

beforeEach(() => {
  mockRequest.mockReset();
  localStorage.setItem('user', JSON.stringify({ id: 1 }));
});

afterEach(() => {
  localStorage.clear();
});

describe('StudentTeamProject — visible error handling', () => {
  test('a failed submitTask shows the fallback error message in the error banner', async () => {
    mockRequest.mockResolvedValueOnce([baseEntry()]);
    render(<StudentTeamProject />);

    const input = await screen.findByLabelText('GitHub havolasi');
    fireEvent.change(input, { target: { value: 'https://github.com/foo/bar' } });

    mockRequest.mockRejectedValueOnce(new Error('boom'));
    const submitBtn = screen.getByRole('button', { name: 'Topshirish' });
    fireEvent.click(submitBtn);

    const banner = await screen.findByRole('alert');
    expect(banner).toHaveClass('stp-error-banner');
    expect(banner).toHaveTextContent("Vazifani topshirib bo'lmadi");
  });

  test('a failed submitTask surfaces the backend error message when present', async () => {
    mockRequest.mockResolvedValueOnce([baseEntry()]);
    render(<StudentTeamProject />);

    const input = await screen.findByLabelText('GitHub havolasi');
    fireEvent.change(input, { target: { value: 'https://github.com/foo/bar' } });

    const backendError = new Error('rejected');
    backendError.response = { data: { detail: 'Havola noto\'g\'ri formatda' } };
    mockRequest.mockRejectedValueOnce(backendError);
    const submitBtn = screen.getByRole('button', { name: 'Topshirish' });
    fireEvent.click(submitBtn);

    const banner = await screen.findByRole('alert');
    expect(banner).toHaveTextContent("Havola noto'g'ri formatda");
  });
});

describe('StudentTeamProject — initial load failure', () => {
  test('a failed initial reload shows the error banner instead of the generic "no team project yet" placeholder', async () => {
    const backendError = new Error('network down');
    backendError.response = { data: { detail: 'Server bilan aloqa yo\'q' } };
    mockRequest.mockRejectedValueOnce(backendError);
    render(<StudentTeamProject />);

    const banner = await screen.findByRole('alert');
    expect(banner).toHaveTextContent("Server bilan aloqa yo'q");
    expect(screen.queryByText('Sizga hali jamoaviy loyiha topshirilmagan.')).not.toBeInTheDocument();
  });
});

describe('StudentTeamProject — progress summary', () => {
  test('renders "2/4 vazifa tasdiqlandi" for a team with 4 tasks, 2 approved', async () => {
    const tasks = [
      baseTask({ id: 1, status: 'approved' }),
      baseTask({ id: 2, status: 'approved' }),
      baseTask({ id: 3, status: 'assigned' }),
      baseTask({ id: 4, status: 'submitted' }),
    ];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);

    expect(await screen.findByText('2/4 vazifa tasdiqlandi')).toBeInTheDocument();
  });
});

describe('StudentTeamProject — deadline chip', () => {
  test('a task 2 days from deadline (status assigned) shows a warning deadline chip', async () => {
    const inTwoDays = new Date(Date.now() + 2 * 24 * 60 * 60 * 1000).toISOString();
    const tasks = [baseTask({ id: 1, status: 'assigned', deadline_at: inTwoDays })];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);

    const chip = await screen.findByText('2 kun qoldi');
    expect(chip).toHaveClass('stp-deadline');
    expect(chip).toHaveClass('stp-deadline--warning');
  });

  test('a blocked task with a past deadline does not render a second, duplicate deadline chip', async () => {
    const inThePast = new Date(Date.now() - 3 * 24 * 60 * 60 * 1000).toISOString();
    const tasks = [baseTask({ id: 1, status: 'blocked', deadline_at: inThePast })];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);

    const matches = await screen.findAllByText('Muddati o\'tgan');
    expect(matches).toHaveLength(1); // the existing status chip only, not a second deadline chip
    expect(screen.queryByText(/kun qoldi/)).not.toBeInTheDocument();
  });

  test('a still-actionable task past its deadline shows a deadline chip proactively, before the backend catches up and flips status to blocked', async () => {
    const twoHoursAgo = new Date(Date.now() - 2 * 60 * 60 * 1000).toISOString();
    const tasks = [baseTask({ id: 1, status: 'assigned', deadline_at: twoHoursAgo })];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);

    const chip = await screen.findByText("Muddati o'tgan — baribir topshirish mumkin");
    expect(chip).toHaveClass('stp-deadline');
    expect(chip).toHaveClass('stp-deadline--warning');
  });

  test('a deadline under 24h away does not claim it is "tomorrow"', async () => {
    const inFiveHours = new Date(Date.now() + 5 * 60 * 60 * 1000).toISOString();
    const tasks = [baseTask({ id: 1, status: 'assigned', deadline_at: inFiveHours })];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);

    const chip = await screen.findByText('24 soatdan kam qoldi');
    expect(chip).toHaveClass('stp-deadline--warning');
    expect(screen.queryByText(/ertaga/i)).not.toBeInTheDocument();
  });
});

describe('StudentTeamProject — accessible lead indicator', () => {
  test('the lead member row contains screen-reader text "(jamoa boshlig\'i)"', async () => {
    const members = [
      baseMember({ student_id: 1, full_name: 'Aziz Aliyev', role: 'lead' }),
      baseMember({ student_id: 2, full_name: 'Vali Valiyev', role: 'member' }),
    ];
    mockRequest.mockResolvedValueOnce([baseEntry({ members })]);
    render(<StudentTeamProject />);

    await waitFor(() => expect(screen.getByText('Aziz Aliyev')).toBeInTheDocument());
    expect(screen.getByText("(jamoa boshlig'i)")).toBeInTheDocument();
  });
});

describe('StudentTeamProject — finalize needs the repo link', () => {
  const leadEntry = () => ({
    ...baseEntry({ tasks: [baseTask({ status: 'approved' })] }),
    my_role: 'lead',
  });

  test('the final-submit button stays disabled until a GitHub link is typed, then sends it', async () => {
    mockRequest.mockResolvedValueOnce([leadEntry()]);
    render(<StudentTeamProject />);

    const btn = await screen.findByRole('button', { name: /Yakuniy loyihani topshirish/ });
    expect(btn).toBeDisabled();

    const input = screen.getByLabelText('Yakuniy loyiha GitHub havolasi');
    fireEvent.change(input, { target: { value: 'github.com/foo/bar' } });   // no scheme
    expect(btn).toBeDisabled();

    fireEvent.change(input, { target: { value: ' https://github.com/foo/bar ' } });
    expect(btn).toBeEnabled();

    mockRequest.mockResolvedValueOnce({});            // finalize
    mockRequest.mockResolvedValueOnce([leadEntry()]); // reload
    fireEvent.click(btn);

    await waitFor(() => expect(mockRequest).toHaveBeenCalledTimes(3));
    const [url, method, body] = mockRequest.mock.calls[1];
    expect(url).toMatch(/teams\/5\/finalize$/);
    expect(method).toBe('POST');
    expect(JSON.parse(body)).toEqual({ github_url: 'https://github.com/foo/bar' });
  });
});

describe('StudentTeamProject — finalize with a ZIP', () => {
  const leadEntry = () => ({
    ...baseEntry({ tasks: [baseTask({ status: 'approved' })] }),
    my_role: 'lead',
  });
  const zipFile = () => new File(['PK'], 'final.zip', { type: 'application/zip' });

  test('switching to "ZIP fayl" swaps the link for a file input; upload then finalize with the ref', async () => {
    mockRequest.mockResolvedValueOnce([leadEntry()]);
    render(<StudentTeamProject />);

    await screen.findByLabelText('Yakuniy loyiha GitHub havolasi');
    fireEvent.click(screen.getByRole('radio', { name: /ZIP fayl/ }));
    expect(screen.queryByLabelText('Yakuniy loyiha GitHub havolasi')).not.toBeInTheDocument();

    const btn = screen.getByRole('button', { name: /Yakuniy loyihani topshirish/ });
    expect(btn).toBeDisabled();
    fireEvent.change(screen.getByLabelText('Yakuniy loyiha ZIP fayli'), { target: { files: [zipFile()] } });
    expect(btn).toBeEnabled();

    mockRequest.mockResolvedValueOnce({ project_files: '/uploads/projects/abc.zip', format_warnings: [] }); // upload
    mockRequest.mockResolvedValueOnce({});            // finalize
    mockRequest.mockResolvedValueOnce([leadEntry()]); // reload
    fireEvent.click(btn);

    await waitFor(() => expect(mockRequest).toHaveBeenCalledTimes(4));
    const [upUrl, upMethod, upBody] = mockRequest.mock.calls[1];
    expect(upUrl).toMatch(/teams\/5\/final-zip$/);
    expect(upMethod).toBe('POST');
    expect(upBody).toBeInstanceOf(FormData);
    expect(upBody.get('file').name).toBe('final.zip');
    const [finUrl, , finBody] = mockRequest.mock.calls[2];
    expect(finUrl).toMatch(/teams\/5\/finalize$/);
    expect(JSON.parse(finBody)).toEqual({ project_files: '/uploads/projects/abc.zip' });
  });

  test('switching back to "GitHub havolasi" sends only the link', async () => {
    mockRequest.mockResolvedValueOnce([leadEntry()]);
    render(<StudentTeamProject />);

    await screen.findByLabelText('Yakuniy loyiha GitHub havolasi');
    fireEvent.click(screen.getByRole('radio', { name: /ZIP fayl/ }));
    fireEvent.change(screen.getByLabelText('Yakuniy loyiha ZIP fayli'), { target: { files: [zipFile()] } });
    fireEvent.click(screen.getByRole('radio', { name: /GitHub havolasi/ }));
    fireEvent.change(screen.getByLabelText('Yakuniy loyiha GitHub havolasi'),
      { target: { value: 'https://github.com/foo/bar' } });

    mockRequest.mockResolvedValueOnce({});
    mockRequest.mockResolvedValueOnce([leadEntry()]);
    fireEvent.click(screen.getByRole('button', { name: /Yakuniy loyihani topshirish/ }));

    await waitFor(() => expect(mockRequest).toHaveBeenCalledTimes(3));
    const [url, , body] = mockRequest.mock.calls[1];
    expect(url).toMatch(/teams\/5\/finalize$/);
    expect(JSON.parse(body)).toEqual({ github_url: 'https://github.com/foo/bar' });
  });

  test('a rejected ZIP upload shows the backend reason and does not finalize', async () => {
    mockRequest.mockResolvedValueOnce([leadEntry()]);
    render(<StudentTeamProject />);

    await screen.findByLabelText('Yakuniy loyiha GitHub havolasi');
    fireEvent.click(screen.getByRole('radio', { name: /ZIP fayl/ }));
    fireEvent.change(screen.getByLabelText('Yakuniy loyiha ZIP fayli'), { target: { files: [zipFile()] } });

    const err = new Error('bad');
    err.response = { status: 400, data: { error: { message: "ZIP fayl bo'sh!" } } };
    mockRequest.mockRejectedValueOnce(err);
    fireEvent.click(screen.getByRole('button', { name: /Yakuniy loyihani topshirish/ }));

    expect(await screen.findByRole('alert')).toHaveTextContent("ZIP fayl bo'sh!");
    expect(mockRequest).toHaveBeenCalledTimes(2);
  });
});

describe('StudentTeamProject — final project rejected without a review', () => {
  const rejected = (role) => ({
    ...baseEntry({
      status: 'submitted',
      tasks: [baseTask({ status: 'approved' })],
      can_refinalize: true,
      final_feedback: "Repozitoriy bo'sh",
    }),
    my_role: role,
  });

  test('the lead sees why and gets the final-submit form back', async () => {
    mockRequest.mockResolvedValue([]);
    mockRequest.mockResolvedValueOnce([rejected('lead')]);
    render(<StudentTeamProject />);

    expect(await screen.findByText(/Repozitoriy bo'sh/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Yakuniy loyihani topshirish/ })).toBeInTheDocument();
    expect(screen.queryByText(/allaqachon yakuniy topshirildi/)).not.toBeInTheDocument();
  });

  test('a regular member sees the reason but no form', async () => {
    mockRequest.mockResolvedValue([]);
    mockRequest.mockResolvedValueOnce([rejected('member')]);
    render(<StudentTeamProject />);

    expect(await screen.findByText(/Repozitoriy bo'sh/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Yakuniy loyihani topshirish/ })).not.toBeInTheDocument();
  });
});

describe('StudentTeamProject — final project graded and rejected', () => {
  test('the lead sees the AI score and feedback and gets the form back (reviewed team)', async () => {
    mockRequest.mockResolvedValue([]);
    mockRequest.mockResolvedValueOnce([{
      ...baseEntry({
        status: 'reviewed',
        tasks: [baseTask({ status: 'approved' })],
        can_refinalize: true,
        final_feedback: 'Testlar yo\'q',
        final_score: 62,
      }),
      my_role: 'lead',
    }]);
    render(<StudentTeamProject />);

    expect(await screen.findByText(/Testlar yo'q/)).toBeInTheDocument();
    expect(screen.getByText(/62\/100/)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Yakuniy loyihani topshirish/ })).toBeInTheDocument();
    expect(screen.queryByText(/allaqachon yakuniy topshirildi/)).not.toBeInTheDocument();
  });
});

describe('StudentTeamProject — the handed-in code of the team', () => {
  const twoMembers = [
    baseMember({ student_id: 1, full_name: 'Aziz Aliyev' }),
    baseMember({ student_id: 2, full_name: 'Vali Valiyev' }),
  ];
  const teamTasks = [
    baseTask({ id: 100, assigned_student_id: 1, status: 'submitted', submission_url: 'https://github.com/aziz/part' }),
    baseTask({ id: 101, assigned_student_id: 2, assigned_student_name: 'Vali Valiyev', status: 'submitted',
               submission_files: '/uploads/projects/abc.zip' }),
  ];

  test('the lead sees every submitted task: the GitHub link and the ZIP download', async () => {
    mockRequest.mockResolvedValueOnce([{ ...baseEntry({ members: twoMembers, tasks: teamTasks }), my_role: 'lead' }]);
    render(<StudentTeamProject />);
    const github = await screen.findByRole('link', { name: /GitHub'da ochish/ });
    expect(github).toHaveAttribute('href', 'https://github.com/aziz/part');
    const zip = screen.getByRole('link', { name: /ZIP yuklab olish/ });
    expect(zip).toHaveAttribute('href', 'http://test/uploads/projects/abc.zip');
  });

  test('a regular member sees the code of their own task only', async () => {
    mockRequest.mockResolvedValueOnce([baseEntry({ members: twoMembers, tasks: teamTasks })]);   // user id 1 = Aziz, member
    render(<StudentTeamProject />);
    expect(await screen.findByRole('link', { name: /GitHub'da ochish/ })).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /ZIP yuklab olish/ })).toBeNull();                 // Vali's ZIP is not shown
  });

  test('nothing is shown for a task that was not submitted yet', async () => {
    mockRequest.mockResolvedValueOnce([{ ...baseEntry({ members: twoMembers, tasks: [baseTask()] }), my_role: 'lead' }]);
    render(<StudentTeamProject />);
    await screen.findByText('Login sahifasi');
    expect(screen.queryByText('Topshirilgan kod')).toBeNull();
  });
});

describe('StudentTeamProject — file format warning after a ZIP upload', () => {
  test('the warning from the upload endpoint is shown above the tasks, the submission still goes through', async () => {
    mockRequest.mockResolvedValueOnce([baseEntry()]);
    const { container } = render(<StudentTeamProject />);
    await screen.findByLabelText('GitHub havolasi');
    const warning = { file: 'OK.html', message: "«OK.html» fayli .html deb nomlangan, lekin ichida Python kodi bor.", message_ru: 'ru' };
    mockRequest
      .mockResolvedValueOnce({ submission_files: '/uploads/projects/a.zip', format_warnings: [warning] })   // upload-zip
      .mockResolvedValueOnce({})                                                                            // submit
      .mockResolvedValueOnce([baseEntry()]);                                                                // reload
    const fileInput = container.querySelector('input[type="file"]');
    const zip = new File(['PK'], 'work.zip', { type: 'application/zip' });
    fireEvent.change(fileInput, { target: { files: [zip] } });
    fireEvent.click(screen.getByRole('button', { name: 'Topshirish' }));
    expect(await screen.findByText(/Python kodi bor/)).toBeInTheDocument();
    expect(mockRequest.mock.calls[2][0]).toMatch(/\/submit$/);
  });
});


describe('StudentTeamProject — AI review status (checking / failed + retry)', () => {
  test('a failed AI review shows a clear message and a retry button that calls retry-review', async () => {
    const tasks = [baseTask({ status: 'submitted', review_state: 'failed', submission_url: 'https://github.com/a/b' })];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);

    expect(await screen.findByText(/AI hozir tekshira olmadi/)).toBeInTheDocument();
    mockRequest.mockResolvedValueOnce({});                   // retry-review
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks: [baseTask({ status: 'submitted', review_state: 'checking' })] })]);
    fireEvent.click(screen.getByRole('button', { name: 'Qayta tekshirish' }));

    await waitFor(() => expect(mockRequest).toHaveBeenCalledWith(
      'http://test/api/v1/team-projects/teams/5/tasks/100/retry-review', 'POST', null, {},
    ));
  });

  test('while the AI is checking, the submit button is disabled and says so', async () => {
    const tasks = [baseTask({ status: 'submitted', review_state: 'checking' })];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);

    expect(await screen.findByText(/AI tekshirmoqda/)).toBeInTheDocument();
    const input = screen.getByLabelText('GitHub havolasi');
    fireEvent.change(input, { target: { value: 'https://github.com/foo/bar' } });
    expect(screen.getByRole('button', { name: 'Topshirish' })).toBeDisabled();
    expect(screen.queryByRole('button', { name: 'Qayta tekshirish' })).not.toBeInTheDocument();
  });

  test('a teammate does not get the retry button for someone else\'s task', async () => {
    const tasks = [baseTask({ status: 'submitted', review_state: 'failed', assigned_student_id: 2, assigned_student_name: 'Boshqa' })];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);

    expect(await screen.findByText(/AI hozir tekshira olmadi/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Qayta tekshirish' })).not.toBeInTheDocument();
  });
});

describe('StudentTeamProject — several team projects at once', () => {
  const twoEntries = () => [
    baseEntry({ id: 5, name: 'Jamoa A', project_title: 'Kutubxona', tasks: [baseTask({ id: 100, title: 'A vazifa' })] }),
    baseEntry({ id: 7, name: 'Jamoa B', project_title: 'Do\'kon', tasks: [baseTask({ id: 200, title: 'B vazifa' })] }),
  ];

  test('a switcher lists every project; the newest is shown first and the other can be opened', async () => {
    mockRequest.mockResolvedValueOnce(twoEntries());
    render(<StudentTeamProject />);

    expect(await screen.findByText('A vazifa')).toBeInTheDocument();
    const tabs = screen.getAllByRole('tab');
    expect(tabs).toHaveLength(2);
    expect(tabs[0]).toHaveAttribute('aria-selected', 'true');

    fireEvent.click(screen.getByRole('tab', { name: "Do'kon" }));
    expect(await screen.findByText('B vazifa')).toBeInTheDocument();
    expect(screen.queryByText('A vazifa')).not.toBeInTheDocument();
  });

  test('a submit from the second project goes to that team', async () => {
    mockRequest.mockResolvedValueOnce(twoEntries());
    render(<StudentTeamProject />);
    fireEvent.click(await screen.findByRole('tab', { name: "Do'kon" }));

    fireEvent.change(screen.getByLabelText('GitHub havolasi'), { target: { value: 'https://github.com/foo/bar' } });
    mockRequest.mockResolvedValueOnce({});
    mockRequest.mockResolvedValueOnce(twoEntries());
    fireEvent.click(screen.getByRole('button', { name: 'Topshirish' }));

    await waitFor(() => expect(mockRequest).toHaveBeenCalledWith(
      'http://test/api/v1/team-projects/teams/7/tasks/200/submit', 'POST', expect.any(String), {},
    ));
    // the chosen project stays open after the reload
    expect(await screen.findByText('B vazifa')).toBeInTheDocument();
  });

  test('one project: no switcher', async () => {
    mockRequest.mockResolvedValueOnce([baseEntry()]);
    render(<StudentTeamProject />);
    await screen.findByText('Login sahifasi');
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument();
  });
});

describe('StudentTeamProject — backend errors in Russian', () => {
  test('a known Uzbek backend error is shown in Russian when the UI is Russian', async () => {
    localStorage.setItem('lang', 'ru');
    mockRequest.mockResolvedValueOnce([baseEntry()]);
    render(<StudentTeamProject />);

    const input = await screen.findByLabelText('Ссылка на GitHub');
    fireEvent.change(input, { target: { value: 'https://github.com/foo/bar' } });
    const err = new Error('409');
    err.response = { data: { detail: 'Oldingi topshiriq hali tekshirilmoqda — natijani kuting' } };
    mockRequest.mockRejectedValueOnce(err);
    fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));

    const banner = await screen.findByRole('alert');
    expect(banner).toHaveTextContent('Предыдущая сдача ещё проверяется — дождитесь результата');
  });

  test('an unknown backend error is shown as is', async () => {
    localStorage.setItem('lang', 'ru');
    mockRequest.mockResolvedValueOnce([baseEntry()]);
    render(<StudentTeamProject />);

    const input = await screen.findByLabelText('Ссылка на GitHub');
    fireEvent.change(input, { target: { value: 'https://github.com/foo/bar' } });
    const err = new Error('400');
    err.response = { data: { detail: 'Nimadir boshqa' } };
    mockRequest.mockRejectedValueOnce(err);
    fireEvent.click(screen.getByRole('button', { name: 'Отправить' }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Nimadir boshqa');
  });
});

describe('StudentTeamProject — secret warnings from the AI review', () => {
  test('shows each warning in the feedback box', async () => {
    const tasks = [baseTask({
      status: 'approved', ai_score: 90,
      ai_feedback: { feedback: 'Yaxshi', feedback_ru: 'Хорошо', warnings: ['Repoda `.env` fayli bor'], warnings_ru: ['Есть `.env`'] },
    })];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);
    const alert = await screen.findByRole('alert', { name: 'Xavfsizlik ogohlantirishi' });
    expect(alert).toHaveTextContent('Repoda `.env` fayli bor');
  });

  test('no warning box without warnings', async () => {
    const tasks = [baseTask({ status: 'approved', ai_score: 90, ai_feedback: { feedback: 'Yaxshi' } })];
    mockRequest.mockResolvedValueOnce([baseEntry({ tasks })]);
    render(<StudentTeamProject />);
    expect(await screen.findByText('Yaxshi')).toBeInTheDocument();
    expect(screen.queryByRole('alert', { name: 'Xavfsizlik ogohlantirishi' })).not.toBeInTheDocument();
  });
});

describe('StudentTeamProject — project name and overview language', () => {
  const team = { project_title: 'Kitob javoni', project_title_ru: 'Книжная полка',
                 project_description: 'Kitoblar katalogi', project_description_ru: 'Каталог книг' };

  test('Uzbek UI shows the Uzbek name and overview', async () => {
    mockRequest.mockResolvedValueOnce([baseEntry(team)]);
    render(<StudentTeamProject />);
    expect(await screen.findByText('Kitoblar katalogi')).toBeInTheDocument();
    expect(screen.queryByText('Каталог книг')).not.toBeInTheDocument();
  });

  test('Russian UI shows the Russian name and overview', async () => {
    localStorage.setItem('lang', 'ru');
    mockRequest.mockResolvedValueOnce([baseEntry(team)]);
    render(<StudentTeamProject />);
    expect(await screen.findByText('Каталог книг')).toBeInTheDocument();
    expect(screen.getAllByText('Книжная полка').length).toBeGreaterThan(0);
    expect(screen.queryByText('Kitoblar katalogi')).not.toBeInTheDocument();
  });

  test('Russian UI falls back to Uzbek when there is no Russian text', async () => {
    localStorage.setItem('lang', 'ru');
    mockRequest.mockResolvedValueOnce([baseEntry({ ...team, project_title_ru: null, project_description_ru: '' })]);
    render(<StudentTeamProject />);
    expect(await screen.findByText('Kitoblar katalogi')).toBeInTheDocument();
  });
});
