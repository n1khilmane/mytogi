/** Priority is a number from 0 (low/green) to 100 (critical/red) */
export type Priority = number;
export type TaskStatus = 'not-categorized' | 'needs-attention' | 'pending' | 'scheduled' | 'completed';

export interface SubTask {
  id: string;
  title: string;
  completed: boolean;
  /** Subtask origin: 'kit-review' (eye), 'kit-proposed' (sparkles), or 'manual' (empty circle) */
  subtaskType?: 'kit-review' | 'kit-proposed' | 'manual';
  dueDate?: Date;
}

export interface BlockerInfo {
  text: string; // raw free-text e.g. "Pricing approval from Sarah"
  personName?: string; // parsed person name if identifiable
  personInitials?: string; // e.g. "SC" for Sarah Chen
  setAt: Date; // when blocker was set (for time-in-pending calculation)
}

export interface Task {
  id: string;
  title: string;
  description?: string;
  priority: Priority; // 0-100 continuous scale (0=low/green, 100=critical/red)
  status: TaskStatus;
  estimatedMinutes?: number;
  reminderDate?: Date;
  dueDate?: Date;
  /** Soft "estimated" due (cadence default) for a waiting-on with no explicit deadline.
   *  Display/sort only — never marks a row late. */
  inferredDueDate?: Date;
  completedAt?: Date;
  scheduledTime?: { date: Date; startHour: number; durationMinutes: number };
  createdAt: Date;
  source?: 'email' | 'meeting' | 'manual' | 'slack' | 'calendar' | 'csv_import';
  sourceRef?: string; // email subject or meeting name
  sourceExcerpt?: string; // original quote or context from the source
  /** Gmail message ID */
  sourceId?: string;
  /** Backend Commitment id this task was accepted from (waiting-on merge addresses commitments) */
  commitmentId?: string;
  /** Waiting-on merge compatibility bucket (pending tasks). Same non-null value = mergeable
   *  together via /merge-waiting-on; null = not mergeable. Drives the Awaiting grey-out. */
  mergeKey?: string | null;
  /** Composition origin + constituent sub-actions (pending waiting-on tasks). When composed/
   *  merged, atomicRecord lists the sub-actions so the UI shows one WOO covering N of them. */
  compositionOrigin?: 'single_atomic' | 'composed' | 'manual_merge' | null;
  atomicRecord?: Array<Record<string, unknown>> | null;
  /** Gmail thread ID — enables opening the full conversation */
  sourceThreadId?: string;
  /** "Name <email>" header from the source email */
  sourceSender?: string;
  /** Subject of the source email */
  sourceSubject?: string;
  notes?: string;
  subtasks: SubTask[];
  contextReasoning?: string; // AI reasoning for why this priority level
  pendingSince?: Date; // when item entered pending status
  blocker?: BlockerInfo; // what/who is blocking this task
  showBlockerPrompt?: boolean; // triggers inline blocker input on card
  /** True when task was AI-placed without explicit dashboard review */
  aiPlaced?: boolean;
  /** When the AI-placed indicator was set — used for the 24h expiry */
  aiPlacedAt?: Date;
  /** Number of Kit agent subtasks complete and awaiting user review */
  kitReviewCount?: number;
  /** True when manually added without a priority — excluded from focus/on-deck until scored */
  unscored?: boolean;
  /** Deal value linked to this commitment, e.g. "$340K" */
  dealValue?: string;
  /** Backend deal ID — used for AI agent context */
  dealId?: string | null;
  /** External URL attached by user (HubSpot record, Google Doc, etc.) */
  link?: string;
  /** Optional label shown on hover for the link */
  linkLabel?: string;
  /** Functional area this commitment belongs to (Deals, Travel, Logistics, Marketing, Internal) */
  area?: string;
  /** Count of follow-up emails sent for the linked commitment (pending tasks only) */
  followUpsSent?: number;
  /** True when a Togi follow-up draft is ready to send for the linked commitment */
  followUpDraftReady?: boolean;
  /** Awaiting party for pending tasks: 'internal' (own team) or 'external' (prospect/customer) */
  awaitingParty?: 'internal' | 'external';
  /** Snoozed until this timestamp; suppressed from review queue while in the future */
  snoozedUntil?: Date;
  /** Whether this task has an active Kit execution plan */
  hasExecutionPlan?: boolean;
  /** Parent task ID for hierarchical nesting (null = root) */
  parentId?: string | null;
  /** Position among siblings under same parent */
  childPosition?: number;
  /** Manual agenda position (replaces AI score). null/undefined = unordered
   *  ("N/A" — lives in the dashboard "to order" queue). Displayed "#" is the
   *  rank among ordered tasks, so exact value/gaps don't matter. */
  agendaOrder?: number | null;
  /** Child tasks (populated client-side from flat list via buildTaskTree) */
  children?: Task[];
}

export interface AISuggestion {
  id: string;
  title: string;
  description?: string;
  suggestedPriority: Priority;
  estimatedMinutes: number;
  source: 'email' | 'meeting';
  sourceRef: string;
  sourceExcerpt?: string; // original quote or context from the source
  /** Short human-readable reason for this AI placement, shown on the ghost card */
  reasoning?: string;
  suggestedStatus: TaskStatus;
  suggestedDueDate?: Date;
  createdAt: Date;
  isQuickTask: boolean; // < 3 minutes
  /** Gmail message ID — cluster key for grouping consecutive review items */
  sourceId?: string;
  /** Gmail thread ID — used to deep-link to the conversation */
  sourceThreadId?: string;
  /** "Name <email>" header from the source email */
  sourceSender?: string;
  /** Subject of the source email */
  sourceSubject?: string;
  expiredAt?: Date;
  expiryReason?: 'read_no_action' | 'unread_aged';
}
