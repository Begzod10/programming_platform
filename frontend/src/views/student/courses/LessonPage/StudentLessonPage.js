import React, {useState, useRef, useCallback, useEffect} from 'react';
import ReactDOM from 'react-dom';
import mermaid from 'mermaid';
import './StudentLessonPage.css';
import {API_URL, useHttp, headers} from '../../../../api/search/base';
import {ensureSectionIds} from '../../../../utils/lessonSections';
import {useTranslation} from '../../../../i18n/useTranslation';
import DictSelectionPopup from '../LessonPage/Dictselectionpopup';
import LessonDictionaryDrawer from './LessonDictionaryDrawer';
import LessonVocabCard from './LessonVocabCard';
import CelebrationOverlay from './CelebrationOverlay';
import { Lock } from 'lucide-react';
import { LessonFeedbackWidget } from './LessonFeedback';
import ProjectEditor from './ProjectEditor';
import { LessonProjectModal } from './LessonProjectModal';
import { LessonContentBlocks } from './LessonContentBlocks';
import LessonCompanion from './LessonCompanion';
import LessonVocabPanel from './LessonVocabPanel';
import DemoBanner from '../../../../components/DemoBanner';
import { useIsDemo } from '../../../../context/AuthContext';

// One-time Mermaid init at module load. startOnLoad:false because we trigger
// run() manually after each lesson's text section mounts.
mermaid.initialize({
    startOnLoad: false,
    theme: 'base',
    securityLevel: 'loose',
    flowchart: {useMaxWidth: true, htmlLabels: true},
    themeVariables: {
        fontFamily: 'system-ui, -apple-system, "Segoe UI", sans-serif',
        primaryColor: '#ede9ff',
        primaryTextColor: '#3c2ca8',
        primaryBorderColor: '#6c5ce7',
        lineColor: '#6c5ce7',
        secondaryColor: '#f0f0ff',
        tertiaryColor: '#f8f7ff',
        background: '#ffffff',
        mainBkg: '#ede9ff',
        nodeBorder: '#6c5ce7',
        clusterBkg: '#f8f7ff',
        titleColor: '#1a1a2e',
        edgeLabelBackground: '#ffffff',
    },
});

