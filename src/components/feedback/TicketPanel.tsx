import { useEffect, useState } from 'react';
import { useQuery } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Bot, ChevronDown, Clock, Film, ImageIcon, Layers, Upload } from 'lucide-react';
import {
  feedbackApi,
  type FeedbackAttachment, type FeedbackCase, type FeedbackComment, type FeedbackDashboardRow,
  type FeedbackArea, type FeedbackDevStatus, type FeedbackEvent, type FeedbackPriority, type FeedbackTicketPatch, type FeedbackVerifyStep,
} from '@/lib/api';
import { useFeedbackTeam } from '@/hooks/useApi';
import { useFeedbackTicketActions, useTicketPart } from '@/hooks/useFeedbackTracker';
import { Sheet, SheetContent, SheetDescription, SheetHeader, SheetTitle } from '@/components/ui/sheet';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from '@/components/ui/collapsible';
import { cn } from '@/lib/utils';
import { Avatar, TypeBadge } from '@/components/feedback/FeedbackBoard';
import { FeedbackEngineeringDetails } from '@/components/feedback/FeedbackDetailPanel';
import {
  AREA_META, CLOSED_STATUSES, featureLabel, PRIORITY_META, findTicketByNumber, SIDE_STATUSES, STATUS_META, STEPPER, VERIFY_STEP_LABEL,
  deadlineLabel, shortDate, ticketId,
} from '@/components/feedback/feedbackMeta';

