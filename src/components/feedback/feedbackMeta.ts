import {
  feedbackApi,
  type FeedbackArea,
  type FeedbackDashboardRow,
  type FeedbackDevStatus,
  type FeedbackFeature,
  type FeedbackPriority,
  type FeedbackTicketType,
  type FeedbackVerifyStep,
} from '@/lib/api';

// Shared labels / colours for the feedback tracker (docs/specs/feedback-tracker/spec.md).

export const STATUS_META: Record<FeedbackDevStatus, { label: string; dot: string; hint?: string }> = {
  new: { label: 'New', dot: 'bg-slate-400', hint: '2 working days' },
  in_progress: { label: 'In Progress', dot: 'bg-sky-500', hint: 'Start date set' },
  discuss: { label: 'Discuss', dot: 'bg-pink-500', hint: 'Needs a decision' },
  verifying: { label: 'Verifying', dot: 'bg-violet-500' },
  done: { label: 'Done', dot: 'bg-emerald-500' },
  long_term: { label: 'Long Term', dot: 'bg-cyan-600', hint: 'Parked' },
  archived: { label: 'Archived', dot: 'bg-slate-300', hint: 'No fix' },
};

/** Board columns; Long Term and Archived only when "show parked" is on. */
export const MAIN_COLUMNS: FeedbackDevStatus[] = ['new', 'in_progress', 'discuss', 'verifying', 'done'];
export const PARKED_COLUMNS: FeedbackDevStatus[] = ['long_term', 'archived'];
/** The main path drawn as a stepper in the ticket panel. */
export const STEPPER: FeedbackDevStatus[] = ['new', 'in_progress', 'verifying', 'done'];
export const SIDE_STATUSES: FeedbackDevStatus[] = ['discuss', 'long_term', 'archived'];
export const CLOSED_STATUSES: FeedbackDevStatus[] = ['done', 'archived'];

export const TICKET_TYPE_META: Record<FeedbackTicketType, { label: string; fromTogi: boolean }> = {
  dismissed: { label: 'Dismissed', fromTogi: true },
  missed: { label: 'Missed', fromTogi: true },
  edited: { label: 'Edited', fromTogi: true },
  ui: { label: 'UI', fromTogi: false },
  backend: { label: 'Backend', fromTogi: false },
};

/** Feature a ticket came from, keyed by `flow` filter value; `pipeline` is what rows carry. */
export const FEATURE_META: Record<FeedbackFeature, { label: string; pipeline: string }> = {
  commitments: { label: 'Commitment detection', pipeline: 'commitment_v1' },
  completions: { label: 'Completion detection', pipeline: 'completion_v1' },
  waiting_on: { label: 'Waiting-on detection', pipeline: 'counterparty_v1' },
  closure: { label: 'Waiting-on closure', pipeline: 'closure_v1' },
  manual: { label: 'Manual', pipeline: 'manual' },
};

export const featureLabel = (pipeline: string | null) =>
  Object.values(FEATURE_META).find((f) => f.pipeline === pipeline)?.label ?? null;

/** Where the fix lives, set by the team at triage. */
export const AREA_META: Record<FeedbackArea, { label: string }> = {
  ui: { label: 'UI' },
  backend: { label: 'Backend' },
  detection: { label: 'Detection' },
};

export const PRIORITY_META: Record<FeedbackPriority, { label: string; swatch: string; rank: number; help: string }> = {
  high: { label: 'High', swatch: 'bg-rose-500', rank: 0, help: "Can't use Togi without this fixed. Needs attention ASAP." },
  med: { label: 'Medium', swatch: 'bg-amber-500', rank: 1, help: 'Affects work, but doesn\'t stop anyone using Togi.' },
  low: { label: 'Low', swatch: 'bg-slate-400', rank: 2, help: 'Nice to have.' },
};

/** Default Long Term review date (backend FEEDBACK_LONG_TERM_REVIEW_DAYS = 30). */
export function defaultReviewOn(): string {
  const d = new Date(Date.now() + 30 * 864e5);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
}

export const VERIFY_STEP_LABEL: Record<FeedbackVerifyStep, string> = {
  internal: 'Internal (dev sandbox)',
  founders: 'Founders (Jordan, Maya)',
  beta: 'Beta users',
  everyone: 'Everyone',
};

export const ticketId = (row: Pick<FeedbackDashboardRow, 'ticketNumber'>) => `FB-${row.ticketNumber}`;

const shortDate = (iso: string) =>
  new Date(iso.length === 10 ? `${iso}T00:00` : iso).toLocaleDateString(undefined, { month: 'short', day: 'numeric' });

/** The line under a card: the New limit while in New, the review date in Long Term,
 *  the Discuss limit, else the target date. */
export function deadlineLabel(row: FeedbackDashboardRow): { text: string; tone: 'over' | 'soon' | 'none' } | null {
  const tone = row.slaState === 'overdue' ? 'over' : row.slaState === 'due_soon' ? 'soon' : 'none';
  if (row.devStatus === 'long_term') {
    if (row.dueForReview) return { text: 'Due for review', tone: 'soon' };
    return row.reviewOn ? { text: `Review ${shortDate(row.reviewOn)}`, tone: 'none' } : null;
  }
  if (row.devStatus === 'discuss' && !row.devTargetDate && row.slaDueAt) {
    if (tone === 'over') return { text: 'Discussion overdue', tone };
    return { text: tone === 'soon' ? 'Decide today' : 'Needs a decision', tone };
  }
  if (row.devStatus === 'new') {
    if (!row.slaDueAt) return null; // backlog from before the cutover
    if (tone === 'over') return { text: 'Over 2 days in New', tone };
    // slaDueAt is the start of the day after the limit; show the limit day itself
    const limit = new Date(new Date(row.slaDueAt).getTime() - 1);
    return { text: `Leave New by ${limit.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' })}`, tone };
  }
  if (!row.devTargetDate) return null;
  if (tone === 'over') {
    const days = Math.round((Date.now() - new Date(`${row.devTargetDate}T00:00`).getTime()) / 864e5);
    return { text: `${shortDate(row.devTargetDate)} · ${days}d late`, tone };
  }
  return { text: tone === 'soon' ? 'Due today' : shortDate(row.devTargetDate), tone };
}

export { shortDate };

/** Resolve "FB-131" / "131" to a ticket row. */
export async function findTicketByNumber(input: string): Promise<FeedbackDashboardRow | null> {
  const n = Number(input.trim().replace(/^fb-?/i, ''));
  if (!Number.isInteger(n) || n <= 0) return null;
  const page = await feedbackApi.listDashboard({ q: `FB-${n}`, limit: 20 });
  return page.rows.find((r) => r.ticketNumber === n) ?? null;
}
