import React, { useCallback, useEffect, useRef, useState } from 'react';
import { API_URL, useHttp, headers } from '../../api/search/base';
import { useTranslation } from '../../i18n/useTranslation';

// Solo capstone (Full Stack certificate): topic -> teacher approval -> repo + live URL -> background check.
// GET /fullstack/capstone, PUT /capstone/topic, POST /capstone/submit.
const BASE = `${API_URL}v1/fullstack/capstone`;
const POLL_MS = 10000;

const RUBRIC = [
    ['functionality', 25, "Ishlashi / to'liqligi", 'Работоспособность / полнота'],
    ['code_quality', 20, 'Kod sifati', 'Качество кода'],
    ['backend', 15, 'Backend + API + DB', 'Backend + API + БД'],
    ['frontend', 15, 'React + TS', 'React + TS'],
    ['auth_security', 10, 'Auth + xavfsizlik', 'Auth + безопасность'],
    ['tests', 10, 'Testlar', 'Тесты'],
    ['devops', 5, 'DevOps', 'DevOps'],
];

const TOPIC_STATUS = {
    proposed: ['kutilmoqda', 'на рассмотрении', 'fsc-wait'],
    approved: ['tasdiqlangan', 'одобрена', 'fsc-ok'],
    rejected: ['rad etilgan', 'отклонена', 'fsc-no'],
};

const fmtDateTime = (v, ru) => {
    if (!v) return '';
    const d = new Date(v);
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleString(ru ? 'ru-RU' : 'uz-UZ', {
        day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit',
    });
};

const serverMessage = (e) => {
    const body = e?.response?.data;
    const msg = body?.error?.message ?? body?.detail;
    if (typeof msg === 'string') return msg;
    return msg && typeof msg.message === 'string' ? msg.message : '';
};

const TopicForm = ({ cap, ru, request, onSaved }) => {
    const [title, setTitle] = useState(cap.title || '');
    const [description, setDescription] = useState(cap.description || '');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');

    const save = async (e) => {
        e.preventDefault();
        if (title.trim().length < 3 || description.trim().length < 10) {
            setError(ru ? 'Название — от 3 символов, описание — от 10.' : "Nom kamida 3, tavsif kamida 10 belgi bo'lsin.");
            return;
        }
        setBusy(true);
        setError('');
        try {
            const res = await request(`${BASE}/topic`, 'PUT',
                JSON.stringify({ title: title.trim(), description: description.trim() }), headers());
            onSaved(res);
        } catch (err) {
            setError(serverMessage(err) || (ru ? 'Не удалось отправить тему.' : "Mavzuni yuborib bo'lmadi."));
        }
        setBusy(false);
    };

    return (
        <form className="fsc-form" onSubmit={save}>
            <label htmlFor="fsc-title">{ru ? 'Название темы' : 'Mavzu nomi'}</label>
            <input id="fsc-title" value={title} maxLength={200} onChange={e => setTitle(e.target.value)} />
            <label htmlFor="fsc-desc">{ru ? 'Что будет в приложении' : "Ilovada nimalar bo'ladi"}</label>
            <textarea id="fsc-desc" value={description} maxLength={1000} rows={3}
                onChange={e => setDescription(e.target.value)} />
            <div className="fsc-ideas">
                <span className="fsr-muted">{ru ? 'или выберите идею:' : "yoki g'oyani tanlang:"}</span>
                {(cap.ideas || []).map(i => (
                    <button key={i.uz} type="button" className="fsc-idea" onClick={() => setTitle(ru ? i.ru : i.uz)}>
                        {ru ? i.ru : i.uz}
                    </button>
                ))}
            </div>
            {error && <p className="fsr-error" role="alert">{error}</p>}
            <button type="submit" className="fsr-btn" disabled={busy}>
                {ru ? 'Отправить учителю' : "O'qituvchiga yuborish"}
            </button>
        </form>
    );
};

