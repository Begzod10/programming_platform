import { useState } from 'react';
import { API_URL, headers } from '../../../api/search/base';

// The team's Russian name and overview — what a Russian-UI student sees (PATCH /team-projects/teams/{id}/russian).
// Prefilled with the current (typed or translated) text; empty = students see the Uzbek text.
const TeamRussianEditor = ({ team, request, onSaved, lang }) => {
    const ru = lang === 'ru';
    const [open, setOpen] = useState(false);
    const [title, setTitle] = useState('');
    const [description, setDescription] = useState('');
    const [busy, setBusy] = useState(false);
    const [error, setError] = useState('');

    const start = () => {
        setTitle(team.project_title_ru || '');
        setDescription(team.project_description_ru || '');
        setError('');
        setOpen(true);
    };

    const save = async () => {
        setBusy(true);
        setError('');
        try {
            await request(`${API_URL}v1/team-projects/teams/${team.id}/russian`, 'PATCH',
                JSON.stringify({ project_title_ru: title, project_description_ru: description }), headers());
            setOpen(false);
            await onSaved();
        } catch {
            setError(ru ? 'Не удалось сохранить' : "Saqlab bo'lmadi");
        } finally {
            setBusy(false);
        }
    };

    if (!open) {
        return (
            <div className="ttd-ru-line">
                <span className="ttd-ru-label">RU:</span>{' '}
                {team.project_title_ru
                    ? <span>{team.project_title_ru}</span>
                    : <em className="ttd-ru-empty">{ru ? 'нет русского текста — показывается узбекский'
                                                         : "ruscha matn yo'q — o'zbekchasi ko'rsatiladi"}</em>}
                {' '}<button type="button" className="ttp-btn ttp-btn--ghost ttp-btn--sm" onClick={start}>
                    {ru ? 'Изменить русский текст' : 'Ruscha matnni tahrirlash'}
                </button>
            </div>
        );
    }
    return (
        <div className="ttd-ru-edit">
            <label className="ttp-field">
                <span>{ru ? 'Название проекта (рус.)' : 'Loyiha nomi (ruscha)'}</span>
                <input value={title} maxLength={300} onChange={e => setTitle(e.target.value)} />
            </label>
            <label className="ttp-field">
                <span>{ru ? 'Описание (рус.)' : 'Tavsif (ruscha)'}</span>
                <textarea className="ttp-textarea" rows={3} maxLength={4000} value={description}
                          onChange={e => setDescription(e.target.value)} />
            </label>
            {error && <div className="ttp-error" role="alert">{error}</div>}
            <div className="ttd-ru-actions">
                <button type="button" className="ttp-btn ttp-btn--ghost ttp-btn--sm" onClick={() => setOpen(false)} disabled={busy}>
                    {ru ? 'Отмена' : 'Bekor qilish'}
                </button>
                <button type="button" className="ttp-btn ttp-btn--primary ttp-btn--sm" onClick={save} disabled={busy}>
                    {busy ? '…' : (ru ? 'Сохранить' : 'Saqlash')}
                </button>
            </div>
        </div>
    );
};

export default TeamRussianEditor;
