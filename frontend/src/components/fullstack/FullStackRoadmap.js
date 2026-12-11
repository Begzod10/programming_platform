import React, { useCallback, useEffect, useState } from 'react';
import { API_URL, useHttp, headers } from '../../api/search/base';
import { useTranslation } from '../../i18n/useTranslation';
import './FullStackRoadmap.css';
import { fullStackCertPdfUrl } from './certPdf';
import CapstonePanel from './CapstonePanel';

const fmtDate = (v, ru) => {
    if (!v) return '';
    const d = new Date(v);
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(ru ? 'ru-RU' : 'uz-UZ');
};

const isHttp = (u) => /^https?:\/\//i.test(u || '');

// Readable names of skill tags in the drop explanations ([uz, ru]); an unknown tag is shown as is.
const TAG_LABELS = {
    ci: ['CI', 'CI'], docker: ['Docker', 'Docker'], tests: ['testlar', 'тесты'],
    migrations: ['migratsiyalar', 'миграции'], openapi: ['OpenAPI', 'OpenAPI'], react: ['React', 'React'],
    typescript: ['TypeScript', 'TypeScript'], css_tailwind: ['Tailwind', 'Tailwind'],
    css_bootstrap: ['Bootstrap', 'Bootstrap'], css_sass: ['SASS', 'SASS'], ai_openai: ['OpenAI', 'OpenAI'],
    ai_groq: ['Groq', 'Groq'], ai_gemini: ['Gemini', 'Gemini'], ai_anthropic: ['Anthropic', 'Anthropic'],
};
const tagLabel = (tag, ru) => (TAG_LABELS[tag] ? TAG_LABELS[tag][ru ? 1 : 0] : tag);

// Why a skill tag of a task did not count toward a requirement ('' for an unknown reason).
const droppedText = (d, ru) => {
    const tag = tagLabel(d.tag, ru);
    if (d.reason === 'teammate_file') {
        return ru ? `${d.task_title}: файл ${tag} принадлежит товарищу — напишите его в своей задаче`
            : `${d.task_title}: ${tag} fayli jamoadoshingizniki — o'z vazifangizda yozing`;
    }
    if (d.reason === 'no_own_evidence') {
        return ru ? `${d.task_title}: ${tag} — не найдено в ваших файлах`
            : `${d.task_title}: ${tag} o'z fayllaringizda topilmadi`;
    }
    return '';
};

