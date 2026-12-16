// Human-readable label + detail line for one TeamProjectEvent row (see GET
// /teams/{team_id}/events). event_type -> label mirrors every write site in
// the backend (team_project_service.py, team_project_planner.py,
// team_project_task_review.py, team_project.py) — add an entry here
// whenever a new event_type is introduced there.
//
// Extracted into its own module (not defined inline in
// TeacherTeamProjectDetail.js, which imports react-router-dom v7 — ESM-only,
// unresolvable by this project's CRA/Jest CommonJS config) so it can be
// unit-tested directly, same reasoning as isStuckWithNoManualPlan.js.
const EVENT_LABELS = {
    team_formed: 'Jamoa tuzildi',
    plan_generated: 'AI reja yaratdi',
    plan_generation_failed: "AI reja yarata olmadi",
    plan_generated_fallback: "AI matn yoza olmadi — reja avtomatik tuzildi",
    plan_requirements_added: "Talablar vazifalarga avtomatik qo'shildi",
    plan_created_manually: "O'qituvchi qo'lda reja tuzdi",
    task_reassigned: 'Vazifa qayta tayinlandi',
    team_finalized: 'Jamoa loyihani yakunladi',
    points_awarded: 'Ballar berildi',
    task_reviewed: 'Vazifa AI tomonidan tekshirildi',
    task_submitted: 'Vazifa topshirildi',
    task_reviewed_by_teacher: "Vazifa o'qituvchi tomonidan baholandi",
    task_deleted: "Vazifa o'chirildi",
    tasks_deleted_bulk: "Barcha vazifalar o'chirildi",
    deadline_extended: 'Muddat uzaytirildi',
    plan_regenerated: 'Reja qayta yaratildi',
    peer_ratings_submitted: "A'zolar bir-birini baholadi",
    stack_changed: "Texnologiya o'zgartirildi",
    task_edited: 'Vazifa tahrirlandi',
    team_closed: "O'qituvchi jamoani yopdi",
};

export function formatTeamEvent(event) {
    const label = EVENT_LABELS[event.event_type] || event.event_type;
    const p = event.payload || {};
    let detail = '';

    switch (event.event_type) {
        case 'plan_generated':
            detail = `${p.task_count ?? '?'} ta vazifa${p.provider ? ` (${p.provider})` : ''}`;
            break;
        case 'plan_generation_failed':
            detail = p.error || '';
            break;
        case 'plan_generated_fallback':
            // A static site: the split was valid but the AI text failed, so code wrote plain task texts.
            detail = `${p.task_count ?? '?'} ta vazifa${p.error ? ` — ${p.error}` : ''}`;
            break;
        case 'plan_requirements_added':
            // The AI left these teacher requirements out; code appended them to the lightest member's task.
            detail = (p.requirements || []).join('; ');
            break;
        case 'plan_created_manually':
            detail = `${p.task_count ?? '?'} ta vazifa`;
            break;
        case 'task_reassigned':
            detail = `Vazifa #${p.task_id ?? '?'}`;
            break;
        case 'points_awarded':
            detail = p.grade ? `Baho: ${p.grade}` : '';
            break;
        case 'task_reviewed':
            detail = `${p.score ?? '?'}/100 — ${p.approved ? 'tasdiqlandi' : 'rad etildi'}`;
            break;
        case 'task_submitted':
            detail = `Vazifa #${p.task_id ?? '?'} (${p.kind === 'zip' ? 'ZIP' : 'GitHub'})`;
            break;
        case 'task_reviewed_by_teacher':
            detail = `Vazifa #${p.task_id ?? '?'} — ${p.decision === 'approve' ? 'tasdiqlandi' : "o'zgartirish so'raldi"}`;
            break;
        case 'task_deleted':
            detail = p.title || `Vazifa #${p.task_id ?? '?'}`;
            break;
        case 'tasks_deleted_bulk':
            detail = `${p.deleted ?? '?'} ta vazifa`;
            break;
        case 'deadline_extended':
            detail = `+${p.days ?? '?'} kun, ${p.tasks ?? '?'} ta vazifa`;
            break;
        case 'plan_regenerated':
            detail = `${p.deleted_tasks ?? '?'} ta eski vazifa o'chirildi`;
            break;
        case 'stack_changed':
            detail = p.from && p.to ? `${p.from} → ${p.to}` : (p.to || '');
            break;
        case 'task_edited':
            detail = `Vazifa #${p.task_id ?? '?'}`;
            break;
        case 'peer_ratings_submitted':
            detail = `${p.count ?? '?'} ta baho`;
            break;
        default:
            detail = '';
    }

    return { label, detail };
}
