import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { API_URL, useHttp, headers } from '../../../api/search/base';
import { useTranslation } from '../../../i18n/useTranslation';
import FullStackRoadmap from '../../../components/fullstack/FullStackRoadmap';
import { capstoneLabel } from './FullStackCapstones';
import './FullStackRating.css';

// Teacher view: own students ranked by how close they are to the Full Stack certificate.
const SORTS = [
    ['done', 'Talablar', 'Требования'],
    ['qualifying', 'Advanced 85+', 'Advanced 85+'],
    ['avg', "O'rtacha ball", 'Средний балл'],
    ['accepted', 'Qabul qilingan loyihalar', 'Принятые проекты'],
    ['name', 'Ism', 'Имя'],
];

const byName = (a, b) => a.full_name.localeCompare(b.full_name);
const desc = (f) => (a, b) => (f(b) - f(a)) || byName(a, b);
const SORTERS = {
    done: (a, b) => (b.done - a.done) || (b.qualifying - a.qualifying) || ((b.avg_score ?? -1) - (a.avg_score ?? -1)) || byName(a, b),
    qualifying: desc(r => r.qualifying),
    avg: desc(r => r.avg_score ?? -1),
    accepted: desc(r => r.projects.accepted),
    name: byName,
};

const Chip = ({ r, ru }) => {
    const title = ru ? r.title_ru : r.title_uz;
    const state = r.done ? 'd' : r.teacher_check ? 't' : 'n';
    const hint = r.done ? `${title} ✓` : r.teacher_check ? `${title} — ${ru ? 'на защите' : 'himoyada'}` : `${title}: ${r.progress}`;
    return <i className={`fsrt-chip fsrt-chip-${state}`} title={hint} />;
};

