/**
 * The v14 detail panel (rollout 06, 380px) — one component for both hosts: the board's
 * TaskDetailPanel (yours) and the awaiting view's CommitmentDetailPanel (waiting on
 * others). Same DOM order as the Gmail card: header → title → description → grid → note
 * → yours: Subtasks / WOO: Activity → action bar. Task fields persist through the host's
 * onUpdate (PATCH /tasks); people / project / nudge / project-due use the commitment
 * endpoints and need ENABLE_UI_V14 on the backend (404 → the cell is read-only).
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { motion } from 'framer-motion';
import { AlertTriangle, ArrowLeftFromLine, Check, CheckCircle2, ChevronDown, ChevronRight, CornerUpRight, Link as LinkIcon, Megaphone, MoreHorizontal, Sparkles, Trash2 } from 'lucide-react';
import { toast } from 'sonner';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { useAuth } from '@/contexts/AuthContext';
import { useCommitmentDisplay, useContexts, useCreateTask, useSetCommitmentProject, useSetContextDue, useSetPeople, useSnoozeFollowup, useUnsnoozeFollowup, useUpdateSubAction } from '@/hooks/useApi';
import { feedbackApi, type PersonInput } from '@/lib/api';
import type { Task } from '@/types/task';
import { autosizeTextarea } from '@/components/tasks/fields/InlineFields';
import { EmailPreview } from '@/components/tasks/EmailPreview';
import { TaskCompletionConfirm } from '@/components/tasks/TaskCompletionConfirm';
import { ActivityList } from './ActivityList';
import { ContextGrid } from './ContextGrid';
import { PanelHeader } from './PanelHeader';
import { PeoplePopover } from './PeoplePopover';
import { ActionBtn, Divider, MenuItem, Row } from './primitives';
import { C, PANEL_WIDTH, SHADOW, evidenceText, initials, kindOf, peopleOf, urgencyColor, type Person } from './v14';

interface CommitmentPanelProps {
  task: Task;
  allTasks: Task[];
  onClose: () => void;
  onUpdate: (task: Task) => void;
  /** Toggles completed ↔ open (same handler as the list card's circle). */
  onComplete: (id: string) => void;
  onDelete?: (id: string) => void;
  onOpenTask?: (task: Task) => void;
  onSetAgendaPosition?: (taskId: string, position: number) => void;
  /** Contiguous agenda rank from the board (the "#n" chip). */
  displayNumber?: number;
  onEscalate?: (task: Task) => void;
}

