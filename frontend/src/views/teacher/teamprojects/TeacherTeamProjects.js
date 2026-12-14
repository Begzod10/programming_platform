import { useCallback, useEffect, useState } from 'react';
import ReactDOM from 'react-dom';
import { useNavigate } from 'react-router-dom';
import { API_URL, useHttp, headers } from '../../../api/search/base';
import { isStuckWithNoManualPlan } from './isStuckWithNoManualPlan';
import { archivable, projectsForTab, bulkArchiveLabel, bulkArchiveConfirm } from './archive';
import FullStackPanel from './FullStackPanel';
import { useTranslation } from '../../../i18n/useTranslation';
import { pickLang } from '../../../utils/pickLang';
import {
    CHOICES, DEFAULT_SPEC, MAX_TEAM, buildCreateBody, courseLine, disabledChoice, formErrors, isStatic, missingTech,
    normalizeSpec, txt,
} from './teamProjectForm';
import './TeacherTeamProjects.css';

// Deterministic pastel-on-dark avatar color, picked from the name so the
// same student always gets the same color across renders/reloads rather
// than a random one that would flicker on every re-render.
const AVATAR_PALETTE = [
    ['#ede9fe', '#6d28d9'], ['#fef3c7', '#b45309'], ['#dbeafe', '#1d4ed8'],
    ['#dcfce7', '#15803d'], ['#fce7f3', '#be185d'], ['#e0f2fe', '#0369a1'],
];
const avatarColors = (name) => {
    let hash = 0;
    for (let i = 0; i < name.length; i++) hash = (hash * 31 + name.charCodeAt(i)) >>> 0;
    return AVATAR_PALETTE[hash % AVATAR_PALETTE.length];
};
const initials = (name) => (name || '?').trim().split(/\s+/).slice(0, 2).map(w => w[0]).join('').toUpperCase();

const ChoiceGroup = ({ group, title, spec, setSpec, lang, withNone = false, note }) => (
    <fieldset className="ttp-tech-group">
        <legend>{title}</legend>
        {[{ value: 'auto', label: txt(lang, 'auto') },
          ...(withNone ? [{ value: 'none', label: txt(lang, 'none') }] : []),
          ...CHOICES[group].map(c => ({ ...c, label: c.labelKey ? txt(lang, c.labelKey) : c.label }))].map(c => {
            const off = disabledChoice(group, c.value, spec);
            return (
                <label key={c.value} className={`ttp-tech-option${off ? ' ttp-tech-option--off' : ''}`}>
                    <input type="radio" name={`tech-${group}`} value={c.value} disabled={off}
                           checked={spec[group] === c.value}
                           onChange={() => setSpec(normalizeSpec({ ...spec, [group]: c.value }))} />
                    {c.label}
                </label>
            );
        })}
        {note && <small className="ttp-tech-note">{note}</small>}
    </fieldset>
);

// The technology choices: frontend, backend (or none), CSS / userbot, extras. Choices that need something the
// current pick rules out are disabled (see disabledChoice); normalizeSpec drops them from the spec.
export const TechPicker = ({ spec, setSpec, lang }) => {
    const isBot = spec.backend === 'aiogram';
    return (
        <div className="ttp-tech-grid">
            <ChoiceGroup group="frontend" title={txt(lang, 'frontend')} spec={spec} setSpec={setSpec}
                         lang={lang} note={spec.frontend === 'react_ts' ? txt(lang, 'reactNote') : null} />
            <ChoiceGroup group="backend" title={txt(lang, 'backend')} spec={spec} setSpec={setSpec} lang={lang}
                         note={isStatic(spec) ? txt(lang, 'staticNote') : null} />
            {isBot
                ? <ChoiceGroup group="userbot" title={txt(lang, 'userbot')} spec={spec} setSpec={setSpec}
                               lang={lang} withNone />
                : <ChoiceGroup group="css" title={txt(lang, 'css')} spec={spec} setSpec={setSpec}
                               lang={lang} withNone />}
            <fieldset className="ttp-tech-group">
                <legend>{txt(lang, 'extras')}</legend>
                {[['docker_ci', 'docker'], ['tests', 'tests'], ['ai', 'ai']].map(([key, label]) => {
                    const off = disabledChoice(key, true, spec);
                    return (
                        <label key={key} className={`ttp-tech-option${off ? ' ttp-tech-option--off' : ''}`}>
                            <input type="checkbox" checked={!!spec[key]} disabled={off}
                                   onChange={e => setSpec(normalizeSpec({ ...spec, [key]: e.target.checked }))} />
                            {txt(lang, label)}
                        </label>
                    );
                })}
            </fieldset>
        </div>
    );
};