/* ═══════════════════════════════════════════════════════════
   MAIN — StudentLessonPage
═══════════════════════════════════════════════════════════ */
const StudentLessonPage = ({lesson, course, allLessons, onBack, onNavigate, onComplete}) => {
    const {request} = useHttp();
    const {t, lang, toggleLang} = useTranslation();
    const ru = lang === 'ru';
    // Back-fill stable section ids (bulk-imported lessons had sections sharing
    // `undefined`, so the TOC jump links, scroll-spy and data-section-id never
    // matched). Idempotent + mutates in place, so the companion and the content
    // blocks — which both read lesson.sections — always agree.
    if (lesson?.sections) ensureSectionIds(lesson.id, lesson.sections);
    // Demo visitors read the lesson and do its exercises, but cannot submit a
    // project, ask the AI, or touch the dictionary (the backend refuses those too).
    const isDemo = useIsDemo();
    const [demoNotice, setDemoNotice] = useState(false);

    // AI review feedback is authored in Uzbek; the backend translates it on
    // read when we say which language the student is reading in.
    const langParam = lang && lang !== 'uz' ? `?lang=${lang}` : '';

    const [copiedId, setCopiedId] = useState(null);
    const [justCompleted, setJustCompleted] = useState(false);
    const [projectModal, setProjectModal] = useState(false);
    const [exitModal, setExitModal] = useState(false);
    const [showCelebration, setShowCelebration] = useState(false);
    const [projectForm, setProjectForm] = useState({github_url: '', live_demo_url: '', description: ''});
    const [projectSubmission, setProjectSubmission] = useState(null);
    const [projectStatusLoading, setProjectStatusLoading] = useState(false);
    // Which lesson.id the current projectSubmission actually belongs to.
    // A ref (not state) on purpose: it must be readable — and wrong-on-purpose
    // stale — during the very first render after lesson.id changes, before
    // any effect for that render has run. See the fetch effect below for why.
    const projectSubmissionLessonId = useRef(null);
    // Daily AI-review budget { used_today, limit, remaining, can_submit }.
    // Drives the disabled state of the project-submit button so a student
    // can't submit once the cap is hit (the auto-review would be skipped
    // and the project left pending). null until the first fetch resolves.
    const [aiQuota, setAiQuota] = useState(null);
    const [projectSaving, setProjectSaving] = useState(false);
    const [projectError, setProjectError] = useState('');
    const [downloadingFile, setDownloadingFile] = useState(null);
    const [fileDownloadError, setFileDownloadError] = useState('');
    const [completing, setCompleting] = useState(false);
    const [activeSection, setActiveSection] = useState(null);
    // Map of exercise_id -> latest submission { is_correct, score, ai_feedback,
    // student_answer, submitted_at }. Hydrates ExerciseCard state after a
    // page refresh so the student sees their previous score + checkmark.
    const [exerciseSubmissions, setExerciseSubmissions] = useState({});
    // Flipped to true once the fetch resolves (success or fail). Drives the
    // ExerciseCard key suffix so cards remount with hydrated initial state.
    const [submissionsReady, setSubmissionsReady] = useState(false);

    useEffect(() => {
        if (!lesson?.id) return;
        let cancelled = false;
        let running = false;
        let scheduled = null;
        const schedule = (delay = 100) => {
            if (scheduled || cancelled) return;
            scheduled = setTimeout(runMermaid, delay);
        };
        const runMermaid = () => {
            scheduled = null;
            if (cancelled) return;
            // If a run is already in flight, retry after it finishes
            if (running) { schedule(120); return; }
            const nodes = document.querySelectorAll(
                'pre.mermaid:not([data-processed="true"])',
            );
            if (nodes.length === 0) return;
            running = true;
            mermaid
                .run({nodes: Array.from(nodes)})
                .catch(() => {})
                .finally(() => {
                    running = false;
                    // Pick up any nodes that appeared while we were running
                    if (!cancelled) {
                        const pending = document.querySelectorAll(
                            'pre.mermaid:not([data-processed="true"])',
                        );
                        if (pending.length > 0) schedule(50);
                    }
                });
        };
        schedule();
        const target =
            document.querySelector('.slp-blocks') || document.body;
        const observer = new MutationObserver(() => schedule(100));
        observer.observe(target, {childList: true, subtree: true});
        return () => {
            cancelled = true;
            observer.disconnect();
            if (scheduled) clearTimeout(scheduled);
        };
    }, [lesson?.id]);

    const watchedSectionsRef = useRef(new Set());
    const recordVideoWatch = useCallback((sectionId) => {
        if (!sectionId || !course?.id || !lesson?.id) return;
        const key = `${lesson.id}:${sectionId}`;
        if (watchedSectionsRef.current.has(key)) return;
        watchedSectionsRef.current.add(key);
        request(
            `${API_URL}v1/courses/${course.id}/lessons/${lesson.id}/sections/${sectionId}/watch`,
            'POST',
            null,
            headers(),
        ).catch(() => {
            watchedSectionsRef.current.delete(key);
        });
    }, [course?.id, lesson?.id, request]);

    const [uploadMethod, setUploadMethod] = useState('github');
    const [zipFile, setZipFile] = useState(null);
    const [zipUploading, setZipUploading] = useState(false);
    const [zipMsg, setZipMsg] = useState('');
    const [editorOpen, setEditorOpen] = useState(false);   // the «Brauzerda yozish» full-screen editor
    const [formErrors, setFormErrors] = useState({});

    // ── Anti-cheat tracking ──────────────────────────────────────────────────
    const projectOpenedAtRef = useRef(null);
    const keystrokeCountRef  = useRef(0);
    const pasteCountRef      = useRef(0);

    // Record when the project modal opens
    const handleProjectModalOpen = () => {
        if (isDemo) { setDemoNotice(true); return; }
        // Daily AI-review cap reached → don't even open the modal; the
        // submit would be skipped and the project stranded in "pending".
        if (quotaExhausted) return;
        if (!projectOpenedAtRef.current) {
            projectOpenedAtRef.current = Date.now();
        }
        keystrokeCountRef.current = 0;
        pasteCountRef.current = 0;
        setProjectModal(true);
    };

    // Explanation modal state
    const [explanationModal, setExplanationModal]     = useState(false);
    const [explanationProjectId, setExplanationProjectId] = useState(null);
    const [explanationText, setExplanationText]       = useState('');
    const [explanationSaving, setExplanationSaving]   = useState(false);

    const currentIndex = allLessons.findIndex(l => l.id === lesson.id);
    const prevLesson = currentIndex > 0 ? allLessons[currentIndex - 1] : null;
    const nextLesson = currentIndex < allLessons.length - 1 ? allLessons[currentIndex + 1] : null;
    const projectSection = lesson.sections?.find(s => s.type === 'project');

    // projectDataFresh gates every value derived from projectSubmission on
    // it actually belonging to the CURRENTLY DISPLAYED lesson. Without this,
    // navigating from a lesson with an approved 80+ project straight into
    // the next lesson hit a real, live bug: for the first render after
    // lesson.id changes, projectSubmission state is still the PREVIOUS
    // lesson's (React hasn't run this lesson's fetch yet), so projectDone/
    // projectScore momentarily read as the old lesson's passed:true/high
    // score while lesson.id already points at the new lesson — the
    // celebration effect below (keyed by lesson.id) reads that combination
    // as "a fresh pass on THIS lesson" and fires. The modal then re-renders
    // with the new lesson's real score (usually 0, no submission yet) once
    // the fetch resolves — which is exactly why it was seen showing
    // "0/100" on lessons the student never submitted anything for, on
    // every single lesson entry. A ref is required (not state): it must
    // already disagree with the new lesson.id on that very first render,
    // before any effect for this render has had a chance to run.
    const projectDataFresh = projectSubmissionLessonId.current === lesson?.id;
    const passThreshold = projectSubmission?.pass_threshold ?? 90;
    const projectDone = projectDataFresh && !!projectSubmission?.passed;
    const projectPending = projectDataFresh && !!projectSubmission?.submitted && !projectSubmission?.reviewed;
    const projectFailed = projectDataFresh && !!projectSubmission?.reviewed && !projectSubmission?.passed;
    const projectScore = projectDataFresh ? (projectSubmission?.points_earned ?? 0) : 0;
    const nextBlocked = !!projectSection && !projectDone;
    const isDone = lesson.completed || justCompleted;

    // Show celebration once when project is approved with 75+ points
    useEffect(() => {
        if (!projectDone || projectScore < 75 || !lesson?.id) return;
        const key = `project_celebrated_${lesson.id}`;
        if (localStorage.getItem(key)) return;
        localStorage.setItem(key, '1');
        setShowCelebration(true);
    }, [projectDone, projectScore, lesson?.id]);

    // This component is not remounted between lessons. Clear the project
    // form when the lesson changes, so an unsubmitted lesson never sends
    // the previous lesson's description / GitHub link (project 12224 was
    // graded on the previous lesson's Symbol description). The fetch effect
    // below refills it only if THIS lesson was already submitted. Keyed on
    // lesson.id alone so a UZ/RU switch doesn't wipe what the student typed.
    useEffect(() => {
        setProjectForm({github_url: '', live_demo_url: '', description: ''});
        setZipFile(null);
    }, [lesson?.id]);

    useEffect(() => {
        // Mark any previous lesson's data as stale immediately — see
        // projectDataFresh above for why this must happen via the ref, not
        // just via setProjectSubmission(null) (state updates aren't visible
        // until the next render, which is too late for the effect above).
        projectSubmissionLessonId.current = null;
        setProjectSubmission(null);
        // A celebration triggered by the PREVIOUS lesson may still be
        // showing (its own 3.8s auto-dismiss timer hasn't fired yet, e.g.
        // the student navigated onward quickly) — left alone, it keeps
        // rendering across the lesson change, now fed the new lesson's
        // projectScore (0, gated fresh above) instead of the score it
        // actually celebrated. Close it; it already did its job (the
        // localStorage guard is already set) and doesn't belong on a
        // different lesson's screen.
        setShowCelebration(false);
        if (!projectSection || !course?.id || !lesson?.id) {
            return;
        }
        let cancelled = false;
        const forLessonId = lesson.id;
        setProjectStatusLoading(true);
        request(
            `${API_URL}v1/courses/${course.id}/lessons/${lesson.id}/submission${langParam}`,
            'GET',
            null,
            headers(),
        )
            .then(res => {
                if (cancelled || !res) return;
                projectSubmissionLessonId.current = forLessonId;
                setProjectSubmission(res);
                if (res.submitted) {
                    setProjectForm(f => ({
                        ...f,
                        github_url: res.github_url || '',
                        live_demo_url: res.live_demo_url || '',
                        description: res.description || '',
                    }));
                }
            })
            .catch(() => {
                if (!cancelled) {
                    projectSubmissionLessonId.current = forLessonId;
                    setProjectSubmission({submitted: false, pass_threshold: 90});
                }
            })
            .finally(() => { if (!cancelled) setProjectStatusLoading(false); });
        return () => { cancelled = true; };
        // langParam is a dependency so flipping UZ/RU refetches the verdict
        // in the newly selected language instead of leaving the old text.
    }, [projectSection, course?.id, lesson?.id, request, langParam]);

    // Fetch the student's remaining AI-review budget for the day, but only
    // on lessons that actually have a project to submit. Refetched via
    // refreshAiQuota() after a submit so the button reflects the review
    // just consumed.
    const refreshAiQuota = useCallback(() => {
        if (!projectSection) return;
        request(`${API_URL}v1/ai/quota`, 'GET', null, headers())
            .then(res => { if (res) setAiQuota(res); })
            .catch(() => { /* leave button enabled if the check fails */ });
    }, [projectSection, request]);

    useEffect(() => {
        if (!projectSection) { setAiQuota(null); return; }
        refreshAiQuota();
    }, [projectSection, lesson?.id, refreshAiQuota]);

    const quotaExhausted = aiQuota != null && aiQuota.can_submit === false;
    const quotaMessage = aiQuota
        ? t('lcb.quotaExhausted').replace('{limit}', aiQuota.limit)
        : '';

    // Hydrate exercise submissions on lesson load so a refresh restores the
    // student's previous answers + checkmarks. The student can still resubmit.
    useEffect(() => {
        if (!lesson?.id) {
            setExerciseSubmissions({});
            setSubmissionsReady(false);
            return;
        }
        let cancelled = false;
        setSubmissionsReady(false);
        setExerciseSubmissions({});
        request(
            `${API_URL}v1/lessons/${lesson.id}/my-exercise-submissions`,
            'GET',
            null,
            headers(),
        )
            .then(rows => {
                if (cancelled) return;
                const map = {};
                if (Array.isArray(rows)) {
                    for (const r of rows) {
                        if (r && r.exercise_id != null) map[r.exercise_id] = r;
                    }
                }
                setExerciseSubmissions(map);
            })
            .catch(() => { if (!cancelled) setExerciseSubmissions({}); })
            .finally(() => { if (!cancelled) setSubmissionsReady(true); });
        return () => { cancelled = true; };
    }, [lesson?.id, request]);

    const totalSections = (lesson.sections || []).filter(s => s.type !== 'project').length;

    const copyCode = (id, code) => {
        navigator.clipboard.writeText(code).then(() => {
            setCopiedId(id);
            setTimeout(() => setCopiedId(null), 2000);
        });
    };

    const handleDownloadFile = async (lessonId, fileName) => {
        if (!fileName) return;
        setDownloadingFile(fileName);
        try {
            // Stays on raw fetch(): this needs a binary blob response, and
            // useHttp().request() (src/api/search/base.js) always returns
            // axios's parsed response.data with no way to request
            // responseType:'blob' — extending that shared helper is outside
            // this file's scope. A 401 here still fails outright instead of
            // refreshing, same as before.
            const token = headers()?.Authorization || headers()?.authorization || '';
            const url = `${API_URL}v1/courses/${course.id}/lessons/${lessonId}/download?file_name=${encodeURIComponent(fileName)}`;
            const response = await fetch(url, {
                method: 'GET',
                headers: {...(token ? {Authorization: token} : {}), 'Content-Type': 'application/json'},
            });
            if (!response.ok) throw new Error('Download failed');
            const blob = await response.blob();
            const blobUrl = window.URL.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = blobUrl;
            a.download = fileName;
            document.body.appendChild(a);
            a.click();
            a.remove();
            window.URL.revokeObjectURL(blobUrl);
        } catch {
            setFileDownloadError(ru ? 'Не удалось скачать файл. Попробуйте ещё раз.' : "Faylni yuklab bo'lmadi. Qayta urinib ko'ring.");
            // Auto-clear so a transient error doesn't stick around forever.
            setTimeout(() => setFileDownloadError(''), 5000);
        } finally {
            setDownloadingFile(null);
        }
    };

    const uploadZip = async (projectId, file) => {
        if (!file) return;
        if (file.size === 0) throw new Error('EMPTY_FILE');
        if (file.size > 15 * 1024 * 1024) throw new Error('TOO_LARGE');
        const formData = new FormData();
        formData.append('file', file);
        // No headers() here: useHttp's request() skips custom headers for
        // FormData bodies (axios sets the multipart boundary itself) and
        // axiosInstance's request interceptor already attaches the bearer
        // token, so this still goes out authenticated.
        await request(`${API_URL}v1/project/${projectId}/upload-zip`, 'POST', formData);
    };

    const handleComplete = async () => {
        // Guard against double-click: the user can rapid-fire the button
        // while onComplete()'s optimistic API call is still in flight.
        if (completing || lesson.completed || justCompleted) return;
        setCompleting(true);
        try {
            onComplete();
            setJustCompleted(true);
            const isLastLesson = currentIndex === allLessons.length - 1;
            if (isLastLesson && course.id) {
                try {
                    await request(
                        `${API_URL}v1/achievements/check-and-earn-certificate?course_id=${course.id}`,
                        'POST', null, headers()
                    );
                } catch (e) {
                    console.warn('check-and-earn-certificate failed:', e);
                }
            }
        } finally {
            setCompleting(false);
        }
    };

    const validateProject = () => {
        const e = {};
        if (uploadMethod === 'github') {
            const url = projectForm.github_url.trim();
            if (!url) {
                e.github_url = ru ? 'Введите GitHub ссылку' : 'GitHub havolasini kiriting';
            } else if (!/^https:\/\/github\.com\/[^/]+\/[^/]+/.test(url)) {
                e.github_url = ru ? 'Введите корректную ссылку GitHub: https://github.com/ваш_логин/репозиторий' : "To'g'ri GitHub havolasini kiriting: https://github.com/sizning_login/repozitoriy";
            } else if (/\/(username|your.?username|user|owner|имя_пользователя|ваш_логин|sizning_username|foydalanuvchi_nomi)\//i.test(url)) {
                e.github_url = ru ? 'Пожалуйста, введите вашу реальную GitHub ссылку, а не пример' : "Iltimos, namunani emas, o'zingizning haqiqiy GitHub havolangizni kiriting";
            }
        } else if (uploadMethod === 'zip') {
            if (!zipFile) {
                e.zip = ru ? 'Выберите ZIP-файл' : 'ZIP-faylni tanlang';
            } else if (zipFile.size === 0) {
                e.zip = ru ? 'ZIP-файл пустой — выберите другой файл' : 'ZIP-fayl bo\'sh — boshqa fayl tanlang';
            } else if (zipFile.size > 15 * 1024 * 1024) {
                e.zip = ru ? 'Файл превышает 15MB' : 'Fayl 15MB dan oshib ketdi';
            }
        }
        setFormErrors(e);
        return !Object.keys(e).length;
    };

    // `editor` = {files, telemetry} when the project was written in the in-browser editor.
    const handleProjectSubmit = async (editor = null) => {
        if (uploadMethod === 'editor' && !editor) { setEditorOpen(true); return; }
        if (!validateProject()) return;

        const elapsedSeconds = projectOpenedAtRef.current
            ? Math.floor((Date.now() - projectOpenedAtRef.current) / 1000)
            : 0;

        const descriptionRaw = (projectForm.description.trim() || projectSection?.description || '').trim();
        const description = descriptionRaw.length >= 10
            ? descriptionRaw
            : `${descriptionRaw} loyiha topshirig'i`.trim();

        setProjectSaving(true);
        setProjectError('');
        setZipMsg('');
        try {
            const techList = projectSection?.techStack
                ? projectSection.techStack.split(',').map(t => t.trim()).filter(Boolean)
                : [];
            const created = await request(
                `${API_URL}v1/project/`, 'POST',
                JSON.stringify({
                    title: projectSection?.label || lesson.title,
                    description,
                    github_url: uploadMethod === 'github' ? projectForm.github_url : '',
                    live_demo_url: projectForm.live_demo_url || '',
                    technologies_used: techList,
                    difficulty_level: 'Easy',
                    project_files: '',
                    lesson_id: lesson.id,
                    time_spent_seconds: elapsedSeconds,
                    keystroke_count: keystrokeCountRef.current + (editor ? editor.telemetry.typed : 0),
                    paste_count: pasteCountRef.current + (editor ? editor.telemetry.pasteEvents : 0),
                }),
                headers()
            );

            if (created?.id && uploadMethod === 'zip' && zipFile) {
                setZipUploading(true);
                try {
                    await uploadZip(created.id, zipFile);
                    setZipMsg(ru ? '✅ ZIP загружен успешно' : '✅ ZIP muvaffaqiyatli yuklandi');
                } catch (err) {
                    // The project row already exists (status stays "Draft" —
                    // create_project() only flips to "Submitted" on the
                    // github_url path, not zip), but nothing else in this
                    // flow runs a fallback /submit for zip uploads. Silently
                    // closing the modal here used to leave the student
                    // believing they'd submitted when nothing was actually
                    // sent for review — keep it open and let them retry
                    // instead (get_lesson_submission already treats a
                    // Draft-status project as "not submitted").
                    setZipMsg(err.message === 'EMPTY_FILE'
                        ? (ru ? '❌ ZIP-файл пустой — загрузка отменена' : "❌ ZIP-fayl bo'sh — yuklash bekor qilindi")
                        : (ru ? '⚠️ Проект создан, но ZIP не загрузился' : '⚠️ Loyiha yaratildi, lekin ZIP yuklanmadi'));
                    setProjectError(ru ? 'ZIP-файл не загрузился. Попробуйте ещё раз.' : "ZIP fayl yuklanmadi. Qayta urinib ko'ring.");
                    return;
                } finally {
                    setZipUploading(false);
                }
            }

            // Editor files: the server zips them and runs the same pipeline
            // as a ZIP upload. On a refusal the project stays "Draft" (like a
            // failed ZIP upload) and the editor stays open with the reason.
            if (created?.id && editor) {
                try {
                    await request(`${API_URL}v1/project/${created.id}/submit-editor`, 'POST',
                        JSON.stringify({files: editor.files}), headers());
                } catch (err) {
                    const data = err?.response?.data;
                    setProjectError(data?.error?.message || data?.detail
                        || (ru ? 'Проект не отправился. Попробуйте ещё раз.' : "Loyiha yuborilmadi. Qayta urinib ko'ring."));
                    return;
                }
            }

            // ZIP and editor uploads already run the full AI review pipeline
            // inside upload_project_zip_by_id; calling submit again would
            // reset the AI-reviewed status back to "Submitted".
            if (created?.id && uploadMethod === 'github') {
                await request(`${API_URL}v1/project/${created.id}/submit`, 'POST', null, headers());
            }

            let fresh = null;
            try {
                fresh = await request(
                    `${API_URL}v1/courses/${course.id}/lessons/${lesson.id}/submission${langParam}`,
                    'GET', null, headers(),
                );
                if (fresh) setProjectSubmission(fresh);
            } catch { /* fall through */ }
            // The submit (or ZIP upload) just consumed one AI review — refresh
            // the budget so the button disables the moment the cap is reached.
            refreshAiQuota();
            setEditorOpen(false);
            setProjectModal(false);
            // ── Code explanation step ────────────────────────────────────────
            if (created?.id) {
                setExplanationProjectId(created.id);
                setExplanationText('');
                setExplanationModal(true);
            }

            // Unlock next lesson ONLY when the project actually passed
            // (backend AI review or teacher review sets passed=true when
            // points_earned >= pass_threshold and status == "Approved").
            // A submitted-but-not-yet-reviewed or Rejected project must NOT
            // create a LessonCompletion — the student has to re-submit.
            if (!lesson.completed && fresh?.passed === true) {
                onComplete();
                setJustCompleted(true);
                const isLastLesson = currentIndex === allLessons.length - 1;
                if (isLastLesson && course.id) {
                    try {
                        await request(
                            `${API_URL}v1/achievements/check-and-earn-certificate?course_id=${course.id}`,
                            'POST', null, headers()
                        );
                    } catch (e) {
                        console.warn('check-and-earn-certificate failed:', e);
                    }
                }
            }
        } catch (err) {
            // 429 = the 10-minute cooldown between submissions; show the
            // server's "wait N minutes" text instead of the generic error.
            const data = err?.response?.data;
            setProjectError(err?.status === 429
                ? (data?.error?.message || data?.detail || (ru ? 'Следующий проект можно отправить через 10 минут.' : 'Keyingi loyihani 10 daqiqadan keyin topshiring.'))
                : (ru ? 'Ошибка при отправке. Проверьте данные и попробуйте ещё раз.' : "Yuborishda xatolik. Ma'lumotlarni tekshirib, qayta urinib ko'ring."));
        } finally {
            setProjectSaving(false);
        }
    };

    const handleMethodChange = (method) => {
        setUploadMethod(method);
        setFormErrors(e => ({...e, github_url: '', zip: ''}));
        if (method === 'github') setZipFile(null);
        if (method !== 'github') setProjectForm(f => ({...f, github_url: ''}));
        if (method === 'editor') setZipFile(null);
    };

    const closeProjectModal = () => {
        setProjectModal(false);
        setEditorOpen(false);
        setProjectError('');
        setZipFile(null);
        setZipMsg('');
        setFormErrors({});
        setUploadMethod('github');
    };

    const isSubmitDisabled = () => {
        if (quotaExhausted) return true;
        if (projectSaving) return true;
        if (uploadMethod === 'github') return !projectForm.github_url.trim();
        if (uploadMethod === 'editor') return false;   // the button opens the editor
        if (!zipFile) return true;
        if (zipFile.size === 0) return true;
        if (zipFile.size > 15 * 1024 * 1024) return true;
        return false;
    };

    return (
        <div className="slp-page">
        <div className="slp-container">

            {/* ──────────── TOP BAR ──────────── */}
            <div className="slp-top-bar">
                <div className="slp-breadcrumb">
                    <button className="slp-bc-btn" onClick={() => onBack('courses')}>{ru ? '🏠 Курсы' : '🏠 Kurslar'}</button>
                    <span className="slp-bc-sep">›</span>
                    <button className="slp-bc-btn" onClick={() => onBack('course')}>{course.title}</button>
                    <span className="slp-bc-sep">›</span>
                    <span className="slp-bc-current">{lesson.title}</span>
                </div>
                <div className="slp-top-actions">
                    <div className="slp-nav-btns">
                        <button className="slp-nav-btn" onClick={() => prevLesson && onNavigate(prevLesson)} disabled={!prevLesson}>
                            {ru ? '← Пред.' : '← Oldingi'}
                        </button>
                        <button className="slp-nav-btn"
                                onClick={() => !nextBlocked && nextLesson && onNavigate(nextLesson)}
                                disabled={!nextLesson || nextBlocked}
                                title={
                                    !nextBlocked ? ''
                                    : projectPending ? (ru ? 'Ожидание проверки проекта' : 'Loyiha tekshiruvi kutilmoqda')
                                    : projectFailed ? (ru ? `Нужно ${passThreshold}/100 (сейчас ${projectScore})` : `${passThreshold}/100 kerak (hozir ${projectScore})`)
                                    : (ru ? 'Сначала сдайте проект' : 'Avval loyihani topshiring')
                                }>
                            {ru ? 'След. →' : 'Keyingi →'}
                        </button>
                    </div>
                    <div className="slp-lang" role="group" aria-label="Til / Язык">
                        <button type="button" className={`slp-lang-btn ${!ru ? 'is-active' : ''}`} onClick={() => { if (ru) toggleLang(); }}>UZ</button>
                        <button type="button" className={`slp-lang-btn ${ru ? 'is-active' : ''}`} onClick={() => { if (!ru) toggleLang(); }}>RU</button>
                    </div>
                    <button className="slp-exit-btn" onClick={() => setExitModal(true)}>{ru ? '✕ Выйти' : '✕ Chiqish'}</button>
                </div>
            </div>

            {/* ──────────── SIDE RAILS: vocab (left) + reading navigator (right) ──────────── */}
            {isDemo && <DemoBanner />}
            {!isDemo && <LessonVocabPanel lessonId={lesson.id} ru={ru} />}
            {!isDemo && (
                <LessonCompanion
                    lesson={lesson}
                    currentIndex={currentIndex}
                    allLessons={allLessons}
                    isDone={isDone}
                    ru={ru}
                />
            )}

            {/* ──────────── LESSON HEADER ──────────── */}
            <div className="slp-lesson-hero">
                <div className="slp-hero-left">
                    {lesson.chapter && <span className="slp-chapter-badge">{lesson.chapter}</span>}
                    <h1>{lesson.title}</h1>
                    <div className="slp-hero-meta">
                        <span className="slp-lesson-progress-text">{ru ? `Урок ${currentIndex + 1} из ${allLessons.length}` : `${currentIndex + 1}-dars / ${allLessons.length}`}</span>
                        {totalSections > 0 && <span className="slp-sections-count">· {totalSections} {ru ? 'раздела' : "bo'lim"}</span>}
                        {isDone && <span className="slp-hero-done-badge">{ru ? '✓ Пройден' : "✓ O'tilgan"}</span>}
                    </div>
                    <div className="slp-lesson-progress-bar-wrap">
                        <div className="slp-lesson-progress-bar"
                             style={{width: `${((currentIndex + (isDone ? 1 : 0)) / allLessons.length) * 100}%`}}/>
                    </div>
                </div>
                {!isDone && !projectSection && (
                    <div className="slp-hero-right">
                        <button
                            className="slp-complete-btn"
                            onClick={handleComplete}
                            disabled={completing}
                        >
                            {completing ? (ru ? 'Сохранение…' : 'Saqlanmoqda…') : (ru ? 'Отметить как пройденный' : "O'tilgan deb belgilash")}
                        </button>
                    </div>
                )}
            </div>

            {/* ──────────── VOCABULARY PREP CARD ──────────── */}
            <LessonVocabCard courseId={lesson.course_id} lessonId={lesson.id} canAddAll={!isDemo} />

            {/* ──────────── CONTENT BLOCKS ──────────── */}
            <LessonContentBlocks
                lesson={lesson}
                course={course}
                activeSection={activeSection}
                setActiveSection={setActiveSection}
                exerciseSubmissions={exerciseSubmissions}
                submissionsReady={submissionsReady}
                copiedId={copiedId}
                copyCode={copyCode}
                downloadingFile={downloadingFile}
                handleDownloadFile={handleDownloadFile}
                fileDownloadError={fileDownloadError}
                recordVideoWatch={recordVideoWatch}
                projectStatus={{
                    done: projectDone,
                    pending: projectPending,
                    failed: projectFailed,
                    score: projectScore,
                    section: projectSection,
                    loading: projectStatusLoading,
                    submission: projectSubmission,
                    passThreshold,
                    quotaExhausted,
                    quotaMessage,
                }}
                onProjectOpen={handleProjectModalOpen}
            />

            {/* ──────────── LESSON FEEDBACK ──────────── */}
            {lesson?.id && !isDemo && <LessonFeedbackWidget lessonId={lesson.id}/>}

            {/* ──────────── BOTTOM NAV ──────────── */}
            <div className="slp-bottom-nav">
                <button className="slp-bottom-btn prev" onClick={() => prevLesson && onNavigate(prevLesson)} disabled={!prevLesson}>
                    {ru ? '← Предыдущий урок' : '← Oldingi dars'}
                </button>
                {nextBlocked ? (
                    <div className="slp-next-locked">
                        {projectPending
                            ? <><Lock size={14} aria-hidden="true" /> {ru ? 'Ожидание проверки проекта' : 'Loyiha tekshiruvi kutilmoqda'}</>
                            : projectFailed
                                ? <><Lock size={14} aria-hidden="true" /> {ru ? `Нужно набрать ${passThreshold}/100 — текущий ${projectScore}` : `${passThreshold}/100 to'plash kerak — hozir ${projectScore}`}</>
                                : <><Lock size={14} aria-hidden="true" /> {ru ? 'Сначала сдайте проект' : 'Avval loyihani topshiring'}</>}
                    </div>
                ) : isDone && nextLesson ? (
                    <button className="slp-bottom-btn next primary" onClick={() => onNavigate(nextLesson)}>
                        {ru ? 'Следующий урок →' : 'Keyingi dars →'}
                    </button>
                ) : !isDone && !projectSection ? (
                    <button
                        className="slp-bottom-btn complete"
                        onClick={handleComplete}
                        disabled={completing}
                    >
                        {completing ? (ru ? '⏳ Сохранение…' : '⏳ Saqlanmoqda…') : (ru ? '✓ Отметить и продолжить' : '✓ Belgilash va davom etish')}
                    </button>
                ) : isDone && !nextLesson ? (
                    <button className="slp-bottom-btn done-label" disabled>{ru ? '🎉 Курс завершён!' : '🎉 Kurs tugadi!'}</button>
                ) : null}
            </div>

            {/* ──────────── EXIT MODAL ──────────── */}
            {exitModal && ReactDOM.createPortal(
                <div className="slp-overlay" onClick={() => setExitModal(false)}>
                    <div className="slp-exit-modal" onClick={e => e.stopPropagation()}>
                        <div className="slp-exit-icon">📖</div>
                        <h4>{ru ? 'Выйти из урока?' : 'Darsdan chiqasizmi?'}</h4>
                        <p>{ru ? 'Куда вы хотите перейти?' : 'Qayerga oʻtmoqchisiz?'}</p>
                        <div className="slp-exit-actions">
                            <button className="slp-exit-opt course" onClick={() => { setExitModal(false); onBack('course'); }}>
                                {ru ? `📚 К курсу «${course.title}»` : `📚 «${course.title}» kursiga`}
                            </button>
                            <button className="slp-exit-opt courses" onClick={() => { setExitModal(false); onBack('courses'); }}>
                                {ru ? '🏠 Ко всем курсам' : '🏠 Barcha kurslarga'}
                            </button>
                            <button className="slp-exit-cancel" onClick={() => setExitModal(false)}>
                                {ru ? 'Остаться в уроке' : 'Darsda qolish'}
                            </button>
                        </div>
                    </div>
                </div>,
                document.body
            )}

            {/* ──────────── PROJECT MODAL ──────────── */}
            <LessonProjectModal
                isOpen={projectModal}
                onClose={closeProjectModal}
                projectSection={projectSection}
                uploadMethod={uploadMethod}
                onMethodChange={handleMethodChange}
                projectForm={projectForm}
                setProjectForm={setProjectForm}
                formErrors={formErrors}
                setFormErrors={setFormErrors}
                zipFile={zipFile}
                setZipFile={setZipFile}
                zipUploading={zipUploading}
                zipMsg={zipMsg}
                projectError={projectError}
                projectSaving={projectSaving}
                isSubmitDisabled={isSubmitDisabled}
                onSubmit={() => handleProjectSubmit()}
                onOpenEditor={() => { setProjectError(''); setEditorOpen(true); }}
                quotaExhausted={quotaExhausted}
                quotaMessage={quotaMessage}
                keystrokeCountRef={keystrokeCountRef}
                pasteCountRef={pasteCountRef}
            />

            {editorOpen && (
                <ProjectEditor
                    lessonId={lesson.id}
                    onClose={() => { setEditorOpen(false); setProjectError(''); }}
                    onSubmit={(payload) => handleProjectSubmit(payload)}
                    submitting={projectSaving}
                    error={projectError}
                />
            )}

            {/* ── Code explanation modal ─────────────────────────────────── */}
            {explanationModal && ReactDOM.createPortal(
                <div className="slp-modal-overlay" onClick={() => setExplanationModal(false)}>
                    <div className="slp-modal-box" onClick={e => e.stopPropagation()} style={{maxWidth: 520}}>
                        <div className="slp-modal-header">
                            <h3>{ru ? 'Объясните код' : 'Kodni tushuntiring'}</h3>
                            <button className="slp-modal-close" onClick={() => setExplanationModal(false)}>✕</button>
                        </div>
                        <div className="slp-modal-body">
                            <p style={{marginBottom: 12, color: '#555', fontSize: 14}}>
                                {ru
                                    ? 'Вы успешно сдали проект! Чтобы преподаватель лучше понял ваш код — коротко объясните, что вы сделали и как это работает.'
                                    : "Loyihangizni muvaffaqiyatli topshirdingiz! O'qituvchiga kodni yaxshiroq tushunishi uchun — nima qilganingizni va qanday ishlashini qisqacha tushuntiring."}
                            </p>
                            <label style={{fontWeight: 600, fontSize: 13, display: 'block', marginBottom: 6}}>
                                {ru ? 'Объясните свой код своими словами:' : "Kodingizni o'z so'zlaringiz bilan tushuntiring:"}
                            </label>
                            <textarea
                                rows={6}
                                style={{width:'100%', padding:'10px', borderRadius: 8, border:'1px solid #ddd', fontSize: 14, resize: 'vertical'}}
                                placeholder={ru
                                    ? 'Например: В файле counter.js я использовал addEventListener, чтобы поймать событие click. Каждый раз при нажатии кнопки переменная count увеличивается на 1 и выводится на экран через innerHTML...'
                                    : "Masalan: Men counter.js faylida click hodisasini ushlash uchun addEventListener ishlatdim. Har safar tugma bosilganda count o'zgaruvchisi 1 ga ortadi va innerHTML orqali ekranga chiqaradi..."}
                                value={explanationText}
                                onChange={e => setExplanationText(e.target.value)}
                            />
                        </div>
                        <div className="slp-modal-footer">
                            <button className="slp-modal-cancel" onClick={() => setExplanationModal(false)}>
                                {ru ? 'Пропустить' : "O'tkazib yuborish"}
                            </button>
                            <button
                                className="slp-modal-submit"
                                disabled={explanationSaving || explanationText.trim().length < 20}
                                onClick={async () => {
                                    if (!explanationProjectId || explanationText.trim().length < 20) return;
                                    setExplanationSaving(true);
                                    try {
                                        await request(
                                            `${API_URL}v1/project/${explanationProjectId}/explanation`,
                                            'PATCH',
                                            JSON.stringify({explanation: explanationText.trim()}),
                                            headers()
                                        );
                                    } catch { /* best-effort */ }
                                    setExplanationSaving(false);
                                    setExplanationModal(false);
                                }}
                            >
                                {explanationSaving ? (ru ? 'Сохранение...' : 'Saqlanmoqda...') : (ru ? 'Отправить' : 'Yuborish')}
                            </button>
                        </div>
                    </div>
                </div>,
                document.body
            )}

            {!isDemo && <DictSelectionPopup lessonId={lesson.id}/>}
            {!isDemo && <LessonDictionaryDrawer lessonId={lesson.id}/>}

            {demoNotice && (
                <div role="dialog" aria-modal="true" onClick={() => setDemoNotice(false)} style={{
                    position: 'fixed', inset: 0, background: 'rgba(0,0,0,.5)', zIndex: 2000,
                    display: 'flex', alignItems: 'center', justifyContent: 'center', padding: 16,
                }}>
                    <div onClick={(e) => e.stopPropagation()} style={{
                        background: '#fff', color: '#1b1b2f', borderRadius: 16, padding: '24px 22px',
                        maxWidth: 420, width: '100%', textAlign: 'center', boxShadow: '0 20px 60px rgba(0,0,0,.3)',
                    }}>
                        <div style={{ fontSize: 38 }}>🔒</div>
                        <h3 style={{ margin: '8px 0' }}>{ru ? 'Недоступно в демо-режиме' : "Demo rejimida yopiq"}</h3>
                        <p style={{ margin: '0 0 16px', lineHeight: 1.5 }}>
                            {ru
                                ? 'Отправка проектов доступна только ученикам курса. Чтобы начать учиться, обратитесь к администратору.'
                                : "Loyiha topshirish faqat kursga yozilgan o'quvchilar uchun. O'qishni boshlash uchun administratorga murojaat qiling."}
                        </p>
                        <button className="slp-exit-btn" onClick={() => setDemoNotice(false)}>{ru ? 'Понятно' : 'Tushunarli'}</button>
                    </div>
                </div>
            )}

            {showCelebration && (
                <CelebrationOverlay
                    score={projectScore}
                    onDone={() => setShowCelebration(false)}
                />
            )}
        </div>
        </div>
    );
};

export default StudentLessonPage;
