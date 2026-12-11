import React, { useCallback, useEffect, useState } from 'react';
import { API_URL, useHttp, headers } from '../../../api/search/base';
import { useTranslation } from '../../../i18n/useTranslation';
import './TeacherTeamProjects.css';
import { fullStackCertPdfUrl } from '../../../components/fullstack/certPdf';

const CHECKS = [
    ['explain_code', 'Kodini tushuntirish', 'Объяснение кода'],
    ['live_change', "Jonli o'zgartirish", 'Живое изменение'],
    ['algorithms', 'Algoritmlar', 'Алгоритмы'],
    ['accessibility', 'Accessibility', 'Доступность'],
    // requirements "userbot_telethon" / "userbot_pyrogram": the student shows both of their own userbots live
    ['userbot_telethon', 'Userbot ishlaydi (Telethon)', 'Userbot работает (Telethon)'],
    ['userbot_pyrogram', 'Userbot ishlaydi (Pyrogram)', 'Userbot работает (Pyrogram)'],
    // requirement "capstone_live": the student's solo capstone works live at the defense
    ['capstone_live', "Capstone jonli ko'rsatildi", 'Capstone показан вживую'],
];
const EMPTY_CHECKS = Object.fromEntries(CHECKS.map(([key]) => [key, false]));

const fmtDate = (v, ru) => {
    if (!v) return '';
    const d = new Date(v);
    return Number.isNaN(d.getTime()) ? '' : d.toLocaleDateString(ru ? 'ru-RU' : 'uz-UZ');
};

const DefenseCard = ({ d, ru, onDecide }) => {
    const [checks, setChecks] = useState(EMPTY_CHECKS);
    const [note, setNote] = useState('');
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);
    const rf = d.random_file;

    const allTicked = CHECKS.every(([key]) => checks[key]);

    const submit = async (approve) => {
        if (approve && !allTicked) return;
        if (!approve && allTicked) {
            setError(ru ? 'Для отказа отметьте хотя бы одну проверку как не пройденную' : "Rad etish uchun kamida bitta tekshiruvni o'tmadi deb belgilang");
            return;
        }
        if (!approve && !note.trim()) {
            setError(ru ? 'Укажите причину отказа в заметке.' : "Rad etish uchun izoh yozing.");
            return;
        }
        setError('');
        setBusy(true);
        const ok = await onDecide(d.id, {
            decision: approve ? 'approve' : 'reject',
            checks,
            notes: {},
            teacher_note: note.trim() || null,
        });
        if (!ok) setError(ru ? 'Не удалось сохранить решение. Попробуйте ещё раз.' : "Qarorni saqlab bo'lmadi. Qayta urinib ko'ring.");
        setBusy(false);
    };

    return (
        <div className="ttp-assignment">
            <div className="ttp-assignment-head">
                <strong>{d.student_full_name}</strong>
                <span className="ttp-muted">{fmtDate(d.requested_at, ru)}</span>
            </div>
            <ul>
                {(d.requirements || []).map((r, i) => (
                    <li key={r.key || i}>
                        <span>{ru ? (r.title_ru || r.title_uz) : r.title_uz}</span>
                        {r.progress && <span className="ttp-muted"> · {r.progress}</span>}
                        {(r.evidence || []).map((e, j) => (
                            <span key={j} className="ttp-muted"> · {/^https?:\/\//i.test(e.github_url || '')
                                ? <a href={e.github_url} target="_blank" rel="noopener noreferrer">{e.task_title || e.project_title}</a>
                                : (e.task_title || e.project_title)}
                                {/^https?:\/\//i.test(e.live_url || '') && <>{' · '}<a href={e.live_url} target="_blank"
                                    rel="noopener noreferrer">{ru ? 'онлайн' : 'jonli'}</a></>}</span>
                        ))}
                    </li>
                ))}
            </ul>
            {rf && (
                <p>
                    {ru ? 'Случайный файл: ' : 'Tasodifiy fayl: '}
                    <code>{rf.path}</code>{' '}
                    {/^https?:\/\//i.test(rf.repo_url || '') && (
                        <a href={rf.repo_url} target="_blank" rel="noopener noreferrer">{rf.task_title || rf.repo_url}</a>
                    )}
                </p>
            )}
            <div>
                {CHECKS.map(([key, uz, rus]) => (
                    <label key={key} style={{ display: 'block' }}>
                        <input type="checkbox" checked={checks[key]}
                            onChange={e => setChecks(c => ({ ...c, [key]: e.target.checked }))} />{' '}
                        {ru ? rus : uz}
                    </label>
                ))}
            </div>
            <label style={{ display: 'block', marginTop: 8 }}>
                {ru ? 'Заметка' : 'Izoh'}
                <textarea style={{ display: 'block', width: '100%' }} value={note} onChange={e => setNote(e.target.value)} />
            </label>
            {allTicked && (
                <p className="ttp-muted">
                    {ru ? 'Для отказа отметьте хотя бы одну проверку как не пройденную' : "Rad etish uchun kamida bitta tekshiruvni o'tmadi deb belgilang"}
                </p>
            )}
            {error && <p className="ttp-error" role="alert">{error}</p>}
            <div style={{ marginTop: 8 }}>
                <button type="button" className="ttp-btn ttp-btn--primary" disabled={busy || !allTicked} onClick={() => submit(true)}>
                    {ru ? 'Подтвердить' : 'Tasdiqlash'}
                </button>{' '}
                <button type="button" className="ttp-btn ttp-btn--ghost" disabled={busy || allTicked} onClick={() => submit(false)}>
                    {ru ? 'Отклонить' : 'Rad etish'}
                </button>
            </div>
        </div>
    );
};