const when = (iso: string) =>
  new Date(iso).toLocaleString(undefined, { month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' });

/** Right-hand ticket panel: status, fields, what happened, cases, files, comments,
 *  activity, and the old engineering view (edit diff, email, model replay) folded away. */
export function TicketPanel({ row, onClose, onMove, onOverdueChange }: {
  row: FeedbackDashboardRow | null;
  onClose: () => void;
  onMove: (row: FeedbackDashboardRow, to: FeedbackDevStatus) => void;
  /** A change to an overdue ticket's target date: the page asks why it slipped first. */
  onOverdueChange: (row: FeedbackDashboardRow, patch: FeedbackTicketPatch) => void;
}) {
  return (
    <Sheet open={row !== null} onOpenChange={(open) => { if (!open) onClose(); }}>
      <SheetContent side="right" className="flex w-full flex-col gap-0 overflow-y-auto p-0 sm:max-w-xl">
        {row && <PanelBody key={row.id} row={row} onMove={onMove} onOverdueChange={onOverdueChange} />}
      </SheetContent>
    </Sheet>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="space-y-2.5">
      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">{title}</h3>
      {children}
    </section>
  );
}

function PanelBody({ row, onMove, onOverdueChange }: {
  row: FeedbackDashboardRow;
  onMove: (row: FeedbackDashboardRow, to: FeedbackDevStatus) => void;
  onOverdueChange: (row: FeedbackDashboardRow, patch: FeedbackTicketPatch) => void;
}) {
  const { update } = useFeedbackTicketActions();
  const { data: team } = useFeedbackTeam();
  const [title, setTitle] = useState(row.title);
  useEffect(() => setTitle(row.title), [row.title]);
  const fromTogi = !['ui', 'backend'].includes(row.ticketType);
  const due = deadlineLabel(row);
  const save = (patch: Parameters<typeof update.mutate>[0]['patch']) => update.mutate({ id: row.id, patch });
  const stepIndex = STEPPER.indexOf(row.devStatus);
  const field = 'h-9 w-full rounded-md border bg-background px-2 text-sm';

  return (
    <>
      <SheetHeader className="border-b px-5 py-3.5 text-left">
        <div className="flex flex-wrap items-center gap-2 pr-8">
          <span className="font-mono text-[11px] text-muted-foreground">{ticketId(row)}</span>
          <TypeBadge row={row} />
          {row.caseCount > 1 && (
            <span className="inline-flex items-center gap-1 rounded-full border px-1.5 text-[11px] font-semibold">
              <Layers className="h-3 w-3" />{row.caseCount} cases
            </span>
          )}
        </div>
        <SheetTitle className="sr-only">{row.title}</SheetTitle>
        <SheetDescription className="sr-only">Feedback ticket details</SheetDescription>
      </SheetHeader>

      <div className="flex flex-col gap-6 px-5 py-5">
        <div>
          <input
            aria-label="Title"
            value={title}
            onChange={(e) => setTitle(e.target.value)}
            onBlur={() => { if (title.trim() && title.trim() !== row.title) save({ title: title.trim() }); }}
            onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }}
            className="-ml-1.5 w-full rounded-md border border-transparent bg-transparent px-1.5 py-1 text-lg font-semibold hover:border-border focus:border-border focus:outline-none"
          />
          <p className="mt-1 text-xs text-muted-foreground">
            {fromTogi ? `Filed automatically by Togi for ${row.userName || row.userEmail}` : `Reported by ${row.userName || row.userEmail}`}
            {' · '}{when(row.createdAt)}
          </p>
        </div>

        <Section title="Status">
          <div className="flex flex-wrap gap-1">
            {STEPPER.map((s, i) => {
              const cur = row.devStatus === s;
              const past = stepIndex > i;
              return (
                <button
                  key={s}
                  type="button"
                  aria-pressed={cur}
                  onClick={() => onMove(row, s)}
                  className={cn(
                    'flex min-w-[88px] flex-1 flex-col items-center gap-1.5 rounded-md border px-1.5 py-2 text-[12.5px] font-medium text-muted-foreground',
                    cur && 'border-primary bg-background text-foreground ring-1 ring-primary',
                    past && 'text-foreground',
                  )}
                >
                  <span className={cn('h-1 w-full rounded', cur || past ? STATUS_META[s].dot : 'bg-border')} />
                  {STATUS_META[s].label}
                </button>
              );
            })}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
            Or move to
            {SIDE_STATUSES.map((s) => (
              <Button
                key={s}
                size="sm"
                variant="outline"
                aria-pressed={row.devStatus === s}
                onClick={() => onMove(row, s)}
                className={cn('h-7 gap-1.5 text-xs', row.devStatus === s && 'ring-1 ring-primary')}
              >
                <span className={cn('h-1.5 w-1.5 rounded-full', STATUS_META[s].dot)} />
                {STATUS_META[s].label}
              </Button>
            ))}
          </div>
          {row.devStatus === 'discuss' && !row.devTargetDate && (
            <p className={cn('flex items-center gap-1.5 text-xs', due?.tone === 'over' ? 'font-semibold text-rose-600' : 'text-muted-foreground')}>
              <Clock className="h-3.5 w-3.5" />
              {due?.tone === 'over'
                ? 'Needs a decision for over 3 working days. Discuss it async rather than wait for the meeting.'
                : 'Needs a decision within 3 working days. Async is fine; no need to wait for the meeting.'}
            </p>
          )}
          {row.groupId === null && <MergeInto row={row} />}
          {row.devStatus === 'new' && due && (
            <p className={cn('flex items-center gap-1.5 text-xs', due.tone === 'over' ? 'font-semibold text-rose-600' : 'text-muted-foreground')}>
              <Clock className="h-3.5 w-3.5" />
              {due.tone === 'over'
                ? 'Over 2 working days in New. Move it to In Progress or Discuss.'
                : `${due.text.replace('Leave New by', 'Move to In Progress or Discuss by')}`}
            </p>
          )}
        </Section>

        {CLOSED_STATUSES.includes(row.devStatus) && row.resolutionNote && (
          <Section title={row.devStatus === 'done' ? 'What was done' : 'Why it was archived'}>
            <p className="whitespace-pre-wrap rounded-md border-l-4 border-l-primary/40 bg-muted/40 px-3 py-2 text-sm">{row.resolutionNote}</p>
          </Section>
        )}

        <Section title="Details">
          <div className="grid gap-3 sm:grid-cols-2">
            <label className="space-y-1 text-xs text-muted-foreground">
              Type
              {fromTogi ? (
                <div className="flex h-9 items-center rounded-md border bg-muted/40 px-2 text-sm text-foreground">
                  {row.ticketType[0].toUpperCase() + row.ticketType.slice(1)} · counts as backend
                </div>
              ) : (
                <select className={field} value={row.ticketType} onChange={(e) => save({ ticketType: e.target.value as 'ui' | 'backend' })}>
                  <option value="ui">UI</option><option value="backend">Backend</option>
                </select>
              )}
            </label>
            <label className="space-y-1 text-xs text-muted-foreground">
              Intake channel
              <div className="flex h-9 items-center rounded-md border bg-muted/40 px-2 text-sm text-foreground">
                {row.intakeChannel === 'web_app' ? 'Web app, New feedback'
                  : row.intakeChannel === 'canny_import' ? 'Canny import'
                    : `Togi, ${featureLabel(row.pipeline) ?? row.pipeline ?? 'unknown feature'}`}
              </div>
            </label>
            <label className="space-y-1 text-xs text-muted-foreground">
              Priority
              <select className={field} value={row.priority} onChange={(e) => save({ priority: e.target.value as FeedbackPriority })}>
                {(Object.keys(PRIORITY_META) as FeedbackPriority[]).map((p) => <option key={p} value={p}>{PRIORITY_META[p].label}</option>)}
              </select>
              <p>{PRIORITY_META[row.priority].help}</p>
            </label>
            <label className="space-y-1 text-xs text-muted-foreground">
              Area
              <select className={field} value={row.area ?? ''} onChange={(e) => save({ area: (e.target.value || null) as FeedbackArea | null })}>
                <option value="">Untagged</option>
                {(Object.keys(AREA_META) as FeedbackArea[]).map((a) => <option key={a} value={a}>{AREA_META[a].label}</option>)}
              </select>
              <p>Where the fix lives.</p>
            </label>
            <label className="space-y-1 text-xs text-muted-foreground">
              Assignee
              <select className={field} value={row.assigneeId ?? ''} onChange={(e) => save({ assigneeId: e.target.value || null })}>
                <option value="">Unassigned</option>
                {team?.map((m) => <option key={m.id} value={m.id}>{m.name || m.email}</option>)}
              </select>
            </label>
            <div className="space-y-1 text-xs text-muted-foreground">
              Start date
              <div className="flex h-9 items-center rounded-md border border-dashed bg-muted/40 px-2 text-sm text-foreground">
                {row.devStartDate ? shortDate(row.devStartDate) : 'Not started'}
              </div>
              <p>Set automatically when moved to In Progress</p>
            </div>
            <label className="space-y-1 text-xs text-muted-foreground">
              Target date
              <input type="date" className={field} key={row.devTargetDate ?? ''} defaultValue={row.devTargetDate ?? ''}
                onBlur={(e) => {
                  const v = e.target.value || null;
                  if (v === row.devTargetDate) return;
                  if (row.slaState === 'overdue' && row.devStatus !== 'new') {
                    // Shows the stored date until the overdue dialog saves (cancel keeps it).
                    e.target.value = row.devTargetDate ?? '';
                    onOverdueChange(row, { devTargetDate: v });
                  } else save({ devTargetDate: v });
                }} />
              <p className={cn(row.slaState === 'overdue' && row.devStatus !== 'new' && 'text-rose-600')}>
                {row.devStatus !== 'new' && row.slaState === 'overdue' ? due?.text : 'When we expect it fixed'}
              </p>
            </label>
            {row.devStatus === 'long_term' && (
              <>
                <label className="space-y-1 text-xs text-muted-foreground">
                  Review on
                  <input type="date" className={field} key={row.reviewOn ?? ''} defaultValue={row.reviewOn ?? ''}
                    onBlur={(e) => { const v = e.target.value; if (v && v !== row.reviewOn) save({ reviewOn: v }); }} />
                  <p className={cn(row.dueForReview && 'font-semibold text-amber-600')}>
                    {row.dueForReview ? 'Due for review: raise it at the next meeting' : 'When to look at it again'}
                  </p>
                </label>
                <label className="space-y-1 text-xs text-muted-foreground">
                  Bring back sooner when…
                  <input className={field} key={row.reviewTrigger ?? ''} defaultValue={row.reviewTrigger ?? ''} placeholder="e.g. after v5 ships"
                    onBlur={(e) => { const v = e.target.value.trim() || null; if (v !== row.reviewTrigger) save({ reviewTrigger: v }); }} />
                  <p>
                    {row.reviewAfterId ? (
                      <>Also resurfaces when its linked ticket closes.{' '}
                        <button type="button" className="font-medium text-primary" onClick={() => save({ reviewAfterId: null })}>Unlink</button>
                      </>
                    ) : 'Free text, a reminder for the meeting'}
                  </p>
                </label>
              </>
            )}
            {row.devStatus === 'verifying' && (
              <label className="space-y-1 text-xs text-muted-foreground">
                Verification step
                <select className={field} value={row.verifyStep ?? 'internal'} onChange={(e) => save({ verifyStep: e.target.value as FeedbackVerifyStep })}>
                  {(Object.keys(VERIFY_STEP_LABEL) as FeedbackVerifyStep[]).map((s) => <option key={s} value={s}>{VERIFY_STEP_LABEL[s]}</option>)}
                </select>
                <p>Skip steps when you're sure of the fix</p>
              </label>
            )}
          </div>
        </Section>

        {fromTogi ? <WhatHappened row={row} /> : <Description row={row} onSave={(body) => save({ body })} />}
        {fromTogi && <Cases row={row} />}
        <Attachments row={row} />
        <Comments row={row} />
        <Activity row={row} />

        <Collapsible>
          <CollapsibleTrigger className="flex w-full items-center gap-1.5 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
            <ChevronDown className="h-3.5 w-3.5" /> Engineering details
          </CollapsibleTrigger>
          <CollapsibleContent className="pt-3">
            <FeedbackEngineeringDetails row={row} />
          </CollapsibleContent>
        </Collapsible>
      </div>
    </>
  );
}

