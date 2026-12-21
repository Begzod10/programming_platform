import { useCallback, useEffect, useRef, useState } from 'react';
import { API_URL, useHttp, headers, resolveImageUrl } from '../../../api/search/base';
import { useSessionSocket } from '../../../hooks/useSessionSocket';
import AppHeader from '../../../components/appheader/AppHeader';
import { Users2, Crown, Link2, Upload, Clock, Rocket, ExternalLink, Download } from 'lucide-react';
import { useTranslation } from '../../../i18n/useTranslation';
import FullStackRoadmap from '../../../components/fullstack/FullStackRoadmap';
import { pickLang, pickLangList } from '../../../utils/pickLang';
import TeamProjectHistory from './TeamProjectHistory';
import TeamContractCard from './TeamContractCard';
import UnmetLessons from '../../../components/teamprojects/UnmetLessons';
import FormatWarnings from '../../../components/formatwarnings/FormatWarnings';
import { localizeTeamProjectError } from './teamProjectErrors';
import './StudentTeamProject.css';

// Matches the two shapes api/search/base.js's request() wrapper can reject
// with (see TeacherTeamGame.js for the same pattern elsewhere in this app).
// A 422's `detail` is an array of objects, not text — use the fallback then.
function getBackendErrorMessage(e, ru, fallback) {
    const detail = e?.response?.data?.detail;
    const msg = e?.response?.data?.error?.message || (typeof detail === 'string' ? detail : null);
    return msg ? localizeTeamProjectError(msg, ru) : fallback;
}

const STATUS_LABELS = (ru) => ({
    assigned: ru ? 'Не начато' : 'Boshlanmagan',
    submitted: ru ? 'На проверке' : 'Tekshirilmoqda',
    changes_requested: ru ? 'Нужны изменения' : "O'zgartirish kerak",
    approved: ru ? 'Подтверждено' : 'Tasdiqlandi',
    blocked: ru ? 'Просрочено' : 'Muddati o\'tgan',
    reassigned: ru ? 'Переназначено' : 'Qayta tayinlandi',
});

// Returns { text, warning } for a small proactive deadline chip, or null when
// the task is already resolved (approved/blocked already has its own status
// chip) or there's no deadline at all. Uses an hours-based cutoff instead of
// a raw day count for the near-term case: a "days left" figure computed with
// Math.ceil() turns anything under 24h into "1 day", which reads as "due
// tomorrow" even when the real deadline is later *today* — misleading about
// urgency, the opposite of the point of this chip. Also, once the deadline
// has actually passed but the backend hasn't flipped status to "blocked"
// yet, this still shows something rather than silently going blank in that
// window (the whole reason this chip exists is to be proactive, not just
// mirror the status chip after the fact).
function deadlineLabel(task, ru) {
    if (task.status === 'approved' || task.status === 'blocked') return null;
    if (!task.deadline_at) return null;
    const msLeft = new Date(task.deadline_at) - new Date();
    if (msLeft <= 0) return { text: ru ? 'Срок прошёл — сдать всё равно можно' : "Muddati o'tgan — baribir topshirish mumkin", warning: true };
    const hoursLeft = msLeft / (1000 * 60 * 60);
    if (hoursLeft < 24) return { text: ru ? 'Осталось меньше 24 часов' : '24 soatdan kam qoldi', warning: true };
    const daysLeft = Math.ceil(hoursLeft / 24);
    return { text: ru ? `Осталось ${daysLeft} дн.` : `${daysLeft} kun qoldi`, warning: daysLeft <= 2 };
}

/** The handed-in code of a task (GitHub link or ZIP) — shown to the team lead for every task (they assemble the
 *  project from these) and to a member for their own task only. Renders nothing before something was submitted. */
export const SubmittedCode = ({ task, ru }) => {
    if (!task.submission_url && !task.submission_files) return null;
    return (
        <div className="stp-code">
            <span className="stp-field-label">{ru ? 'Сданный код' : 'Topshirilgan kod'}</span>
            {task.submission_url && (
                <a className="stp-code-link" href={task.submission_url} target="_blank" rel="noopener noreferrer">
                    <ExternalLink size={13} aria-hidden="true" /> {ru ? 'Открыть на GitHub' : "GitHub'da ochish"}
                </a>
            )}
            {task.submission_files && (
                <a className="stp-code-link" href={resolveImageUrl(task.submission_files)} download>
                    <Download size={13} aria-hidden="true" /> {ru ? 'Скачать ZIP' : 'ZIP yuklab olish'}
                </a>
            )}
        </div>
    );
};

