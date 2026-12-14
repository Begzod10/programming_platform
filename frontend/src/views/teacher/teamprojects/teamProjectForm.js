// The teacher's "new team project" form: texts (uz/ru), the technology choices and their rules, the
// "nobody finished this course" warning and the request body. Kept apart from the modal so it is testable.
// The choice keys are the backend's TeamProjectSpec values (backend/app/schemas/team_project.py).

export const MAX_TEAM = 6;
const FINISHED = 0.9; // a course counts as finished from 90% of its lessons (same as the backend)

export const DEFAULT_SPEC = {
    frontend: 'auto', backend: 'auto', css: 'auto', ai: false, userbot: 'auto', docker_ci: false, tests: false,
};

const T = {
    uz: {
        title: "Jamoaviy loyiha topshirig'i",
        subtitle: "Loyihani yozing, texnologiyalarni belgilang, jamoani o'zingiz tanlang",
        name: 'Loyiha nomi', namePh: 'Masalan: Kutubxona — kitob ijarasi',
        description: "Nimalar bo'lishi kerak (funksiyalar)",
        descriptionPh: "Masalan: ro'yxatdan o'tish; kitoblar katalogi va qidiruv; kitobni ijaraga olish va qaytarish; admin statistikasi",
        deadline: 'Muddat (kun)', deadlineMin: 'Kamida 7 kun kerak',
        deadlineHint: "Tavsiya: kamida 10 kun (backend tayyor bo'lgach frontend ulanadi, oxirida birlashtirish)",
        tech: 'Texnologiyalar', frontend: 'Frontend', backend: 'Backend (bittasi)', css: 'CSS framework',
        extras: "Qo'shimcha", userbot: 'Userbot', auto: 'Avto', none: "Yo'q",
        ai: 'AI endpoint', docker: 'Docker + CI', tests: 'Avtomatik testlar', bot: 'Telegram bot',
        reactNote: 'React + TS faqat FastAPI yoki Express bilan',
        noBackend: "Backend yo'q",
        staticNote: "Backendsiz statik sayt: Full Stack sertifikatida faqat frontend ishi sifatida hisoblanadi",
        warnPrefix: 'Tanlanganlardan hech kim bu kursni tugatmagan',
        warnTail: "Baribir yaratish mumkin — vazifa eng yaqin a'zoga beriladi.",
        members: "Jamoa a'zolari (tanlanganlar = bitta jamoa)", selected: 'ta tanlandi',
        pickerHint: "2–6 o'quvchi tanlang, kerak bo'lsa boshqa guruhdan ham qo'shing.",
        quickGroup: "Guruh bo'yicha tezkor tanlash (ixtiyoriy)", quickGroupPh: "— guruh tanlab, hammasini belgilash —",
        search: "🔍 Ism bo'yicha qidirish…", selectAll: 'Hammasini tanlash', unselectAll: 'Hammasini bekor qilish',
        noStudents: "O'quvchilar yo'q", nobodyFound: "bo'yicha hech kim topilmadi",
        now: 'Hozir', noCurrent: "Hozir kurs yo'q", noneFinished: "tugatgan kurs yo'q",
        details: 'batafsil', finished: 'tugatgan', current: 'hozirgi',
        lead: 'Jamoa sardori', leadAuto: "Tizim tanlasin (eng kuchli o'quvchi)",
        aiNote: "AI: tavsifdan API shartnomani yozadi va vazifalarni a'zolarga bo'ladi",
        cancel: 'Bekor qilish', create: 'Yaratish', creating: 'Yaratilmoqda…', failed: "Topshiriq yaratib bo'lmadi",
        needTitle: 'Loyiha nomini yozing', needDescription: "Loyihada nimalar bo'lishini yozing",
        needTwo: "Kamida 2 ta o'quvchi tanlang", tooMany: `Bitta jamoada ko'pi bilan ${MAX_TEAM} ta o'quvchi`,
        needGroup: "Kamida bitta o'quvchi biror guruhga tegishli bo'lishi kerak",
        ruSection: 'Ruscha nom va tavsif (ixtiyoriy)',
        ruHint: "Bo'sh qoldirsangiz, avtomatik tarjima qilinadi. Rus tilidagi o'quvchilar shu matnni ko'radi.",
        nameRu: 'Loyiha nomi (ruscha)', descriptionRu: 'Tavsif (ruscha)',
    },
    ru: {
        title: 'Командный проект',
        subtitle: 'Опишите проект, отметьте технологии и сами выберите команду',
        name: 'Название проекта', namePh: 'Например: Библиотека — аренда книг',
        description: 'Что должно быть (функции)',
        descriptionPh: 'Например: регистрация; каталог книг и поиск; аренда и возврат книги; статистика для админа',
        deadline: 'Срок (дней)', deadlineMin: 'Нужно минимум 7 дней',
        deadlineHint: 'Рекомендуется не меньше 10 дней (фронтенд подключается после бэкенда, в конце — интеграция)',
        tech: 'Технологии', frontend: 'Фронтенд', backend: 'Бэкенд (один)', css: 'CSS-фреймворк',
        extras: 'Дополнительно', userbot: 'Юзербот', auto: 'Авто', none: 'Нет',
        ai: 'AI-эндпоинт', docker: 'Docker + CI', tests: 'Автотесты', bot: 'Telegram-бот',
        reactNote: 'React + TS только с FastAPI или Express',
        noBackend: 'Без бэкенда',
        staticNote: 'Статический сайт без бэкенда: в сертификате Full Stack засчитывается только как фронтенд',
        warnPrefix: 'Никто из выбранных не прошёл этот курс',
        warnTail: 'Создать всё равно можно — задача достанется самому близкому участнику.',
        members: 'Участники (выбранные = одна команда)', selected: 'выбрано',
        pickerHint: 'Выберите 2–6 учеников, при необходимости — и из другой группы.',
        quickGroup: 'Быстрый выбор по группе (необязательно)', quickGroupPh: '— выбрать группу целиком —',
        search: '🔍 Поиск по имени…', selectAll: 'Выбрать всех', unselectAll: 'Снять всех',
        noStudents: 'Нет учеников', nobodyFound: '— никого не найдено',
        now: 'Сейчас', noCurrent: 'Сейчас курса нет', noneFinished: 'нет пройденных курсов',
        details: 'подробнее', finished: 'пройден', current: 'текущий',
        lead: 'Лидер команды', leadAuto: 'Пусть выберет система (самый сильный ученик)',
        aiNote: 'AI: по описанию пишет API-контракт и делит задачи между участниками',
        cancel: 'Отмена', create: 'Создать', creating: 'Создаём…', failed: 'Не удалось создать задание',
        needTitle: 'Напишите название проекта', needDescription: 'Опишите, что должно быть в проекте',
        needTwo: 'Выберите минимум 2 ученика', tooMany: `В одной команде не больше ${MAX_TEAM} учеников`,
        needGroup: 'Хотя бы один ученик должен состоять в группе',
        ruSection: 'Название и описание на русском (необязательно)',
        ruHint: 'Если оставить пустым, переведём автоматически. Ученики с русским интерфейсом увидят этот текст.',
        nameRu: 'Название проекта (рус.)', descriptionRu: 'Описание (рус.)',
    },
};