export function CommitmentPanel({
  task, allTasks, onClose, onUpdate, onComplete, onDelete, onOpenTask, onSetAgendaPosition, displayNumber, onEscalate,
}: CommitmentPanelProps) {
  const { user } = useAuth();
  const me = useMemo<Person>(() => ({
    name: user?.name || 'You', email: user?.email, initials: initials(user?.name, user?.email), isMe: true,
  }), [user?.name, user?.email]);

  const commitmentId = task.commitmentId ?? null;
  const { data: display } = useCommitmentDisplay(commitmentId);
  const { data: contexts } = useContexts(!!commitmentId);
  const setPeople = useSetPeople();
  const setProject = useSetCommitmentProject();
  const setContextDue = useSetContextDue();
  const snooze = useSnoozeFollowup();
  const unsnooze = useUnsnoozeFollowup();
  const createTask = useCreateTask();
  const updateSubAction = useUpdateSubAction();

  const kind = kindOf(task, display);
  const stage = task.status === 'completed' ? 'completed' : 'accepted';
  const { holder, owner, owedTo, holders } = peopleOf(task, kind, me, display);
  const bar = urgencyColor(kind, stage, task.dueDate);
  const enriched = !!display?.holder; // backend flag on → people/project/nudge editable

  const [editing, setEditing] = useState<null | 'title' | 'description'>(null);
  const [draft, setDraft] = useState('');
  const [subtasksOpen, setSubtasksOpen] = useState(false);
  const [addingSubtask, setAddingSubtask] = useState(false);
  const [subtaskTitle, setSubtaskTitle] = useState('');
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [posOpen, setPosOpen] = useState(false);
  const [posInput, setPosInput] = useState('');
  const [previewThread, setPreviewThread] = useState<string | null>(null);
  const sourceRef = useRef<HTMLDivElement>(null);

  // Reset transient UI on task swap. A blank commitment (UI v4 "+" / More options with an
  // empty bar) opens straight into the title field.
  useEffect(() => {
    if (task.title) setEditing(null); else { setDraft(''); setEditing('title'); }
    setSubtasksOpen(false); setAddingSubtask(false); setSubtaskTitle('');
    setConfirmDelete(false); setPosOpen(false); setPreviewThread(null);
    // Keyed on the task swap only: later title edits must not re-open the field.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [task.id]);

  // Esc closes the panel unless a field or popover is open.
  useEffect(() => {
    const h = (e: KeyboardEvent) => {
      if (e.key !== 'Escape') return;
      const t = e.target as HTMLElement | null;
      if (t?.closest('input, textarea, [role="dialog"]')) return;
      onClose();
    };
    window.addEventListener('keydown', h);
    return () => window.removeEventListener('keydown', h);
  }, [onClose]);

  const parentTask = task.parentId ? allTasks.find((t) => t.id === task.parentId) : undefined;
  const childTasks = allTasks.filter((t) => t.parentId === task.id).sort((a, b) => (a.childPosition ?? 0) - (b.childPosition ?? 0));
  const atomic = Array.isArray(task.atomicRecord) ? task.atomicRecord : [];

  const commitText = () => {
    const what = editing; setEditing(null);
    const t = draft.trim();
    if (what === 'title' && t && t !== task.title) onUpdate({ ...task, title: t });
    if (what === 'description' && t !== (task.description ?? '')) onUpdate({ ...task, description: t || undefined });
  };

  const needCommitment = (): string | null => {
    if (!commitmentId) { toast.error('No linked commitment for this task'); return null; }
    if (!enriched) { toast.error('Needs the v14 backend (ENABLE_UI_V14)'); return null; }
    return commitmentId;
  };

  /** UI v4 multi-holder: the whole list; [0] is the primary (hand-off / take-back rules). */
  const changeHolders = (list: Person[]) => {
    const id = needCommitment(); if (!id) return;
    const body = { holders: list.map((p) => (p.isMe ? { name: me.name, email: me.email ?? null } : { name: p.name, email: p.email ?? null })) };
    setPeople.mutate({ commitmentId: id, taskId: task.id, body }, {
      onSuccess: (res) => {
        if (res.hidden) { toast('Hidden — neither holder nor owner is you'); onClose(); return; }
        if (list[0]?.isMe) { toast.success('Back to you'); onClose(); } else toast.success('Updated');
      },
    });
  };
  const changeHolder = (p: PersonInput & { isMe: boolean }) => {
    const id = needCommitment(); if (!id) return;
    const body = { holder: p.isMe ? { name: me.name, email: me.email ?? null } : { name: p.name ?? null, email: p.email ?? null } };
    setPeople.mutate({ commitmentId: id, taskId: task.id, body }, {
      onSuccess: (res) => {
        if (res.hidden) { toast('Hidden — neither holder nor owner is you'); onClose(); return; }
        if (kind === 'yours' && !p.isMe) { toast.success(`Handed off to ${p.name || p.email}`); onClose(); }
        else if (kind === 'woo' && p.isMe) { toast.success('Back to you'); onClose(); }
        else toast.success('Updated');
      },
    });
  };
  const changeOwner = (p: PersonInput & { isMe: boolean }) => {
    const id = needCommitment(); if (!id) return;
    const body = { owner: p.isMe ? { name: me.name, email: me.email ?? null } : { name: p.name ?? null, email: p.email ?? null } };
    setPeople.mutate({ commitmentId: id, taskId: task.id, body }, {
      onSuccess: (res) => { if (res.hidden) { toast('Hidden — neither holder nor owner is you'); onClose(); } else toast.success('Owner updated'); },
    });
  };

  // UI v4: "Owed to" on your own commitments — its own field, not the project owner.
  const changeOwedTo = (p: PersonInput & { isMe: boolean }) => {
    const id = needCommitment(); if (!id) return;
    const body = { owedTo: p.isMe ? { name: me.name, email: me.email ?? null } : { name: p.name ?? null, email: p.email ?? null } };
    setPeople.mutate({ commitmentId: id, taskId: task.id, body }, {
      onSuccess: () => toast.success(p.isMe ? 'Owed to you' : `Owed to ${p.name || p.email}`),
    });
  };

  const setStatus = (s: Task['status'], pending?: { who: string; what: string }) => {
    if (s === task.status) return;
    if (s === 'completed') { onComplete(task.id); return; }
    if (s === 'pending' && pending) {
      const now = new Date();
      onUpdate({
        ...task, status: 'pending', pendingSince: now,
        blocker: { text: pending.what || 'Pending action', personName: pending.who || undefined, personInitials: pending.who ? initials(pending.who) : undefined, setAt: now },
      });
      toast.success('Moved to awaiting');
      onClose();
      return;
    }
    onUpdate({ ...task, status: s });
  };

  const setNudge = (d?: Date) => {
    if (!commitmentId) { toast.error('No linked commitment'); return; }
    if (d === undefined) { unsnooze.mutate({ commitmentId, taskId: task.id }, { onSuccess: () => toast.success('Nudges resumed') }); return; }
    const until = new Date(d);
    until.setHours(9, 0, 0, 0);
    snooze.mutate({ commitmentId, taskId: task.id, until: until.toISOString(), mode: 'date' }, {
      onSuccess: () => toast.success(`Next nudge ${until.toLocaleDateString(undefined, { month: 'short', day: 'numeric' })}`),
    });
  };

  const addSubtask = () => {
    const title = subtaskTitle.trim();
    if (!title) return;
    createTask.mutate({ title, priority: task.priority, status: 'not-categorized', parentId: task.id, childPosition: childTasks.length });
    setSubtaskTitle('');
    setSubtasksOpen(true);
  };

  const setPosition = () => {
    const n = parseInt(posInput, 10);
    if (!Number.isFinite(n) || n < 1 || !onSetAgendaPosition) return;
    onSetAgendaPosition(task.id, n);
    setPosOpen(false);
    if (commitmentId) feedbackApi.fieldChange({ commitmentId, field: 'placement', before: displayNumber ?? null, after: n }).catch(() => {});
  };

  const evidence = stage === 'completed' ? evidenceText(display, kind, holder.name) : null;
  const evidenceThread = display?.closureThreadId ?? task.sourceThreadId ?? null;
  const projectName = display?.initiativeName ?? display?.dealName ?? '';  // same rule as the cards (backend)
  const isRoot = task.parentId == null;
  const sourceSubject = task.sourceSubject ?? task.sourceRef ?? undefined;
  // WOO tasks can lack the thread id; the commitment (display) always carries it.
  const sourceThreadId = task.sourceThreadId ?? display?.sourceThreadId ?? null;

  return (
    <motion.div
      initial={{ width: 0, opacity: 0 }}
      animate={{ width: PANEL_WIDTH, opacity: 1 }}
      exit={{ width: 0, opacity: 0 }}
      transition={{ duration: 0.3, ease: [0.25, 1, 0.5, 1] }}
      className="border-l border-border bg-card flex flex-col h-full shrink-0 overflow-hidden"
      style={{ position: 'relative', boxShadow: SHADOW, background: stage === 'completed' ? C.greenFill : '#fff' }}
    >
      {bar && <div style={{ position: 'absolute', left: 0, top: 0, bottom: 0, width: 3, background: bar }} />}

      <PanelHeader
        kind={kind} stage={stage} status={task.status} due={task.dueDate} completedAt={task.completedAt}
        holder={holder} owner={owner} owedTo={owedTo} holders={holders} me={me}
        editablePeople={stage !== 'completed' && enriched}
        onStatus={setStatus}
        onReopen={() => onComplete(task.id)}
        onClose={onClose}
        onHolder={changeHolder}
        onHolders={changeHolders}
        onOwner={changeOwner}
        onOwedTo={changeOwedTo}
      />

      <div className="flex-1 overflow-y-auto" style={{ paddingBottom: 8 }}>
        <div className="empty:hidden" style={{ padding: '0 12px 8px 15px' }}><TaskCompletionConfirm commitmentId={task.commitmentId} /></div>

        {/* Title */}
        {editing === 'title' ? (
          <input
            autoFocus value={draft} placeholder="What needs to be done?" onChange={(e) => setDraft(e.target.value)} onBlur={commitText}
            onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); commitText(); } if (e.key === 'Escape') { e.preventDefault(); setEditing(null); } }}
            style={{ display: 'block', width: `calc(100% - 27px)`, margin: '0 12px 8px 15px', fontSize: 18, fontWeight: 500, lineHeight: 1.3, color: C.text, border: 'none', borderBottom: `1px solid ${C.violet}`, outline: 'none', background: 'transparent', padding: 0 }}
          />
        ) : (
          <div
            title="Click to edit"
            onClick={() => { if (stage !== 'completed') { setDraft(task.title); setEditing('title'); } }}
            style={{ fontSize: 18, fontWeight: 500, lineHeight: 1.3, color: C.text, padding: '0 12px 8px 15px', cursor: stage === 'completed' ? 'default' : 'text', textDecoration: stage === 'completed' ? 'line-through' : 'none', textDecorationColor: C.iconDim }}
          >
            {task.title || <span style={{ color: C.iconDim }}>What needs to be done?</span>}
          </div>
        )}

        {/* Description — or, once completed, the evidence line */}
        {evidence ? (
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, padding: '0 12px 8px 15px' }}>
            <CheckCircle2 size={14} color={C.green} strokeWidth={1.75} style={{ flex: 'none', marginTop: 2 }} />
            <div style={{ fontSize: 13, lineHeight: 1.5, color: C.text2 }}>
              {evidence.text}
              {evidence.link && evidenceThread && (
                <button type="button" title="Open the closing email" onClick={() => setPreviewThread(evidenceThread)} style={{ marginLeft: 6, fontSize: 12, color: C.violet, background: 'none', border: 'none', cursor: 'pointer', padding: 0 }}>↗</button>
              )}
            </div>
          </div>
        ) : (
          <div style={{ display: 'flex', alignItems: 'flex-start', gap: 8, padding: '0 12px 8px 15px' }}>
            <Sparkles size={14} color={C.violet} strokeWidth={1.75} style={{ flex: 'none', marginTop: 3 }} />
            {editing === 'description' ? (
              <textarea
                ref={(el) => autosizeTextarea(el)}
                autoFocus value={draft} rows={3} onChange={(e) => { setDraft(e.target.value); autosizeTextarea(e.target); }} onBlur={commitText}
                onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) commitText(); if (e.key === 'Escape') { e.preventDefault(); setEditing(null); } }}
                style={{ flex: 1, minWidth: 0, fontSize: 13, lineHeight: 1.5, color: C.text2, border: `1px solid ${C.border}`, borderRadius: 4, padding: '4px 6px', outline: 'none', resize: 'vertical', maxHeight: '50vh', overflow: 'auto' }}
              />
            ) : (
              <div onClick={() => { setDraft(task.description ?? ''); setEditing('description'); }} style={{ flex: 1, minWidth: 0, fontSize: 13, lineHeight: 1.5, color: task.description ? C.text2 : C.muted2, fontStyle: task.description ? 'normal' : 'italic', cursor: 'text', whiteSpace: 'pre-wrap', wordBreak: 'break-word' }}>
                {task.description || 'Add description'}
                {task.contextReasoning && task.contextReasoning !== task.description && (
                  <div style={{ fontSize: 12, color: C.muted, marginTop: 4, fontStyle: 'normal' }}>{task.contextReasoning}</div>
                )}
              </div>
            )}
          </div>
        )}

        <Divider inset={15} top={0} />

        <ContextGrid
          kind={kind}
          v={{
            project: projectName, projectId: display?.primaryContextId ?? null, area: task.area,
            sourceSubject, sourceCount: display?.sourceThreadMessageCount,
            link: task.link, linkLabel: task.linkLabel, due: task.dueDate, estimateMinutes: task.estimatedMinutes,
            projectDue: display?.projectDueDate, nudgeDate: display?.nextFollowUpAt, note: task.notes,
          }}
          contexts={contexts}
          onProject={enriched && commitmentId ? (id) => setProject.mutate({ commitmentId, primaryContextId: id }, { onSuccess: () => toast.success('Project updated') }) : undefined}
          onArea={(a) => onUpdate({ ...task, area: a })}
          onLink={(url) => onUpdate({ ...task, link: url, linkLabel: url ? task.linkLabel : undefined })}
          onDue={(d) => onUpdate({ ...task, dueDate: d })}
          onEstimate={(m) => onUpdate({ ...task, estimatedMinutes: m })}
          onNudge={kind === 'woo' ? setNudge : undefined}
          onProjectDue={enriched && display?.primaryContextId ? (d) => setContextDue.mutate({ contextId: display.primaryContextId!, dueDate: d ? d.toISOString() : null, commitmentId: commitmentId ?? undefined }) : undefined}
          onNote={(n) => onUpdate({ ...task, notes: n })}
          onOpenSource={sourceThreadId ? () => setPreviewThread(sourceThreadId) : undefined}
          sourceAnchorRef={sourceRef}
        />

        <Divider />

        {parentTask && (
          <Row icon={<LinkIcon size={14} color={C.icon} strokeWidth={1.75} />} title="Parent commitment" wide interactive onClick={() => onOpenTask?.(parentTask)}>
            <span style={{ fontSize: 11, color: C.muted2 }}>Parent</span>
            <span style={{ minWidth: 0, fontSize: 13, color: C.text, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{parentTask.title}</span>
          </Row>
        )}

        {kind === 'yours' ? (
          <>
            {/* Subtasks (n) · + Add */}
            <Row icon={null} title="Subtasks — break this commitment down" wide interactive={childTasks.length > 0} onClick={() => { if (childTasks.length) setSubtasksOpen((v) => !v); }}>
              <span style={{ fontSize: 13, fontWeight: 500, color: C.text3, whiteSpace: 'nowrap' }}>Subtasks ({childTasks.length})</span>
              <span style={{ marginLeft: 'auto', display: 'flex', alignItems: 'center', gap: 10 }}>
                {stage !== 'completed' && (
                  <button type="button" title="Add a subtask" onClick={(e) => { e.stopPropagation(); setAddingSubtask(true); setSubtasksOpen(true); }} style={{ fontSize: 12, color: C.violet, background: 'none', border: 'none', cursor: 'pointer', padding: 0 }}>+ Add</button>
                )}
                {childTasks.length > 0 && (subtasksOpen ? <ChevronDown size={12} color={C.muted2} /> : <ChevronRight size={12} color={C.muted2} />)}
              </span>
            </Row>
            {(subtasksOpen || addingSubtask) && (
              <div style={{ padding: '0 12px 4px 15px', display: 'flex', flexDirection: 'column', gap: 2 }}>
                {childTasks.map((c) => {
                  const done = c.status === 'completed';
                  return (
                    <div key={c.id} className="hover:bg-[#f9fafb]" style={{ display: 'flex', alignItems: 'center', gap: 8, height: 26, borderRadius: 4, padding: '0 4px' }}>
                      <button type="button" title={done ? 'Reopen subtask' : 'Complete subtask'} onClick={() => onComplete(c.id)} style={{ width: 14, height: 14, borderRadius: '50%', border: `1.5px solid ${done ? C.green : C.iconDim}`, background: done ? C.green : 'transparent', display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 'none', cursor: 'pointer', padding: 0 }}>
                        {done && <Check size={9} color="#fff" strokeWidth={3} />}
                      </button>
                      <button type="button" onClick={() => onOpenTask?.(c)} style={{ flex: 1, minWidth: 0, textAlign: 'left', fontSize: 13, color: done ? C.muted2 : C.text, textDecoration: done ? 'line-through' : 'none', background: 'none', border: 'none', cursor: 'pointer', padding: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>
                        {c.title}
                      </button>
                    </div>
                  );
                })}
                {addingSubtask && (
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, height: 26, padding: '0 4px' }}>
                    <span style={{ width: 14, height: 14, borderRadius: '50%', border: `1.5px solid ${C.iconDim}`, flex: 'none' }} />
                    <input
                      autoFocus value={subtaskTitle} onChange={(e) => setSubtaskTitle(e.target.value)} placeholder="Subtask title…"
                      onKeyDown={(e) => { if (e.key === 'Enter') addSubtask(); if (e.key === 'Escape') { setAddingSubtask(false); setSubtaskTitle(''); } }}
                      onBlur={() => { if (!subtaskTitle.trim()) setAddingSubtask(false); }}
                      style={{ flex: 1, minWidth: 0, fontSize: 13, color: C.text, border: 'none', outline: 'none', background: 'transparent' }}
                    />
                  </div>
                )}
              </div>
            )}
          </>
        ) : (
          <>
            {atomic.length > 0 && (
              <>
                <Row icon={null} title="Sub-actions covered by this waiting-on" wide interactive={false}>
                  <span style={{ fontSize: 13, fontWeight: 500, color: C.text3 }}>Sub-actions ({atomic.length})</span>
                </Row>
                <div style={{ padding: '0 12px 4px 15px', display: 'flex', flexDirection: 'column', gap: 2 }}>
                  {atomic.map((rec, i) => {
                    const label = (rec.title as string) || (rec.description as string) || '';
                    if (!label) return null;
                    const done = !!rec.done;
                    return (
                      <div key={i} style={{ display: 'flex', alignItems: 'flex-start', gap: 8, padding: '3px 4px' }}>
                        <button type="button" title={done ? 'Mark not done' : 'Mark done'} disabled={!commitmentId} onClick={() => commitmentId && updateSubAction.mutate({ commitmentId, index: i, patch: { done: !done } })} style={{ width: 14, height: 14, marginTop: 2, borderRadius: '50%', border: `1.5px solid ${done ? C.green : C.iconDim}`, background: done ? C.green : 'transparent', display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 'none', cursor: 'pointer', padding: 0 }}>
                          {done && <Check size={9} color="#fff" strokeWidth={3} />}
                        </button>
                        <span style={{ flex: 1, minWidth: 0, fontSize: 13, color: done ? C.muted2 : C.text, textDecoration: done ? 'line-through' : 'none', lineHeight: 1.4 }}>{label}</span>
                      </div>
                    );
                  })}
                </div>
                <Divider />
              </>
            )}
            <ActivityList taskId={task.id} />
          </>
        )}
      </div>

      {/* Action bar */}
      <div style={{ display: 'flex', alignItems: 'center', gap: 2, padding: '8px 10px 8px 8px', borderTop: `1px solid ${C.border}`, background: '#fff' }}>
        {kind === 'yours' && stage !== 'completed' && (
          <>
            <ActionBtn tone="green" icon={<CheckCircle2 size={14} color={C.greenText} strokeWidth={1.75} />} label="Complete" title="Mark complete — Togi couldn't have known" onClick={() => { onComplete(task.id); toast.success('Commitment completed'); }} />
            <PeoplePopover title="Hand off to" me={me} extra={[holder, owner]} exclude={me} align="start" onPick={changeHolder}>
              <ActionBtn icon={<CornerUpRight size={14} color={C.text2} strokeWidth={1.75} />} label="Hand off" title="Give this to someone → becomes waiting on others" disabled={!enriched} />
            </PeoplePopover>
            {isRoot ? (
              <Popover open={posOpen} onOpenChange={(o) => { setPosOpen(o); if (o) setPosInput(displayNumber != null ? String(displayNumber) : ''); }}>
                <PopoverTrigger asChild>
                  <ActionBtn tone="chip" label={displayNumber != null ? `#${displayNumber}` : 'Place'} title={displayNumber != null ? `Position #${displayNumber} — change` : 'Not on your agenda yet — place it'} icon={null} style={{ marginLeft: 4 }}>
                  </ActionBtn>
                </PopoverTrigger>
                <PopoverContent align="start" side="top" sideOffset={6} className="w-auto p-3">
                  {onSetAgendaPosition ? (
                    <div style={{ display: 'flex', flexDirection: 'column', gap: 8, width: 190 }}>
                      <span style={{ fontSize: 12, fontWeight: 500, color: C.text }}>Agenda position</span>
                      <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                        <span style={{ fontSize: 12, color: C.muted }}>#</span>
                        <input type="number" min={1} value={posInput} onChange={(e) => setPosInput(e.target.value)} onKeyDown={(e) => { if (e.key === 'Enter') setPosition(); }} autoFocus style={{ width: 60, height: 28, textAlign: 'center', fontSize: 13, border: `1px solid ${C.border}`, borderRadius: 4, outline: 'none' }} />
                        <button type="button" onClick={setPosition} style={{ height: 28, padding: '0 12px', borderRadius: 6, background: C.violet, color: '#fff', fontSize: 12, fontWeight: 500, border: 'none', cursor: 'pointer' }}>Set</button>
                      </div>
                      <span style={{ fontSize: 11, color: C.muted2 }}>1 = top of your agenda. Others shift down.</span>
                    </div>
                  ) : (
                    <span style={{ fontSize: 12, color: C.muted }}>Order it from the board.</span>
                  )}
                </PopoverContent>
              </Popover>
            ) : (
              <ActionBtn tone="chip" label={displayNumber != null ? `#${displayNumber}` : '—'} title="Position within its parent — reorder on the board" icon={null} style={{ marginLeft: 4 }} />
            )}
          </>
        )}
        {kind === 'woo' && stage !== 'completed' && (
          <>
            <ActionBtn icon={<Megaphone size={14} color={C.text2} strokeWidth={1.75} />} label="Nudge" title={`Nudge ${holder.name} on the thread`} onClick={() => {
              if (!sourceThreadId) { toast.error('No source thread to reply on'); return; }
              window.open(`https://mail.google.com/mail/u/0/#all/${sourceThreadId}`, '_blank', 'noopener');
            }} />
            <ActionBtn icon={<ArrowLeftFromLine size={14} color={C.text2} strokeWidth={1.75} />} label="Back to me" title="Take it back → becomes your commitment" disabled={!enriched} onClick={() => changeHolder({ name: me.name, email: me.email ?? null, isMe: true })} />
          </>
        )}
        <span style={{ flex: 1 }} />
        <Popover open={confirmDelete} onOpenChange={setConfirmDelete}>
          <PopoverTrigger asChild>
            <ActionBtn icon={<Trash2 size={14} color={C.iconDim} strokeWidth={1.75} />} title="Delete this commitment" />
          </PopoverTrigger>
          <PopoverContent align="end" side="top" sideOffset={6} className="w-auto p-3">
            <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              <span style={{ fontSize: 12, fontWeight: 500, color: C.text }}>Delete this commitment?</span>
              <div style={{ display: 'flex', gap: 8 }}>
                <button type="button" onClick={() => { onDelete?.(task.id); setConfirmDelete(false); onClose(); }} style={{ height: 28, padding: '0 12px', borderRadius: 6, background: C.red, color: '#fff', fontSize: 12, fontWeight: 500, border: 'none', cursor: 'pointer' }}>Delete</button>
                <button type="button" onClick={() => setConfirmDelete(false)} style={{ height: 28, padding: '0 8px', fontSize: 12, color: C.muted, background: 'none', border: 'none', cursor: 'pointer' }}>Cancel</button>
              </div>
            </div>
          </PopoverContent>
        </Popover>
        {kind === 'woo' && onEscalate && (
          <Popover>
            <PopoverTrigger asChild>
              <ActionBtn icon={<MoreHorizontal size={15} color={C.muted2} strokeWidth={1.75} />} title="More" />
            </PopoverTrigger>
            <PopoverContent align="end" side="top" sideOffset={6} className="p-1 w-44">
              <MenuItem onClick={() => onEscalate(task)}><AlertTriangle size={13} color={C.amberText} /> Escalate</MenuItem>
            </PopoverContent>
          </Popover>
        )}
      </div>

      {previewThread && (
        <EmailPreview
          threadId={previewThread}
          sourceRef={sourceSubject}
          anchorRef={sourceRef as React.RefObject<HTMLElement>}
          open
          onClose={() => setPreviewThread(null)}
          initialFullThread
        />
      )}
    </motion.div>
  );
}
