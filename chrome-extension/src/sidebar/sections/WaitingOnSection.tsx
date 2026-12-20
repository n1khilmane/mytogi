/**
 * § WAITING ON OTHERS (rollout 06 P3 — extracted from Sidebar.tsx, behaviour
 * unchanged): header with Add / "Missed one?", counterparty WOO cards (accept-prompt or
 * tracked), possible-closure suggestions and recently-fulfilled closures.
 */
import { Plus, AlertCircle } from 'lucide-react';
import type { BackendCommitment, PeopleBody, PendingClosuresResponse, ProjectRef } from '../../lib/api';
import { acceptCommitment, editCommitment } from '../../lib/api';
import { companyFromEmailOrDomain } from '../../lib/org';
import { ownershipOf } from '../../lib/ownership';
import type { DismissingWoo, MissedCompletionTarget } from '../SidebarDialogs';
import { CounterpartyClosureCard } from '../CounterpartyClosureCard';
import { WaitingOnCard } from '../WaitingOnCard';
import { CommitmentCard } from '../cards/CommitmentCard';
import { CheckingStrip } from '../cards/CheckingStrip';
import { cardKey } from '../cards/model';
import type { Me } from '../cards/model';
import { C } from '../ui/tokens';
import { scrollToMessage } from '../../content/gmail';

const TOGI_PURPLE = C.violet;

/** Compact deal value: $X / $XK / $X.XM. */
function fmtDealValue(v?: number | null): string | undefined {
  if (v == null || !Number.isFinite(v) || v <= 0) return undefined;
  if (v >= 1_000_000) { const m = v / 1_000_000; return `$${m % 1 === 0 ? m.toFixed(0) : m.toFixed(1)}M`; }
  if (v >= 1_000) return `$${Math.round(v / 1_000)}K`;
  return `$${Math.round(v)}`;
}
function fmtDue(iso?: string | null): string | undefined {
  if (!iso) return undefined;
  const d = new Date(iso);
  return isNaN(d.getTime()) ? undefined : d.toLocaleDateString(undefined, { month: 'numeric', day: 'numeric' });
}
function waitingCounterparty(c: BackendCommitment): string | undefined {
  // "{org the mail is from} · {who}". Org from the counterparty's email domain, not
  // dealName (which is often a person's name / the wrong contact). dealName is only a
  // fallback when there's no counterparty domain.
  const org = companyFromEmailOrDomain(c.counterpartyEmailOrDomain);
  const contact = (c.counterpartyName ?? '').trim();
  const s = [...new Set([org, contact].filter(Boolean))].join(' · ') || (c.dealName ?? '').trim();
  return s || undefined;
}

interface Props {
  counterpartyWaiting: BackendCommitment[];
  closures: PendingClosuresResponse;
  dismissedClosures: Set<string>;
  openWOODialog: () => void;
  setShowWOOFalseNegDialog: (v: boolean) => void;
  removeFromFeed: (id: string) => void;
  setDismissingWoo: (v: DismissingWoo | null) => void;
  setMissedCompletionFor: (v: MissedCompletionTarget | null) => void;
  handleClosureConfirm: (recordId: string) => Promise<void>;
  setDismissingClosureSug: (v: { id: string; title: string } | null) => void;
  handleClosureReopen: (recordId: string) => Promise<void>;
  handleClosureAck: (recordId: string) => void;
  handleClosureEdit: (recordId: string, fields: Parameters<typeof editCommitment>[1]) => Promise<void>;
  /** Rollout 06: render the v14 CommitmentCard (kind = waiting-on) instead of WaitingOnCard. */
  uiV14: boolean;
  me: Me | null;
  onCompleteWOO: (c: BackendCommitment) => Promise<void>;
  onDraftWOO: (c: BackendCommitment) => Promise<void>;
  onSetWOODate: (c: BackendCommitment, iso: string) => Promise<void>;
  onOpenInApp: (taskId: string | null) => void;
  onPeopleChange: (id: string, body: PeopleBody) => Promise<BackendCommitment | null>;
  projects: ProjectRef[];
  threadId: string | null;
  detection: 'running' | 'idle';
  nothingNew: boolean;
}