const SubmitForm = ({ cap, ru, request, onSaved }) => {
    const [repo, setRepo] = useState(cap.repo_url || '');
    const [live, setLive] = useState(cap.live_url || '');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');

    const submit = async (e) => {
        e.preventDefault();
        if (!/^https:\/\/github\.com\/[^/]+\/[^/]+/i.test(repo.trim())) {
            setError(ru ? 'Укажите ссылку на GitHub-репозиторий.' : 'GitHub repo havolasini kiriting.');
            return;
        }
        if (!/^https:\/\//i.test(live.trim())) {
            setError(ru ? 'Онлайн-адрес должен начинаться с https://' : 'Jonli manzil https:// bilan boshlansin.');
            return;
        }
        setBusy(true);
        setError('');
        try {
            const res = await request(`${BASE}/submit`, 'POST',
                JSON.stringify({ repo_url: repo.trim(), live_url: live.trim() }), headers());
            onSaved(res);
        } catch (err) {
            setError(serverMessage(err) || (ru ? 'Не удалось отправить.' : "Yuborib bo'lmadi."));
        }
        setBusy(false);
    };

    const block = cap.block;
    return (
        <form className="fsc-form" onSubmit={submit}>
            <label htmlFor="fsc-repo">{ru ? 'GitHub-репозиторий (публичный, в вашем аккаунте)' : 'GitHub repo (public, sizning akkauntingizda)'}</label>
            <input id="fsc-repo" value={repo} placeholder="https://github.com/login/app" onChange={e => setRepo(e.target.value)} />
            <label htmlFor="fsc-live">{ru ? 'Онлайн-адрес (https)' : 'Jonli manzil (https)'}</label>
            <input id="fsc-live" value={live} placeholder="https://app.example.com" onChange={e => setLive(e.target.value)} />
            {error && <p className="fsr-error" role="alert">{error}</p>}
            <div className="fsr-action">
                <button type="submit" className="fsr-btn" disabled={busy || !cap.can_submit}>
                    {cap.attempts > 0 ? (ru ? 'Отправить снова' : 'Qayta topshirish') : (ru ? 'Сдать capstone' : 'Capstoneni topshirish')}
                </button>
                <span className="fsr-muted">
                    {ru ? 'Попытки' : 'Urinishlar'}: {cap.attempts}/{cap.max_attempts}
                    {block?.code === 'wait' && block.retry_after && (
                        <> · {ru ? 'снова можно: ' : 'qayta: '}{fmtDateTime(block.retry_after, ru)}</>
                    )}
                    {block?.code === 'attempts' && (
                        <> · {ru ? 'попытки закончились — попросите учителя открыть' : "urinishlar tugadi — o'qituvchidan qayta ochishni so'rang"}</>
                    )}
                </span>
            </div>
        </form>
    );
};

const Result = ({ cap, ru }) => {
    const result = cap.result || {};
    const review = result.review || {};
    const feedback = ru ? review.feedback_ru : review.feedback_uz;
    return (
        <div className="fsc-result">
            {result.error && <p className="fsr-error" role="alert">{result.error}</p>}
            {feedback && (
                <div className="fsc-feedback"><strong>{ru ? 'Отзыв AI: ' : 'AI izohi: '}</strong>{feedback}</div>
            )}
            {review.rubric && (
                <table className="fsc-rubric">
                    <tbody>
                        {RUBRIC.map(([key, max, uz, r]) => (
                            <tr key={key}><td>{ru ? r : uz}</td><td>{review.rubric[key] ?? 0}/{max}</td></tr>
                        ))}
                    </tbody>
                </table>
            )}
            {result.live && !result.live.ok && (
                <p className="fsr-muted">{ru ? 'Онлайн-адрес: ' : 'Jonli manzil: '}{result.live.error}</p>
            )}
            {result.author && !result.author.ok && (
                <p className="fsr-muted">
                    {ru ? 'Автор: ' : 'Muallif: '}
                    {result.author.error
                        || (result.author.others?.length ? `${ru ? 'чужие коммиты' : 'boshqa mualliflar'}: ${result.author.others.join(', ')}` : '')
                        || (!result.author.owner_ok ? (ru ? 'репозиторий не в вашем аккаунте' : 'repo sizning akkauntingizda emas') : '')
                        || (ru ? 'коммиты без привязки к GitHub' : "GitHub'ga bog'lanmagan commitlar")}
                </p>
            )}
        </div>
    );
};