export const txt = (lang, key) => (T[lang] && T[lang][key]) || T.uz[key] || key;

// Each choice: value, label, the course areas a member must have FINISHED (all of them) for no warning.
export const CHOICES = {
    frontend: [
        { value: 'vanilla', label: 'Vanilla JS', areas: ['javascript'] },
        { value: 'react_ts', label: 'React + TypeScript', areas: ['react', 'typescript'] },
    ],
    backend: [
        { value: 'fastapi', label: 'FastAPI', areas: ['fastapi'] },
        { value: 'django', label: 'Django', areas: ['django'] },
        { value: 'flask', label: 'Flask', areas: ['flask'] },
        { value: 'express', label: 'Node / Express', areas: ['node'] },
        { value: 'aiogram', labelKey: 'bot', label: 'Telegram bot (aiogram)', areas: ['aiogram'] },
        // A frontend-only static site (HTML, CSS, vanilla JS, localStorage): nothing to warn about.
        { value: 'none', labelKey: 'noBackend', label: "Backend yo'q", areas: [] },
    ],
    css: [
        { value: 'css_tailwind', label: 'Tailwind', areas: ['tailwind'] },
        { value: 'css_bootstrap', label: 'Bootstrap', areas: ['bootstrap'] },
        { value: 'css_sass', label: 'SASS', areas: ['sass'] },
    ],
    userbot: [
        { value: 'userbot_telethon', label: 'Telethon', areas: ['telethon'] },
        { value: 'userbot_pyrogram', label: 'Pyrogram', areas: ['pyrogram'] },
    ],
};

