import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import ReactDOM from 'react-dom';
import { API_URL, useHttp, headers } from '../../../../api/search/base';
import { useTranslation } from '../../../../i18n/useTranslation';
import LazyCodeEditor from '../../../../components/CodeEditor/LazyCodeEditor';
import './ProjectEditor.css';

// Same limits as the server (backend/app/services/editor_project.py).
const MAX_FILES = 10;
const MAX_FILE_BYTES = 100 * 1024;
const MAX_TOTAL_BYTES = 300 * 1024;
const NAME_RE = /^[A-Za-z0-9_-]{1,40}\.(html|css|js)$/;
const AUTOSAVE_MS = 2000;
const PREVIEW_MS = 500;
const LANGUAGE = { html: 'html', css: 'css', js: 'javascript' };

const TXT = {
    uz: {
        title: 'Brauzerda yozish', close: 'Yopish', code: 'Kod', preview: 'Natija', addFile: "Fayl qo'shish",
        submit: '🚀 Yuborish', sending: 'Yuborilmoqda…', loading: 'Yuklanmoqda…',
        saving: 'Saqlanmoqda…', saved: 'Saqlandi', saveErr: 'Saqlanmadi (tarmoq)', remove: "O'chirish",
        confirmRemove: (n) => `${n} faylini o'chiraymi?`, files: (n) => `${n} fayl`,
        badName: "Nomi noto'g'ri — faqat .html, .css, .js (masalan about.html)", dup: 'Bu nomli fayl bor',
        tooMany: `Ko'pi bilan ${MAX_FILES} ta fayl`, fileBig: (n) => `${n} 100 KB dan katta`,
        totalBig: 'Jami 300 KB dan oshmasin', previewNote: 'Faqat index.html ko\'rsatiladi',
    },
    ru: {
        title: 'Писать в браузере', close: 'Закрыть', code: 'Код', preview: 'Результат', addFile: 'Добавить файл',
        submit: '🚀 Отправить', sending: 'Отправка…', loading: 'Загрузка…',
        saving: 'Сохранение…', saved: 'Сохранено', saveErr: 'Не сохранено (сеть)', remove: 'Удалить',
        confirmRemove: (n) => `Удалить файл ${n}?`, files: (n) => `Файлов: ${n}`,
        badName: 'Недопустимое имя — только .html, .css, .js (например about.html)', dup: 'Такой файл уже есть',
        tooMany: `Не больше ${MAX_FILES} файлов`, fileBig: (n) => `${n} больше 100 KB`,
        totalBig: 'Всего не больше 300 KB', previewNote: 'Показывается только index.html',
    },
};

const DEFAULT_FILES = [
    { name: 'index.html', content: '<!DOCTYPE html>\n<html>\n<head>\n  <meta charset="utf-8">\n'
        + '  <meta name="viewport" content="width=device-width, initial-scale=1">\n'
        + '  <title>Mening saytim</title>\n  <link rel="stylesheet" href="style.css">\n'
        + '</head>\n<body>\n  <h1>Salom, dunyo!</h1>\n\n  <script src="script.js"></script>\n'
        + '</body>\n</html>\n' },
    { name: 'style.css', content: 'body {\n  font-family: sans-serif;\n}\n' },
    { name: 'script.js', content: '' },
];

const bytes = (s) => new Blob([s]).size;
const ext = (name) => name.split('.').pop();
const storageKey = (lessonId) => `slp-editor-draft-${lessonId}`;
const escapeRe = (s) => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');

/** index.html with the project's own css/js files inlined, for a srcdoc preview. */
export function buildPreview(files) {
    const index = files.find((f) => f.name === 'index.html');
    let doc = index ? index.content : '';
    files.forEach((f) => {
        const n = escapeRe(f.name);
        if (ext(f.name) === 'css') {
            const css = f.content.replace(/<\/style/gi, '<\\/style');
            doc = doc.replace(new RegExp(`<link\\b[^>]*href=["']\\.?/?${n}["'][^>]*>`, 'gi'), () => `<style>${css}</style>`);
        } else if (ext(f.name) === 'js') {
            const js = f.content.replace(/<\/script/gi, '<\\/script');
            doc = doc.replace(new RegExp(`<script\\b[^>]*src=["']\\.?/?${n}["'][^>]*>\\s*</script>`, 'gi'),
                () => `<script>${js}</script>`);
        }
    });
    return doc;
}

