// Students see a block's exercises sorted by `order` (LessonExercise.js), and the
// editor save sends only fields that changed. So moving an exercise must change
// `order` itself — and only for the exercises whose position changed, so a save
// PUTs just those.

const isStrictlyIncreasing = (list) => list.every((e, i) => i === 0 || (e.order || 0) > (list[i - 1].order || 0));

/** Move the exercise at `idx` by `dir` (-1 up, +1 down); returns a new list (or the same one if nothing moves). */
export const moveExerciseInList = (list, idx, dir) => {
    const t = idx + dir;
    if (idx < 0 || idx >= list.length || t < 0 || t >= list.length) return list;
    // Stored orders that can't express the list order (legacy all-0, duplicates): renumber once.
    const base = isStrictlyIncreasing(list)
        ? [...list]
        : list.map((e, i) => ((e.order || 0) === i ? e : { ...e, order: i }));
    const a = base[idx];
    const b = base[t];
    base[idx] = { ...b, order: a.order || 0 };
    base[t] = { ...a, order: b.order || 0 };
    return base;
};

/** `order` for an exercise added at the end of the block. */
export const nextExerciseOrder = (list) => (list.length ? Math.max(...list.map(e => e.order || 0)) + 1 : 0);