const CandidateDetails = ({ candidate, lang }) => {
    if (!candidate) return null;
    const rows = [
        ...candidate.finished.map(c => ({ ...c, state: txt(lang, 'finished'), mark: '✓' })),
        ...(candidate.current ? [{ ...candidate.current, state: txt(lang, 'current'), mark: '▶' }] : []),
    ];
    if (rows.length === 0) return <p className="ttp-muted">{txt(lang, 'noneFinished')}</p>;
    return (
        <table className="ttp-course-table">
            <tbody>
                {rows.map(r => (
                    <tr key={`${r.mark}${r.course_id}`}>
                        <td>{r.mark} {r.title}</td><td>{r.percent}%</td><td>{r.state}</td>
                    </tr>
                ))}
            </tbody>
        </table>
    );
};

const CreateModal = ({ onClose, onCreated }) => {
    const { request } = useHttp();
    const { lang } = useTranslation();
    const [groups, setGroups] = useState([]);
    // Students' finished / current courses, one request for the whole picker (GET /team-projects/candidates).
    const [candidates, setCandidates] = useState({});
    // groupId is a quick-select convenience only (bulk-checks a group's students); the group_id sent to the
    // backend is derived from the final selection at submit time (inferGroupId).
    const [groupId, setGroupId] = useState('');
    const [title, setTitle] = useState('');
    const [description, setDescription] = useState('');
    const [titleRu, setTitleRu] = useState('');
    const [descriptionRu, setDescriptionRu] = useState('');
    const [spec, setSpec] = useState(DEFAULT_SPEC);
    const [deadlineDays, setDeadlineDays] = useState(14);
    const [lead, setLead] = useState('');
    const [selected, setSelected] = useState({});
    const [expanded, setExpanded] = useState(null);
    const [search, setSearch] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState(null);

    useEffect(() => {
        request(`${API_URL}v1/groups/`, 'GET', null, headers())
            .then(data => setGroups(Array.isArray(data) ? data : []))
            .catch(() => {});
        request(`${API_URL}v1/team-projects/candidates`, 'GET', null, headers())
            .then(data => setCandidates(Object.fromEntries((Array.isArray(data) ? data : []).map(c => [c.student_id, c]))))
            .catch(() => {});
    }, [request]);

    const chooseGroup = (id) => {
        setGroupId(id);
        const group = groups.find(g => String(g.id) === String(id));
        if (!group) return;
        setSelected(prev => {
            const next = { ...prev };
            for (const s of group.students || []) next[s.id] = true;
            return next;
        });
    };

    const toggleStudent = (studentId) => {
        setSelected(prev => ({ ...prev, [studentId]: !prev[studentId] }));
    };

    const setGroupAll = (group, value) => {
        setSelected(prev => {
            const next = { ...prev };
            for (const s of group.students || []) next[s.id] = value;
            return next;
        });
    };

    const selectedIds = Object.keys(selected).filter(id => selected[id]).map(Number);
    const selectedCount = selectedIds.length;
    const query = search.trim().toLowerCase();
    const matches = (s) => !query || (s.full_name || s.username || '').toLowerCase().includes(query);
    const studentsById = {};
    for (const g of groups) for (const s of g.students || []) studentsById[s.id] = s;
    const missing = missingTech(spec, selectedIds, candidates);

    // The backend still needs ONE group_id (its FK): whichever of the teacher's groups has the most students
    // in common with the selection (ties: first group). Bookkeeping only, never who is on the team.
    const inferGroupId = () => {
        let bestId = null;
        let bestCount = -1;
        for (const g of groups) {
            const count = (g.students || []).filter(s => selected[s.id]).length;
            if (count > bestCount) { bestCount = count; bestId = g.id; }
        }
        return bestId;
    };

    const submit = async () => {
        const form = { title, description, titleRu, descriptionRu, deadlineDays, lead, spec };
        const problems = formErrors(form, selectedIds, lang);
        if (problems.length) { setError(problems.join('. ')); return; }
        const derivedGroupId = inferGroupId();
        if (!derivedGroupId) { setError(txt(lang, 'needGroup')); return; }
        setBusy(true);
        setError(null);
        try {
            await request(`${API_URL}v1/team-projects`, 'POST',
                JSON.stringify(buildCreateBody(form, selectedIds, derivedGroupId)), headers());
            onCreated();
            onClose();
        } catch (e) {
            // Prefer the clean backend message over useHttp's "Could not fetch <url>, status: N" wrapper.
            const backendMessage = e?.response?.data?.error?.message || e?.response?.data?.detail;
            setError(typeof backendMessage === 'string' ? backendMessage : txt(lang, 'failed'));
        } finally {
            setBusy(false);
        }
    };

    return ReactDOM.createPortal(
        <div className="ttp-overlay" onClick={onClose}>
            <div className="ttp-modal ttp-modal--wide ttp-modal--create" onClick={e => e.stopPropagation()}>
                <header className="ttp-modal-head ttp-modal-head--accent">
                    <div>
                        <h3>{txt(lang, 'title')}</h3>
                        <p className="ttp-modal-subtitle">{txt(lang, 'subtitle')}</p>
                    </div>
                    <button className="ttp-close" onClick={onClose}>✕</button>
                </header>
                <div className="ttp-modal-body">
                    <div className="ttp-form-row">
                        <label className="ttp-field">
                            <span>{txt(lang, 'name')} *</span>
                            <input value={title} maxLength={300} placeholder={txt(lang, 'namePh')}
                                   onChange={e => setTitle(e.target.value)} />
                        </label>
                        <label className="ttp-field ttp-field--sm">
                            <span>{txt(lang, 'deadline')} *</span>
                            <input type="number" min={7} max={90} value={deadlineDays}
                                   onChange={e => setDeadlineDays(e.target.value)} />
                            {Number(deadlineDays) < 10 && (
                                <small className="ttp-hint" role="note">
                                    {Number(deadlineDays) < 7 ? txt(lang, 'deadlineMin') : txt(lang, 'deadlineHint')}
                                </small>
                            )}
                        </label>
                    </div>
                    <label className="ttp-field">
                        <span>{txt(lang, 'description')} *</span>
                        <textarea className="ttp-textarea" rows={3} maxLength={4000} value={description}
                                  placeholder={txt(lang, 'descriptionPh')} onChange={e => setDescription(e.target.value)} />
                    </label>
                    <details className="ttp-ru-fields" open={!!(titleRu || descriptionRu)}>
                        <summary>{txt(lang, 'ruSection')}</summary>
                        <small className="ttp-hint">{txt(lang, 'ruHint')}</small>
                        <label className="ttp-field">
                            <span>{txt(lang, 'nameRu')}</span>
                            <input value={titleRu} maxLength={300} onChange={e => setTitleRu(e.target.value)} />
                        </label>
                        <label className="ttp-field">
                            <span>{txt(lang, 'descriptionRu')}</span>
                            <textarea className="ttp-textarea" rows={2} maxLength={4000} value={descriptionRu}
                                      onChange={e => setDescriptionRu(e.target.value)} />
                        </label>
                    </details>

                    <div className="ttp-field">
                        <span>{txt(lang, 'tech')}</span>
                        <TechPicker spec={spec} setSpec={setSpec} lang={lang} />
                        {missing.length > 0 && (
                            <div className="ttp-tech-warn" role="alert">
                                ⚠ {txt(lang, 'warnPrefix')}: <b>{missing.map(m => m.label).join(', ')}</b>. {txt(lang, 'warnTail')}
                            </div>
                        )}
                    </div>

                    {groups.length > 0 && (
                        <div className="ttp-field">
                            <div className="ttp-picker-label-row">
                                <span>{txt(lang, 'members')}</span>
                                <span className={`ttp-selected-pill${selectedCount < 2 || selectedCount > MAX_TEAM ? ' ttp-selected-pill--warn' : ''}`}>
                                    {selectedCount} {txt(lang, 'selected')}
                                </span>
                            </div>
                            <p className="ttp-picker-hint">{txt(lang, 'pickerHint')}</p>
                            <div className="ttp-form-row">
                                <select className="ttp-quick-group" value={groupId} onChange={e => chooseGroup(e.target.value)}
                                        aria-label={txt(lang, 'quickGroup')}>
                                    <option value="">{txt(lang, 'quickGroupPh')}</option>
                                    {groups.map(g => (
                                        <option key={g.id} value={g.id}>{g.name} ({g.students?.length ?? 0})</option>
                                    ))}
                                </select>
                                <input className="ttp-search" placeholder={txt(lang, 'search')} value={search}
                                       onChange={e => setSearch(e.target.value)} />
                            </div>
                            <div className="ttp-student-picker">
                                {groups.map(g => {
                                    const visible = (g.students || []).filter(matches);
                                    if (query && visible.length === 0) return null;
                                    const allChecked = (g.students || []).length > 0
                                        && (g.students || []).every(s => selected[s.id]);
                                    return (
                                        <div key={g.id} className="ttp-student-picker-group">
                                            <div className="ttp-student-picker-group-head">
                                                <span className="ttp-student-picker-group-name">{g.name}</span>
                                                {(g.students || []).length > 0 && (
                                                    <button type="button" className="ttp-select-all-btn"
                                                            onClick={() => setGroupAll(g, !allChecked)}>
                                                        {allChecked ? txt(lang, 'unselectAll') : txt(lang, 'selectAll')}
                                                    </button>
                                                )}
                                            </div>
                                            {(g.students || []).length === 0 && (
                                                <p className="ttp-muted">{txt(lang, 'noStudents')}</p>
                                            )}
                                            <div className="ttp-student-grid">
                                                {visible.map(s => {
                                                    const name = s.full_name || s.username;
                                                    const [bg, fg] = avatarColors(name);
                                                    const checked = !!selected[s.id];
                                                    const c = candidates[s.id];
                                                    const key = `${g.id}-${s.id}`;
                                                    const open = expanded === key;
                                                    return (
                                                        <div key={s.id}
                                                             className={`ttp-student-card${checked ? ' ttp-student-card--on' : ''}${open ? ' ttp-student-card--open' : ''}`}>
                                                            <label className="ttp-student-card-top">
                                                                <input type="checkbox" checked={checked}
                                                                       onChange={() => toggleStudent(s.id)} />
                                                                <span className="ttp-student-avatar" style={{ background: bg, color: fg }}>
                                                                    {initials(name)}
                                                                </span>
                                                                <span className="ttp-student-chip-name">{name}</span>
                                                                {checked && String(s.id) === String(lead) && (
                                                                    <span className="ttp-lead-mark" title={txt(lang, 'lead')}>♛</span>
                                                                )}
                                                                <span className="ttp-student-chip-check" aria-hidden="true">✓</span>
                                                            </label>
                                                            {c && (
                                                                <>
                                                                    <div className="ttp-student-now">{courseLine(c, lang)}</div>
                                                                    {c.current && (
                                                                        <div className="ttp-progress">
                                                                            <span style={{ width: `${c.current.percent}%` }} />
                                                                        </div>
                                                                    )}
                                                                    <div className="ttp-student-done">
                                                                        {c.finished.length === 0
                                                                            ? <span className="ttp-done-tag ttp-done-tag--none">{txt(lang, 'noneFinished')}</span>
                                                                            : c.finished.slice(0, 3).map(f => (
                                                                                <span key={f.course_id} className="ttp-done-tag" title={f.title}>✓ {f.title}</span>
                                                                            ))}
                                                                        {c.finished.length > 3 && <span className="ttp-done-tag">+{c.finished.length - 3}</span>}
                                                                    </div>
                                                                    <button type="button" className="ttp-details-btn" aria-expanded={open}
                                                                            onClick={() => setExpanded(open ? null : key)}>
                                                                        {open ? '▾' : '▸'} {txt(lang, 'details')}
                                                                    </button>
                                                                    {open && <CandidateDetails candidate={c} lang={lang} />}
                                                                </>
                                                            )}
                                                        </div>
                                                    );
                                                })}
                                            </div>
                                        </div>
                                    );
                                })}
                                {query && groups.every(g => (g.students || []).filter(matches).length === 0) && (
                                    <p className="ttp-muted ttp-no-results">"{search}" {txt(lang, 'nobodyFound')}</p>
                                )}
                            </div>
                        </div>
                    )}

                    {selectedCount >= 2 && (
                        <label className="ttp-field ttp-lead-field">
                            <span>{txt(lang, 'lead')}</span>
                            <select value={lead} onChange={e => setLead(e.target.value)}>
                                <option value="">{txt(lang, 'leadAuto')}</option>
                                {selectedIds.map(id => (
                                    <option key={id} value={id}>
                                        {studentsById[id]?.full_name || studentsById[id]?.username || `#${id}`}
                                    </option>
                                ))}
                            </select>
                        </label>
                    )}

                    {error && <div className="ttp-error">{error}</div>}
                </div>
                <footer className="ttp-modal-foot">
                    <span className="ttp-foot-note">{txt(lang, 'aiNote')}</span>
                    <button className="ttp-btn ttp-btn--ghost" onClick={onClose} disabled={busy}>{txt(lang, 'cancel')}</button>
                    <button className="ttp-btn ttp-btn--primary" onClick={submit} disabled={busy}>
                        {busy ? txt(lang, 'creating') : txt(lang, 'create')}
                    </button>
                </footer>
            </div>
        </div>,
        document.body,
    );
};