/** Merge this ticket (and its cases) into another one, e.g. two users reporting the
 *  same bug. Backed by POST /move-case. */
function MergeInto({ row }: { row: FeedbackDashboardRow }) {
  const { moveCase } = useFeedbackTicketActions();
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState('');
  const [error, setError] = useState<string | null>(null);
  async function merge() {
    const target = await findTicketByNumber(value);
    if (!target || target.id === row.id) { setError(`No other ticket ${value.trim() || 'with that number'}`); return; }
    moveCase.mutate({ id: row.id, targetTicketId: target.id }, { onSuccess: () => { setOpen(false); setValue(''); } });
  }
  if (!open) {
    return (
      <button type="button" className="self-start text-xs font-medium text-primary" onClick={() => setOpen(true)}>
        Merge into another ticket…
      </button>
    );
  }
  return (
    <div className="flex flex-wrap items-center gap-2 text-xs">
      <span className="text-muted-foreground">Merge into</span>
      <input autoFocus value={value} onChange={(e) => { setValue(e.target.value); setError(null); }}
        onKeyDown={(e) => { if (e.key === 'Enter') void merge(); }}
        placeholder="FB-131" className="h-7 w-28 rounded-md border bg-background px-2 text-xs" />
      <Button size="sm" className="h-7 text-xs" disabled={moveCase.isPending || !value.trim()} onClick={() => void merge()}>Merge</Button>
      <Button size="sm" variant="ghost" className="h-7 text-xs" onClick={() => { setOpen(false); setError(null); }}>Cancel</Button>
      {error && <span className="w-full text-rose-600">{error}</span>}
    </div>
  );
}

