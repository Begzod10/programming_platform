import React, { useEffect, useState } from 'react';
import './LessonVocabEditor.css';

export default function LessonVocabEditor({ courseId, lessonId, apiBaseUrl = '/api/v1' }) {
    const [words, setWords] = useState([]);
    const [loading, setLoading] = useState(true);
    const [newWord, setNewWord] = useState('');
    const [newDef, setNewDef] = useState('');
    const [newDefRu, setNewDefRu] = useState('');
    const [generating, setGenerating] = useState(false);
    const [genNote, setGenNote] = useState(null);   // { ok: bool, text } — the outcome of the last "generate"
    const [saving, setSaving] = useState(false);
    const [editId, setEditId] = useState(null);
    const [editWord, setEditWord] = useState('');
    const [editDef, setEditDef] = useState('');
    const [editDefRu, setEditDefRu] = useState('');

    const token = localStorage.getItem('token') || sessionStorage.getItem('token') || '';
    const authHeaders = {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
    };
    const base = `${apiBaseUrl}/courses/${courseId}/lessons/${lessonId}/vocabulary`;

    const load = () => {
        setLoading(true);
        fetch(base, { headers: authHeaders })
            .then(r => r.ok ? r.json() : [])
            .then(data => { setWords(data); setLoading(false); })
            .catch(() => setLoading(false));
    };

    useEffect(() => { load(); }, [lessonId]);

    const handleAdd = async () => {
        if (!newWord.trim() || !newDef.trim()) return;
        setSaving(true);
        try {
            const r = await fetch(base, {
                method: 'POST',
                headers: authHeaders,
                body: JSON.stringify({
                    word: newWord.trim(), definition: newDef.trim(), definition_ru: newDefRu.trim(), order: words.length,
                }),
            });
            if (r.ok) {
                const created = await r.json();
                setWords(prev => [...prev, created]);
                setNewWord('');
                setNewDef('');
                setNewDefRu('');
            }
        } finally { setSaving(false); }
    };

    // AI adds the lesson's key terms (UZ + RU). Words already in the list are left exactly as they are.
    const handleGenerate = async () => {
        setGenerating(true);
        setGenNote(null);
        try {
            const r = await fetch(`${base}/generate`, { method: 'POST', headers: authHeaders });
            const data = await r.json().catch(() => ({}));
            if (!r.ok) {
                setGenNote({ ok: false, text: data?.error?.message || data?.detail || 'Не удалось сгенерировать, попробуйте позже' });
                return;
            }
            const added = data.added || [];
            setWords(prev => [...prev, ...added]);
            setGenNote({
                ok: true,
                text: added.length
                    ? `Добавлено терминов: ${added.length}`
                    : 'Новых терминов не найдено (текст урока короткий или термины уже есть)',
            });
        } catch {
            setGenNote({ ok: false, text: 'Не удалось сгенерировать, попробуйте позже' });
        } finally { setGenerating(false); }
    };

    // Deleting is immediate on the server, so ask first (same as the quiz questions).
    const handleDelete = async (w) => {
        if (!window.confirm(`Удалить термин «${w.word}»?`)) return;
        const id = w.id;
        await fetch(`${base}/${id}`, { method: 'DELETE', headers: authHeaders });
        setWords(prev => prev.filter(w => w.id !== id));
    };

    const startEdit = (w) => {
        setEditId(w.id);
        setEditWord(w.word);
        setEditDef(w.definition);
        setEditDefRu(w.definition_ru || '');
    };

    const handleSaveEdit = async () => {
        if (!editWord.trim() || !editDef.trim()) return;
        setSaving(true);
        try {
            const r = await fetch(`${base}/${editId}`, {
                method: 'PUT',
                headers: authHeaders,
                body: JSON.stringify({
                    word: editWord.trim(), definition: editDef.trim(), definition_ru: editDefRu.trim(),
                    order: words.find(w => w.id === editId)?.order ?? 0,
                }),
            });
            if (r.ok) {
                const updated = await r.json();
                setWords(prev => prev.map(w => w.id === editId ? updated : w));
                setEditId(null);
            }
        } finally { setSaving(false); }
    };

    return (
        <div className="lve-panel">
            <div className="lve-header">
                <span className="lve-icon">📚</span>
                <span className="lve-title">Список для подготовки к уроку</span>
                <span className="lve-count">Терминов: {words.length}</span>
                <button className="lve-btn-gen" onClick={handleGenerate} disabled={generating || loading}>
                    {generating ? 'Генерация...' : '🤖 Сгенерировать автоматически'}
                </button>
            </div>
            <p className="lve-gen-explain">ИИ добавит только новые термины урока; уже существующие не изменяются.</p>
            {genNote && (
                <div className={`lve-gen-note ${genNote.ok ? 'lve-gen-note--ok' : 'lve-gen-note--bad'}`} role="status">
                    {genNote.text}
                </div>
            )}

            <div className="lve-add-row">
                <input
                    className="lve-input"
                    placeholder="Термин (слово)"
                    aria-label="Термин"
                    value={newWord}
                    onChange={e => setNewWord(e.target.value)}
                    onKeyDown={e => e.key === 'Enter' && document.getElementById('lve-def-input')?.focus()}
                />
                <input
                    id="lve-def-input"
                    className="lve-input lve-input--def"
                    placeholder="Определение (узб.)"
                    aria-label="Определение (узб.)"
                    value={newDef}
                    onChange={e => setNewDef(e.target.value)}
                    onKeyDown={e => e.key === 'Enter' && handleAdd()}
                />
                <input
                    className="lve-input lve-input--def"
                    placeholder="Определение (рус.)"
                    aria-label="Определение (рус.)"
                    value={newDefRu}
                    onChange={e => setNewDefRu(e.target.value)}
                    onKeyDown={e => e.key === 'Enter' && handleAdd()}
                />
                <button
                    className="lve-btn-add"
                    onClick={handleAdd}
                    disabled={saving || !newWord.trim() || !newDef.trim()}
                >
                    {saving ? '...' : '+ Добавить'}
                </button>
            </div>

            {loading ? (
                <div className="lve-empty">Загрузка...</div>
            ) : words.length === 0 ? (
                <div className="lve-empty">Термины ещё не добавлены</div>
            ) : (
                <div className="lve-list">
                    {words.map(w => (
                        <div key={w.id} className="lve-item">
                            {editId === w.id ? (
                                <div className="lve-edit-row">
                                    <input className="lve-input" placeholder="Термин (слово)" aria-label="Термин" value={editWord} onChange={e => setEditWord(e.target.value)} />
                                    <input className="lve-input lve-input--def" placeholder="Определение (узб.)" aria-label="Определение (узб.)" value={editDef} onChange={e => setEditDef(e.target.value)} />
                                    <input className="lve-input lve-input--def" placeholder="Определение (рус.)" aria-label="Определение (рус.)" value={editDefRu} onChange={e => setEditDefRu(e.target.value)} />
                                    <button className="lve-btn-save" onClick={handleSaveEdit} disabled={saving}>Сохранить</button>
                                    <button className="lve-btn-cancel" onClick={() => setEditId(null)} title="Отменить редактирование">✕</button>
                                </div>
                            ) : (
                                <>
                                    <div className="lve-item-word">
                                        {w.word}
                                        {w.source === 'ai' && <span className="lve-badge-ai" title="Создано ИИ">AI</span>}
                                    </div>
                                    <div className="lve-item-defs">
                                        <div className="lve-item-def" title="Определение (узб.)">{w.definition}</div>
                                        {w.definition_ru
                                            ? <div className="lve-item-def lve-item-def--ru" title="Определение (рус.)">{w.definition_ru}</div>
                                            : <div className="lve-item-def lve-item-def--missing">Нет определения на русском</div>}
                                    </div>
                                    <div className="lve-item-actions">
                                        <button className="lve-btn-edit" onClick={() => startEdit(w)} title="Редактировать">✎</button>
                                        <button className="lve-btn-del" onClick={() => handleDelete(w)} title="Удалить термин" aria-label="Удалить термин">✕</button>
                                    </div>
                                </>
                            )}
                        </div>
                    ))}
                </div>
            )}
        </div>
    );
}
