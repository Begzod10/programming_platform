import React, { useEffect, useState } from 'react';
import { API_URL, headers } from '../../api/search/base';
import { fullStackCertPdfUrl } from './certPdf';
import './FullStackDashboardCard.css';

// Student dashboard: overall Full Stack certificate stats (GET /fullstack/me, same numbers as the teacher rating).
// Hidden for a student with no team project, no capstone and no certificate.
const RING = 2 * Math.PI * 48;

const capstoneText = (c, ru) => {
    if (c.status === 'passed') return [`${c.ai_score} ✓`, 'fsd-ok'];
    if (c.status === 'checking') return [ru ? 'проверяется' : 'tekshirilmoqda', 'fsd-wait'];
    if (c.status === 'failed') return [`${c.ai_score ?? 0} ✗ · ${c.attempts}/${c.max_attempts}`, 'fsd-no'];
    if (c.topic_status === 'approved') return [ru ? 'тема одобрена' : 'mavzu tasdiqlangan', 'fsd-wait'];
    if (c.topic_status === 'rejected') return [ru ? 'тема отклонена' : 'mavzu rad etilgan', 'fsd-no'];
    return [ru ? 'тема на рассмотрении' : 'mavzu kutilmoqda', 'fsd-wait'];
};

export default function FullStackDashboardCard({ ru }) {
    const [data, setData] = useState(null);

    useEffect(() => {
        let cancelled = false;
        fetch(`${API_URL}v1/fullstack/me`, { headers: headers() })
            .then(r => (r.ok ? r.json() : null))
            .then(d => { if (!cancelled) setData(d); })
            .catch(() => {});
        return () => { cancelled = true; };
    }, []);

    const st = data?.stats;
    if (!data || !st) return null;
    const cert = data.certificate;
    if (!cert && !st.capstone && !(st.projects?.joined > 0)) return null;

    const auto = (data.requirements || []).filter(r => !r.locked && !r.teacher_check);
    const done = auto.filter(r => r.done).length;
    const pct = auto.length ? done / auto.length : 0;
    const stacks = (data.requirements || []).find(r => r.key === 'stacks');
    const p = st.projects || {};
    const next = st.next_step;
    const cap = st.capstone;

    return (
        <section className="db-card fsd db-rise" aria-label="Full Stack">
            <div className="fsd-head">
                <span className="fsd-title">🏆 {ru ? 'Сертификат Full Stack' : 'Full Stack sertifikati'}</span>
                <a className="fsd-link" href="/student/team-projects">{ru ? 'Дорожная карта →' : "Yo'l xaritasi →"}</a>
            </div>
            <div className="fsd-body">
                <div className="fsd-ring" data-testid="fsd-ring">
                    <svg viewBox="0 0 110 110" aria-hidden="true">
                        <circle cx="55" cy="55" r="48" className="fsd-ring-bg" />
                        <circle cx="55" cy="55" r="48" className="fsd-ring-fg"
                            strokeDasharray={RING} strokeDashoffset={RING * (1 - pct)} />
                    </svg>
                    <div className="fsd-ring-text">
                        <b>{done}/{auto.length}</b>
                        <small>{ru ? 'требований' : 'talab'}</small>
                    </div>
                </div>
                <div className="fsd-main">
                    <div className="fsd-stats">
                        <div className="fsd-stat">
                            <b>{p.joined || 0} / {p.submitted || 0} / {p.accepted || 0}</b>
                            <small>{ru ? 'проекты: вступил / сдал / принят' : "loyihalar: qo'shilgan / topshirgan / qabul"}</small>
                        </div>
                        <div className="fsd-stat"><b>{st.qualifying || 0}</b><small>Advanced 85+</small></div>
                        <div className="fsd-stat"><b>{st.avg_score ?? '—'}</b><small>{ru ? 'средний балл AI' : "o'rtacha AI ball"}</small></div>
                        <div className="fsd-stat" data-testid="fsd-stacks">
                            <b>{stacks?.progress || '—'}</b><small>{ru ? 'backend-стеки' : 'backend steklar'}</small>
                        </div>
                    </div>
                    {cert ? (
                        <div className="fsd-cert">
                            <a className="fsd-btn" href={`/verify/${cert.code}`}>
                                🎓 {ru ? 'Сертификат' : 'Sertifikat'} {cert.code}{cert.revoked ? (ru ? ' (отозван)' : ' (bekor qilingan)') : ''}
                            </a>
                            {!cert.revoked && (
                                <a className="fsd-btn" href={fullStackCertPdfUrl(cert.code, ru)} target="_blank" rel="noopener noreferrer">
                                    ⬇ PDF
                                </a>
                            )}
                        </div>
                    ) : next && (
                        <div className="fsd-next">
                            ➡ <b>{ru ? 'Следующий шаг: ' : 'Keyingi qadam: '}</b>
                            {ru ? next.title_ru : next.title_uz}{next.progress ? ` — ${next.progress}` : ''}
                        </div>
                    )}
                    {cap && (
                        <div className="fsd-cap">
                            Capstone: «{cap.title}»{' '}
                            <span className={`fsd-badge ${capstoneText(cap, ru)[1]}`}>{capstoneText(cap, ru)[0]}</span>
                        </div>
                    )}
                </div>
            </div>
        </section>
    );
}
