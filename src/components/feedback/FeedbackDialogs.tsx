import { useEffect, useState } from 'react';
import type { FeedbackDashboardRow, FeedbackPriority } from '@/lib/api';
import { useFeedbackTeam } from '@/hooks/useApi';
import { useFeedbackTicketActions } from '@/hooks/useFeedbackTracker';
import {
  Dialog, DialogContent, DialogDescription, DialogFooter, DialogHeader, DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { Textarea } from '@/components/ui/textarea';
import { cn } from '@/lib/utils';
import { AttachmentDrop } from '@/components/feedback/TicketPanel';
import { PRIORITY_META, defaultReviewOn, findTicketByNumber, ticketId } from '@/components/feedback/feedbackMeta';

const isOverdue = (row?: FeedbackDashboardRow | null) => row?.slaState === 'overdue';

/** "Why did this slip?" Asked whenever an overdue ticket is moved or re-dated, so the
 *  activity log says what caused the delay. */
function OverdueReasonField({ value, onChange, error }: { value: string; onChange: (v: string) => void; error: boolean }) {
  return (
    <div className="space-y-1.5">
      <Label htmlFor="overdue-reason">This ticket is overdue. Why did it slip? <span className="text-rose-600">*</span></Label>
      <Input id="overdue-reason" value={value} onChange={(e) => onChange(e.target.value)} maxLength={500}
        placeholder="e.g. Waiting on the Gmail API quota increase" />
      {error && <p className="text-xs text-rose-600">Add one line so we can learn what causes delays.</p>}
    </div>
  );
}

/** Done / Archived need a resolution note (spec decision 006). */
export function CloseTicketDialog({ target, onCancel, onConfirm, pending }: {
  target: { row: FeedbackDashboardRow; status: 'done' | 'archived' } | null;
  onCancel: () => void;
  onConfirm: (note: string, overdueReason?: string) => void;
  pending: boolean;
}) {
  const [note, setNote] = useState('');
  const [reason, setReason] = useState('');
  const [error, setError] = useState(false);
  useEffect(() => { setNote(target?.row.resolutionNote ?? ''); setReason(''); setError(false); }, [target]);
  const done = target?.status === 'done';
  const overdue = isOverdue(target?.row);

  function submit() {
    if (!note.trim() || (overdue && !reason.trim())) { setError(true); return; }
    onConfirm(note.trim(), overdue ? reason.trim() : undefined);
  }

  return (
    <Dialog open={target !== null} onOpenChange={(open) => { if (!open) onCancel(); }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{done ? 'Mark as Done' : 'Archive ticket'}</DialogTitle>
          {target && <DialogDescription>{ticketId(target.row)} · {target.row.title}</DialogDescription>}
        </DialogHeader>
        <div className="space-y-1.5">
          <Label htmlFor="close-note">{done ? 'What was done?' : 'Why is it closed without a fix?'}</Label>
          <Textarea
            id="close-note"
            autoFocus
            value={note}
            onChange={(e) => { setNote(e.target.value); setError(false); }}
            placeholder={done ? 'e.g. Stored due dates in UTC. PR #71.' : 'e.g. Duplicate of FB-118, already shipped.'}
          />
          {error && !note.trim() && (
            <p className="text-xs text-rose-600">
              Add a short note so the team knows {done ? 'what changed' : 'why it was closed'}.
            </p>
          )}
        </div>
        {overdue && <OverdueReasonField value={reason} onChange={setReason} error={error && !reason.trim()} />}
        <DialogFooter>
          <Button variant="outline" onClick={onCancel}>Cancel</Button>
          <Button onClick={submit} disabled={pending}>{done ? 'Mark as Done' : 'Archive'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Moving to Long Term: when to look again, and what would bring it back sooner
 *  (spec decision 008). The review date is required and defaults to a month out. */
export function LongTermDialog({ target, onCancel, onConfirm, pending }: {
  target: FeedbackDashboardRow | null;
  onCancel: () => void;
  onConfirm: (v: { reviewOn: string; reviewTrigger: string | null; reviewAfterId: string | null; overdueReason?: string }) => void;
  pending: boolean;
}) {
  const [reviewOn, setReviewOn] = useState(defaultReviewOn());
  const [trigger, setTrigger] = useState('');
  const [waitOn, setWaitOn] = useState('');
  const [waitError, setWaitError] = useState<string | null>(null);
  const [reason, setReason] = useState('');
  const [error, setError] = useState(false);
  const overdue = isOverdue(target);
  useEffect(() => {
    setReviewOn(target?.reviewOn ?? defaultReviewOn()); setTrigger(target?.reviewTrigger ?? '');
    setWaitOn(''); setWaitError(null); setReason(''); setError(false);
  }, [target]);

  async function submit() {
    if (!reviewOn || (overdue && !reason.trim())) { setError(true); return; }
    let reviewAfterId: string | null = target?.reviewAfterId ?? null;
    if (waitOn.trim()) {
      const found = await findTicketByNumber(waitOn);
      if (!found || found.id === target?.id) { setWaitError(`No other ticket ${waitOn.trim()}`); return; }
      reviewAfterId = found.id;
    }
    onConfirm({ reviewOn, reviewTrigger: trigger.trim() || null, reviewAfterId, overdueReason: overdue ? reason.trim() : undefined });
  }

  return (
    <Dialog open={target !== null} onOpenChange={(open) => { if (!open) onCancel(); }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>Move to Long Term</DialogTitle>
          {target && <DialogDescription>{ticketId(target)} · {target.title}</DialogDescription>}
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="lt-review">Review on <span className="text-rose-600">*</span></Label>
            <Input id="lt-review" type="date" value={reviewOn} onChange={(e) => setReviewOn(e.target.value)} />
            {error && !reviewOn && <p className="text-xs text-rose-600">Pick a date to look at this again.</p>}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="lt-trigger">Bring back sooner when…</Label>
            <Input id="lt-trigger" value={trigger} onChange={(e) => setTrigger(e.target.value)} maxLength={500}
              placeholder="e.g. after the UI detail bar ships" />
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="lt-wait">…or when this ticket is done</Label>
            <Input id="lt-wait" value={waitOn} onChange={(e) => { setWaitOn(e.target.value); setWaitError(null); }}
              placeholder="FB-131" />
            {waitError && <p className="text-xs text-rose-600">{waitError}</p>}
            <p className="text-xs text-muted-foreground">It shows as "Due for review" on the review date, or as soon as that ticket closes.</p>
          </div>
          {overdue && <OverdueReasonField value={reason} onChange={setReason} error={error && !reason.trim()} />}
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={onCancel}>Cancel</Button>
          <Button onClick={submit} disabled={pending}>Move to Long Term</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** Any other change to an overdue ticket (a move or a new target date) asks why it slipped. */
export function OverdueReasonDialog({ target, onCancel, onConfirm, pending }: {
  target: { row: FeedbackDashboardRow; action: string } | null;
  onCancel: () => void;
  onConfirm: (reason: string) => void;
  pending: boolean;
}) {
  const [reason, setReason] = useState('');
  const [error, setError] = useState(false);
  useEffect(() => { setReason(''); setError(false); }, [target]);
  return (
    <Dialog open={target !== null} onOpenChange={(open) => { if (!open) onCancel(); }}>
      <DialogContent className="sm:max-w-md">
        <DialogHeader>
          <DialogTitle>{target?.action}</DialogTitle>
          {target && <DialogDescription>{ticketId(target.row)} · {target.row.title}</DialogDescription>}
        </DialogHeader>
        <OverdueReasonField value={reason} onChange={(v) => { setReason(v); setError(false); }} error={error} />
        <DialogFooter>
          <Button variant="outline" onClick={onCancel}>Cancel</Button>
          <Button onClick={() => (reason.trim() ? onConfirm(reason.trim()) : setError(true))} disabled={pending}>Save</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}

/** New feedback form: the team's replacement for filing in Canny. */
export function NewFeedbackDialog({ open, onOpenChange, onCreated }: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (row: FeedbackDashboardRow) => void;
}) {
  const { create, upload } = useFeedbackTicketActions();
  const { data: team } = useFeedbackTeam(open);
  const [title, setTitle] = useState('');
  const [body, setBody] = useState('');
  const [ticketType, setTicketType] = useState<'ui' | 'backend' | null>(null);
  const [priority, setPriority] = useState<FeedbackPriority>('med');
  const [assigneeId, setAssigneeId] = useState('');
  const [target, setTarget] = useState('');
  const [files, setFiles] = useState<File[]>([]);
  const [tried, setTried] = useState(false);

  useEffect(() => {
    if (!open) return;
    setTitle(''); setBody(''); setTicketType(null); setPriority('med'); setAssigneeId('');
    setTarget(''); setFiles([]); setTried(false);
  }, [open]);

  async function submit() {
    setTried(true);
    if (!title.trim() || !ticketType) return;
    const row = await create.mutateAsync({
      title: title.trim(),
      body: body.trim() || undefined,
      ticketType,
      priority,
      assigneeId: assigneeId || null,
      devTargetDate: target || null,
    });
    if (files.length) await upload.mutateAsync({ id: row.id, files }).catch(() => undefined);
    onCreated(row);
    onOpenChange(false);
  }

  const busy = create.isPending || upload.isPending;
  const select = 'h-9 w-full rounded-md border bg-background px-2 text-sm';
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[90vh] overflow-y-auto sm:max-w-xl">
        <DialogHeader>
          <DialogTitle>New feedback</DialogTitle>
          <DialogDescription>Lands in New. Nikhil or Anish picks it up within 2 working days.</DialogDescription>
        </DialogHeader>
        <div className="space-y-4">
          <div className="space-y-1.5">
            <Label htmlFor="nf-title">Title <span className="text-rose-600">*</span></Label>
            <Input id="nf-title" autoFocus value={title} onChange={(e) => setTitle(e.target.value)}
              placeholder="Short summary, e.g. Sidebar doesn't load on shared inboxes" maxLength={200} />
            {tried && !title.trim() && <p className="text-xs text-rose-600">Add a title so the team can find this later.</p>}
          </div>
          <div className="space-y-1.5">
            <span className="text-sm font-medium">Is this UI or backend? <span className="text-rose-600">*</span></span>
            <div className="flex gap-2" role="group" aria-label="UI or backend">
              {(['ui', 'backend'] as const).map((t) => (
                <Button key={t} type="button" size="sm" variant={ticketType === t ? 'default' : 'outline'}
                  aria-pressed={ticketType === t} onClick={() => setTicketType(t)}>
                  {t === 'ui' ? 'UI' : 'Backend'}
                </Button>
              ))}
            </div>
            <p className="text-xs text-muted-foreground">UI = how it looks or behaves on screen. Backend = what Togi detects, stores or sends.</p>
            {tried && !ticketType && <p className="text-xs text-rose-600">Pick UI or Backend so the right fixes get batched together.</p>}
          </div>
          <div className="space-y-1.5">
            <Label htmlFor="nf-body">What happened?</Label>
            <Textarea id="nf-body" value={body} onChange={(e) => setBody(e.target.value)}
              placeholder="Steps, what you expected, what you saw instead" />
          </div>
          <div className="grid gap-3 sm:grid-cols-3">
            <div className="space-y-1.5">
              <Label htmlFor="nf-priority">Priority</Label>
              <select id="nf-priority" className={select} value={priority} onChange={(e) => setPriority(e.target.value as FeedbackPriority)}>
                <option value="high">High</option><option value="med">Medium</option><option value="low">Low</option>
              </select>
              <p className="text-xs text-muted-foreground">{PRIORITY_META[priority].help}</p>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="nf-assignee">Assignee</Label>
              <select id="nf-assignee" className={select} value={assigneeId} onChange={(e) => setAssigneeId(e.target.value)}>
                <option value="">Unassigned</option>
                {team?.map((m) => <option key={m.id} value={m.id}>{m.name || m.email}</option>)}
              </select>
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="nf-target">Target date</Label>
              <Input id="nf-target" type="date" value={target} onChange={(e) => setTarget(e.target.value)} />
            </div>
          </div>
          <div className="space-y-1.5">
            <span className="text-sm font-medium">Screenshots or recordings</span>
            <AttachmentDrop onFiles={(f) => setFiles((prev) => [...prev, ...f])} />
            {files.length > 0 && (
              <ul className={cn('space-y-1 text-xs text-muted-foreground')}>
                {files.map((f, i) => <li key={`${f.name}-${i}`}>{f.name}</li>)}
              </ul>
            )}
          </div>
        </div>
        <DialogFooter>
          <Button variant="outline" onClick={() => onOpenChange(false)}>Cancel</Button>
          <Button onClick={submit} disabled={busy}>{busy ? 'Creating…' : 'Create feedback'}</Button>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  );
}
