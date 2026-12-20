/**
 * Pure derivations for the v14 card (rollout 06): which column a commitment belongs
 * to, which stage it is in, who holds / owns it, the urgency colour and the sort.
 * Nothing here touches the network or React.
 */
import type { BackendCommitment } from '../../lib/api';
import { C, initials, isPast } from '../ui/tokens';

export type Kind = 'yours' | 'woo';
export type Stage = 'suggested' | 'accepted' | 'completed';

export interface Me { name: string; email: string; initials: string }
export interface Person { name: string; initials: string; isMe: boolean; email?: string | null }

/** Spec: holder.isMe → yours; !holder.isMe && owner.isMe → waiting on others. Until the
 *  backend ships `holder`/`owner` (rollout 06 P5), outputClass carries the same fact. */
export function kindOf(c: BackendCommitment): Kind {
  if (c.holder) return c.holder.isMe ? 'yours' : 'woo';
  return c.outputClass === 'counterparty_commitment' ? 'woo' : 'yours';
}

/** React key for <CommitmentCard>: the card keeps local copies of editable fields, so remount it
 *  whenever the server row changes (e.g. after the Edit dialog saves and the thread reloads). */
export function cardKey(c: BackendCommitment): string {
  return [c.id, c.title, c.description, c.suggestedDueDate, c.estimatedMinutes, c.link, c.agendaOrder, c.status, c.acceptedAt, c.area, c.primaryContextId, c.nextFollowUpAt].join('|');
}

export function stageOf(c: BackendCommitment): Stage {
  if (c.status === 'completed') return 'completed';
  return c.acceptedAt ? 'accepted' : 'suggested';
}

/** Who-strip people. Yours: holder = me, owner = project owner (me unless the Gate C
 *  tag says otherwise). WOO: holder = the counterparty, owner = me. */
export function peopleOf(c: BackendCommitment, kind: Kind, me: Me | null): { holder: Person; owner: Person } {
  const meP: Person = { name: me?.name || 'You', initials: me?.initials || 'ME', isMe: true, email: me?.email };
  // Server-derived people (rollout 06 P5) win over the client guess below.
  if (c.holder && c.owner) {
    const toPerson = (r: NonNullable<BackendCommitment['holder']>): Person =>
      r.isMe ? meP : { name: (r.name ?? '').trim() || r.email || 'Them', initials: initials(r.name, r.email), isMe: false, email: r.email };
    return { holder: toPerson(c.holder), owner: toPerson(c.owner) };
  }
  const cp: Person = {
    name: (c.counterpartyName ?? '').trim() || c.counterpartyEmailOrDomain || 'Them',
    initials: initials(c.counterpartyName, c.counterpartyEmailOrDomain),
    isMe: false,
    email: c.counterpartyEmailOrDomain,
  };
  const projectOwner: Person | null = c.projectOwner
    ? { name: c.projectOwner, initials: initials(c.projectOwner), isMe: false }
    : null;
  if (kind === 'woo') {
    return { holder: cp, owner: c.userIsOwner === false && projectOwner ? projectOwner : meP };
  }
  return { holder: meP, owner: c.userIsOwner === false && projectOwner ? projectOwner : meP };
}

/** 3px left bar, accepted only: red = due/expected past · amber = awaiting (WOO) · grey. */
export function urgencyColor(c: BackendCommitment, kind: Kind, stage: Stage, due?: string | null): string | null {
  if (stage !== 'accepted') return null;
  if (isPast(due ?? c.suggestedDueDate)) return C.red;
  if (kind === 'woo') return C.amber;
  return C.iconDim;
}

/** past due/expected first → agendaOrder asc (nulls last) → due → created. */
export function sortAccepted(list: BackendCommitment[]): BackendCommitment[] {
  const key = (c: BackendCommitment) => {
    const past = isPast(c.suggestedDueDate) ? 0 : 1;
    const order = c.agendaOrder ?? Number.MAX_SAFE_INTEGER;
    const due = c.suggestedDueDate ? new Date(c.suggestedDueDate).getTime() : Number.MAX_SAFE_INTEGER;
    const created = new Date(c.createdAt).getTime() || 0;
    return [past, order, due, created];
  };
  return [...list].sort((a, b) => {
    const ka = key(a), kb = key(b);
    for (let i = 0; i < ka.length; i++) if (ka[i] !== kb[i]) return ka[i] - kb[i];
    return 0;
  });
}

/** The card's one-line project label. */
export function projectLabel(c: BackendCommitment): string {
  return (c.initiativeName ?? c.projectLabel ?? c.dealName ?? '').trim();
}

/** Completed-card evidence line without a snippet (the snippet arrives in P7). */
export function evidenceText(c: BackendCommitment, kind: Kind): { text: string; link: boolean } {
  switch (c.closureChannel) {
    case 'outbound_match': return { text: 'Closed from your reply', link: true };
    case 'inbound_implicit': return { text: kind === 'woo' ? `Closed from ${c.counterpartyName || 'their'} reply` : 'Closed from their reply', link: true };
    case 'task_cascade': return { text: 'Completed on the dashboard', link: false };
    default: return { text: 'Marked complete', link: !!c.closureArtifactId };
  }
}