const REACT_BACKENDS = ['fastapi', 'express'];
const isBot = (spec) => spec.backend === 'aiogram';
export const isStatic = (spec) => spec.backend === 'none';

// `group` is a choice group, or an extras checkbox key ('ai', 'docker_ci', 'tests') with value true.
export const disabledChoice = (group, value, spec) => {
    if (value === 'auto' || (value === 'none' && group !== 'backend')) return false;
    if (group === 'frontend') {
        return isBot(spec) || (value === 'react_ts' && (['django', 'flask'].includes(spec.backend) || isStatic(spec)));
    }
    if (group === 'backend') return spec.frontend === 'react_ts' && value !== 'aiogram' && !REACT_BACKENDS.includes(value);
    if (group === 'css') return isBot(spec);
    if (group === 'ai') return isBot(spec) || isStatic(spec);
    if (group === 'docker_ci') return isStatic(spec);   // a static site has no server to containerise
    if (group === 'userbot') return !isBot(spec);
    return false;
};

// After a change: drop whatever the new choice makes impossible (React + Django, a bot's frontend, ...).
export const normalizeSpec = (spec) => {
    const s = { ...spec };
    if (isBot(s)) {
        s.frontend = 'auto';
        s.css = 'auto';
        s.ai = false;
    } else if (isStatic(s)) {
        s.userbot = 'auto';
        s.ai = false;
        s.docker_ci = false;
        if (s.frontend === 'react_ts') s.frontend = 'auto';
    } else {
        s.userbot = 'auto';
        if (s.frontend === 'react_ts' && !REACT_BACKENDS.includes(s.backend) && s.backend !== 'auto') s.backend = 'auto';
    }
    return s;
};

// The chosen technologies (not auto/none) that no picked member has finished the course for.
export const missingTech = (spec, ids, byId) => {
    if (!ids || ids.length === 0) return [];
    const out = [];
    for (const group of ['frontend', 'backend', 'css', 'userbot']) {
        const value = spec[group];
        const choice = (CHOICES[group] || []).find(c => c.value === value);
        if (!choice || disabledChoice(group, value, spec)) continue;
        const someone = ids.some(id => {
            const areas = (byId[id] && byId[id].areas) || {};
            return choice.areas.every(a => (areas[a] || 0) >= FINISHED);
        });
        if (!someone) out.push({ key: value, label: choice.label });
    }
    return out;
};

export const courseLine = (candidate, lang) => {
    if (!candidate) return '';
    if (!candidate.current) return txt(lang, 'noCurrent');
    return `${txt(lang, 'now')}: ${candidate.current.title} · ${candidate.current.percent}%`;
};

export const formErrors = (form, ids, lang) => {
    const errors = [];
    if (!(form.title || '').trim()) errors.push(txt(lang, 'needTitle'));
    if (!(form.description || '').trim()) errors.push(txt(lang, 'needDescription'));
    if (ids.length < 2) errors.push(txt(lang, 'needTwo'));
    if (ids.length > MAX_TEAM) errors.push(txt(lang, 'tooMany'));
    return errors;
};

export const buildCreateBody = (form, ids, groupId) => {
    const lead = Number(form.lead);
    // Russian is sent only when typed: left out, the backend translates it in the background.
    const titleRu = (form.titleRu || '').trim();
    const descriptionRu = (form.descriptionRu || '').trim();
    return {
        group_id: Number(groupId),
        student_ids: ids,
        deadline_days: Number(form.deadlineDays),
        title: form.title.trim(),
        description: form.description.trim(),
        ...(titleRu ? { title_ru: titleRu } : {}),
        ...(descriptionRu ? { description_ru: descriptionRu } : {}),
        spec: form.spec,
        lead_student_id: lead && ids.includes(lead) ? lead : null,
    };
};
