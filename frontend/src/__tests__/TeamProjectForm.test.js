import {
    CHOICES, DEFAULT_SPEC, buildCreateBody, courseLine, disabledChoice, formErrors, missingTech, normalizeSpec, txt,
} from '../views/teacher/teamprojects/teamProjectForm';

const cand = (id, areas = {}, extra = {}) => ({ student_id: id, finished: [], current: null, areas, ...extra });

describe('disabledChoice', () => {
    test('React + TS cannot go with Django or Flask, and back', () => {
        expect(disabledChoice('backend', 'django', { ...DEFAULT_SPEC, frontend: 'react_ts' })).toBe(true);
        expect(disabledChoice('backend', 'flask', { ...DEFAULT_SPEC, frontend: 'react_ts' })).toBe(true);
        expect(disabledChoice('backend', 'fastapi', { ...DEFAULT_SPEC, frontend: 'react_ts' })).toBe(false);
        expect(disabledChoice('frontend', 'react_ts', { ...DEFAULT_SPEC, backend: 'django' })).toBe(true);
    });

    test('a Telegram bot has no frontend or CSS, a web project no userbot', () => {
        const bot = { ...DEFAULT_SPEC, backend: 'aiogram' };
        expect(disabledChoice('frontend', 'vanilla', bot)).toBe(true);
        expect(disabledChoice('css', 'css_sass', bot)).toBe(true);
        expect(disabledChoice('userbot', 'userbot_telethon', DEFAULT_SPEC)).toBe(true);
        expect(disabledChoice('userbot', 'userbot_telethon', bot)).toBe(false);
    });
});

describe('no backend (frontend-only static site)', () => {
    const none = { ...DEFAULT_SPEC, backend: 'none' };

    test('"Backend yo\'q" is a backend choice, disabled only with React + TS', () => {
        expect(CHOICES.backend.map(c => c.value)).toContain('none');
        expect(disabledChoice('backend', 'none', DEFAULT_SPEC)).toBe(false);
        expect(disabledChoice('backend', 'none', { ...DEFAULT_SPEC, frontend: 'react_ts' })).toBe(true);
    });

    test('options that need a backend are disabled, frontend tests and CSS stay', () => {
        expect(disabledChoice('frontend', 'react_ts', none)).toBe(true);
        expect(disabledChoice('frontend', 'vanilla', none)).toBe(false);
        expect(disabledChoice('ai', true, none)).toBe(true);
        expect(disabledChoice('docker_ci', true, none)).toBe(true);
        expect(disabledChoice('tests', true, none)).toBe(false);
        expect(disabledChoice('css', 'css_sass', none)).toBe(false);
        expect(disabledChoice('docker_ci', true, DEFAULT_SPEC)).toBe(false);
        expect(disabledChoice('ai', true, DEFAULT_SPEC)).toBe(false);
    });

    test('choosing it drops AI, Docker + CI and React', () => {
        expect(normalizeSpec({ ...none, ai: true, docker_ci: true, tests: true, frontend: 'react_ts', css: 'css_sass' }))
            .toEqual({ ...none, ai: false, docker_ci: false, tests: true, frontend: 'auto', css: 'css_sass' });
    });

    test('it is never warned about and the body sends backend "none"', () => {
        expect(missingTech({ ...none, frontend: 'vanilla' }, [1], { 1: cand(1, { javascript: 1 }) })).toEqual([]);
        const form = { title: 'Kitob javoni', description: 'Qidiruv', deadlineDays: '10', lead: '', spec: none };
        expect(buildCreateBody(form, [1, 2], 3).spec.backend).toBe('none');
    });

    test('the Full Stack note exists in both languages', () => {
        expect(txt('uz', 'staticNote')).toMatch(/frontend/);
        expect(txt('ru', 'staticNote')).not.toBe(txt('uz', 'staticNote'));
        expect(txt('uz', 'noBackend')).toBe("Backend yo'q");
    });
});

describe('normalizeSpec', () => {
    test('picking a bot resets the web-only choices, picking React drops Django', () => {
        expect(normalizeSpec({ ...DEFAULT_SPEC, frontend: 'react_ts', css: 'css_sass', ai: true, backend: 'aiogram' }))
            .toMatchObject({ frontend: 'auto', css: 'auto', ai: false });
        expect(normalizeSpec({ ...DEFAULT_SPEC, backend: 'django', frontend: 'react_ts' }).backend).toBe('auto');
        expect(normalizeSpec({ ...DEFAULT_SPEC, userbot: 'userbot_pyrogram' }).userbot).toBe('auto');
    });
});

