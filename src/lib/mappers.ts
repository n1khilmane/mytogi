import type { BackendTask, BackendAISuggestion, BackendCommitment, BackendSubTask, BackendDraft } from '@/lib/api';
import type { Task, AISuggestion, SubTask, TaskStatus, Priority } from '@/types/task';
import type { DraftCommitment } from '@/data/mockDrafts';

// --- Priority Mapping ---

function backendPriorityToNumber(p: number | null | undefined): Priority {
  if (p == null) return 50;
  return Math.max(0, Math.min(100, Math.round(p)));
}

export function numberToBackendPriority(n: number): number {
  return Math.max(0, Math.min(100, Math.round(n)));
}

// --- Deal Value Mapping ---

/** Format a numeric deal value (in dollars) as a compact display string: $X / $XK / $X.XM. */
function formatDealValue(v: number | null | undefined): string | undefined {
  if (v == null || !Number.isFinite(v) || v <= 0) return undefined;
  if (v >= 1_000_000) {
    const m = v / 1_000_000;
    return `$${m % 1 === 0 ? m.toFixed(0) : m.toFixed(1)}M`;
  }
  if (v >= 1_000) return `$${Math.round(v / 1_000)}K`;
  return `$${Math.round(v)}`;
}

/** Parse a UI deal value string ("$180K", "$1.2M", "180000") into a numeric dollar amount. */
export function parseDealValue(s: string | null | undefined): number | null {
  if (s == null) return null;
  const cleaned = String(s).trim();
  if (!cleaned) return null;
  const num = parseFloat(cleaned.replace(/[^0-9.]/g, ''));
  if (!Number.isFinite(num)) return null;
  if (/m/i.test(cleaned)) return num * 1_000_000;
  if (/k/i.test(cleaned)) return num * 1_000;
  return num;
}

// --- Status Mapping ---

const STATUS_BACKEND_TO_UI: Record<string, TaskStatus> = {
  needs_attention: 'needs-attention',
  not_categorized: 'not-categorized',
  scheduled: 'scheduled',
  pending: 'pending',
  completed: 'completed',
};

const STATUS_UI_TO_BACKEND: Record<string, string> = {
  'needs-attention': 'needs_attention',
  'not-categorized': 'not_categorized',
  scheduled: 'scheduled',
  pending: 'pending',
  completed: 'completed',
};

function backendStatusToUI(s: string | null | undefined): TaskStatus {
  if (!s) return 'not-categorized';
  return STATUS_BACKEND_TO_UI[s] ?? 'not-categorized';
}

export function uiStatusToBackend(s: TaskStatus): BackendTask['status'] {
  return (STATUS_UI_TO_BACKEND[s] ?? 'not_categorized') as BackendTask['status'];
}

// --- Full Object Transformations ---

function mapSubtask(s: BackendSubTask): SubTask {
  return {
    id: s.id,
    title: s.title,
    completed: s.completed,
  };
}

/** Card "why" text: generated rationale first, description as the pre-v2.8 fallback;
 *  hidden entirely when the winning text only repeats the title. Mirrors the
 *  extension's SuggestionCard rule so web and extension never disagree. */
export function pickReasoning(
  detectionReasoning: string | null | undefined,
  description: string | null | undefined,
  title: string | null | undefined,
): string | undefined {
  const text = (detectionReasoning || description || '').trim();
  if (!text || text === (title ?? '').trim()) return undefined;
  return text;
}