// The day the teacher closed the team, in the reader's language.
const closedDate = (iso, ru) => {
    try {
        return new Date(iso).toLocaleDateString(ru ? 'ru-RU' : 'uz-UZ');
    } catch {
        return iso;
    }
};

const TaskCard = ({ task, isMine, isLead, onSubmit, onSubmitFile, onRetryReview, submitting, retrying, lang, closed }) => {
    const ru = lang === 'ru';
    const [url, setUrl] = useState('');
    const [file, setFile] = useState(null);
    const [fileError, setFileError] = useState('');
    const feedback = task.ai_feedback;
    const deadline = deadlineLabel(task, ru);
    const checking = task.review_state === 'checking';
    const reviewFailed = task.review_state === 'failed';

    const handleFileChange = (e) => {
        const picked = e.target.files?.[0] || null;
        setFileError('');
        if (picked && picked.size > 15 * 1024 * 1024) {
            setFile(null);
            setFileError(ru ? 'Файл не должен быть больше 15 МБ' : "Fayl 15MB dan katta bo'lmasligi kerak");
            e.target.value = '';
            return;
        }
        setFile(picked);
    };

    const submit = () => {
        if (url) onSubmit(task.id, url);
        else if (file) onSubmitFile(task.id, file);
    };

    return (
        <div className={`stp-task${isMine ? ' stp-task--mine' : ''}`}>
            <div className="stp-task-head">
                <strong>{pickLang(task, 'title', lang)}</strong>
                <span className={`stp-chip stp-chip--${task.status}`}>
                    {reviewFailed
                        ? (ru ? 'Проверка не удалась' : "Tekshiruv to'xtadi")
                        : (STATUS_LABELS(ru)[task.status] || task.status)}
                </span>
            </div>
            <p className="stp-task-desc">{pickLang(task, 'description', lang)}</p>
            {task.acceptance_criteria?.length > 0 && (
                <ul className="stp-criteria">
                    {pickLangList(task, 'acceptance_criteria', lang).map((c, i) => <li key={i}>{c}</li>)}
                </ul>
            )}
            {deadline && (
                <span className={`stp-deadline${deadline.warning ? ' stp-deadline--warning' : ''}`}>
                    <Clock size={12} aria-hidden="true" /> {deadline.text}
                </span>
            )}
            {!isMine && (
                <p className="stp-muted">{ru ? 'Исполнитель:' : 'Bajaruvchi:'} {task.assigned_student_name}</p>
            )}
            {(isLead || isMine) && <SubmittedCode task={task} ru={ru} />}
            {checking && (
                <p className="stp-review-note" role="status">
                    {ru ? 'ИИ проверяет код — результат появится здесь сам.' : "AI tekshirmoqda — natija shu yerda o'zi chiqadi."}
                </p>
            )}
            {reviewFailed && (
                <div className="stp-review-failed" role="status">
                    <p>
                        {ru
                            ? 'ИИ сейчас не смог проверить работу. Попробуйте ещё раз чуть позже — учитель тоже может проверить вручную.'
                            : "AI hozir tekshira olmadi. Birozdan keyin qayta urinib ko'ring — o'qituvchi ham qo'lda tekshirishi mumkin."}
                    </p>
                    {isMine && (
                        <button
                            className="stp-btn"
                            disabled={retrying}
                            onClick={() => onRetryReview(task.id)}
                        >
                            {ru ? 'Проверить ещё раз' : 'Qayta tekshirish'}
                        </button>
                    )}
                </div>
            )}
            {isMine && task.status !== 'approved' && !closed && (
                <div className="stp-submit-row">
                    <label className="stp-field-label" htmlFor={`stp-url-${task.id}`}><Link2 size={13} /> {ru ? 'Ссылка на GitHub' : 'GitHub havolasi'}</label>
                    <input
                        id={`stp-url-${task.id}`}
                        placeholder={ru ? 'https://github.com/polzovatel/proekt' : 'https://github.com/foydalanuvchi/loyiha'}
                        value={url}
                        onChange={e => { setUrl(e.target.value); if (e.target.value) { setFile(null); setFileError(''); } }}
                    />
                    <div className="stp-submit-divider"><span>{ru ? 'или' : 'yoki'}</span></div>
                    <label className="stp-field-label" htmlFor={`stp-file-${task.id}`}><Upload size={13} /> {ru ? 'Загрузить ZIP-файл' : 'ZIP fayl yuklash'}</label>
                    <input
                        id={`stp-file-${task.id}`}
                        type="file"
                        accept=".zip"
                        onChange={e => { handleFileChange(e); if (e.target.files?.[0]) setUrl(''); }}
                    />
                    {fileError && <p className="stp-file-error">{fileError}</p>}
                    <button
                        className="stp-btn stp-btn--primary"
                        disabled={(!url && !file) || submitting || checking}
                        onClick={submit}
                    >
                        {submitting ? (ru ? 'Отправка…' : 'Yuborilmoqda…') : (ru ? 'Отправить' : 'Topshirish')}
                    </button>
                </div>
            )}
            {feedback && (
                <div className={`stp-feedback${task.status === 'approved' ? ' stp-feedback--ok' : ''}`}>
                    <strong>{task.ai_score != null ? `${task.ai_score}/100` : ''}</strong>
                    <p>{lang === 'ru' && feedback.feedback_ru ? feedback.feedback_ru : feedback.feedback}</p>
                </div>
            )}
            {feedback && (feedback.warnings || []).length > 0 && (
                <div className="stp-feedback stp-feedback--warning" role="alert"
                    aria-label={ru ? 'Предупреждение о безопасности' : 'Xavfsizlik ogohlantirishi'}>
                    <strong>⚠️ {ru ? 'Безопасность' : 'Xavfsizlik'}</strong>
                    <ul>
                        {(ru && feedback.warnings_ru?.length ? feedback.warnings_ru : feedback.warnings)
                            .map((w, i) => <li key={i}>{w}</li>)}
                    </ul>
                </div>
            )}
            {task.lead_comment && (
                <div className="stp-feedback">
                    <strong>{lang === 'ru' ? 'Комментарий учителя' : "O'qituvchi izohi"}</strong>
                    <p>{task.lead_comment}</p>
                </div>
            )}
        </div>
    );
};