function WhatHappened({ row }: { row: FeedbackDashboardRow }) {
  const head = { dismissed: 'User dismissed a suggestion', missed: 'User reported a missed commitment', edited: 'User flagged an edit' }[
    row.ticketType as 'dismissed' | 'missed' | 'edited'];
  const source = row.email?.subject ? `Email subject: ${row.email.subject}` : row.meeting ? `Meeting: ${row.meeting.meetingName}` : null;
  const items: [string, string][] = [];
  if (source) items.push(['Togi inputs', source]);
  if (row.editDiff && Object.keys(row.editDiff).length) items.push(['What the user changed', Object.keys(row.editDiff).join(', ')]);
  if (row.reasonCategory) items.push(["User's reason", row.reasonCategory.replace(/_/g, ' ')]);
  if (row.reasonText) items.push(["User's note", row.reasonText]);
  return (
    <Section title="What happened">
      <div className="overflow-hidden rounded-xl border">
        <div className="flex items-center gap-2 bg-cyan-50 px-3 py-2 text-[12.5px] font-semibold text-cyan-800 dark:bg-cyan-950 dark:text-cyan-300">
          <Bot className="h-3.5 w-3.5" />{head}
        </div>
        <dl className="grid grid-cols-[130px_minmax(0,1fr)] gap-x-3 gap-y-1.5 px-3 py-2.5 text-sm">
          {items.map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-muted-foreground">{k}</dt>
              <dd className="break-words">{v}</dd>
            </div>
          ))}
          {items.length === 0 && <dd className="col-span-2 text-muted-foreground">No details captured.</dd>}
        </dl>
      </div>
    </Section>
  );
}

