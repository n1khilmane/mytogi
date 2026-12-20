import type { BackendCommitment } from './api';

/** Project + project owner for a card, as the backend's cached Gate C tag reports it. */
export interface Ownership {
  project?: string | null;
  owner?: string | null;
  userIsOwner?: boolean | null;
  reasoning?: string | null;
}

/** Null fields = not assessed — the ⓘ icon still renders so the user can see that.
 *  Never falls back to `contextName`: contexts are named after the counterparty person
 *  (auto_deal_link), so an unassessed card would present "Ayla Brennan" as the project. */
export function ownershipOf(
  c: Pick<BackendCommitment, 'projectLabel' | 'projectOwner' | 'userIsOwner' | 'ownershipReasoning'>,
): Ownership {
  return {
    project: c.projectLabel ?? null,
    owner: c.projectOwner ?? null,
    userIsOwner: c.userIsOwner ?? null,
    reasoning: c.ownershipReasoning ?? null,
  };
}