export function backendTaskToUI(t: BackendTask): Task {
  // Reconstruct scheduledTime when status is 'scheduled' and dueDate encodes a time
  let scheduledTime: Task['scheduledTime'] = undefined;
  if (t.status === 'scheduled' && t.dueDate) {
    const d = new Date(t.dueDate);
    const startHour = d.getHours() + d.getMinutes() / 60;
    scheduledTime = {
      date: d,
      startHour,
      durationMinutes: t.estimatedMinutes ?? 30,
    };
  }

  return {
    id: t.id,
    title: t.title,
    description: t.description ?? undefined,
    priority: backendPriorityToNumber(t.priority),
    status: backendStatusToUI(t.status),
    estimatedMinutes: t.estimatedMinutes ?? undefined,
    dueDate: t.dueDate ? new Date(t.dueDate) : undefined,
    inferredDueDate: t.inferredDueDate ? new Date(t.inferredDueDate) : undefined,
    reminderDate: t.reminderDate ? new Date(t.reminderDate) : undefined,
    completedAt: t.completedAt ? new Date(t.completedAt) : undefined,
    createdAt: new Date(t.createdAt),
    source: (t.source as Task['source']) ?? undefined,
    sourceRef: t.sourceRef ?? undefined,
    sourceId: t.sourceId ?? undefined,
    sourceThreadId: t.sourceThreadId ?? undefined,
    sourceSender: t.sourceSender ?? undefined,
    sourceSubject: t.sourceSubject ?? undefined,
    notes: t.notes ?? undefined,
    contextReasoning: t.contextReasoning ?? undefined,
    subtasks: (t.subtasks || []).map(mapSubtask),
    scheduledTime,
    dealId: t.dealId ?? null,
    dealValue: formatDealValue(t.dealValue),
    link: t.link ?? undefined,
    linkLabel: t.linkLabel ?? undefined,
    area: t.category ?? undefined,
    parentId: t.parentId ?? null,
    childPosition: t.childPosition ?? 0,
    agendaOrder: t.agendaOrder ?? null,
    pendingSince: t.pendingSince ? new Date(t.pendingSince) : undefined,
    blocker: t.blocker
      ? {
          text: t.blocker.text,
          personName: t.blocker.personName ?? undefined,
          personInitials: t.blocker.personInitials ?? undefined,
          setAt: new Date(t.blocker.setAt),
        }
      : undefined,
    awaitingParty: t.awaitingParty ?? undefined,
    followUpsSent: t.followUpsSent ?? undefined,
    followUpDraftReady: t.followUpDraftReady ?? undefined,
    commitmentId: t.commitmentId ?? undefined,
    mergeKey: t.mergeKey ?? null,
    compositionOrigin: t.compositionOrigin ?? null,
    atomicRecord: t.atomicRecord ?? null,
  };
}

export function backendSuggestionToUI(s: BackendAISuggestion): AISuggestion {
  return {
    id: s.id,
    title: s.title,
    description: s.description ?? undefined,
    suggestedPriority: backendPriorityToNumber(s.suggestedPriority),
    estimatedMinutes: s.estimatedMinutes ?? 15,
    source: (s.source as AISuggestion['source']) ?? 'email',
    sourceRef: s.sourceRef ?? '',
    suggestedStatus: backendStatusToUI(s.suggestedStatus) as AISuggestion['suggestedStatus'],
    suggestedDueDate: s.suggestedDueDate ? new Date(s.suggestedDueDate) : undefined,
    createdAt: new Date(s.createdAt),
    isQuickTask: s.isQuickTask,
    sourceId: s.sourceId ?? undefined,
    sourceThreadId: s.sourceThreadId ?? undefined,
    sourceSender: s.sourceSender ?? undefined,
    sourceSubject: s.sourceSubject ?? undefined,
    expiredAt: s.expiredAt ? new Date(s.expiredAt) : undefined,
    expiryReason: (s.expiryReason as AISuggestion['expiryReason']) ?? undefined,
  };
}

/**
 * Convert a backend Commitment (new pipeline) into the UI's AISuggestion shape.
 * The UI type is reused so existing components render commitments without changes.
 * Field-level mapping notes:
 *  - `sourceRef` doubles as both the email subject (compatibility) and `sourceSubject`.
 *  - `expiryReason` only fires from the dismiss flow when the user redetects or expiry job runs.
 */