const STATUS_LABELS = {
    planning: 'Rejalashtirilmoqda', forming: 'Shakillanmoqda', working: 'Ishlanmoqda',
    submitted: 'Topshirilgan', reviewed: 'Baholangan', active: 'Faol',
};

const TeamCard = ({ team, onRegenerate, onOpen, showName = true, lang }) => (
    <div className="ttp-team-card" onClick={() => onOpen()}>
        <div className="ttp-team-head">
            {/* A project with only one team has nothing to distinguish it
                from — "Team 1" repeated on every single-team card's the
                only label read as noise, not information. Multi-team
                projects still need the number. */}
            {showName && <strong>{team.name}</strong>}
            <span className={`ttp-status ttp-status--${team.status}`}>
                {STATUS_LABELS[team.status] || team.status}
            </span>
        </div>
        {isStuckWithNoManualPlan(team) && (
            <div className="ttp-stuck-banner">
                <span aria-hidden="true">⚠️</span> Reja yaratilmadi — qo'lda reja tuzish kerak
            </div>
        )}
        <div className="ttp-team-badges">
            {team.theme_label && <span className="ttp-badge">{team.theme_label}</span>}
            {team.tech_stack_label && <span className="ttp-badge ttp-badge--tech">{team.tech_stack_label}</span>}
        </div>
        {team.project_title && <p className="ttp-project-title">{pickLang(team, 'project_title', lang)}</p>}
        <div className="ttp-members">
            {team.members.map(m => (
                <span key={m.student_id} className={`ttp-member${m.role === 'lead' ? ' ttp-member--lead' : ''}`}>
                    {m.full_name}{m.role === 'lead' ? ' 👑' : ''}
                </span>
            ))}
        </div>
        {team.tasks.length > 0 && (
            <ul className="ttp-tasks">
                {team.tasks.map(t => (
                    <li key={t.id}>
                        <span className={`ttp-task-dot ttp-task-dot--${t.status}`} />
                        {pickLang(t, 'title', lang)} — <em>{t.assigned_student_name}</em>
                    </li>
                ))}
            </ul>
        )}
        {team.generation_attempts < 3 && (
            <button
                className="ttp-btn ttp-btn--ghost ttp-btn--sm"
                onClick={e => { e.stopPropagation(); onRegenerate(team.id); }}
            >
                Rejani qayta yaratish ({team.generation_attempts}/3)
            </button>
        )}
    </div>
);