function Description({ row, onSave }: { row: FeedbackDashboardRow; onSave: (body: string | null) => void }) {
  const [body, setBody] = useState(row.body ?? '');
  return (
    <Section title="Description">
      <Textarea
        value={body}
        onChange={(e) => setBody(e.target.value)}
        onBlur={() => { if ((body || null) !== (row.body || null)) onSave(body || null); }}
        placeholder="Steps, what you expected, what you saw instead"
        className="min-h-[96px]"
      />
    </Section>
  );
}

function Cases({ row }: { row: FeedbackDashboardRow }) {
  const { data: cases } = useTicketPart<FeedbackCase[]>(row.caseCount > 1 ? row.id : null, 'cases');
  const { moveCase } = useFeedbackTicketActions();
  if (row.caseCount <= 1) return null;
  return (
    <Section title={`Cases · ${row.caseCount}`}>
      <ul className="overflow-hidden rounded-xl border text-sm">
        {(cases ?? []).map((c, i) => (
          <li key={c.id} className="flex items-baseline gap-2 border-t px-3 py-2 first:border-t-0">
            <span className="min-w-0 font-medium">{c.userName || c.userEmail}</span>
            <span className="min-w-0 truncate text-xs text-muted-foreground">{c.emailSubject || c.meetingName || c.reasonText}</span>
            <span className="ml-auto whitespace-nowrap text-xs tabular-nums text-muted-foreground">{shortDate(c.createdAt)}</span>
            {i > 0 && (
              <Button size="sm" variant="ghost" className="h-6 px-2 text-xs" disabled={moveCase.isPending}
                onClick={() => moveCase.mutate({ id: c.id, targetTicketId: null })} title="Split into its own ticket">
                Split out
              </Button>
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}

// Same allow-list and cap as backend feedback_uploads (no SVG: it can carry script).
const ATTACHMENT_TYPES = ['image/png', 'image/jpeg', 'image/gif', 'image/webp', 'video/mp4', 'video/quicktime', 'video/webm'];
const ATTACHMENT_MAX_BYTES = 20 * 1024 * 1024;

export function AttachmentDrop({ onFiles }: { onFiles: (files: File[]) => void }) {
  const [over, setOver] = useState(false);
  const accept = (list: FileList | null) => {
    const all = Array.from(list ?? []);
    const files = all.filter((f) => ATTACHMENT_TYPES.includes(f.type) && f.size <= ATTACHMENT_MAX_BYTES);
    if (files.length < all.length) toast.error('Skipped files that are not PNG, JPG, GIF, WebP, MP4, MOV or WebM, or are over 20 MB');
    if (files.length) onFiles(files);
  };
  return (
    <label
      onDragOver={(e) => { e.preventDefault(); setOver(true); }}
      onDragLeave={() => setOver(false)}
      onDrop={(e) => { e.preventDefault(); setOver(false); accept(e.dataTransfer.files); }}
      className={cn(
        'flex cursor-pointer flex-col items-center gap-1 rounded-md border border-dashed bg-muted/30 p-3.5 text-center text-sm text-muted-foreground',
        over && 'border-primary bg-primary/5 text-foreground',
      )}
    >
      <Upload className="h-4 w-4" />
      <span>Drop images or videos here, or <span className="font-semibold text-primary">browse</span></span>
      <span className="text-xs">PNG, JPG, GIF, WebP, MP4, MOV, WebM · up to 20 MB</span>
      <input type="file" accept={ATTACHMENT_TYPES.join(',')} multiple hidden onChange={(e) => accept(e.target.files)} />
    </label>
  );
}

function AttachmentThumb({ att }: { att: FeedbackAttachment }) {
  const { data: blob } = useQuery({
    queryKey: ['feedback', 'attachment-blob', att.id],
    queryFn: () => feedbackApi.getAttachmentBlob(att.id),
    staleTime: Infinity,
  });
  const [url, setUrl] = useState<string | null>(null);
  useEffect(() => {
    if (!blob) return;
    const u = URL.createObjectURL(blob);
    setUrl(u);
    return () => URL.revokeObjectURL(u);
  }, [blob]);
  return (
    <a href={url ?? undefined} target="_blank" rel="noreferrer" className="flex min-w-0 flex-col overflow-hidden rounded-md border bg-muted/30">
      <div className="grid aspect-[16/10] max-w-full place-items-center overflow-hidden bg-background">
        {url && att.kind === 'image' && <img src={url} alt={att.filename} className="h-full w-full object-cover" />}
        {url && att.kind === 'video' && <video src={url} muted playsInline preload="metadata" className="h-full w-full object-cover" />}
        {!url && <span className="text-xs text-muted-foreground">Loading…</span>}
      </div>
      <span className="flex items-center gap-1.5 truncate px-2 py-1.5 text-[11.5px] text-muted-foreground">
        {att.kind === 'image' ? <ImageIcon className="h-3 w-3 flex-none" /> : <Film className="h-3 w-3 flex-none" />}
        <span className="truncate">{att.filename}</span>
      </span>
    </a>
  );
}

function Attachments({ row }: { row: FeedbackDashboardRow }) {
  const { data: atts } = useTicketPart<FeedbackAttachment[]>(row.id, 'attachments');
  const { upload } = useFeedbackTicketActions();
  return (
    <Section title={`Attachments${atts?.length ? ` · ${atts.length}` : ''}`}>
      {!!atts?.length && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(140px,1fr))] gap-2">
          {atts.map((a) => <AttachmentThumb key={a.id} att={a} />)}
        </div>
      )}
      <AttachmentDrop onFiles={(files) => upload.mutate({ id: row.id, files })} />
      {upload.isPending && <p className="text-xs text-muted-foreground">Uploading…</p>}
    </Section>
  );
}

function Comments({ row }: { row: FeedbackDashboardRow }) {
  const { data: comments } = useTicketPart<FeedbackComment[]>(row.id, 'comments');
  const { comment } = useFeedbackTicketActions();
  const [draft, setDraft] = useState('');
  function post() {
    const body = draft.trim();
    if (!body) return;
    comment.mutate({ id: row.id, body }, { onSuccess: () => setDraft('') });
  }
  return (
    <Section title={`Comments${comments?.length ? ` · ${comments.length}` : ''}`}>
      <div className="space-y-3">
        {comments?.map((c) => (
          <div key={c.id} className="flex gap-2.5">
            <Avatar name={c.authorName} />
            <div className="min-w-0 flex-1">
              <p className="text-[12.5px] font-semibold">{c.authorName}<span className="ml-1.5 font-normal text-muted-foreground">{when(c.createdAt)}</span></p>
              <p className="whitespace-pre-wrap break-words text-sm">{c.body}</p>
            </div>
          </div>
        ))}
        <div className="flex items-end gap-2">
          <Textarea value={draft} onChange={(e) => setDraft(e.target.value)} placeholder="Add a comment" aria-label="Add a comment"
            className="min-h-[40px]" onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) post(); }} />
          <Button size="sm" onClick={post} disabled={comment.isPending || !draft.trim()}>Post</Button>
        </div>
      </div>
    </Section>
  );
}

