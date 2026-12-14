import { useState } from 'react';
import { fireEvent, render, screen } from '@testing-library/react';
import { TechPicker } from '../views/teacher/teamprojects/TeacherTeamProjects';
import { DEFAULT_SPEC } from '../views/teacher/teamprojects/teamProjectForm';

jest.mock('../api/search/base', () => ({ API_URL: '', useHttp: () => ({ request: jest.fn() }), headers: () => ({}) }));
jest.mock('react-router-dom', () => ({ useNavigate: () => jest.fn() }), { virtual: true });

const Harness = ({ initial = DEFAULT_SPEC }) => {
    const [spec, setSpec] = useState(initial);
    return (<><TechPicker spec={spec} setSpec={setSpec} lang="uz" /><output data-testid="spec">{JSON.stringify(spec)}</output></>);
};
const spec = () => JSON.parse(screen.getByTestId('spec').textContent);
const box = (name) => screen.getByLabelText(name);

test('"Backend yo\'q" disables what needs a backend and shows the Full Stack note', () => {
    render(<Harness initial={{ ...DEFAULT_SPEC, ai: true, docker_ci: true }} />);
    expect(screen.queryByText(/faqat frontend ishi/)).toBeNull();
    fireEvent.click(box("Backend yo'q"));
    expect(spec()).toMatchObject({ backend: 'none', ai: false, docker_ci: false });
    expect(box('AI endpoint')).toBeDisabled();
    expect(box('Docker + CI')).toBeDisabled();
    expect(box('Avtomatik testlar')).not.toBeDisabled();
    expect(box('React + TypeScript')).toBeDisabled();
    expect(box('Tailwind')).not.toBeDisabled();
    expect(screen.getByText(/faqat frontend ishi/)).toBeInTheDocument();
});

test('a backend project keeps every option enabled', () => {
    render(<Harness />);
    fireEvent.click(box('FastAPI'));
    expect(box('AI endpoint')).not.toBeDisabled();
    expect(box('Docker + CI')).not.toBeDisabled();
    expect(box('React + TypeScript')).not.toBeDisabled();
    expect(screen.queryByText(/faqat frontend ishi/)).toBeNull();
});
