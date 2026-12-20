import { useEffect, useMemo, useState } from 'react';
import { useQuery, useQueries } from '@tanstack/react-query';
import { Plus, Search } from 'lucide-react';
import {
  feedbackApi,
  type FeedbackDashboardFilters, type FeedbackDashboardRow, type FeedbackDevStatus,
  type FeedbackArea, type FeedbackFeature,
  type FeedbackPriority, type FeedbackTicketPatch, type FeedbackTicketType,
} from '@/lib/api';
import { queryKeys } from '@/lib/queryClient';
import {
  useFeedbackAccess, useFeedbackDashboard, useFeedbackStats, useFeedbackTeam,
} from '@/hooks/useApi';
import { useFeedbackTicketActions } from '@/hooks/useFeedbackTracker';
import { Button } from '@/components/ui/button';
import { cn } from '@/lib/utils';
import { FeedbackBoard, type BoardColumn } from '@/components/feedback/FeedbackBoard';
import { FeedbackList } from '@/components/feedback/FeedbackList';
import { TicketPanel } from '@/components/feedback/TicketPanel';
import {
  CloseTicketDialog, LongTermDialog, NewFeedbackDialog, OverdueReasonDialog,
} from '@/components/feedback/FeedbackDialogs';
import {
  AREA_META, CLOSED_STATUSES, FEATURE_META, MAIN_COLUMNS, PARKED_COLUMNS, STATUS_META,
} from '@/components/feedback/feedbackMeta';

// Feedback tracker (docs/specs/feedback-tracker/spec.md): board / list of tickets from
// Togi corrections and team-filed feedback. Team-only (FEEDBACK_TEAM_USER_IDS).

export default function FeedbackDashboard() {
  const { data: access, isLoading } = useFeedbackAccess();
  if (isLoading) return null;
  if (!access?.isTeam) {
    return (
      <div className="container mx-auto max-w-3xl px-4 py-16 text-center">
        <h1 className="text-xl font-semibold">Feedback is team-only</h1>
        <p className="mt-2 text-sm text-muted-foreground">
          This page shows every user's feedback, so only the Togi team can open it.
        </p>
      </div>
    );
  }
  return <FeedbackTracker />;
}

type View = 'board' | 'list';
type Page = Awaited<ReturnType<typeof feedbackApi.listDashboard>>;
const VIEW_KEY = 'fb-view';
const COLUMN_LIMIT = 100;
const PRIORITY_ORDER = ['high', 'med', 'low'];

function readView(): View {
  try { return localStorage.getItem(VIEW_KEY) === 'list' ? 'list' : 'board'; } catch { return 'board'; }
}

