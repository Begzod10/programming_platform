import React, { useCallback, useEffect, useState } from 'react';
import './TeacherSummative.css';
import { API_URL, useHttp, headers } from '../../../api/search/base';

// (The earlier teacher-built test editor lived here; see git history before 2026-12.)

const KIND_LABEL = { summative_1: 'Summativ 1', summative_2: 'Summativ 2', final: 'Yakuniy' };
const STATE_LABEL = {
    upcoming: 'Hali ochilmagan', open: 'Ochiq (topshirmagan)', in_progress: 'Yechmoqda',
    reopened: 'Qayta ochilgan', none: '—',
};
const dayMonth = (iso) => { const [, m, d] = String(iso || '').split('-'); return d && m ? `${d.slice(0, 2)}.${m}` : ''; };
const errText = (e, fallback) => (e?.message || '').split(': ').pop() || fallback;

function cellText(t) {
    if (t.state === 'done') return `${t.score}%`;
    if (t.state === 'missed') return '0 (topshirmagan)';
    if (t.state === 'reopened' && t.score !== null && t.score !== undefined) return `${t.score}% · qayta ochilgan`;
    return STATE_LABEL[t.state] || t.state;
}

/** /teacher/summative — the teacher's Turon students per group with the
 * current quarter's Summativ 1 / Summativ 2 / Yakuniy status, and a
 * "Qayta ochish" button that gives one student one more attempt. */
export default function TeacherSummative() {
    const { request } = useHttp();
    const [data, setData] = useState(null);
    const [msg, setMsg] = useState('');
    const [busyKey, setBusyKey] = useState('');

    const load = useCallback(() => {
        request(`${API_URL}v1/summative/teacher/overview`, 'GET', null, headers())
            .then(setData)
            .catch((e) => setMsg(errText(e, "Ma'lumot yuklanmadi")));
    }, [request]);

    useEffect(() => { load(); }, [load]);

    const reopen = async (student, kind) => {
        const key = `${student.id}-${kind}`;
        setBusyKey(key);
        setMsg('');
        try {
            await request(`${API_URL}v1/summative/teacher/reopen`, 'POST',
                JSON.stringify({ student_id: student.id, kind, quarter_key: data.quarter.key }),
                { ...headers(), 'Content-Type': 'application/json' });
            setMsg(`${student.name}: «${KIND_LABEL[kind]}» qayta ochildi (${data.reopen_days || 7} kun).`);
            load();
        } catch (e) {
            setMsg(errText(e, 'Xatolik yuz berdi'));
        } finally {
            setBusyKey('');
        }
    };

    if (!data) {
        return <div className="ts-page"><h1>Summativ testlar</h1>{msg ? <p className="ts-msg">{msg}</p> : <p>Yuklanmoqda…</p>}</div>;
    }

    const kinds = data.kinds || ['summative_1', 'summative_2', 'final'];
    const anyTest = data.groups[0]?.students[0]?.tests || {};

    return (
        <div className="ts-page">
            <h1>Summativ testlar — {data.quarter.number}-chorak</h1>
            <p className="ts-sub">
                Faqat Turon o'quvchilari. Har test belgilangan 7 kun ichida bir marta topshiriladi; topshirilmasa 0 ball.
                «Qayta ochish» o'quvchiga yana bitta urinish beradi ({data.reopen_days || 7} kun ichida).
            </p>
            <div className="ts-dates">
                {kinds.map((k) => anyTest[k] && (
                    <span key={k}><b>{KIND_LABEL[k]}:</b> {dayMonth(anyTest[k].start)} – {dayMonth(anyTest[k].end)}</span>
                ))}
            </div>
            {msg && <p className="ts-msg">{msg}</p>}
            {data.groups.length === 0 && <p>Guruhlaringizda Turon o'quvchilari yo'q.</p>}
            {data.groups.map((g) => (
                <div key={g.id} className="ts-group">
                    <h2>{g.name}</h2>
                    <table className="ts-table">
                        <thead>
                            <tr>
                                <th>O'quvchi</th>
                                {kinds.map((k) => <th key={k}>{KIND_LABEL[k]}</th>)}
                            </tr>
                        </thead>
                        <tbody>
                            {g.students.map((s) => (
                                <tr key={s.id} data-testid={`ts-row-${s.id}`}>
                                    <td>{s.name}</td>
                                    {kinds.map((k) => {
                                        const t = s.tests[k];
                                        return (
                                            <td key={k} className={`ts-cell is-${t.state}`}>
                                                <span>{cellText(t)}</span>
                                                {t.can_reopen && (
                                                    <button
                                                        className="ts-reopen"
                                                        disabled={busyKey === `${s.id}-${k}`}
                                                        onClick={() => reopen(s, k)}
                                                    >
                                                        Qayta ochish
                                                    </button>
                                                )}
                                            </td>
                                        );
                                    })}
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            ))}
        </div>
    );
}