const FullStackRating = () => {
    const { request } = useHttp();
    const { lang } = useTranslation();
    const ru = lang === 'ru';
    const [data, setData] = useState(null);
    const [error, setError] = useState(false);
    const [groupId, setGroupId] = useState('');
    const [onlyTeam, setOnlyTeam] = useState(true);
    const [search, setSearch] = useState('');
    const [sort, setSort] = useState('done');
    const [openId, setOpenId] = useState(null);

    const load = useCallback(async (refresh = false) => {
        const qs = [groupId && `group_id=${groupId}`, refresh && 'refresh=1'].filter(Boolean).join('&');
        try {
            const res = await request(`${API_URL}v1/fullstack/teacher/rating${qs ? `?${qs}` : ''}`, 'GET', null, headers());
            setData(res);
            setError(false);
        } catch {
            setError(true);
        }
    }, [request, groupId]);

    useEffect(() => { load(); }, [load]);

    const rows = useMemo(() => {
        const q = search.trim().toLowerCase();
        return (data?.students || [])
            .filter(s => !onlyTeam || s.projects.joined > 0)
            .filter(s => !q || s.full_name.toLowerCase().includes(q))
            .slice()
            .sort(SORTERS[sort]);
    }, [data, onlyTeam, search, sort]);

    const all = data?.students || [];
    const total = all[0]?.total ?? 0;
    const kpis = [
        [all.filter(s => s.projects.joined > 0).length, ru ? 'в командных проектах' : 'jamoaviy loyihada'],
        [all.filter(s => total && s.done * 2 >= total).length, ru ? 'выполнили половину и больше' : 'yarmidan ko\'pini bajargan'],
        [all.filter(s => total && s.done === total).length, ru ? 'готовы к защите' : 'himoyaga tayyor'],
        [all.filter(s => s.certificate && !s.certificate.revoked).length, ru ? 'сертификатов' : 'sertifikat berilgan'],
    ];

    return (
        <section className="fsrt">
            {error && (
                <p className="ttp-error" role="alert">{ru ? 'Не удалось загрузить рейтинг.' : "Reytingni yuklab bo'lmadi."}</p>
            )}
            <div className="fsrt-kpis">
                {kpis.map(([n, label]) => (
                    <div key={label} className="fsrt-kpi"><b>{n}</b><span>{label}</span></div>
                ))}
            </div>
            <div className="fsrt-filters">
                <label>
                    {ru ? 'Группа' : 'Guruh'}
                    <select aria-label="Guruh" value={groupId} onChange={e => setGroupId(e.target.value)}>
                        <option value="">{ru ? 'Все' : 'Hammasi'}</option>
                        {(data?.groups || []).map(g => <option key={g.id} value={g.id}>{g.name}</option>)}
                    </select>
                </label>
                <label>
                    {ru ? 'Сортировка' : 'Saralash'}
                    <select aria-label="Saralash" value={sort} onChange={e => setSort(e.target.value)}>
                        {SORTS.map(([k, uz, r]) => <option key={k} value={k}>{ru ? r : uz}</option>)}
                    </select>
                </label>
                <input type="search" placeholder={ru ? 'Имя' : 'Ism'} value={search} onChange={e => setSearch(e.target.value)} />
                <label className="fsrt-check">
                    <input type="checkbox" checked={onlyTeam} onChange={e => setOnlyTeam(e.target.checked)} />
                    {ru ? 'Только в командных проектах' : 'Faqat jamoaviy loyihadagilar'}
                </label>
                <button type="button" className="ttp-btn ttp-btn--ghost ttp-btn--inline" onClick={() => load(true)}>
                    ↻ {ru ? 'Обновить' : 'Yangilash'}
                </button>
            </div>

            {data && rows.length === 0 && (
                <p className="ttp-muted">{ru ? 'Нет студентов.' : "Talabalar yo'q."}</p>
            )}
            {rows.length > 0 && (
                <div className="fsrt-table-wrap">
                    <table className="fsrt-table">
                        <thead>
                            <tr>
                                <th>#</th>
                                <th>{ru ? 'Студент' : 'Talaba'}</th>
                                <th>{ru ? 'Требования' : 'Talablar'}</th>
                                <th>{ru ? 'Все требования' : 'Hamma talablar'}</th>
                                <th title={ru ? 'вступил / сдал / принят финал' : "qo'shilgan / topshirgan / final qabul"}>
                                    {ru ? 'Проекты' : 'Loyihalar'}
                                    <small>{ru ? 'вступил / сдал / принят' : "qo'shilgan / topshirgan / qabul"}</small>
                                </th>
                                <th>Advanced 85+</th>
                                <th>{ru ? 'Средний балл' : "O'rtacha ball"}</th>
                                <th>Capstone</th>
                                <th>{ru ? 'Следующий шаг' : 'Keyingi qadam'}</th>
                            </tr>
                        </thead>
                        <tbody>
                            {rows.map((s, i) => (
                                <tr key={s.student_id} className={openId === s.student_id ? 'fsrt-on' : ''}
                                    onClick={() => setOpenId(s.student_id)}>
                                    <td>{i + 1}</td>
                                    <td>
                                        <button type="button" className="fsrt-name" data-testid="fsrt-name">{s.full_name}</button>
                                        <div className="ttp-muted fsrt-sub">
                                            {s.groups.join(', ')}
                                            {s.certificate && <> · 🎓 <code>{s.certificate.code}</code>{s.certificate.revoked ? (ru ? ' (отозван)' : ' (bekor)') : ''}</>}
                                            {s.open_defense && <> · {ru ? 'ждёт защиты' : 'himoya kutilmoqda'}</>}
                                        </div>
                                    </td>
                                    <td className="fsrt-nowrap">
                                        <span className="fsrt-bar"><i style={{ width: `${s.total ? Math.round(100 * s.done / s.total) : 0}%` }} /></span>
                                        {s.done}/{s.total}
                                    </td>
                                    <td className="fsrt-chips">{s.requirements.map(r => <Chip key={r.key} r={r} ru={ru} />)}</td>
                                    <td className="fsrt-nowrap">{s.projects.joined} / {s.projects.submitted} / {s.projects.accepted}</td>
                                    <td>{s.qualifying}</td>
                                    <td>{s.avg_score ?? '—'}</td>
                                    <td className="fsrt-nowrap" data-testid="fsrt-capstone">{capstoneLabel(s.capstone, ru)}</td>
                                    <td className="fsrt-next">
                                        {s.next_step
                                            ? `${ru ? s.next_step.title_ru : s.next_step.title_uz} — ${s.next_step.progress}`
                                            : (ru ? 'Защита' : 'Himoya')}
                                    </td>
                                </tr>
                            ))}
                        </tbody>
                    </table>
                </div>
            )}
            <p className="ttp-muted fsrt-legend">
                {ru
                    ? '■ зелёный — выполнено · ■ серый — нет · ⬚ пунктир — проверит учитель на защите (userbot, capstone). Наведите на квадрат — название требования.'
                    : "■ yashil — bajarilgan · ■ kulrang — yo'q · ⬚ punktir — himoyada o'qituvchi tekshiradi (userbot, capstone). Kvadratga sichqonchani olib boring — talab nomi."}
            </p>

            {openId != null && (
                <div className="fsrt-drawer-back" onClick={() => setOpenId(null)}>
                    <aside className="fsrt-drawer" role="dialog" aria-modal="true" onClick={e => e.stopPropagation()}>
                        <div className="fsrt-drawer-head">
                            <strong>{all.find(s => s.student_id === openId)?.full_name}</strong>
                            <button type="button" className="ttp-btn ttp-btn--ghost ttp-btn--inline"
                                aria-label={ru ? 'Закрыть' : 'Yopish'} onClick={() => setOpenId(null)}>✕</button>
                        </div>
                        <FullStackRoadmap studentId={openId} />
                    </aside>
                </div>
            )}
        </section>
    );
};

export default FullStackRating;