const RequirementRow = ({ r, ru }) => {
    const [open, setOpen] = useState(false);
    const title = ru ? r.title_ru : r.title_uz;
    const icon = r.locked ? '🔒' : r.done ? '✅' : r.teacher_check ? '🧑‍🏫' : '⬜';
    const evidence = r.evidence || [];
    const dropped = (r.dropped || []).filter(d => droppedText(d, ru));
    return (
        <li className={`fsr-row${r.locked ? ' fsr-locked' : ''}${r.teacher_check ? ' fsr-teacher' : ''}`}>
            <div className="fsr-row-main">
                <span className="fsr-ico" aria-hidden="true">{icon}</span>
                <span className="fsr-title">{title}</span>
                <span className="fsr-progress">
                    {r.locked ? (ru ? 'скоро' : 'tez orada')
                        : r.teacher_check && !r.done ? (ru ? 'Проверит учитель на защите' : "Himoyada o'qituvchi tekshiradi")
                        : r.progress}
                </span>
                {!r.locked && evidence.length > 0 && (
                    <button type="button" className="fsr-evidence-btn" aria-expanded={open}
                        onClick={() => setOpen(o => !o)}>
                        {open ? '▾' : '▸'} {ru ? 'доказательства' : 'isbot'}
                    </button>
                )}
            </div>
            {!r.locked && (r.items || []).length > 0 && (
                <div className="fsr-chips">
                    {r.items.map(it => (
                        <span key={it.key} className={`fsr-chip${it.done ? ' fsr-chip-done' : ''}`}
                            title={it.done ? (ru ? 'Есть' : 'Bor') : (ru ? 'Ещё нет' : "Hali yo'q")}>
                            {ru && it.label_ru ? it.label_ru : it.label}
                        </span>
                    ))}
                </div>
            )}
            {!r.locked && !r.done && dropped.length > 0 && (
                <ul className="fsr-dropped">
                    {dropped.map((d, i) => (
                        <li key={i} className="fsr-muted">{droppedText(d, ru)}</li>
                    ))}
                </ul>
            )}
            {open && (
                <ul className="fsr-evidence">
                    {evidence.map((e, i) => (
                        <li key={i}>
                            {isHttp(e.github_url)
                                ? <a href={e.github_url} target="_blank" rel="noopener noreferrer">{e.task_title || e.project_title}</a>
                                : <span>{e.task_title || e.project_title}</span>}
                            {e.task_title && e.project_title && <span className="fsr-muted"> · {e.project_title}</span>}
                            {e.stack && <span className="fsr-muted"> · {e.stack}</span>}
                            {e.ai_score != null && <span className="fsr-muted"> · {e.ai_score}</span>}
                            {e.grade && <span className="fsr-muted"> · {e.grade}</span>}
                            {isHttp(e.live_url) && <> · <a href={e.live_url} target="_blank" rel="noopener noreferrer">{ru ? 'онлайн' : 'jonli'}</a></>}
                            {e.date && <span className="fsr-muted"> · {fmtDate(e.date, ru)}</span>}
                        </li>
                    ))}
                </ul>
            )}
        </li>
    );
};

const serverMessage = (e) => {
    const body = e?.response?.data;
    const msg = body?.error?.message ?? body?.detail;
    return typeof msg === 'string' ? msg : '';
};

// "Git workflow": merged PRs approved by a teammate, read from GitHub on demand (10-minute limit).
const GitCheckPanel = ({ data, ru, request, onChecked }) => {
    const [busy, setBusy] = useState(false);
    const [teams, setTeams] = useState(null);
    const [error, setError] = useState('');

    if (!data.github_username) {
        return (
            <div className="fsr-git">
                {ru ? 'Для требования «Git workflow» укажите ' : '"Git workflow" talabi uchun '}
                <a href="/student/profile">{ru ? 'GitHub логин в профиле' : 'profilda GitHub loginingizni kiriting'}</a>.
            </div>
        );
    }

    const run = async () => {
        setBusy(true);
        setError('');
        try {
            const res = await request(`${API_URL}v1/fullstack/git-check`, 'POST', JSON.stringify({}), headers());
            setTeams(res?.teams || []);
            await onChecked();
        } catch (e) {
            setError(serverMessage(e) || (ru ? 'Не удалось проверить GitHub.' : "GitHub'ni tekshirib bo'lmadi."));
        }
        setBusy(false);
    };

    return (
        <div className="fsr-git">
            <button type="button" className="fsr-btn fsr-btn-secondary" onClick={run} disabled={busy}>
                {ru ? 'Проверить GitHub' : "GitHub'ni tekshirish"}
            </button>
            <span className="fsr-muted">
                {' '}@{data.github_username}
                {data.git_checked_at && <> · {ru ? 'проверено ' : 'tekshirilgan: '}{fmtDate(data.git_checked_at, ru)}</>}
            </span>
            {teams && teams.length === 0 && (
                <p className="fsr-muted">{ru ? 'Нет завершённых командных проектов.' : "Yakunlangan jamoaviy loyiha yo'q."}</p>
            )}
            {teams && teams.filter(t => t.error).map(t => (
                <p key={t.team_id} className="fsr-muted">{t.project_title || t.repo}: {t.error}</p>
            ))}
            {error && <p className="fsr-error" role="alert">{error}</p>}
        </div>
    );
};