const CapstonePanel = () => {
    const { request } = useHttp();
    const { lang } = useTranslation();
    const ru = lang === 'ru';
    const [cap, setCap] = useState(null);
    const [error, setError] = useState('');
    const [editing, setEditing] = useState(false);
    const timer = useRef(null);

    const load = useCallback(async () => {
        try {
            setCap(await request(BASE, 'GET', null, headers()));
            setError('');
        } catch {
            setError(ru ? 'Не удалось загрузить capstone.' : "Capstoneni yuklab bo'lmadi.");
        }
    }, [request, ru]);

    useEffect(() => { load(); }, [load]);

    // while the background check runs, ask again every few seconds
    useEffect(() => {
        if (cap?.status !== 'checking') return undefined;
        timer.current = setTimeout(load, POLL_MS);
        return () => clearTimeout(timer.current);
    }, [cap, load]);

    if (!cap) return error ? <div className="fsr-error" role="alert">{error}</div> : null;

    const saved = (res) => { setCap(res); setEditing(false); };
    const topic = TOPIC_STATUS[cap.topic_status];
    const showTopicForm = !cap.topic_status || cap.topic_status === 'rejected' || editing;

    return (
        <div className="fsc" data-testid="capstone-panel">
            <div className="fsr-row-main">
                <strong className="fsr-title">{ru ? 'Личный capstone' : 'Shaxsiy capstone'}</strong>
                {cap.status === 'passed' && <span className="fsc-badge fsc-ok">{cap.ai_score} ✓</span>}
                {cap.status === 'failed' && <span className="fsc-badge fsc-no">{cap.ai_score ?? 0} ✗</span>}
                {cap.status === 'checking' && <span className="fsc-badge fsc-wait">{ru ? 'проверяется…' : 'tekshirilmoqda…'}</span>}
            </div>
            <p className="fsr-muted">
                {ru
                    ? 'Одно полное приложение, которое вы делаете сами: React+TS, backend, БД с миграциями, auth, Docker, GitHub Actions и онлайн-деплой. Нужно 85+.'
                    : "Bitta to'liq ilova, o'zingiz yolg'iz qurasiz: React+TS, backend, migratsiyali baza, auth, Docker, GitHub Actions va jonli deploy. 85+ kerak."}
            </p>

            {cap.topic_status && !showTopicForm && (
                <p>
                    {ru ? 'Тема: ' : 'Mavzu: '}<strong>«{cap.title}»</strong>{' '}
                    <span className={`fsc-badge ${topic[2]}`}>{ru ? topic[1] : topic[0]}</span>
                    {cap.topic_status === 'proposed' && (
                        <>{' '}<button type="button" className="fsr-evidence-btn" onClick={() => setEditing(true)}>
                            {ru ? 'изменить' : "o'zgartirish"}
                        </button></>
                    )}
                </p>
            )}
            {cap.topic_status === 'rejected' && cap.topic_note && (
                <p className="fsr-muted">{ru ? 'Учитель: ' : "O'qituvchi: "}{cap.topic_note}</p>
            )}
            {showTopicForm && <TopicForm cap={cap} ru={ru} request={request} onSaved={saved} />}

            {cap.topic_status === 'approved' && cap.status !== 'passed' && (
                cap.unlocked
                    ? <SubmitForm key={cap.attempts} cap={cap} ru={ru} request={request} onSaved={saved} />
                    : <p className="fsr-muted">🔒 {ru ? 'Сдать можно после всех требований командных проектов.' : 'Topshirish jamoa loyihalari talablari bajarilgandan keyin ochiladi.'}</p>
            )}
            {cap.status === 'passed' && (
                <p className="fsr-muted">
                    <a href={cap.repo_url} target="_blank" rel="noopener noreferrer">GitHub</a>
                    {' · '}<a href={cap.live_url} target="_blank" rel="noopener noreferrer">{ru ? 'онлайн' : 'jonli'}</a>
                    {' · '}{ru ? 'на защите покажите приложение вживую' : "himoyada ilovani jonli ko'rsatasiz"}
                </p>
            )}
            {(cap.status === 'failed' || cap.status === 'passed') && <Result cap={cap} ru={ru} />}
        </div>
    );
};

export default CapstonePanel;