const CertificateRow = ({ c, ru, onRevoke }) => {
    const [open, setOpen] = useState(false);
    const [reason, setReason] = useState('');
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);

    const confirm = async () => {
        if (reason.trim().length < 3) {
            setError(ru ? 'Причина — минимум 3 символа.' : "Sabab kamida 3 belgi bo'lsin.");
            return;
        }
        setError('');
        setBusy(true);
        const ok = await onRevoke(c.id, reason.trim());
        if (!ok) setError(ru ? 'Не удалось отозвать. Попробуйте ещё раз.' : "Bekor qilib bo'lmadi. Qayta urinib ko'ring.");
        setBusy(false);
    };

    return (
        <li>
            <strong>{c.student_full_name}</strong> · <code>{c.code}</code> · {fmtDate(c.issued_at, ru)}
            {' '}<a className="ttp-btn ttp-btn--ghost ttp-btn--inline" href={fullStackCertPdfUrl(c.code)}
                target="_blank" rel="noopener noreferrer">PDF</a>
            {' '}<a className="ttp-btn ttp-btn--ghost ttp-btn--inline" href={fullStackCertPdfUrl(c.code, true)}
                target="_blank" rel="noopener noreferrer">PDF RU</a>
            {' '}<a className="ttp-btn ttp-btn--ghost ttp-btn--inline" href={`/verify/${c.code}`}
                target="_blank" rel="noopener noreferrer">Verify ↗</a>
            {c.revoked ? (
                <span className="ttp-muted"> · {ru ? 'отозван' : 'bekor qilingan'}
                    {c.revoked_reason ? `: ${c.revoked_reason}` : ''}</span>
            ) : (
                !open && (
                    <>{' '}<button type="button" className="ttp-btn ttp-btn--ghost ttp-btn--inline" onClick={() => setOpen(true)}>
                        {ru ? 'Отозвать' : 'Bekor qilish'}
                    </button></>
                )
            )}
            {!c.revoked && open && (
                <div>
                    <label>
                        {ru ? 'Причина' : 'Sabab'}
                        <input type="text" value={reason} onChange={e => setReason(e.target.value)} />
                    </label>{' '}
                    <button type="button" className="ttp-btn ttp-btn--primary ttp-btn--inline" disabled={busy} onClick={confirm}>
                        {ru ? 'Подтвердить отзыв' : 'Bekor qilishni tasdiqlash'}
                    </button>
                    {error && <p className="ttp-error" role="alert">{error}</p>}
                </div>
            )}
        </li>
    );
};

// show: 'all' (both lists), 'defenses' or 'certificates' (one sub-tab of the Full Stack panel)
const FullStackDefenses = ({ show = 'all' }) => {
    const { request } = useHttp();
    const { lang } = useTranslation();
    const ru = lang === 'ru';
    const [defenses, setDefenses] = useState([]);
    const [certs, setCerts] = useState([]);
    const [loadError, setLoadError] = useState(false);

    const load = useCallback(async () => {
        try {
            const [d, c] = await Promise.all([
                request(`${API_URL}v1/fullstack/teacher/defenses`, 'GET', null, headers()),
                request(`${API_URL}v1/fullstack/teacher/certificates`, 'GET', null, headers()),
            ]);
            setDefenses(Array.isArray(d) ? d : []);
            setCerts(Array.isArray(c) ? c : []);
            setLoadError(false);
        } catch {
            setLoadError(true);
        }
    }, [request]);

    useEffect(() => { load(); }, [load]);

    const post = async (url, body) => {
        let ok = true;
        try {
            await request(`${API_URL}${url}`, 'POST', JSON.stringify(body), headers());
        } catch {
            ok = false;
        }
        await load();
        return ok;
    };
    const decide = (id, body) => post(`v1/fullstack/teacher/defenses/${id}/decide`, body);
    const revoke = (id, reason) => post(`v1/fullstack/certificates/${id}/revoke`, { reason });

    const open = defenses.filter(d => d.status === 'requested');

    return (
        <section className="ttp-fullstack">
            {loadError && (
                <p className="ttp-error" role="alert">
                    {ru ? 'Не удалось загрузить данные.' : "Ma'lumotlarni yuklab bo'lmadi."}
                </p>
            )}
            {show !== 'certificates' && (
                <>
                    <h3>{ru ? 'Защиты Full Stack' : 'Full Stack himoyalari'}</h3>
                    {open.length === 0 && !loadError && (
                        <p className="ttp-muted">{ru ? 'Нет ожидающих защит.' : "Kutayotgan himoyalar yo'q."}</p>
                    )}
                    {open.map(d => <DefenseCard key={d.id} d={d} ru={ru} onDecide={decide} />)}
                </>
            )}
            {show !== 'defenses' && (
                <>
                    <h4>{ru ? 'Сертификаты' : 'Sertifikatlar'}</h4>
                    {certs.length === 0 ? (
                        <p className="ttp-muted">{ru ? 'Сертификатов пока нет.' : "Hali sertifikat yo'q."}</p>
                    ) : (
                        <ul className="ttp-cert-list">{certs.map(c => <CertificateRow key={c.id} c={c} ru={ru} onRevoke={revoke} />)}</ul>
                    )}
                </>
            )}
        </section>
    );
};

export default FullStackDefenses;