// "Git workflow" needs a teammate's approve: warn about finished teams where a teammate has no GitHub login.
const TeammatesWithoutGithub = ({ teams, ru }) => (
    <div className="fsr-git fsr-git-warn">
        {teams.map((t, i) => (
            <p key={i}>
                ⚠️ {t.project_title && <span className="fsr-muted">{t.project_title}:</span>}{' '}
                <span>
                    {!ru ? `Jamoadoshda GitHub login yo'q: ${t.names.join(', ')} — ular approve qila olmaydi`
                        : t.names.length > 1
                            ? `У товарищей нет логина GitHub: ${t.names.join(', ')} — они не смогут сделать approve`
                            : `У товарища нет логина GitHub: ${t.names.join(', ')} — он не сможет сделать approve`}
                </span>
            </p>
        ))}
    </div>
);

// «Kerakli kurslar»: per certificate technology, course %, verified project and the resulting level.
const RequiredCourses = ({ courses, ru }) => (
    <div className="fsr-courses">
        <strong>{ru ? 'Нужные курсы' : 'Kerakli kurslar'}</strong>
        <div className="fsr-chips">
            {courses.map(c => (
                <span key={c.area} data-testid={`fsr-course-${c.area}`}
                    className={`fsr-chip fsr-course${c.advanced ? ' fsr-course-adv' : ''}`}>
                    {c.label} {c.percent}% · {c.has_project
                        ? (ru ? '✓ проект' : '✓ loyiha')
                        : (ru ? 'нет проекта' : "loyiha yo'q")} · {c.level}
                </span>
            ))}
        </div>
        <p className="fsr-muted">
            {ru ? 'Advanced = курс 80% + 1 одобренный проект' : 'Advanced = kurs 80% + 1 tasdiqlangan loyiha'}
        </p>
    </div>
);

