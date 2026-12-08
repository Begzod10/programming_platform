import { apiToExercise, exerciseToApi, lessonToApi } from './helpers';

// Saving from the teacher lesson editor. Exercises live in their own DB rows; sections_json only
// keeps `{id}` stubs pointing at them (the lesson GET hydrates stubs for rendering, without answer
// keys). So the editor loads the full rows, and a save sends only what the teacher changed:
// a no-op save sends nothing, and fields the teacher never touched are never overwritten.

const exerciseSections = (sections) => (sections || []).filter(s => s.type === 'exercise');
const allExercises = (sections) => exerciseSections(sections).flatMap(s => s.exercises || []);

/** Replace every exercise that has a DB row with the full row (answer keys included), in editor form. */
export const hydrateEditorLesson = (lesson, rows) => {
    if (!lesson) return lesson;
    const byId = new Map((rows || []).map(r => [String(r.id), r]));
    return {
        ...lesson,
        sections: (lesson.sections || []).map(sec => sec.type !== 'exercise' ? sec : {
            ...sec,
            exercises: (sec.exercises || []).map(ex => {
                const row = ex.id != null ? byId.get(String(ex.id)) : null;
                if (row) return apiToExercise(row);
                // No row: a snapshot embedded in sections_json (kept as is) or a dangling stub.
                return { ...apiToExercise({ ...ex, id: ex.id }), _noRow: true, _raw: ex };
            }),
        }),
    };
};

/** sections_json as stored: exercises become `{id}` stubs, the made-up project block is dropped. */
const sectionsForApi = (sections, createdIds) => (sections || [])
    .filter(s => !s._injected)
    .map(s => s.type !== 'exercise' ? s : {
        ...s,
        exercises: (s.exercises || []).map(ex => {
            if (ex._noRow) return ex._raw;
            const id = ex.id ?? createdIds[ex._localId];
            return id != null ? { id } : null;
        }).filter(Boolean),
    });

const lessonBody = (form, createdIds) => ({
    ...lessonToApi(form),
    sections_json: JSON.stringify(sectionsForApi(form.sections, createdIds)),
});

const changedFields = (before, after) => {
    const out = {};
    Object.keys(after).forEach(k => {
        if (JSON.stringify(before[k]) !== JSON.stringify(after[k])) out[k] = after[k];
    });
    return out;
};

/**
 * Save the editor form. `send(url, method, bodyObject)` performs one request and rejects on error.
 * `original` is the lesson as the editor opened it (null for a new lesson).
 * Order: new exercises first, then changed exercises, then the lesson (with stubs), then deletions,
 * so a failure never leaves the lesson pointing at exercises that do not exist.
 * Returns the lesson id.
 */
export const saveLessonFlow = async (send, { lessonsUrl, original, form, newOrder = 0 }) => {
    let lessonId = original?.id;
    const createdIds = {};

    if (!original) {
        const created = await send(lessonsUrl, 'POST', { ...lessonBody(form, {}), order: newOrder });
        lessonId = created?.id;
    }
    const exUrl = `${lessonsUrl}/${lessonId}/exercises`;

    const formExercises = allExercises(form.sections);
    const newOnes = formExercises.filter(ex => ex.id == null);
    for (let i = 0; i < newOnes.length; i += 1) {
        const ex = newOnes[i];
        const saved = await send(exUrl, 'POST', { ...exerciseToApi(ex), order: ex.order || formExercises.indexOf(ex) });
        createdIds[ex._localId] = saved.id;
    }

    const originalById = new Map(allExercises(original?.sections).filter(e => e.id != null).map(e => [String(e.id), e]));
    for (const ex of formExercises) {
        if (ex.id == null || ex._noRow) continue;
        const before = originalById.get(String(ex.id));
        if (!before) continue;
        const patch = changedFields(exerciseToApi(before), exerciseToApi(ex));
        if (Object.keys(patch).length) await send(`${exUrl}/${ex.id}`, 'PUT', patch);
    }

    if (original) {
        const patch = changedFields(lessonBody(original, {}), lessonBody(form, createdIds));
        if (Object.keys(patch).length) await send(`${lessonsUrl}/${lessonId}`, 'PUT', patch);
    } else if (newOnes.length) {
        await send(`${lessonsUrl}/${lessonId}`, 'PUT', { sections_json: lessonBody(form, createdIds).sections_json });
    }

    const keptIds = new Set(formExercises.filter(e => e.id != null).map(e => String(e.id)));
    for (const [id, ex] of originalById) {
        if (!keptIds.has(id) && !ex._noRow) await send(`${exUrl}/${id}`, 'DELETE', null);
    }
    return lessonId;
};