export function backendCommitmentToUI(c: BackendCommitment): AISuggestion {
  return {
    id: c.id,
    title: c.title || (c.description ? c.description.slice(0, 80) : ''),
    description: c.description ?? undefined,
    suggestedPriority: backendPriorityToNumber(c.suggestedPriority),
    estimatedMinutes: c.estimatedMinutes,
    source: (c.sourceType as AISuggestion['source']) ?? 'email',
    sourceRef: c.sourceRef ?? '',
    suggestedStatus: backendStatusToUI(c.suggestedStatus) as AISuggestion['suggestedStatus'],
    suggestedDueDate: c.suggestedDueDate ? new Date(c.suggestedDueDate) : undefined,
    createdAt: new Date(c.createdAt),
    isQuickTask: c.isQuickTask,
    sourceId: c.sourceId ?? undefined,
    sourceThreadId: c.sourceThreadId ?? undefined,
    sourceSender: c.sourceSender ?? undefined,
    sourceSubject: c.sourceRef ?? undefined,
    // Brain-icon "why" = the generated rationale, never the source excerpt (it echoes the
    // email). Pre-v2.8 rows fall back to the description. Same rule as the extension's
    // SuggestionCard: whichever text wins is hidden when it only repeats the title.
    reasoning: pickReasoning(c.detectionReasoning, c.description, c.title),
    expiredAt: undefined,  // commitments expose lifecycle via status; UI doesn't need timestamp here
    expiryReason: undefined,
  };
}

export function backendDraftToUI(d: BackendDraft): DraftCommitment {
  return {
    id: d.id,
    title: d.title,
    addedAt: new Date(d.addedAt),
    filledFields: d.filledFields ?? {},
    missingFields: d.missingFields ?? [],
    isCustomerFacing: d.isCustomerFacing,
    hasTemporalLanguage: d.hasTemporalLanguage,
    hasExternalParty: d.hasExternalParty,
  };
}

/** Convert partial UI task updates to backend-shaped object for PATCH */
export function uiTaskToBackendUpdate(updates: Partial<Task>): Record<string, unknown> {
  const result: Record<string, unknown> = {};

  if (updates.title !== undefined) result.title = updates.title;
  if ('description' in updates) result.description = updates.description ?? null;
  if (updates.priority !== undefined) result.priority = numberToBackendPriority(updates.priority);
  if (updates.status !== undefined) result.status = uiStatusToBackend(updates.status);
  if ('estimatedMinutes' in updates) result.estimatedMinutes = updates.estimatedMinutes ?? null;
  // Key-presence (not `!== undefined`) so an explicit clear — dueDate set to undefined —
  // persists as null instead of being silently dropped. Callers that don't touch the due
  // date omit the key entirely, so they're unaffected.
  if ('dueDate' in updates) result.dueDate = updates.dueDate ? updates.dueDate.toISOString() : null;
  if ('reminderDate' in updates) result.reminderDate = updates.reminderDate ? updates.reminderDate.toISOString() : null;
  if ('notes' in updates) result.notes = updates.notes ?? null;
  if (updates.dealValue !== undefined) result.dealValue = parseDealValue(updates.dealValue);
  if (updates.dealId !== undefined) result.dealId = updates.dealId ?? null;
  if ('link' in updates) result.link = updates.link ?? null;
  if ('linkLabel' in updates) result.linkLabel = updates.linkLabel ?? null;
  // UI "area" maps to the backend "category" column; null clears it.
  if ('area' in updates) result.category = updates.area ?? null;
  // Awaiting/blocker — persisted in backend Task.flags JSONB.
  if (updates.pendingSince !== undefined) {
    result.pendingSince = updates.pendingSince ? updates.pendingSince.toISOString() : null;
  }
  if (updates.blocker !== undefined) {
    result.blocker = updates.blocker
      ? {
          text: updates.blocker.text,
          personName: updates.blocker.personName ?? null,
          personInitials: updates.blocker.personInitials ?? null,
          setAt: updates.blocker.setAt.toISOString(),
        }
      : null;
  }
  if (updates.awaitingParty !== undefined) result.awaitingParty = updates.awaitingParty ?? null;

  return result;
}