const TeacherTeamProjects = () => {
    const navigate = useNavigate();
    const { request } = useHttp();
    const { lang } = useTranslation();
    const [assignments, setAssignments] = useState([]);
    const [archivedList, setArchivedList] = useState([]);
    const [tab, setTab] = useState('active');
    const [archiveError, setArchiveError] = useState('');
    const [loading, setLoading] = useState(true);
    const [showCreate, setShowCreate] = useState(false);

    const reload = useCallback(async () => {
        setLoading(true);
        try {
            const [active, archived] = await Promise.all([
                request(`${API_URL}v1/team-projects`, 'GET', null, headers()),
                request(`${API_URL}v1/team-projects?archived=true`, 'GET', null, headers()),
            ]);
            setAssignments(Array.isArray(active) ? active : []);
            setArchivedList(Array.isArray(archived) ? archived : []);
        } catch {
            setAssignments([]);
            setArchivedList([]);
        } finally {
            setLoading(false);
        }
    }, [request]);

    const setArchived = async (projectIds, archive) => {
        setArchiveError('');
        try {
            for (const id of projectIds) {
                await request(`${API_URL}v1/team-projects/${id}/${archive ? 'archive' : 'unarchive'}`, 'POST', null, headers());
            }
        } catch (e) {
            setArchiveError(e?.response?.data?.error?.message || e?.response?.data?.detail
                || "Arxivlab bo'lmadi. Keyinroq qayta urinib ko'ring.");
        }
        await reload();
    };

    const archiveAllPast = () => {
        const ids = archivable(assignments).map(p => p.id);
        if (ids.length && window.confirm(bulkArchiveConfirm(ids.length))) setArchived(ids, true);
    };

    useEffect(() => { reload(); }, [reload]);

    const regenerate = async (teamId) => {
        try {
            await request(`${API_URL}v1/team-projects/teams/${teamId}/regenerate`, 'POST', null, headers());
            await reload();
        } catch {}
    };

    const shownProjects = tab === 'fullstack' ? [] : projectsForTab(assignments, archivedList, tab);

    return (
        <div className="ttp-page">
            <div className="ttp-page-head">
                <h2>Jamoaviy loyihalar</h2>
                <button className="ttp-btn ttp-btn--primary" onClick={() => setShowCreate(true)}>
                    + Yangi topshiriq
                </button>
            </div>

            <div className="ttp-tabs" role="tablist">
                <button role="tab" aria-selected={tab === 'active'} className={`ttp-tab${tab === 'active' ? ' ttp-tab--on' : ''}`}
                    onClick={() => setTab('active')}>Faol ({assignments.length})</button>
                <button role="tab" aria-selected={tab === 'archive'} className={`ttp-tab${tab === 'archive' ? ' ttp-tab--on' : ''}`}
                    onClick={() => setTab('archive')}>Arxiv ({archivedList.length})</button>
                <button role="tab" aria-selected={tab === 'fullstack'} className={`ttp-tab${tab === 'fullstack' ? ' ttp-tab--on' : ''}`}
                    onClick={() => setTab('fullstack')}>🏆 Full Stack sertifikat</button>
                {tab === 'active' && archivable(assignments).length >= 2 && (
                    <button className="ttp-btn ttp-btn--ghost ttp-tabs-bulk" onClick={archiveAllPast}>
                        {bulkArchiveLabel(archivable(assignments).length)}
                    </button>
                )}
            </div>
            {archiveError && <p className="ttp-error" role="alert">{archiveError}</p>}

            {tab === 'fullstack' && <FullStackPanel />}

            {tab !== 'fullstack' && loading && <p className="ttp-muted">Yuklanmoqda…</p>}
            {tab !== 'fullstack' && !loading && shownProjects.length === 0 && (
                <p className="ttp-muted">
                    {tab === 'archive' ? "Arxiv bo'sh." : 'Hali topshiriq yaratilmagan.'}
                </p>
            )}

            <div className="ttp-assignments-row">
                {shownProjects.map(tp => (
                    <div key={tp.id} className="ttp-assignment">
                        <div className="ttp-assignment-head">
                            <span>#{tp.id} · {STATUS_LABELS[tp.status] || tp.status}</span>
                            <span className="ttp-assignment-side">
                                <span className="ttp-muted">{tp.teams.length} ta jamoa</span>
                                {tab === 'active' && tp.can_archive && (
                                    <button className="ttp-btn ttp-btn--ghost ttp-btn--inline" onClick={() => setArchived([tp.id], true)}>
                                        Arxivlash
                                    </button>
                                )}
                                {tab === 'archive' && (
                                    <button className="ttp-btn ttp-btn--ghost ttp-btn--inline" onClick={() => setArchived([tp.id], false)}>
                                        Arxivdan chiqarish
                                    </button>
                                )}
                            </span>
                        </div>
                        <div className="ttp-team-grid">
                            {tp.teams.map(team => (
                                <TeamCard
                                    key={team.id} team={team} onRegenerate={regenerate}
                                    onOpen={() => navigate(`/teacher/team-projects/${tp.id}?team=${team.id}`)}
                                    showName={tp.teams.length > 1}
                                    lang={lang}
                                />
                            ))}
                        </div>
                    </div>
                ))}
            </div>

            {showCreate && (
                <CreateModal onClose={() => setShowCreate(false)} onCreated={reload} />
            )}
        </div>
    );
};

export default TeacherTeamProjects;
