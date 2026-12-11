import { useEffect, useState } from 'react';
import { useParams } from 'react-router-dom';
import { API_URL } from '../../../api/search/base';
import { useTranslation } from '../../../i18n/useTranslation';
import { fullStackCertPdfUrl } from '../../../components/fullstack/certPdf';
import './FullStackVerify.css';

function fmtDate(iso, ru) {
    if (!iso) return '';
    return new Date(iso).toLocaleDateString(ru ? 'ru-RU' : 'uz-UZ', {
        day: 'numeric', month: 'long', year: 'numeric',
    });
}

export default function FullStackVerify() {
    const { code } = useParams();
    const { lang } = useTranslation();
    const ru = lang === 'ru';
    const [data, setData] = useState(null);
    const [loading, setLoading] = useState(true);
    const [error, setError] = useState('');

    useEffect(() => {
        setLoading(true);
        setError('');
        fetch(`${API_URL}v1/fullstack/verify/${encodeURIComponent(code)}`)
            .then(async r => {
                if (!r.ok) throw new Error(r.status === 404 ? 'not_found' : 'fetch_failed');
                return r.json();
            })
            .then(setData)
            .catch(e => setError(e.message))
            .finally(() => setLoading(false));
    }, [code]);

    if (loading) return <div className="fsv-shell fsv-shell--state"><div className="fsv-spinner" /></div>;

    if (error === 'not_found') return (
        <div className="fsv-shell fsv-shell--state">
            <div className="fsv-empty">
                <div className="fsv-empty__title">{ru ? 'Сертификат не найден' : 'Sertifikat topilmadi'}</div>
                <div className="fsv-empty__sub">
                    {ru ? 'Проверьте правильность кода.' : "Kodning to'g'riligini tekshiring."}
                </div>
            </div>
        </div>
    );

    if (error || !data) return (
        <div className="fsv-shell fsv-shell--state">
            <div className="fsv-empty">
                <div className="fsv-empty__title">{ru ? 'Не удалось загрузить' : "Yuklab bo'lmadi"}</div>
            </div>
        </div>
    );

    return (
        <div className="fsv-shell">
            <div className="fsv-card">
                <div className="fsv-kicker">Full Stack Developer</div>
                {data.revoked && (
                    <div className="fsv-revoked" role="alert">
                        <strong>{ru ? 'Аннулирован' : 'Bekor qilingan'}</strong>
                        {data.revoked_at && <span> · {fmtDate(data.revoked_at, ru)}</span>}
                    </div>
                )}
                <h1 className="fsv-name">{data.full_name}</h1>
                <div className="fsv-meta">
                    <div>{ru ? 'Дата выдачи' : 'Berilgan sana'}: {fmtDate(data.issued_at, ru)}</div>
                    <div>{ru ? 'Преподаватель' : "O'qituvchi"}: {data.teacher_full_name}</div>
                    <div>{ru ? 'Код' : 'Kod'}: <code className="fsv-code">{data.code}</code></div>
                </div>
                <a className="fsv-pdf" href={fullStackCertPdfUrl(data.code, ru)} target="_blank" rel="noopener noreferrer">
                    ⬇ {ru ? 'Скачать PDF' : 'PDF yuklab olish'}
                </a>

                <h2 className="fsv-h2">{ru ? 'Подтверждения' : 'Isbotlar'}</h2>
                <div className="fsv-reqs">
                    {(data.evidence || []).map(req => (
                        <div key={req.key} className="fsv-req">
                            <div className="fsv-req__head">
                                <span className="fsv-req__title">{ru ? req.title_ru : req.title_uz}</span>
                                {req.progress && <span className="fsv-req__progress">{req.progress}</span>}
                            </div>
                            <ul className="fsv-ev">
                                {(req.evidence || []).map((ev, i) => (
                                    <li key={i}>
                                        <span className="fsv-ev__project">{ev.project_title}</span>
                                        {ev.task_title && (
                                            <>
                                                {' · '}
                                                {/^https?:\/\//i.test(ev.github_url || '')
                                                    ? <a href={ev.github_url} target="_blank" rel="noopener noreferrer">{ev.task_title}</a>
                                                    : <span>{ev.task_title}</span>}
                                            </>
                                        )}
                                        {ev.stack && <span className="fsv-ev__tag">{ev.stack}</span>}
                                        {ev.grade && <span className="fsv-ev__tag">{ev.grade}</span>}
                                        {ev.ai_score != null && <span className="fsv-ev__tag">{ev.ai_score}</span>}
                                        {/^https?:\/\//i.test(ev.live_url || '') && (
                                            <>
                                                {' · '}
                                                <a href={ev.live_url} target="_blank" rel="noopener noreferrer">
                                                    {ru ? 'Онлайн-приложение' : 'Jonli ilova'}
                                                </a>
                                                <span className="fsv-ev__note">
                                                    {ru ? ' (ссылка на момент выдачи)' : ' (sertifikat berilgan paytdagi havola)'}
                                                </span>
                                            </>
                                        )}
                                    </li>
                                ))}
                            </ul>
                        </div>
                    ))}
                </div>
            </div>
        </div>
    );
}
