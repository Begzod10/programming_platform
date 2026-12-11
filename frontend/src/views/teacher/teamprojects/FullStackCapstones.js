import React, { useCallback, useEffect, useState } from 'react';
import { API_URL, useHttp, headers } from '../../../api/search/base';
import { useTranslation } from '../../../i18n/useTranslation';
import './TeacherTeamProjects.css';

// Teacher: solo capstones of own students — approve / reject topics, reopen attempts.
const BASE = `${API_URL}v1/fullstack/teacher/capstones`;
const isHttp = (u) => /^https?:\/\//i.test(u || '');

export const capstoneLabel = (c, ru) => {
    if (!c) return '—';
    if (c.topic_status === 'proposed') return ru ? 'тема ждёт' : 'mavzu kutilmoqda';
    if (c.topic_status === 'rejected') return ru ? 'тема отклонена' : 'mavzu rad etilgan';
    if (c.status === 'passed') return `${c.ai_score} ✓`;
    if (c.status === 'checking') return ru ? 'проверяется' : 'tekshirilmoqda';
    if (c.status === 'failed') return `${c.ai_score ?? 0} ✗ ${c.attempts}/${c.max_attempts}`;
    return ru ? 'тема одобрена' : 'mavzu tasdiqlangan';
};

const Row = ({ c, ru, onPost }) => {
    const [rejecting, setRejecting] = useState(false);
    const [note, setNote] = useState('');
    const [error, setError] = useState('');
    const [busy, setBusy] = useState(false);

    const act = async (url, body) => {
        setBusy(true);
        setError('');
        const ok = await onPost(url, body);
        if (!ok) setError(ru ? 'Не удалось сохранить.' : "Saqlab bo'lmadi.");
        setBusy(false);
        return ok;
    };
    const reject = async () => {
        if (!note.trim()) {
            setError(ru ? 'Укажите причину отказа.' : 'Rad etish sababini yozing.');
            return;
        }
        if (await act(`${BASE}/${c.id}/topic`, { decision: 'reject', note: note.trim() })) setRejecting(false);
    };

    return (
        <tr>
            <td><strong>{c.student_full_name}</strong></td>
            <td>
                {c.title}
                <div className="ttp-muted">{c.description}</div>
                {(isHttp(c.repo_url) || isHttp(c.live_url)) && (
                    <div className="ttp-muted">
                        {isHttp(c.repo_url) && <a href={c.repo_url} target="_blank" rel="noopener noreferrer">GitHub</a>}
                        {isHttp(c.live_url) && <>{' · '}<a href={c.live_url} target="_blank" rel="noopener noreferrer">{ru ? 'онлайн' : 'jonli'}</a></>}
                    </div>
                )}
            </td>
            <td className="fsrt-nowrap">{capstoneLabel(c, ru)}</td>
            <td>
                {c.topic_status === 'proposed' && !rejecting && (
                    <>
                        <button type="button" className="ttp-btn ttp-btn--primary ttp-btn--inline" disabled={busy}
                            onClick={() => act(`${BASE}/${c.id}/topic`, { decision: 'approve' })}>
                            {ru ? 'Одобрить' : 'Tasdiqlash'}
                        </button>{' '}
                        <button type="button" className="ttp-btn ttp-btn--ghost ttp-btn--inline" disabled={busy}
                            onClick={() => setRejecting(true)}>
                            {ru ? 'Отклонить' : 'Rad etish'}
                        </button>
                    </>
                )}
                {rejecting && (
                    <div>
                        <input type="text" aria-label={ru ? 'Причина' : 'Sabab'} value={note}
                            placeholder={ru ? 'Причина' : 'Sabab'} onChange={e => setNote(e.target.value)} />{' '}
                        <button type="button" className="ttp-btn ttp-btn--primary ttp-btn--inline" disabled={busy} onClick={reject}>
                            {ru ? 'Подтвердить отказ' : 'Rad etishni tasdiqlash'}
                        </button>
                    </div>
                )}
                {c.topic_status === 'approved' && c.status !== 'passed' && c.attempts >= c.max_attempts && (
                    <button type="button" className="ttp-btn ttp-btn--ghost ttp-btn--inline" disabled={busy}
                        onClick={() => act(`${BASE}/${c.id}/reset-attempts`, {})}>
                        {ru ? 'Открыть попытки' : 'Urinishlarni ochish'}
                    </button>
                )}
                {error && <p className="ttp-error" role="alert">{error}</p>}
            </td>
        </tr>
    );
};

const FullStackCapstones = () => {
    const { request } = useHttp();
    const { lang } = useTranslation();
    const ru = lang === 'ru';
    const [items, setItems] = useState(null);
    const [loadError, setLoadError] = useState(false);

    const load = useCallback(async () => {
        try {
            const res = await request(BASE, 'GET', null, headers());
            setItems(Array.isArray(res) ? res : []);
            setLoadError(false);
        } catch {
            setLoadError(true);
        }
    }, [request]);

    useEffect(() => { load(); }, [load]);

    const post = async (url, body) => {
        let ok = true;
        try {
            await request(url, 'POST', JSON.stringify(body), headers());
        } catch {
            ok = false;
        }
        await load();
        return ok;
    };

    const waiting = (items || []).filter(c => c.topic_status === 'proposed').length;
    return (
        <section className="ttp-fullstack">
            <h3>
                {ru ? 'Capstone: темы и сдачи' : 'Capstone: mavzular va topshiriqlar'}
                {waiting > 0 && <span className="ttp-muted"> · {waiting} {ru ? 'ждут решения' : 'ta kutmoqda'}</span>}
            </h3>
            {loadError && <p className="ttp-error" role="alert">{ru ? 'Не удалось загрузить данные.' : "Ma'lumotlarni yuklab bo'lmadi."}</p>}
            {items && items.length === 0 && (
                <p className="ttp-muted">{ru ? 'Студенты ещё не предложили темы.' : "Talabalar hali mavzu taklif qilmagan."}</p>
            )}
            {items && items.length > 0 && (
                <table className="fsrt-table">
                    <thead>
                        <tr>
                            <th>{ru ? 'Студент' : 'Talaba'}</th>
                            <th>{ru ? 'Тема' : 'Mavzu'}</th>
                            <th>{ru ? 'Статус' : 'Holat'}</th>
                            <th />
                        </tr>
                    </thead>
                    <tbody>{items.map(c => <Row key={c.id} c={c} ru={ru} onPost={post} />)}</tbody>
                </table>
            )}
        </section>
    );
};

export default FullStackCapstones;
