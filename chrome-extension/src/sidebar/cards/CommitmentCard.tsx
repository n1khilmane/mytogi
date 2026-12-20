/**
 * The v14 commitment card (rollout 06): one component for your commitments and
 * waiting-on-others across suggested → accepted → completed. Frame, header, title,
 * description, context grid, subtasks, action bar, and the placement tray that hangs
 * under the card. Field edits PATCH the commitment directly (same as the old
 * SuggestionCard); lifecycle mutations come from the section as handlers.
 *
 * P7 lights up the backend-bound pieces: editable who-strip (PATCH /people → hand
 * off / back to me / owner), project + area selects, the nudge date, real subtasks,
 * the completed evidence snippet and the source-thread message count.
 */
import { useEffect, useRef, useState } from 'react';
import type { KeyboardEvent, ReactNode } from 'react';
import { Briefcase, Lightbulb, Link2, Mail, Sparkles } from 'lucide-react';
import type { AcceptOverrides, BackendCommitment, DismissPayload, PeopleBody, ProjectRef } from '../../lib/api';
import { editCommitment, fetchThreadMessages, fieldChange, flagEdit, setAgendaPosition, snoozeFollowup } from '../../lib/api';
import { DismissReasonDialog } from '../DismissReasonDialog';
import { CardActions } from './CardActions';
import { CardHeader } from './CardHeader';
import { CheckingStrip } from './CheckingStrip';
import { ContextGrid } from './ContextGrid';
import { DismissMenu } from './DismissMenu';
import { PeoplePopover } from './PeoplePopover';
import { PlacementTray } from './PlacementTray';
import { SelectPopover } from './SelectPopover';
import { SubtasksRow } from './SubtasksRow';
import { evidenceText, kindOf, peopleOf, projectLabel, stageOf, urgencyColor } from './model';
import type { Me, Stage } from './model';
import { DatePicker } from '../ui/DatePicker';
import { Avatar, Card, Divider, Input } from '../ui/primitives';
import { MenuItem, Popover } from '../ui/Popover';
import { AREAS, C, R, areaColor, hexAlpha, toDateInput } from '../ui/tokens';

interface CommitmentCardProps {
  c: BackendCommitment;
  me: Me | null;
  threadId?: string | null;
  onAccept: (overrides?: AcceptOverrides) => Promise<{ taskId: string | null } | void>;
  /** Yours: payload from the Dismiss ▾ menu. WOO: called without a payload — the section
   *  opens its own reasons dialog. */
  onDismiss: (payload?: DismissPayload) => Promise<void> | void;
  onComplete?: () => Promise<string | null>;
  onReopen?: (payload?: DismissPayload) => Promise<void>;
  onMissedCompletion?: () => void;
  onEdit?: () => void;
  onJumpToSource?: () => void;
  onJumpToCompletion?: () => void;
  onOpenInApp?: (taskId: string | null) => void;
  onNudge?: () => Promise<void>;
  /** PATCH /people — returns the updated commitment, or null when the card was hidden. */
  onPeopleChange?: (body: PeopleBody) => Promise<BackendCommitment | null>;
  /** WOO expected-reply edits go through the closure date-override; yours PATCH dueDate. */
  onSetDate?: (yyyyMmDd: string | null) => Promise<void>;
  onSplit?: () => Promise<void>;
  selectMode?: boolean;
  selected?: boolean;
  onToggleSelect?: () => void;
  /** Top strip: "Checking… your last reply, for completion". */
  checkingReply?: boolean;
  /** The user's projects for the Project ▾ select. */
  projects?: ProjectRef[];
}

// Closing-email snippets: one live Gmail call per thread, shared by every completed card.
const threadSnippets = new Map<string, Promise<Map<string, string>>>();
function snippetFor(threadId: string, messageId: string): Promise<string | null> {
  let p = threadSnippets.get(threadId);
  if (!p) {
    p = fetchThreadMessages(threadId)
      .then((msgs) => new Map(msgs.map((m) => [m.id, m.snippet])));
    // Only successful fetches are cached (a failure retries on the next card); cap at 50 threads.
    p.catch(() => { if (threadSnippets.get(threadId) === p) threadSnippets.delete(threadId); });
    threadSnippets.set(threadId, p);
    if (threadSnippets.size > 50) threadSnippets.delete(threadSnippets.keys().next().value!);
  }
  return p.then((m) => m.get(messageId) ?? null, () => null);
}

