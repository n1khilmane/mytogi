// Counterparty follow-up drafts (Spec 5) + cadence defaults — frontend types.
// Mirrors the response shapes from /api/counterparty-followup and /api/cadence-defaults.

// Follow-up Execution (Spec 5)
export type FollowupDraftStatus =
  | 'generating' | 'ready' | 'awaiting_mark_sent' | 'sent' | 'rejected' | 'superseded';

export type FollowupAutoDraft = 'yes' | 'no' | 'surface_only';

export interface FollowupDraft {
  id: string;
  status: FollowupDraftStatus;
  tone_level: number;
  subject: string | null;
  body: string | null;
  edited: boolean;
  counterparty: string | null;
  actor_name: string | null;
  context_id: string | null;
  thread_id: string | null;
  dependency_ids: string[];
  lead_summary: string | null;
  gmail_draft_id: string | null;
  mark_sent_deadline: string | null;
  next_follow_up_at: string | null;
  prior_follow_up_count: number | null;
  generated_at: string | null;
  sent_at: string | null;
}

export interface PendingDrafts {
  drafts: FollowupDraft[];
}

export interface CadenceOverride {
  id: string;
  scope: 'user' | 'account' | 'context';
  scope_ref_id: string | null;
  context_type: string | null;
  cadence_days: number;
  updated_at: string | null;
}

export interface CadenceDefaultsResponse {
  system_defaults: Record<string, number>;
  user_type_defaults: Record<string, number>;
  overrides: CadenceOverride[];
}