const EVENT_TEXT: Record<string, (e: FeedbackEvent) => string> = {
  created: () => 'created the ticket',
  status: (e) => `moved from ${STATUS_META[e.fromValue as FeedbackDevStatus]?.label ?? e.fromValue} to ${STATUS_META[e.toValue as FeedbackDevStatus]?.label ?? e.toValue}`,
  resolutionNote: (e) => `noted: ${e.toValue}`,
  title: () => 'renamed the ticket',
  body: () => 'edited the description',
  priority: (e) => `set priority to ${PRIORITY_META[e.toValue as FeedbackPriority]?.label ?? e.toValue}`,
  area: (e) => (e.toValue ? `set area to ${AREA_META[e.toValue as FeedbackArea]?.label ?? e.toValue}` : 'cleared the area'),
  assigneeId: (e) => (e.toValue ? 'changed the assignee' : 'removed the assignee'),
  devTargetDate: (e) => (e.toValue ? `set the target date to ${shortDate(e.toValue)}` : 'cleared the target date'),
  verifyStep: (e) => `moved verification to ${VERIFY_STEP_LABEL[e.toValue as FeedbackVerifyStep] ?? e.toValue}`,
  reviewOn: (e) => (e.toValue ? `set the review date to ${shortDate(e.toValue)}` : 'cleared the review date'),
  reviewTrigger: (e) => (e.toValue ? `will bring it back when: ${e.toValue}` : 'cleared the review trigger'),
  reviewAfterId: (e) => (e.toValue ? 'linked it to another ticket for review' : 'unlinked the review ticket'),
  overdue_reason: (e) => `explained the delay: ${e.toValue}`,
  ticketType: (e) => `changed type to ${e.toValue === 'ui' ? 'UI' : 'Backend'}`,
  case_moved: (e) => (e.toValue ? 'merged this into another ticket' : 'split this case into its own ticket'),
  attachment: (e) => `attached ${e.toValue}`,
  flagged: () => 'flagged: Togi should have known this',
};

function Activity({ row }: { row: FeedbackDashboardRow }) {
  const { data: events } = useTicketPart<FeedbackEvent[]>(row.id, 'events');
  const items = [...(events ?? [])].reverse();
  return (
    <Section title="Activity">
      <ul className="space-y-2 text-[12.5px] text-muted-foreground">
        {items.map((e) => (
          <li key={e.id} className="flex items-baseline gap-2">
            <span className="h-1.5 w-1.5 flex-none rounded-full bg-border" />
            <span><b className="font-medium text-foreground">{e.actor ?? 'Togi'}</b> {(EVENT_TEXT[e.kind] ?? (() => e.kind))(e)}</span>
            <time className="ml-auto whitespace-nowrap tabular-nums">{when(e.createdAt)}</time>
          </li>
        ))}
        <li className="flex items-baseline gap-2">
          <span className="h-1.5 w-1.5 flex-none rounded-full bg-border" />
          <span>{['ui', 'backend'].includes(row.ticketType) ? 'Filed by the team' : 'Filed automatically by Togi'}</span>
          <time className="ml-auto whitespace-nowrap tabular-nums">{when(row.createdAt)}</time>
        </li>
      </ul>
    </Section>
  );
}