const PeerRatings = ({ team, meId, onSubmit, submitting, submitted, initialRatings }) => {
    const { lang } = useTranslation();
    const ru = lang === 'ru';
    const teammates = team.members.filter(m => m.student_id !== meId);
    const [ratings, setRatings] = useState(
        () => Object.fromEntries(teammates.map(m => [
            m.student_id, initialRatings?.[m.student_id] || { score: 0, comment: '' },
        ]))
    );

    if (teammates.length === 0) return null;

    const allScored = teammates.every(m => ratings[m.student_id]?.score > 0);
    const setScore = (studentId, score) =>
        setRatings(prev => ({ ...prev, [studentId]: { ...prev[studentId], score } }));
    const setComment = (studentId, comment) =>
        setRatings(prev => ({ ...prev, [studentId]: { ...prev[studentId], comment } }));

    if (submitted) {
        return (
            <div className="stp-peer-ratings">
                <h3>{ru ? 'Оценка товарищей по команде' : 'Jamoadoshlarni baholash'}</h3>
                <p className="stp-muted">{ru ? 'Спасибо! Ваши оценки приняты.' : 'Rahmat! Baholaringiz qabul qilindi.'}</p>
            </div>
        );
    }

    return (
        <div className="stp-peer-ratings">
            <h3>{ru ? 'Оценка товарищей по команде' : 'Jamoadoshlarni baholash'}</h3>
            <p className="stp-muted">
                {ru
                    ? 'Оцените от 1 до 5, какой вклад каждый товарищ по команде внёс в проект.'
                    : "Jamoadoshlaringiz loyihaga qanchalik hissa qo'shganini 1–5 baho bilan belgilang."}
            </p>
            {teammates.map(m => (
                <div key={m.student_id} className="stp-peer-row">
                    <span className="stp-peer-name">{m.full_name}</span>
                    <div className="stp-peer-stars">
                        {[1, 2, 3, 4, 5].map(n => (
                            <button
                                key={n}
                                type="button"
                                className={`stp-star${(ratings[m.student_id]?.score || 0) >= n ? ' stp-star--on' : ''}`}
                                onClick={() => setScore(m.student_id, n)}
                                aria-label={ru ? `${n} балл.` : `${n} ball`}
                            >★</button>
                        ))}
                    </div>
                    <input
                        className="stp-peer-comment"
                        placeholder={ru ? 'Комментарий (необязательно)' : 'Izoh (ixtiyoriy)'}
                        value={ratings[m.student_id]?.comment || ''}
                        onChange={e => setComment(m.student_id, e.target.value)}
                    />
                </div>
            ))}
            <button
                className="stp-btn stp-btn--primary"
                disabled={!allScored || submitting}
                onClick={() => onSubmit(
                    teammates.map(m => ({
                        rated_student_id: m.student_id,
                        score: ratings[m.student_id].score,
                        comment: ratings[m.student_id].comment || null,
                    }))
                )}
            >
                {submitting ? (ru ? 'Отправка…' : 'Yuborilmoqda…') : (ru ? 'Отправить оценки' : 'Baholarni yuborish')}
            </button>
            {!allScored && <p className="stp-muted">{ru ? 'Перед отправкой поставьте оценку каждому участнику.' : "Yuborishdan oldin har bir a'zoga baho qo'ying."}</p>}
        </div>
    );
};