describe('missingTech', () => {
    const byId = {
        1: cand(1, { javascript: 1, fastapi: 0.95, tailwind: 0.2 }),
        2: cand(2, { javascript: 0.5, react: 0.4, typescript: 0.1 }),
    };

    test('a chosen technology nobody finished is listed, one somebody finished is not', () => {
        const spec = { ...DEFAULT_SPEC, frontend: 'react_ts', backend: 'fastapi', css: 'css_tailwind' };
        expect(missingTech(spec, [1, 2], byId).map(m => m.key)).toEqual(['react_ts', 'css_tailwind']);
    });

    test('auto and none choices are never warned about, nor with fewer than one student', () => {
        expect(missingTech(DEFAULT_SPEC, [1, 2], byId)).toEqual([]);
        expect(missingTech({ ...DEFAULT_SPEC, backend: 'django' }, [], byId)).toEqual([]);
    });

    test('a bot needs the aiogram course, a userbot its library', () => {
        const spec = { ...DEFAULT_SPEC, backend: 'aiogram', userbot: 'userbot_telethon' };
        expect(missingTech(spec, [1], byId).map(m => m.key)).toEqual(['aiogram', 'userbot_telethon']);
    });
});

describe('courseLine', () => {
    test('the current course with its percent, or a fallback', () => {
        expect(courseLine(cand(1, {}, { current: { title: 'React', percent: 62 } }), 'uz')).toBe('Hozir: React · 62%');
        expect(courseLine(cand(1, {}, { current: { title: 'React', percent: 62 } }), 'ru')).toBe('Сейчас: React · 62%');
        expect(courseLine(cand(1), 'uz')).toBe(txt('uz', 'noCurrent'));
        expect(courseLine(undefined, 'uz')).toBe('');
    });
});

describe('formErrors and buildCreateBody', () => {
    const form = { title: ' Kutubxona ', description: ' Katalog va ijara ', deadlineDays: '14', lead: '', spec: DEFAULT_SPEC };

    test('title, description and 2-6 students are required', () => {
        expect(formErrors({ ...form, title: ' ' }, [1, 2], 'uz')).toContain(txt('uz', 'needTitle'));
        expect(formErrors({ ...form, description: '' }, [1, 2], 'uz')).toContain(txt('uz', 'needDescription'));
        expect(formErrors(form, [1], 'uz')).toContain(txt('uz', 'needTwo'));
        expect(formErrors(form, [1, 2, 3, 4, 5, 6, 7], 'uz')).toContain(txt('uz', 'tooMany'));
        expect(formErrors(form, [1, 2], 'uz')).toEqual([]);
    });

    test('the body carries the spec, trimmed texts and a lead only when picked', () => {
        expect(buildCreateBody(form, [1, 2], 9)).toEqual({
            group_id: 9, student_ids: [1, 2], deadline_days: 14, title: 'Kutubxona', description: 'Katalog va ijara',
            spec: DEFAULT_SPEC, lead_student_id: null,
        });
        expect(buildCreateBody({ ...form, lead: '2' }, [1, 2], 9).lead_student_id).toBe(2);
        expect(buildCreateBody({ ...form, lead: '5' }, [1, 2], 9).lead_student_id).toBe(null);
    });

    test('every uz text has a ru twin', () => {
        expect(txt('ru', 'title')).not.toBe(txt('uz', 'title'));
        expect(txt('xx', 'title')).toBe(txt('uz', 'title'));
    });
});

describe('Russian name and overview', () => {
    const base = { title: ' Kitob javoni ', description: 'Qidiruv', deadlineDays: '10', lead: '', spec: DEFAULT_SPEC };

    test('typed Russian is sent trimmed', () => {
        const body = buildCreateBody({ ...base, titleRu: ' Книжная полка ', descriptionRu: 'Поиск ' }, [1, 2], 3);
        expect(body.title_ru).toBe('Книжная полка');
        expect(body.description_ru).toBe('Поиск');
    });

    test('empty Russian is not sent (the backend translates it)', () => {
        const body = buildCreateBody({ ...base, titleRu: '  ' }, [1, 2], 3);
        expect(body).not.toHaveProperty('title_ru');
        expect(body).not.toHaveProperty('description_ru');
    });

    test('the optional Russian fields are labelled in both languages', () => {
        expect(txt('uz', 'ruSection')).toMatch(/ixtiyoriy/);
        expect(txt('ru', 'ruSection')).not.toBe(txt('uz', 'ruSection'));
    });
});