export function CommitmentCard(p: CommitmentCardProps) {
  const { c, me } = p;
  const kind = kindOf(c);
  // Lifecycle transitions apply locally first; the parent list catches up on the next load.
  const [stageOverride, setStage] = useState<Stage | null>(null);
  const stage: Stage = stageOverride ?? stageOf(c);
  const [dismissed, setDismissed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [tray, setTray] = useState<null | 'accept' | 'slot'>(null);
  const [dismissAnchor, setDismissAnchor] = useState<HTMLElement | null>(null);
  const [completeAnchor, setCompleteAnchor] = useState<HTMLElement | null>(null);
  const [people, setPeople] = useState<{ role: 'holder' | 'owner'; anchor: HTMLElement } | null>(null);
  const [projectAnchor, setProjectAnchor] = useState<HTMLElement | null>(null);
  const [areaAnchor, setAreaAnchor] = useState<HTMLElement | null>(null);
  const [nudgeAnchor, setNudgeAnchor] = useState<HTMLElement | null>(null);
  const [showUndo, setShowUndo] = useState(false);
  const [editing, setEditing] = useState<null | 'title' | 'description'>(null);
  const [error, setError] = useState<string | null>(null);

  // Local copies of the editable fields (the parent list is stale until the next load).
  const [title, setTitle] = useState(c.title);
  const [description, setDescription] = useState(c.description || '');
  const [link, setLink] = useState(c.link ?? '');
  const [due, setDue] = useState(toDateInput(c.suggestedDueDate));
  const [estimate, setEstimate] = useState<number | null>(c.estimatedMinutes ?? null);
  const [area, setArea] = useState<string | null>(c.area ?? null);
  const [project, setProject] = useState<{ id: string | null; label: string }>({ id: c.primaryContextId ?? null, label: projectLabel(c) });
  const [nudgeDate, setNudgeDate] = useState<string | null>(c.nextFollowUpAt ?? null);
  const [agendaOrder, setAgendaOrder] = useState<number | null>(c.agendaOrder ?? null);
  const [taskId, setTaskId] = useState<string | null>(c.taskId ?? null);
  const [evidence, setEvidence] = useState<string | null>(null);
  const titleDraft = useRef(title);
  const descDraft = useRef(description);

  const isComposed = c.compositionOrigin === 'composed' || c.compositionOrigin === 'manual_merge';
  const { holder, owner } = peopleOf(c, kind, me);
  const bar = urgencyColor(c, kind, stage, due || null);
  const editablePeople = !!p.onPeopleChange && stage !== 'completed';

  // Completed evidence: the closing email's snippet (one thread fetch, memoised).
  const evThread = c.closureThreadId ?? c.sourceThreadId ?? null;
  useEffect(() => {
    if (stage !== 'completed' || !c.closureArtifactId || !evThread) return;
    let cancelled = false;
    snippetFor(evThread, c.closureArtifactId).then((s) => { if (!cancelled && s) setEvidence(s.length > 90 ? `${s.slice(0, 90)}…` : s); });
    return () => { cancelled = true; };
  }, [stage, c.closureArtifactId, evThread]);

  // Feedback (spec decision 003): after any edit, offer "Togi should have known this".
  // Only a tap turns the edit into a feedback ticket; plain edits stay test data.
  const [edited, setEdited] = useState(false);
  const [flag, setFlag] = useState<'idle' | 'sending' | 'sent'>('idle');
  // A new edit can be flagged again (it may be a new feedback row after the coalesce window).
  function markEdited() { if (stage !== 'completed') { setEdited(true); setFlag('idle'); } }
  async function flagThisEdit() {
    if (flag !== 'idle') return;
    setFlag('sending');
    try { await flagEdit(c.id); setFlag('sent'); } catch (e) { setFlag('idle'); fail(e); }
  }

  async function run<T>(fn: () => Promise<T>): Promise<T | undefined> {
    if (busy) return undefined;
    setBusy(true);
    try { return await fn(); } catch (e) { fail(e); return undefined; } finally { setBusy(false); }
  }
  /** One-line error under the action bar for ~4 s (timer lives in a callback, not an effect). */
  function fail(e: unknown, rollback?: () => void) {
    console.error('[togi] card action failed', e);
    rollback?.();
    setError(e instanceof Error && e.message ? e.message : 'Save failed');
    setTimeout(() => setError(null), 4000);
  }
  async function save(patch: Parameters<typeof editCommitment>[1], rollback?: () => void) {
    try { await editCommitment(c.id, patch); markEdited(); } catch (e) { fail(e, rollback); }
  }

  const accept = (overrides?: AcceptOverrides) => run(async () => {
    const r = await p.onAccept({ status: kind === 'woo' ? 'pending' : 'needs_attention', ...overrides });
    if (r && 'taskId' in r && r.taskId) setTaskId(r.taskId);
    if (overrides?.agendaOrder != null) {
      setAgendaOrder(overrides.agendaOrder);
      // Spec "Placement · Feedback": {commitmentId, suggestedOrdinal|null, chosenOrdinal}.
      void fieldChange({ commitmentId: c.id, field: 'placement', before: null, after: overrides.agendaOrder });
    }
    setTray(null);
    setStage('accepted');
  });
  const dismiss = (payload?: DismissPayload) => run(async () => {
    await p.onDismiss(payload);
    if (kind === 'yours') setDismissed(true);
  });
  const complete = () => run(async () => { await p.onComplete?.(); setStage('completed'); });
  const reopen = (payload?: DismissPayload) => run(async () => { await p.onReopen?.(payload); setShowUndo(false); setStage(c.acceptedAt ? 'accepted' : 'suggested'); });
  const place = (k: number) => run(async () => {
    if (!taskId) return;
    await setAgendaPosition(taskId, k);
    void fieldChange({ commitmentId: c.id, field: 'placement', before: agendaOrder, after: k });
    markEdited();
    setAgendaOrder(k);
    setTray(null);
  });
  const changePeople = (body: PeopleBody) => run(async () => {
    const updated = await p.onPeopleChange!(body);
    if (!updated) setDismissed(true); // hidden by the ownership gate — the section drops it too
    else markEdited();
  });  // failures (400 detail / 404) surface through run()'s catch

  if (dismissed) return null;

  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (e.target !== e.currentTarget) return;
    if (e.key === 'Escape') { setTray(null); setDismissAnchor(null); setCompleteAnchor(null); setPeople(null); }
    if (e.key === 'Enter' && stage === 'suggested' && !busy) { e.preventDefault(); accept(); }
  };

  // ── completed ──────────────────────────────────────────────────────────────
  if (stage === 'completed') {
    const ev = evidenceText(c, kind);
    const isAutoClosed = c.closureChannel === 'outbound_match' || c.closureChannel === 'inbound_implicit';
    return (
      <Card variant="completed">
        <CardHeader stage="completed" kind={kind} completedAt={c.completedAt} holder={holder} owner={owner}
          onReopen={p.onReopen ? () => (isAutoClosed ? setShowUndo(true) : reopen()) : undefined} reopening={busy} />
        <div style={{ fontSize: 14, fontWeight: 500, lineHeight: 1.35, color: C.text, padding: '0 12px 6px' }}>{title}</div>
        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, padding: '0 12px 6px' }}>
          <Sparkles size={13} color={C.violet} strokeWidth={1.75} style={{ flex: 'none', marginTop: 2 }} />
          <div style={{ minWidth: 0, fontSize: 12, lineHeight: 1.45, color: C.text2 }}>
            <span>{evidence ? `${ev.text} — “${evidence}”` : ev.text}</span>
            {ev.link && p.onJumpToCompletion && (
              <span onClick={p.onJumpToCompletion} title="Open the email that completed this" style={{ color: C.violet, whiteSpace: 'nowrap', cursor: 'pointer', marginLeft: 4 }}>↗</span>
            )}
          </div>
        </div>
        <Divider />
        <div style={{ display: 'flex', alignItems: 'center', gap: 2, padding: '0 6px' }}>
          <IconCell title={project.label ? `Project · ${project.label}` : 'No project'}><Briefcase size={14} color={project.label ? C.icon : C.iconFaint} strokeWidth={1.75} /></IconCell>
          <IconCell title={c.sourceRef ? `Source · ${c.sourceRef}` : 'Source'} onClick={p.onJumpToSource}>
            <Mail size={14} color={C.icon} strokeWidth={1.75} />{p.onJumpToSource && <span style={{ fontSize: 11, color: C.violet }}>↗</span>}
          </IconCell>
          <IconCell title={link ? link : 'No link'} onClick={link ? () => window.open(link, '_blank', 'noopener') : undefined}><Link2 size={14} color={link ? C.icon : C.iconFaint} strokeWidth={1.75} /></IconCell>
          <span style={{ width: 1, height: 14, background: C.border, margin: '0 4px' }} />
          {area && (
            <IconCell title={`Area · ${area}`}>
              <span style={{ width: 14, height: 14, borderRadius: R.tile, background: hexAlpha(areaColor(area), 0.15), color: areaColor(area), fontSize: 9, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>{area[0].toUpperCase()}</span>
            </IconCell>
          )}
          <IconCell title={`Holder — ${holder.name}`}><Avatar initials={holder.initials} me={holder.isMe} size={16} /></IconCell>
          <IconCell title={`Project owner — ${owner.name}`}><Avatar initials={owner.initials} me={owner.isMe} size={16} /></IconCell>
        </div>
        <div style={{ height: 6 }} />
        {showUndo && (
          <DismissReasonDialog variant="undo" suggestionTitle={title} submitLabel="Undo" onSubmit={reopen} onCancel={() => setShowUndo(false)} />
        )}
      </Card>
    );
  }

  // ── suggested / accepted ───────────────────────────────────────────────────
  const slotLabel = agendaOrder != null ? `#${agendaOrder}` : 'Place';
  const projectItems = (p.projects ?? []).map((pr) => ({ id: pr.id, label: pr.name }));
  return (
    <div style={{ display: 'flex', flexDirection: 'column' }}>
      <Card variant={stage} bar={bar} tabIndex={0} onKeyDown={onKeyDown} style={{ borderRadius: tray ? '8px 8px 0 0' : R.card }}>
        {stage === 'accepted' && p.checkingReply && <CheckingStrip kind="checking" detail="your last reply, for completion" inset />}
        <CardHeader
          stage={stage} kind={kind} due={due || null} holder={holder} owner={owner}
          editablePeople={editablePeople}
          onHolderClick={(e) => setPeople({ role: 'holder', anchor: e.currentTarget as HTMLElement })}
          onOwnerClick={(e) => setPeople({ role: 'owner', anchor: e.currentTarget as HTMLElement })}
        />

        {editing === 'title' ? (
          <div style={{ padding: '0 12px 6px', display: 'flex' }}>
            <Input value={title} onChange={setTitle} placeholder="Title"
              onCommit={() => { setEditing(null); const t = title.trim(); if (t && t !== titleDraft.current) { const prev = titleDraft.current; titleDraft.current = t; save({ title: t }, () => { titleDraft.current = prev; setTitle(prev); }); } else setTitle(titleDraft.current); }}
              onCancel={() => setTitle(titleDraft.current)}
              style={{ fontSize: 14, fontWeight: 500 }} />
          </div>
        ) : (
          <div onClick={() => setEditing('title')} title="Click to edit"
            style={{ fontSize: 14, fontWeight: 500, lineHeight: 1.35, color: C.text, padding: '0 12px 6px', cursor: 'text', display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>
            {title}
          </div>
        )}

        <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, padding: '0 12px 8px' }}>
          <Sparkles size={13} color={C.violet} strokeWidth={1.75} style={{ flex: 'none', marginTop: 2 }} />
          {editing === 'description' ? (
            <textarea
              autoFocus rows={3} value={description}
              onChange={(e) => setDescription(e.target.value)}
              onClick={(e) => e.stopPropagation()}
              onKeyDown={(e) => { e.stopPropagation(); if (e.key === 'Escape') { setDescription(descDraft.current); setEditing(null); } }}
              onBlur={() => { setEditing(null); const d = description.trim(); if (d !== descDraft.current) { const prev = descDraft.current; descDraft.current = d; save({ description: d }, () => { descDraft.current = prev; setDescription(prev); }); } }}
              style={{ flex: 1, minWidth: 0, fontSize: 12, lineHeight: 1.45, color: C.text2, border: `1px solid ${C.violet}`, borderRadius: R.row, padding: '2px 6px', outline: 'none', resize: 'vertical', fontFamily: 'inherit', background: C.white }}
            />
          ) : (
            <div onClick={() => setEditing('description')} title={c.detectionReasoning || 'Click to edit'}
              style={{ fontSize: 12, lineHeight: 1.45, color: description ? C.text2 : C.muted2, fontStyle: description ? 'normal' : 'italic', cursor: 'text', minWidth: 0 }}>
              {description || 'Add a description'}
            </div>
          )}
        </div>

        <Divider />
        <ContextGrid
          kind={kind}
          v={{
            project: project.label,
            area,
            sourceSubject: c.sourceRef,
            sourceCount: c.sourceThreadMessageCount ?? null,
            link,
            due,
            estimateMinutes: estimate,
            projectDue: c.projectDueDate ?? null,
            nudgeDate,
          }}
          onLink={(u) => { const prev = link; setLink(u); save({ link: u }, () => setLink(prev)); }}
          onDue={(d) => {
            const prev = due; setDue(d ?? '');
            if (p.onSetDate) p.onSetDate(d).catch((e) => fail(e, () => setDue(prev)));
            else save({ dueDate: d }, () => setDue(prev));
          }}
          onEstimate={(m) => { const prev = estimate; setEstimate(m); save({ estimatedMinutes: m }, () => setEstimate(prev)); }}
          onJumpToSource={p.onJumpToSource}
          onProjectClick={p.projects ? (a) => setProjectAnchor(a) : undefined}
          onAreaClick={(a) => setAreaAnchor(a)}
          onNudgeClick={kind === 'woo' && stage === 'accepted' ? (a) => setNudgeAnchor(a) : undefined}
        />

        {stage === 'accepted' && kind === 'yours' && taskId && (
          <SubtasksRow key={taskId} taskId={taskId} initial={c.subtasks ?? []} />
        )}

        <CardActions
          stage={stage} kind={kind} busy={busy}
          selectMode={p.selectMode} selected={p.selected} selectDisabled={isComposed} onToggleSelect={p.onToggleSelect}
          h={{
            onAccept: () => accept(),
            onAcceptMenu: kind === 'yours' ? () => setTray((t) => (t === 'accept' ? null : 'accept')) : undefined,
            onDismiss: () => dismiss(),
            onDismissMenu: kind === 'yours' ? (a) => setDismissAnchor(a) : undefined,
            onEdit: p.onEdit,
            onSplit: p.onSplit && isComposed ? () => run(() => p.onSplit!()) : undefined,
            splitCount: c.atomicRecord?.length,
            onComplete: p.onComplete ? complete : undefined,
            onCompleteMenu: p.onMissedCompletion ? (a) => setCompleteAnchor(a) : undefined,
            onHandOff: editablePeople && kind === 'yours' ? (a) => setPeople({ role: 'holder', anchor: a }) : undefined,
            onSlotChip: kind === 'yours' ? () => setTray((t) => (t === 'slot' ? null : 'slot')) : undefined,
            slotLabel, slotOpen: tray === 'slot',
            onArchive: () => dismiss({ reasonCategory: 'no_dev_attention' }),
            onOpen: p.onOpenInApp ? () => p.onOpenInApp!(taskId) : undefined,
            onNudge: p.onNudge ? () => run(() => p.onNudge!()) : undefined,
            onBackToMe: editablePeople && kind === 'woo' && me ? () => changePeople({ holder: { name: me.name, email: me.email } }) : undefined,
          }}
        />
        {edited && <FlagEditHint state={flag} onFlag={flagThisEdit} />}
        {error && <div role="alert" style={{ fontSize: 11, color: C.red, padding: '0 12px 6px' }}>{error}</div>}
      </Card>

      {tray === 'accept' && (
        <PlacementTray dashed current={null} title={title} onPin={() => accept({ agendaOrder: 1 }).then(() => undefined)} onPlace={(k) => accept({ agendaOrder: k }).then(() => undefined)} onClose={() => setTray(null)} />
      )}
      {tray === 'slot' && (
        <PlacementTray dashed={false} current={agendaOrder} selfTaskId={taskId} title={title} confirmLabel="Move to"
          onPin={() => place(1).then(() => undefined)} onPlace={(k) => place(k).then(() => undefined)} onClose={() => setTray(null)} />
      )}

      {dismissAnchor && (
        <DismissMenu anchor={dismissAnchor} onClose={() => setDismissAnchor(null)} onPick={(payload) => dismiss(payload)} />
      )}
      {completeAnchor && (
        <Popover anchor={completeAnchor} onClose={() => setCompleteAnchor(null)} width={240}>
          <MenuItem label={kind === 'woo' ? 'Already received — pick the email' : 'Already done — Togi missed this'} onClick={() => { setCompleteAnchor(null); p.onMissedCompletion?.(); }} />
        </Popover>
      )}
      {people && (
        <PeoplePopover
          anchor={people.anchor}
          threadId={p.threadId ?? c.sourceThreadId ?? null}
          me={me}
          title={people.role === 'holder' ? (kind === 'yours' ? 'Hand off to' : 'Who holds it') : 'Project owner'}
          excludeMe={people.role === 'holder' && kind === 'yours'}
          onClose={() => setPeople(null)}
          onPick={(person) => changePeople(people.role === 'holder' ? { holder: person } : { owner: person })}
        />
      )}
      {projectAnchor && (
        <SelectPopover
          anchor={projectAnchor} title="Project" items={projectItems} selectedId={project.id}
          onClose={() => setProjectAnchor(null)}
          onPick={(id) => {
            if (!id) return;
            const pr = (p.projects ?? []).find((x) => x.id === id);
            setProject({ id, label: pr?.name ?? project.label });
            save({ primaryContextId: id });
          }}
        />
      )}
      {areaAnchor && (
        <SelectPopover
          anchor={areaAnchor} title="Area" selectedId={area} noneLabel="No area" width={180}
          items={AREAS.map((a) => ({
            id: a, label: a,
            icon: <span style={{ width: 14, height: 14, borderRadius: R.tile, background: hexAlpha(areaColor(a), 0.15), color: areaColor(a), fontSize: 9, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>{a[0]}</span>,
          }))}
          onClose={() => setAreaAnchor(null)}
          onPick={(id) => { setArea(id); save({ area: id ?? '' }); }}
        />
      )}
      {nudgeAnchor && (
        <DatePicker
          anchor={nudgeAnchor} value={nudgeDate} align="right"
          onClose={() => setNudgeAnchor(null)}
          onSelect={(d) => {
            if (!d) return;
            const [y, m, day] = d.split('-').map(Number);
            const iso = new Date(y, m - 1, day, 9, 0, 0).toISOString(); // 09:00 local, not UTC
            const prev = nudgeDate;
            setNudgeDate(iso);
            snoozeFollowup(c.id, iso).catch((e) => fail(e, () => setNudgeDate(prev)));
          }}
        />
      )}
    </div>
  );
}

function IconCell({ title, onClick, children }: { title: string; onClick?: () => void; children: ReactNode }) {
  return (
    <div title={title} onClick={onClick} style={{ display: 'flex', alignItems: 'center', gap: 6, height: 26, padding: '0 6px', borderRadius: R.row, minWidth: 0, overflow: 'hidden', cursor: onClick ? 'pointer' : 'default' }}>
      {children}
    </div>
  );
}

/** Fades in under the action bar once the card was edited. */
function FlagEditHint({ state, onFlag }: { state: 'idle' | 'sending' | 'sent'; onFlag: () => void }) {
  const sent = state === 'sent';
  return (
    <button
      type="button"
      onClick={onFlag}
      disabled={state !== 'idle'}
      title={sent ? 'Thanks, the team will look at this' : 'Tell the Togi team it should have got this right on its own'}
      style={{
        display: 'flex', alignItems: 'center', gap: 6, margin: '0 12px 8px', padding: '4px 8px',
        border: `1px solid ${sent ? C.border : hexAlpha(C.violet, 0.35)}`, borderRadius: R.chip,
        background: sent ? 'transparent' : hexAlpha(C.violet, 0.06), color: sent ? C.text2 : C.violet,
        fontSize: 11.5, cursor: state === 'idle' ? 'pointer' : 'default', animation: 'fade-in 300ms ease-out',
      }}
    >
      <Lightbulb size={12} strokeWidth={1.75} />
      {sent ? 'Flagged for the team. Thanks.' : state === 'sending' ? 'Flagging…' : 'Should Togi have known this?'}
    </button>
  );
}