const StudentTeamProject = () => {
    const { request } = useHttp();
    const { lang } = useTranslation();
    const ru = lang === 'ru';
    const [entries, setEntries] = useState([]);
    const [selectedTeamId, setSelectedTeamId] = useState(null);
    const [loading, setLoading] = useState(true);
    const [submittingId, setSubmittingId] = useState(null);
    const [finalizing, setFinalizing] = useState(false);
    const [finalUrl, setFinalUrl] = useState('');
    // The final can be a GitHub repo or a ZIP (most beginner teams have no repo).
    const [finalMode, setFinalMode] = useState('github');
    const [finalFile, setFinalFile] = useState(null);
    const [finalFileError, setFinalFileError] = useState('');
    const [meId, setMeId] = useState(null);
    const [ratingSubmitting, setRatingSubmitting] = useState(false);
    const [ratingSubmitted, setRatingSubmitted] = useState(false);
    const [myRatings, setMyRatings] = useState({});
    const [myRatingsLoaded, setMyRatingsLoaded] = useState(false);
    const [error, setError] = useState(null);
    const [formatWarnings, setFormatWarnings] = useState([]);

    const loadedOnce = useRef(false);
    const reload = useCallback(async () => {
        // Only the first load replaces the page with a spinner — a submit or
        // finalize reloads in place so typed URLs / peer-rating stars survive.
        if (!loadedOnce.current) setLoading(true);
        setError(null);
        try {
            const data = await request(`${API_URL}v1/team-projects/my`, 'GET', null, headers());
            setEntries(Array.isArray(data) ? data : []);
        } catch (e) {
            if (!loadedOnce.current) setEntries([]);
            setError(getBackendErrorMessage(e, ru, ru ? 'Не удалось загрузить данные. Обновите страницу.' : "Ma'lumotlarni yuklab bo'lmadi. Sahifani yangilang."));
        } finally {
            loadedOnce.current = true;
            setLoading(false);
        }
    }, [request, ru]);

    useEffect(() => { reload(); }, [reload]);

    // Realtime: a teammate submitting/getting reassigned, or the team's own
    // status advancing, used to only show up after a manual reload. Merges
    // the pushed team into state rather than re-running reload() (a REST
    // round-trip) — safe to do unconditionally since child components
    // (TaskCard's typed-but-unsubmitted URL, PeerRatings' picked stars)
    // keep their own local useState across a prop update; only a
    // remount would lose it, and nothing here causes one.
    // A student can be in several groups' team projects at once (newest
    // first from /my). One is shown at a time; the switcher above the page
    // picks which. Default: the newest, as before.
    const current = entries.find(e => e.my_team?.id === selectedTeamId) || entries[0];
    const myTeamId = current?.my_team?.id;
    const handleTeamWsMessage = useCallback((msg) => {
        if (msg.type !== 'team_update' || !msg.data) return;
        setEntries(prev => prev.map(e => (e.my_team?.id === msg.data.id ? { ...e, my_team: msg.data } : e)));
    }, []);
    useSessionSocket(myTeamId, null, null, handleTeamWsMessage, 'team-projects/teams');

    // Hydrates the peer-rating form from what THIS student already
    // submitted, so a reload after rating doesn't reset to blank stars
    // with no signal ratings exist (see PeerRatings' initialRatings).
    // ratingSubmitted flips true only once every teammate is covered,
    // matching submitRatings' own all-or-nothing submit.
    // Server-computed (TeamRead.finished): final submitted, teacher closed, or deadline passed.
    const myTeamFinished = !!current?.my_team?.finished;
    useEffect(() => {
        if (!myTeamId || !myTeamFinished) return;
        let cancelled = false;
        (async () => {
            try {
                const data = await request(
                    `${API_URL}v1/team-projects/teams/${myTeamId}/peer-ratings/mine`, 'GET', null, headers(),
                );
                if (cancelled) return;
                const map = Object.fromEntries(
                    (Array.isArray(data) ? data : []).map(r => [r.rated_student_id, { score: r.score, comment: r.comment || '' }])
                );
                setMyRatings(map);
                setMyRatingsLoaded(true);
                const team = current?.my_team;
                const teammateIds = (team?.members || []).filter(m => m.student_id !== meId).map(m => m.student_id);
                if (teammateIds.length > 0 && teammateIds.every(id => map[id])) {
                    setRatingSubmitted(true);
                }
            } catch {
                // Best-effort hydration only — on failure the form just stays
                // blank/resubmittable, same as before this fix existed.
                if (!cancelled) setMyRatingsLoaded(true);
            }
        })();
        return () => { cancelled = true; };
    }, [myTeamId, myTeamFinished, meId, request]);

    useEffect(() => {
        try {
            const user = JSON.parse(localStorage.getItem('user') || sessionStorage.getItem('user') || '{}');
            setMeId(user.id ?? null);
        } catch { setMeId(null); }
    }, []);

    const submitTask = async (taskId, url) => {
        const entry = current;
        if (!entry) return;
        setSubmittingId(taskId);
        setError(null);
        try {
            await request(
                `${API_URL}v1/team-projects/teams/${entry.my_team.id}/tasks/${taskId}/submit`,
                'POST', JSON.stringify({ submission_url: url }), headers(),
            );
            await reload();
        } catch (e) {
            // 409: the teacher closed the team meanwhile — reload so the closed notice replaces the form.
            if (e?.response?.status === 409) await reload();
            setError(getBackendErrorMessage(e, ru, ru ? 'Не удалось отправить задание' : "Vazifani topshirib bo'lmadi"));
        } finally {
            setSubmittingId(null);
        }
    };

    // Two-step, mirroring the backend split (upload-zip validates+saves and
    // hands back a submission_files reference; /submit is the one place
    // that actually flips task status and triggers AI review — see
    // upload_task_zip's docstring on why that logic isn't duplicated here
    // either). A student without a GitHub repo can attach a ZIP instead.
    const submitTaskFile = async (taskId, file) => {
        const entry = current;
        if (!entry) return;
        setSubmittingId(taskId);
        setError(null);
        setFormatWarnings([]);
        try {
            const formData = new FormData();
            formData.append('file', file);
            const uploadResult = await request(
                `${API_URL}v1/team-projects/teams/${entry.my_team.id}/tasks/${taskId}/upload-zip`,
                'POST', formData,
            );
            setFormatWarnings(uploadResult?.format_warnings || []);
            await request(
                `${API_URL}v1/team-projects/teams/${entry.my_team.id}/tasks/${taskId}/submit`,
                'POST', JSON.stringify({ submission_files: uploadResult.submission_files }), headers(),
            );
            await reload();
        } catch (e) {
            // 409: the teacher closed the team meanwhile — reload so the closed notice replaces the form.
            if (e?.response?.status === 409) await reload();
            setError(getBackendErrorMessage(e, ru, ru ? 'Не удалось отправить задание' : "Vazifani topshirib bo'lmadi"));
        } finally {
            setSubmittingId(null);
        }
    };

    const [retryingId, setRetryingId] = useState(null);
    const retryReview = async (taskId) => {
        const entry = current;
        if (!entry) return;
        setRetryingId(taskId);
        setError(null);
        try {
            await request(
                `${API_URL}v1/team-projects/teams/${entry.my_team.id}/tasks/${taskId}/retry-review`,
                'POST', null, headers(),
            );
            await reload();
        } catch (e) {
            setError(getBackendErrorMessage(e, ru, ru ? 'Не удалось запустить проверку' : "Tekshiruvni boshlab bo'lmadi"));
        } finally {
            setRetryingId(null);
        }
    };

    const finalize = async (team) => {
        setFinalizing(true);
        setError(null);
        setFormatWarnings([]);
        try {
            let body;
            if (finalMode === 'zip') {
                // Two-step like submitTaskFile: final-zip validates + saves, finalize reviews.
                const formData = new FormData();
                formData.append('file', finalFile);
                const uploadResult = await request(
                    `${API_URL}v1/team-projects/teams/${team.id}/final-zip`, 'POST', formData,
                );
                setFormatWarnings(uploadResult?.format_warnings || []);
                body = { project_files: uploadResult.project_files };
            } else {
                body = { github_url: finalUrl.trim() };
            }
            await request(
                `${API_URL}v1/team-projects/teams/${team.id}/finalize`,
                'POST', JSON.stringify(body), headers(),
            );
            setFinalFile(null);
            await reload();
        } catch (e) {
            if (e?.response?.status === 409) await reload();  // closed meanwhile (or already finalized)
            setError(getBackendErrorMessage(e, ru, ru ? 'Не удалось завершить проект' : "Loyihani yakunlab bo'lmadi"));
        } finally {
            setFinalizing(false);
        }
    };

    const submitRatings = async (team, items) => {
        setRatingSubmitting(true);
        setError(null);
        try {
            await request(
                `${API_URL}v1/team-projects/teams/${team.id}/peer-ratings`,
                'POST', JSON.stringify(items), headers(),
            );
            setRatingSubmitted(true);
        } catch (e) {
            setError(getBackendErrorMessage(e, ru, ru ? 'Не удалось отправить оценки' : "Baholarni yuborib bo'lmadi"));
        } finally {
            setRatingSubmitting(false);
        }
    };

    if (loading) return (
        <div className="stp-page">
            <AppHeader />
            <div className="stp-shell">
                <div className="stp-skel-head" />
                <div className="stp-skel-grid">
                    {[0, 1, 2].map(i => <div key={i} className="stp-skel-card" style={{ animationDelay: `${i * 0.08}s` }} />)}
                </div>
            </div>
        </div>
    );
    if (entries.length === 0) {
        // A failed reload() also lands here (its catch sets entries to []) —
        // without checking `error` first, the very first load failing (the
        // single most common failure path, including the automatic
        // mount-time reload) would show the same friendly "no project yet"
        // placeholder as a genuinely empty account, silently hiding the
        // real problem instead of surfacing it via the error banner below.
        return (
            <div className="stp-page">
                <AppHeader />
                <div className="stp-shell">
                    {error
                        ? <div className="stp-error-banner" role="alert">{error}</div>
                        : (
                            <div className="stp-empty">
                                <span className="stp-empty-ico"><Users2 size={46} /></span>
                                <p className="stp-empty-title">{ru ? 'Вам ещё не назначен командный проект.' : 'Sizga hali jamoaviy loyiha topshirilmagan.'}</p>
                                <p className="stp-empty-sub">{ru ? 'Когда преподаватель сформирует команду, ваш проект появится здесь.' : "O'qituvchingiz jamoa tuzganda loyihangiz shu yerda paydo bo'ladi."}</p>
                            </div>
                        )}
                </div>
            </div>
        );
    }

    const { my_team: team, my_role: role } = current;
    const allApproved = team.tasks.length > 0 && team.tasks.every(t => t.status === 'approved');

    const initials = (n) => (n || '?').trim().split(/\s+/).map(w => w[0]).join('').slice(0, 2).toUpperCase();

    return (
        <div className="stp-page">
            <AppHeader />
            <div className="stp-shell">
            <div className="stp-pagetitle">
                <span className="stp-pagetitle-ico"><Users2 size={22} /></span>
                <span>{ru ? 'Командный проект' : 'Jamoaviy loyiha'}</span>
                <TeamProjectHistory ru={ru} />
            </div>

            {entries.length > 1 && (
                <div className="stp-switcher" role="tablist" aria-label={ru ? 'Ваши командные проекты' : 'Jamoaviy loyihalaringiz'}>
                    {entries.map(e => (
                        <button
                            key={e.my_team.id}
                            role="tab"
                            aria-selected={e.my_team.id === team.id}
                            className={`stp-switcher-tab${e.my_team.id === team.id ? ' stp-switcher-tab--active' : ''}`}
                            onClick={() => { setSelectedTeamId(e.my_team.id); setRatingSubmitted(false); setMyRatings({}); setMyRatingsLoaded(false); setFinalUrl(''); setFinalFile(null); setFinalFileError(''); }}
                        >
                            {pickLang(e.my_team, 'project_title', lang) || e.my_team.name}
                        </button>
                    ))}
                </div>
            )}

            <div className="stp-header">
                <span className="stp-header-glow" aria-hidden="true" />
                <div className="stp-header-main">
                    <h2>{team.name}</h2>
                    <div className="stp-badges">
                        {team.theme_label && <span className="stp-badge">{team.theme_label}</span>}
                        {team.tech_stack_label && <span className="stp-badge stp-badge--tech">{team.tech_stack_label}</span>}
                    </div>
                    {team.project_title && <p className="stp-project-title">{pickLang(team, 'project_title', lang)}</p>}
                    {team.project_description && <p className="stp-project-desc">{pickLang(team, 'project_description', lang)}</p>}
                </div>
            </div>

            {error && <div className="stp-error-banner" role="alert">{error}</div>}

            {team.closed_at && (
                <p className="stp-closed-notice" role="status">
                    {ru
                        ? `Команда закрыта учителем (${closedDate(team.closed_at, ru)}) — сдача закрыта. Ваши одобренные задачи уровня Advanced с оценкой 85+ засчитываются в сертификат.`
                        : `Jamoa o'qituvchi tomonidan yopilgan (${closedDate(team.closed_at, ru)}) — topshirish yopiq. Advanced darajadagi, 85+ ball bilan tasdiqlangan vazifalaringiz sertifikatga hisoblanadi.`}
                </p>
            )}

            <TeamContractCard contract={team.shared_contract} ru={ru} />
            <UnmetLessons lessons={team.unmet_lessons} ru={ru} audience="student" />

            <div className="stp-members">
                {team.members.map(m => (
                    <span key={m.student_id} className={`stp-member${m.role === 'lead' ? ' stp-member--lead' : ''}`}>
                        <span className="stp-member-av">{initials(m.full_name)}</span>
                        {m.full_name}
                        {m.role === 'lead' && (
                            <>
                                <span aria-hidden="true"><Crown size={14} className="stp-crown" /></span>
                                <span className="stp-sr-only">{ru ? ' (глава команды)' : " (jamoa boshlig'i)"}</span>
                            </>
                        )}
                    </span>
                ))}
            </div>

            {team.tasks.length > 0 && (() => {
                const total = team.tasks.length;
                const approvedCount = team.tasks.filter(t => t.status === 'approved').length;
                const pct = Math.round((approvedCount / total) * 100);
                return (
                    <div className="stp-progress">
                        <div
                            className="stp-progress-bar"
                            role="progressbar"
                            aria-valuenow={approvedCount}
                            aria-valuemin={0}
                            aria-valuemax={total}
                            aria-label={ru ? 'Выполнение заданий' : 'Vazifalar bajarilishi'}
                        >
                            <div className="stp-progress-fill" style={{ width: `${pct}%` }} />
                        </div>
                        <span className="stp-progress-label">{ru ? `Подтверждено заданий: ${approvedCount}/${total}` : `${approvedCount}/${total} vazifa tasdiqlandi`}</span>
                    </div>
                );
            })()}

            {team.tasks.length === 0 && (
                team.status === 'forming' && team.generation_attempts >= 3 ? (
                    <p className="stp-muted stp-muted--error">
                        {ru
                            ? 'Не удалось автоматически создать план проекта. Сообщите об этом своему учителю.'
                            : "Loyiha rejasini avtomatik yaratib bo'lmadi. Iltimos, o'qituvchingizga xabar bering."}
                    </p>
                ) : (
                    <p className="stp-muted">
                        {ru
                            ? 'План проекта ещё готовится — подождите или дождитесь, пока учитель его создаст…'
                            : "Loyiha rejasi tayyorlanmoqda yoki o'qituvchi tomonidan yaratilishi kutilmoqda…"}
                    </p>
                )
            )}

            <FormatWarnings warnings={formatWarnings} ru={ru} />
            <div className="stp-tasks-grid">
                {team.tasks.map(task => (
                    <TaskCard
                        key={task.id}
                        task={task}
                        isMine={task.assigned_student_id === meId}
                        isLead={role === 'lead'}
                        submitting={submittingId === task.id}
                        retrying={retryingId === task.id}
                        onSubmit={submitTask}
                        onSubmitFile={submitTaskFile}
                        onRetryReview={retryReview}
                        lang={lang}
                        closed={!!team.closed_at}
                    />
                ))}
            </div>

            {team.can_refinalize && (
                <p className="stp-muted">
                    {ru ? 'Финальный проект не прошёл проверку' : "Yakuniy loyiha tekshiruvdan o'tmadi"}
                    {team.final_score != null && ` (${ru ? 'оценка ИИ' : 'AI bahosi'}: ${team.final_score}/100)`}
                    {': '}
                    {team.final_feedback || (ru ? 'репозиторий недоступен.' : 'repozitoriy ochilmadi.')}
                    {role === 'lead' && (ru ? ' Исправьте и отправьте ещё раз.' : " Tuzatib, qayta topshiring.")}
                </p>
            )}

            {role === 'lead' && !team.closed_at && ((team.status !== 'submitted' && team.status !== 'reviewed') || team.can_refinalize) && (
                <div className="stp-finalize">
                    <div className="stp-final-mode" role="radiogroup" aria-label={ru ? 'Как сдать финальный проект' : 'Yakuniy loyihani qanday topshirish'}>
                        {[['github', ru ? 'Ссылка на GitHub' : 'GitHub havolasi', Link2],
                          ['zip', ru ? 'ZIP-файл' : 'ZIP fayl', Upload]].map(([mode, label, Icon]) => (
                            <button
                                key={mode}
                                type="button"
                                role="radio"
                                aria-checked={finalMode === mode}
                                className={`stp-final-mode-btn${finalMode === mode ? ' stp-final-mode-btn--active' : ''}`}
                                onClick={() => setFinalMode(mode)}
                            >
                                <Icon size={14} aria-hidden="true" /> {label}
                            </button>
                        ))}
                    </div>
                    {finalMode === 'github' ? (
                        <div key="final-github" className="stp-submit-row" style={{ width: '100%' }}>
                            <label className="stp-field-label" htmlFor="stp-final-url"><Link2 size={13} /> {ru ? 'Ссылка на GitHub итогового проекта' : "Yakuniy loyiha GitHub havolasi"}</label>
                            <input
                                id="stp-final-url"
                                placeholder={ru ? 'https://github.com/polzovatel/proekt' : 'https://github.com/foydalanuvchi/loyiha'}
                                value={finalUrl}
                                onChange={e => setFinalUrl(e.target.value)}
                            />
                        </div>
                    ) : (
                        <div key="final-zip" className="stp-submit-row" style={{ width: '100%' }}>
                            <label className="stp-field-label" htmlFor="stp-final-file"><Upload size={13} /> {ru ? 'ZIP-файл итогового проекта' : 'Yakuniy loyiha ZIP fayli'}</label>
                            <input
                                id="stp-final-file"
                                type="file"
                                accept=".zip"
                                onChange={e => {
                                    const picked = e.target.files?.[0] || null;
                                    setFinalFileError('');
                                    if (picked && picked.size > 15 * 1024 * 1024) {
                                        setFinalFile(null);
                                        setFinalFileError(ru ? 'Файл не должен быть больше 15 МБ' : "Fayl 15MB dan katta bo'lmasligi kerak");
                                        e.target.value = '';
                                        return;
                                    }
                                    setFinalFile(picked);
                                }}
                            />
                            {finalFileError && <p className="stp-file-error">{finalFileError}</p>}
                            <p className="stp-muted">{ru ? 'Весь проект одним ZIP-архивом (.html, .css, .js…), до 15 МБ.' : "Butun loyiha bitta ZIP arxivda (.html, .css, .js…), 15MB gacha."}</p>
                        </div>
                    )}
                    <button
                        className="stp-btn stp-btn--primary stp-btn--finalize"
                        disabled={!allApproved || finalizing || (finalMode === 'zip'
                            ? !finalFile
                            : !/^https?:\/\//i.test(finalUrl.trim()))}
                        onClick={() => finalize(team)}
                    >
                        <Rocket size={16} /> {finalizing ? (ru ? 'Отправка…' : 'Yuborilmoqda…') : (ru ? 'Отправить финальный проект' : "Yakuniy loyihani topshirish")}
                    </button>
                    {!allApproved && <p className="stp-muted">{ru ? 'Завершить можно после того, как все задания будут подтверждены.' : 'Barcha vazifalar tasdiqlangach yakunlashingiz mumkin.'}</p>}
                </div>
            )}

            {role === 'lead' && !team.can_refinalize && (team.status === 'submitted' || team.status === 'reviewed') && (
                <p className="stp-muted">{ru ? 'Проект уже отправлен как финальный.' : 'Loyiha allaqachon yakuniy topshirildi.'}</p>
            )}

            {team.finished && (
                <PeerRatings
                    key={myRatingsLoaded ? 'hydrated' : 'loading'}
                    team={team}
                    meId={meId}
                    submitting={ratingSubmitting}
                    submitted={ratingSubmitted}
                    initialRatings={myRatings}
                    onSubmit={items => submitRatings(team, items)}
                />
            )}

            <FullStackRoadmap />
            </div>
        </div>
    );
};

export default StudentTeamProject;