// Student: own roadmap (GET /me). Teacher: pass studentId for a read-only view of that student
// (GET /teacher/students/{id}): no git check, no defense request.
const FullStackRoadmap = ({ studentId = null }) => {
    const readOnly = studentId != null;
    const url = readOnly ? `${API_URL}v1/fullstack/teacher/students/${studentId}` : `${API_URL}v1/fullstack/me`;
    const { request } = useHttp();
    const { lang } = useTranslation();
    const ru = lang === 'ru';
    const [data, setData] = useState(null);
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);

    const load = useCallback(async () => {
        const res = await request(url, 'GET', null, headers());
        setData(res);
    }, [request, url]);

    useEffect(() => {
        let cancelled = false;
        (async () => {
            try {
                const res = await request(url, 'GET', null, headers());
                if (!cancelled) setData(res);
            } catch {
                if (!cancelled) setError(ru ? 'Не удалось загрузить дорожную карту.' : "Yo'l xaritasini yuklab bo'lmadi.");
            }
        })();
        return () => { cancelled = true; };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [url]);

    const requestDefense = async () => {
        setBusy(true);
        setError('');
        try {
            await request(`${API_URL}v1/fullstack/defense`, 'POST', JSON.stringify({}), headers());
        } catch {
            setError(ru ? 'Не удалось отправить запрос. Попробуйте ещё раз.' : "So'rovni yuborib bo'lmadi. Qayta urinib ko'ring.");
        }
        try {
            await load();
        } catch { /* keep the previous state */ }
        setBusy(false);
    };

    if (!data) {
        return error ? <div className="fsr fsr-error" role="alert">{error}</div> : null;
    }

    const reqs = data.requirements || [];
    // teacher checks (userbot) are decided at the defense: shown, but not counted as unmet
    const active = reqs.filter(r => !r.locked && !r.teacher_check);
    const done = active.filter(r => r.done).length;
    const notDone = active.length - done;
    const lockedCount = reqs.filter(r => r.locked).length;
    const cert = data.certificate;
    const gitReq = reqs.find(r => r.key === 'git_workflow');
    const failed = data.open_defense ? null : data.last_failed;

    return (
        <section className="fsr">
            <div className="fsr-head">
                <h3>🏆 {ru ? 'Сертификат Full Stack' : 'Full Stack sertifikati'}</h3>
                <span className="fsr-count">
                    <span>{done} / {active.length}</span> {ru ? 'активных требований' : 'faol talab'}
                </span>
            </div>

            {cert && (
                <a className={`fsr-cert${cert.revoked ? ' fsr-cert-revoked' : ''}`} href={`/verify/${cert.code}`}>
                    🎓 {ru ? 'Сертификат' : 'Sertifikat'} {cert.code}
                    {cert.revoked ? (ru ? ' (отозван)' : ' (bekor qilingan)') : ''}
                </a>
            )}
            {cert && !cert.revoked && (
                <a className="fsr-cert fsr-cert-pdf" href={fullStackCertPdfUrl(cert.code, ru)}
                   target="_blank" rel="noopener noreferrer">
                    ⬇ {ru ? 'Скачать PDF' : 'PDF yuklab olish'}
                </a>
            )}

            <ul className="fsr-list">
                {reqs.map(r => <RequirementRow key={r.key} r={r} ru={ru} />)}
            </ul>

            {(data.required_courses || []).length > 0 && <RequiredCourses courses={data.required_courses} ru={ru} />}

            {!readOnly && !cert && reqs.some(r => r.key === 'capstone') && <CapstonePanel />}

            {!cert && gitReq && !gitReq.locked && !gitReq.done && (data.teammates_without_github || []).length > 0 && (
                <TeammatesWithoutGithub teams={data.teammates_without_github} ru={ru} />
            )}

            {!readOnly && !cert && gitReq && !gitReq.locked && !gitReq.done && (
                <GitCheckPanel data={data} ru={ru} request={request} onChecked={() => load().catch(() => {})} />
            )}

            {failed && (
                <div className="fsr-failed">
                    <strong>{ru ? 'Последняя защита не пройдена' : "Oxirgi himoya o'tmadi"}</strong>
                    {failed.teacher_note && <p>{failed.teacher_note}</p>}
                    {data.retry_after && (
                        <p className="fsr-muted">
                            {ru ? 'Повторить можно с ' : "Qayta so'rash mumkin: "}{fmtDate(data.retry_after, ru)}
                        </p>
                    )}
                </div>
            )}

            {readOnly && data.open_defense && (
                <p className="fsr-muted">{ru ? 'Ожидает защиты' : 'Himoya kutilmoqda'}</p>
            )}
            {!readOnly && !cert && (
                <div className="fsr-action">
                    {data.open_defense ? (
                        <button type="button" className="fsr-btn" disabled>
                            {ru ? 'Защита ожидается' : 'Himoya kutilmoqda'}
                        </button>
                    ) : (
                        <>
                            <button type="button" className="fsr-btn"
                                disabled={!data.can_request || !!data.retry_after || busy} onClick={requestDefense}>
                                {ru ? 'Запросить защиту' : "Himoyaga so'rash"}
                            </button>
                            {data.retry_after ? (
                                <span className="fsr-muted">
                                    {ru ? 'Повторно: ' : "Qayta so'rash: "}{fmtDate(data.retry_after, ru)}
                                </span>
                            ) : !data.can_request && (
                                <span className="fsr-muted">
                                    {ru
                                        ? `${notDone} требований не выполнено` + (lockedCount ? `, ${lockedCount} требований ещё не добавлено` : '')
                                        : `${notDone} talab bajarilmagan` + (lockedCount ? `, ${lockedCount} talab hali qo'shilmagan` : '')}
                                </span>
                            )}
                        </>
                    )}
                </div>
            )}
            {error && <div className="fsr-error" role="alert">{error}</div>}
        </section>
    );
};

export default FullStackRoadmap;