export function WaitingOnSection({
  counterpartyWaiting, closures, dismissedClosures,
  openWOODialog, setShowWOOFalseNegDialog, removeFromFeed,
  setDismissingWoo, setMissedCompletionFor,
  handleClosureConfirm, setDismissingClosureSug, handleClosureReopen, handleClosureAck, handleClosureEdit,
  uiV14, me, onCompleteWOO, onDraftWOO, onSetWOODate, onOpenInApp,
  onPeopleChange, projects, threadId, detection, nothingNew,
}: Props) {
  const noCards = counterpartyWaiting.length === 0 && closures.suggestions.length === 0 &&
    closures.recently_closed.filter((rec) => !dismissedClosures.has(rec.id)).length === 0;
  const sectionStrip = !uiV14 || !noCards ? null
    : detection === 'running' ? <CheckingStrip kind="checking" />
    : nothingNew ? <CheckingStrip kind="nothing" />
    : null;
  return (
    <>
      {/* ── § WAITING ON OTHERS ────────────────────────────── */}
      <div style={{ marginTop: 8 }}>
        <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6 }}>
          <span
            style={{
              fontSize: 11,
              fontWeight: 600,
              color: C.muted,
              letterSpacing: '0.05em',
              textTransform: 'uppercase',
            }}
          >
            Waiting on Others
          </span>
          <button
            onClick={openWOODialog}
            title="Track a waiting-on"
            style={{
              background: 'none',
              border: `1px solid ${TOGI_PURPLE}`,
              borderRadius: 4,
              padding: '2px 6px',
              cursor: 'pointer',
              color: TOGI_PURPLE,
              display: 'flex',
              alignItems: 'center',
              gap: 3,
              fontSize: 10,
              fontWeight: 500,
            }}
          >
            <Plus style={{ width: 11, height: 11 }} />
            Add
          </button>
          <button
            onClick={() => setShowWOOFalseNegDialog(true)}
            title="Togi missed a waiting-on here"
            style={{
              background: 'none', border: 'none', cursor: 'pointer',
              color: '#9CA3AF', display: 'flex', alignItems: 'center', gap: 3,
              fontSize: 10, fontWeight: 500, padding: '2px 4px',
            }}
          >
            <AlertCircle style={{ width: 11, height: 11 }} />
            Missed one?
          </button>
        </div>

        {/* Counterparty WOOs: accepted / manually-added (tracked, pending)
            ALWAYS show. Auto-detected accept/decline prompts surface only once
            the thread has a completed user commitment (backend gate in
            /contextual-commitments). */}
        {counterpartyWaiting.map((c) => uiV14 ? (
          <CommitmentCard
            key={`cp-${cardKey(c)}`}
            c={c}
            me={me}
            onAccept={async (overrides) => {
              const r = await acceptCommitment(c.id, { status: 'pending', ...overrides });
              removeFromFeed(c.id); // accepted WOO leaves the feed — apply locally
              return { taskId: r.taskId };
            }}
            onDismiss={() => {
              const o = ownershipOf(c);
              setDismissingWoo({ id: c.id, title: c.title, project: o.project, owner: o.owner });
            }}
            onComplete={c.acceptedAt ? async () => { await onCompleteWOO(c); return null; } : undefined}
            onMissedCompletion={c.acceptedAt && c.sourceThreadId
              ? () => setMissedCompletionFor({ id: c.id, title: c.title, threadId: c.sourceThreadId })
              : undefined}
            onNudge={c.acceptedAt && c.primaryContextId ? () => onDraftWOO(c) : undefined}
            onSetDate={async (d) => { if (d) await onSetWOODate(c, d); }}
            onJumpToSource={c.sourceId && c.sourceType !== 'meeting' ? () => { void scrollToMessage(c.sourceId!); } : undefined}
            onOpenInApp={onOpenInApp}
            onPeopleChange={(body) => onPeopleChange(c.id, body)}
            projects={projects}
            threadId={threadId}
          />
        ) : (
          <WaitingOnCard
            key={`cp-${c.id}`}
            mode={c.acceptedAt ? 'tracked' : 'accept-prompt'}
            actionTitle={c.title}
            counterparty={waitingCounterparty(c)}
            dueText={fmtDue(c.suggestedDueDate)}
            dealValue={fmtDealValue(c.dealValue)}
            taskId={c.taskId}
            atomicRecord={c.atomicRecord}
            onAccept={async ({ title }) => {
              const r = await acceptCommitment(c.id, { status: 'pending', ...(title !== c.title ? { title } : {}) });
              removeFromFeed(c.id); // accepted WOO leaves the feed — apply locally
              return r.taskId;
            }}
            onDismiss={() => {
              const o = ownershipOf(c);
              setDismissingWoo({ id: c.id, title: c.title, project: o.project, owner: o.owner });
            }}
            onMissedCompletion={c.acceptedAt && c.sourceThreadId
              ? () => setMissedCompletionFor({ id: c.id, title: c.title, threadId: c.sourceThreadId })
              : undefined}
            ownership={ownershipOf(c)}
          />
        ))}

        {/* Possible-closure suggestions (low confidence) → Confirm / leave open */}
        {closures.suggestions.map((rec) => (
          <CounterpartyClosureCard
            key={`sug-${rec.id}`}
            record={rec}
            variant="suggestion"
            onConfirm={() => handleClosureConfirm(rec.id)}
            onDismiss={async () => { setDismissingClosureSug({ id: rec.id, title: rec.title || '' }); }}
            onReopen={() => handleClosureReopen(rec.id)}
          />
        ))}
        {/* Recently fulfilled (high confidence, within Undo window) → Reopen / Dismiss.
            Shown under a "Fulfilled" label when open items are also present (#5). */}
        {(() => {
          const fulfilled = closures.recently_closed.filter((rec) => !dismissedClosures.has(rec.id));
          if (fulfilled.length === 0) return null;
          const hasOpen = counterpartyWaiting.length > 0 || closures.suggestions.length > 0;
          return (
            <>
              {hasOpen && (
                <div style={{ fontSize: 9, fontWeight: 700, color: '#10B981', letterSpacing: '0.08em', textTransform: 'uppercase', margin: '8px 0 4px 0' }}>
                  Fulfilled
                </div>
              )}
              {fulfilled.map((rec) => (
                <CounterpartyClosureCard
                  key={`closed-${rec.id}`}
                  record={rec}
                  variant="fulfilled"
                  onConfirm={() => handleClosureConfirm(rec.id)}
                  onDismiss={async () => handleClosureAck(rec.id)}
                  onReopen={() => handleClosureReopen(rec.id)}
                  onEdit={(fields) => handleClosureEdit(rec.id, fields)}
                />
              ))}
            </>
          );
        })()}

        {sectionStrip}
        {/* Empty WOO section hint */}
        {noCards && !sectionStrip && (
          <div style={{ fontSize: 11, color: '#9CA3AF', padding: '4px 0 2px 0' }}>
            Nothing tracked yet.
          </div>
        )}
      </div>
    </>
  );
}