const readLocal = (lessonId) => {
    try { return JSON.parse(localStorage.getItem(storageKey(lessonId))); } catch { return null; }
};

/** Full-screen editor for a lesson project (index.html, style.css, script.js, …) — for students writing on a phone.
 *  The draft autosaves to the server (and to localStorage as a backup); onSubmit({files, telemetry}) hands the files
 *  and the typed/pasted counts to the page, which submits them. */
export default function ProjectEditor({ lessonId, onClose, onSubmit, submitting, error }) {
    const { request } = useHttp();
    const { lang } = useTranslation();
    const t = TXT[lang === 'ru' ? 'ru' : 'uz'];

    const [files, setFiles] = useState(null);
    const [active, setActive] = useState(0);
    const [view, setView] = useState('code');            // code | preview (phones show one at a time)
    const [saveState, setSaveState] = useState('idle');  // idle | saving | saved | error
    const [adding, setAdding] = useState(false);
    const [newName, setNewName] = useState('');
    const [nameErr, setNameErr] = useState('');
    const [previewDoc, setPreviewDoc] = useState('');
    const telemetry = useRef({ typed: 0, pasted: 0, pasteEvents: 0 });
    const filesRef = useRef(null);
    const dirtyRef = useRef(false);
    const saveTimer = useRef(null);

    useEffect(() => {
        let alive = true;
        const local = readLocal(lessonId);
        request(`${API_URL}v1/project/editor-draft?lesson_id=${lessonId}`, 'GET', null, headers())
            .then((d) => {
                const serverAt = d.updated_at ? Date.parse(d.updated_at) : 0;
                return local && local.at > serverAt ? local.files : d.files;
            })
            .catch(() => (local ? local.files : DEFAULT_FILES))
            .then((f) => { if (alive) { filesRef.current = f; setFiles(f); } });
        return () => { alive = false; };
    }, [lessonId, request]);

    const save = useCallback(async () => {
        clearTimeout(saveTimer.current);
        if (!dirtyRef.current || !filesRef.current) return;
        dirtyRef.current = false;
        setSaveState('saving');
        try {
            await request(`${API_URL}v1/project/editor-draft`, 'PUT',
                JSON.stringify({ lesson_id: lessonId, files: filesRef.current }), headers());
            setSaveState('saved');
        } catch {
            setSaveState('error');
        }
    }, [lessonId, request]);

    useEffect(() => {
        const flush = () => { if (document.visibilityState === 'hidden') save(); };
        document.addEventListener('visibilitychange', flush);
        return () => { document.removeEventListener('visibilitychange', flush); clearTimeout(saveTimer.current); };
    }, [save]);

    const update = (next) => {
        filesRef.current = next;
        setFiles(next);
        dirtyRef.current = true;
        try { localStorage.setItem(storageKey(lessonId), JSON.stringify({ files: next, at: Date.now() })); } catch { /* full */ }
        clearTimeout(saveTimer.current);
        saveTimer.current = setTimeout(save, AUTOSAVE_MS);
    };

    useEffect(() => {
        if (!files) return undefined;
        const id = setTimeout(() => setPreviewDoc(buildPreview(files)), PREVIEW_MS);
        return () => clearTimeout(id);
    }, [files]);

    const onInsert = useCallback((kind, n) => {
        const m = telemetry.current;
        if (kind === 'pasted') { m.pasted += n; m.pasteEvents += 1; } else { m.typed += n; }
    }, []);

    const limitError = useMemo(() => {
        if (!files) return '';
        const big = files.find((f) => bytes(f.content) > MAX_FILE_BYTES);
        if (big) return t.fileBig(big.name);
        if (files.reduce((s, f) => s + bytes(f.content), 0) > MAX_TOTAL_BYTES) return t.totalBig;
        return '';
    }, [files, t]);

    const addFile = () => {
        const name = newName.trim();
        if (!NAME_RE.test(name)) { setNameErr(t.badName); return; }
        if (files.some((f) => f.name.toLowerCase() === name.toLowerCase())) { setNameErr(t.dup); return; }
        if (files.length >= MAX_FILES) { setNameErr(t.tooMany); return; }
        update([...files, { name, content: '' }]);
        setActive(files.length);
        setAdding(false); setNewName(''); setNameErr('');
    };

    const removeFile = (i) => {
        if (!window.confirm(t.confirmRemove(files[i].name))) return;
        update(files.filter((_, j) => j !== i));
        setActive(0);
    };

    const submit = () => {
        clearTimeout(saveTimer.current);
        save();
        onSubmit({ files: filesRef.current, telemetry: { ...telemetry.current } });
    };

    const totalKb = files ? (files.reduce((s, f) => s + bytes(f.content), 0) / 1024).toFixed(1) : '0';
    const current = files && files[active];

    return ReactDOM.createPortal(
        <div className="pe-root" role="dialog" aria-label={t.title}>
            <header className="pe-top">
                <button type="button" className="pe-icon-btn" onClick={() => { save(); onClose(); }} aria-label={t.close}>←</button>
                <div className="pe-title">{t.title}</div>
                <span className={`pe-save pe-save-${saveState}`}>
                    {saveState === 'saving' ? t.saving : saveState === 'saved' ? `✓ ${t.saved}` : saveState === 'error' ? t.saveErr : ''}
                </span>
            </header>

            {!files ? <div className="pe-loading" role="status">{t.loading}</div> : (<>
                <div className="pe-tabs" role="tablist">
                    {files.map((f, i) => (
                        <span key={f.name} className={`pe-tab ${i === active ? 'pe-tab-active' : ''}`}>
                            <button type="button" role="tab" aria-selected={i === active}
                                    onClick={() => { setActive(i); setView('code'); }}>{f.name}</button>
                            {i === active && f.name !== 'index.html' && (
                                <button type="button" className="pe-tab-x" aria-label={`${t.remove} ${f.name}`}
                                        onClick={() => removeFile(i)}>×</button>
                            )}
                        </span>
                    ))}
                    {files.length < MAX_FILES && (
                        <button type="button" className="pe-add" aria-label={t.addFile} title={t.addFile}
                                onClick={() => { setAdding((a) => !a); setNameErr(''); }}>＋</button>
                    )}
                </div>
                {adding && (
                    <div className="pe-addrow">
                        <input value={newName} placeholder="about.html" autoFocus autoCapitalize="off" autoCorrect="off"
                               onChange={(e) => { setNewName(e.target.value); setNameErr(''); }}
                               onKeyDown={(e) => { if (e.key === 'Enter') addFile(); }} />
                        <button type="button" onClick={addFile}>OK</button>
                        {nameErr && <div className="pe-err">{nameErr}</div>}
                    </div>
                )}

                <div className="pe-toggle">
                    <button type="button" className={view === 'code' ? 'on' : ''} onClick={() => setView('code')}>{t.code}</button>
                    <button type="button" className={view === 'preview' ? 'on' : ''} onClick={() => setView('preview')}>{t.preview}</button>
                </div>

                <div className={`pe-body pe-view-${view}`}>
                    <div className="pe-code">
                        {current && (
                            <LazyCodeEditor key={current.name} value={current.content} language={LANGUAGE[ext(current.name)]}
                                            minHeight="100%" onInsert={onInsert}
                                            onChange={(v) => update(files.map((f, i) => (i === active ? { ...f, content: v } : f)))} />
                        )}
                    </div>
                    <div className="pe-preview">
                        {view === 'preview' || window.matchMedia?.('(min-width: 900px)').matches ? (
                            <iframe title="preview" sandbox="allow-scripts allow-modals" srcDoc={previewDoc} />
                        ) : null}
                        <div className="pe-preview-note">🔒 {t.previewNote}</div>
                    </div>
                </div>
            </>)}

            <footer className="pe-foot">
                <span className="pe-stat">
                    {limitError ? <span className="pe-err">{limitError}</span>
                        : files ? `${t.files(files.length)} · ${totalKb} KB / 300 KB` : ''}
                </span>
                <button type="button" className="pe-submit" onClick={submit} disabled={!files || submitting || !!limitError}>
                    {submitting ? t.sending : t.submit}
                </button>
            </footer>
            {error && <div className="pe-error" role="alert">{error}</div>}
        </div>,
        document.body,
    );
}