function FeedbackTracker() {
  const [view, setViewState] = useState<View>(readView);
  const [search, setSearch] = useState('');
  const [q, setQ] = useState('');
  const [ticketType, setTicketType] = useState<FeedbackTicketType | ''>('');
  const [priority, setPriority] = useState<FeedbackPriority | ''>('');
  const [feature, setFeature] = useState<FeedbackFeature | ''>('');
  const [area, setArea] = useState<FeedbackArea | 'none' | ''>('');
  const [assigneeId, setAssigneeId] = useState('');
  const [overdueOnly, setOverdueOnly] = useState(false);
  const [showParked, setShowParked] = useState(false);
  const [openRow, setOpenRow] = useState<FeedbackDashboardRow | null>(null);
  const [newOpen, setNewOpen] = useState(false);
  const [closeTarget, setCloseTarget] = useState<{ row: FeedbackDashboardRow; status: 'done' | 'archived' } | null>(null);
  const [longTermTarget, setLongTermTarget] = useState<FeedbackDashboardRow | null>(null);
  // An overdue ticket being moved or re-dated: ask why it slipped, then apply.
  const [overdueTarget, setOverdueTarget] = useState<{
    row: FeedbackDashboardRow; action: string; to?: FeedbackDevStatus; patch?: FeedbackTicketPatch;
  } | null>(null);
  const [reviewDue, setReviewDue] = useState(false);
  const { setStatus, update } = useFeedbackTicketActions();
  const { data: team } = useFeedbackTeam();
  const { data: stats } = useFeedbackStats();

  useEffect(() => {
    const t = setTimeout(() => setQ(search.trim()), 250);
    return () => clearTimeout(t);
  }, [search]);

  function setView(v: View) {
    setViewState(v);
    try { localStorage.setItem(VIEW_KEY, v); } catch { /* storage blocked: keep it in memory */ }
  }

  const base: FeedbackDashboardFilters = {
    ticketType: ticketType || undefined,
    priority: priority || undefined,
    flow: feature || undefined,
    area: area || undefined,
    assigneeId: assigneeId || undefined,
    q: q || undefined,
    sla: overdueOnly ? 'overdue' : undefined,
    review: reviewDue ? 'due' : undefined,
  };

  const statuses = reviewDue ? ['long_term' as const] : showParked ? [...MAIN_COLUMNS, ...PARKED_COLUMNS] : MAIN_COLUMNS;
  const columnQueries = useQueries({
    queries: statuses.map((devStatus) => {
      const filters = { ...base, devStatus, limit: COLUMN_LIMIT };
      return {
        queryKey: queryKeys.feedbackDashboard(filters as unknown as Record<string, unknown>),
        queryFn: () => feedbackApi.listDashboard(filters),
        enabled: view === 'board',
        placeholderData: (prev: Page | undefined) => prev,
      };
    }),
  });
  const listQuery = useFeedbackDashboard({ ...base, limit: 200 });

  const columns: BoardColumn[] = statuses.map((status, i) => {
    const data = columnQueries[i]?.data;
    const rows = [...(data?.rows ?? [])].sort((a, b) => (
      Number(b.slaState === 'overdue') - Number(a.slaState === 'overdue')
      || PRIORITY_ORDER.indexOf(a.priority) - PRIORITY_ORDER.indexOf(b.priority)
      || (a.devTargetDate ?? '9999').localeCompare(b.devTargetDate ?? '9999')
    ));
    return { status, rows, total: data?.total ?? 0, loading: columnQueries[i]?.isLoading ?? true };
  });

  // Keep the open panel on the freshest copy of its row after refetches.
  const allRows = useMemo(
    () => [...columns.flatMap((c) => c.rows), ...(listQuery.data?.rows ?? [])],
    [columns, listQuery.data],
  );
  // List rows are redacted (SEC-11); opening a row fetches the full one (logged server-side).
  const openId = openRow?.id;
  const detailQuery = useQuery({
    queryKey: queryKeys.feedbackDashboardRow(openId ?? ''),
    queryFn: () => feedbackApi.getDashboardRow(openId as string),
    enabled: !!openId,
    refetchOnWindowFocus: false,
  });
  const listRow = openRow ? allRows.find((r) => r.id === openRow.id) ?? openRow : null;
  const detail = detailQuery.data;
  const current = listRow && detail
    ? {
        ...listRow,
        userEmail: detail.userEmail, body: detail.body, email: detail.email,
        originalSuggestion: detail.originalSuggestion, editDiff: detail.editDiff,
        title: detail.title, reasonText: detail.reasonText, redacted: false,
      }
    : listRow;

  function move(row: FeedbackDashboardRow, to: FeedbackDevStatus) {
    if (row.devStatus === to) return;
    if (CLOSED_STATUSES.includes(to)) {
      setCloseTarget({ row, status: to as 'done' | 'archived' });
      return;
    }
    if (to === 'long_term') {
      setLongTermTarget(row);
      return;
    }
    if (row.slaState === 'overdue') {
      setOverdueTarget({ row, to, action: `Move to ${STATUS_META[to].label}` });
      return;
    }
    setStatus.mutate({ id: row.id, devStatus: to });
  }

  function overdueChange(row: FeedbackDashboardRow, patch: FeedbackTicketPatch) {
    setOverdueTarget({ row, patch, action: 'Change the target date' });
  }

  const select = 'h-8 rounded-md border bg-background px-2 text-[13px]';
  return (
    <div className="min-h-full bg-muted/20">
      <header className="sticky top-0 z-10 border-b bg-background">
        <div className="flex flex-wrap items-center gap-3 px-4 py-3">
          <div className="mr-auto min-w-0">
            <h1 className="text-[17px] font-semibold tracking-tight">Feedback</h1>
            <p className="hidden text-xs text-muted-foreground sm:block">Everything Togi and the team report, in one place</p>
          </div>
          <label className="order-3 flex h-9 w-full items-center gap-1.5 rounded-md border bg-muted/40 px-2.5 sm:order-none sm:w-72">
            <Search className="h-4 w-4 text-muted-foreground" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search feedback or FB-131"
              aria-label="Search feedback"
              className="w-full min-w-0 bg-transparent text-sm outline-none"
            />
          </label>
          <div className="inline-flex rounded-md border bg-muted/40 p-0.5" role="group" aria-label="View">
            {(['board', 'list'] as const).map((v) => (
              <button
                key={v}
                type="button"
                aria-pressed={view === v}
                onClick={() => setView(v)}
                className={cn('rounded px-3 py-1 text-[13px] font-medium text-muted-foreground', view === v && 'bg-background text-foreground shadow-sm')}
              >
                {v === 'board' ? 'Board' : 'List'}
              </button>
            ))}
          </div>
          <Button onClick={() => setNewOpen(true)} className="gap-1.5"><Plus className="h-4 w-4" />New feedback</Button>
        </div>
      </header>

      <main className="px-4">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2.5 py-3.5">
          <div className="mr-auto flex flex-wrap gap-2">
            <Stat value={stats?.openTickets} label="open" />
            <Stat value={stats?.newOverLimit} label="over 2 days in New" warn />
            <Stat value={stats?.slaOverdue} label="overdue" warn onClick={() => setOverdueOnly(true)} />
            <Stat value={stats?.unassignedOpen} label="unassigned" onClick={() => setAssigneeId('none')} />
            <Stat value={stats?.dueForReview} label="due for review" warn onClick={() => setReviewDue((v) => !v)} active={reviewDue} />
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <select aria-label="Type" className={select} value={ticketType} onChange={(e) => setTicketType(e.target.value as FeedbackTicketType | '')}>
              <option value="">Any type</option>
              <optgroup label="From Togi">
                <option value="dismissed">Dismissed</option><option value="missed">Missed</option><option value="edited">Edited</option>
              </optgroup>
              <optgroup label="From team">
                <option value="ui">UI</option><option value="backend">Backend</option>
              </optgroup>
            </select>
            <select aria-label="Priority" className={select} value={priority} onChange={(e) => setPriority(e.target.value as FeedbackPriority | '')}>
              <option value="">Any priority</option><option value="high">High</option><option value="med">Medium</option><option value="low">Low</option>
            </select>
            <select aria-label="Feature" className={select} value={feature} onChange={(e) => setFeature(e.target.value as FeedbackFeature | '')}>
              <option value="">Any feature</option>
              {Object.entries(FEATURE_META).map(([k, m]) => <option key={k} value={k}>{m.label}</option>)}
            </select>
            <select aria-label="Area" className={select} value={area} onChange={(e) => setArea(e.target.value as FeedbackArea | 'none' | '')}>
              <option value="">Any area</option><option value="none">Untagged</option>
              {Object.entries(AREA_META).map(([k, m]) => <option key={k} value={k}>{m.label}</option>)}
            </select>
            <select aria-label="Assignee" className={select} value={assigneeId} onChange={(e) => setAssigneeId(e.target.value)}>
              <option value="">Anyone</option><option value="none">Unassigned</option>
              {team?.map((m) => <option key={m.id} value={m.id}>{m.name || m.email}</option>)}
            </select>
            <label className="inline-flex items-center gap-1.5 px-1 text-[13px] text-muted-foreground">
              <input type="checkbox" checked={overdueOnly} onChange={(e) => setOverdueOnly(e.target.checked)} /> Overdue only
            </label>
            {view === 'board' && (
              <label className="inline-flex items-center gap-1.5 px-1 text-[13px] text-muted-foreground">
                <input type="checkbox" checked={showParked} onChange={(e) => setShowParked(e.target.checked)} />
                Show {STATUS_META.long_term.label} and {STATUS_META.archived.label}
              </label>
            )}
          </div>
        </div>

        {view === 'board'
          ? <FeedbackBoard columns={columns} onOpen={setOpenRow} onMove={move} />
          : <FeedbackList rows={listQuery.data?.rows ?? []} loading={listQuery.isLoading} onOpen={setOpenRow} />}
        {view === 'list' && (listQuery.data?.total ?? 0) > (listQuery.data?.rows.length ?? 0) && (
          <p className="pb-6 text-xs text-muted-foreground">
            Showing the newest {listQuery.data?.rows.length} of {listQuery.data?.total}. Narrow with filters or search.
          </p>
        )}
      </main>

      <TicketPanel row={detail ? current : null} onClose={() => setOpenRow(null)} onMove={move} onOverdueChange={overdueChange} />
      <LongTermDialog
        target={longTermTarget}
        pending={setStatus.isPending}
        onCancel={() => setLongTermTarget(null)}
        onConfirm={(extra) => {
          if (!longTermTarget) return;
          setStatus.mutate({ id: longTermTarget.id, devStatus: 'long_term', extra }, { onSuccess: () => setLongTermTarget(null) });
        }}
      />
      <OverdueReasonDialog
        target={overdueTarget}
        pending={setStatus.isPending || update.isPending}
        onCancel={() => setOverdueTarget(null)}
        onConfirm={(overdueReason) => {
          if (!overdueTarget) return;
          const done = { onSuccess: () => setOverdueTarget(null) };
          if (overdueTarget.to) setStatus.mutate({ id: overdueTarget.row.id, devStatus: overdueTarget.to, extra: { overdueReason } }, done);
          else update.mutate({ id: overdueTarget.row.id, patch: { ...overdueTarget.patch, overdueReason } }, done);
        }}
      />
      <NewFeedbackDialog open={newOpen} onOpenChange={setNewOpen} onCreated={setOpenRow} />
      <CloseTicketDialog
        target={closeTarget}
        pending={setStatus.isPending}
        onCancel={() => setCloseTarget(null)}
        onConfirm={(note, overdueReason) => {
          if (!closeTarget) return;
          setStatus.mutate(
            { id: closeTarget.row.id, devStatus: closeTarget.status, resolutionNote: note, extra: overdueReason ? { overdueReason } : undefined },
            { onSuccess: () => setCloseTarget(null) },
          );
        }}
      />
    </div>
  );
}

function Stat({ value, label, warn, onClick, active }: {
  value?: number; label: string; warn?: boolean; onClick?: () => void; active?: boolean;
}) {
  const className = cn(
    'inline-flex items-baseline gap-1.5 rounded-full border bg-background px-2.5 py-1 text-[13px] text-muted-foreground',
    active && 'border-primary ring-1 ring-primary',
  );
  const inner = (
    <>
      <b className={cn('text-sm tabular-nums text-foreground', warn && value ? 'text-rose-600' : '')}>{value ?? '–'}</b>
      {label}
    </>
  );
  return onClick
    ? <button type="button" onClick={onClick} className={cn(className, 'hover:bg-muted')}>{inner}</button>
    : <span className={className}>{inner}</span>;
}
