import { useMemo, useState } from 'react';
import { ArrowDown, ArrowUp } from 'lucide-react';
import type { FeedbackDashboardRow } from '@/lib/api';
import { cn } from '@/lib/utils';
import { Avatar, TypeBadge } from '@/components/feedback/FeedbackBoard';
import {
  PRIORITY_META, STATUS_META, TICKET_TYPE_META, deadlineLabel, shortDate, ticketId,
} from '@/components/feedback/feedbackMeta';

type SortKey = 'title' | 'status' | 'type' | 'priority' | 'assignee' | 'start' | 'target';
const STATUS_ORDER = Object.keys(STATUS_META);
const FAR = '9999-12-31';

const sortValue: Record<SortKey, (r: FeedbackDashboardRow) => string | number> = {
  title: (r) => r.title.toLowerCase(),
  status: (r) => STATUS_ORDER.indexOf(r.devStatus),
  type: (r) => TICKET_TYPE_META[r.ticketType].label,
  priority: (r) => PRIORITY_META[r.priority].rank,
  assignee: (r) => r.assigneeName?.toLowerCase() ?? '~',
  start: (r) => r.devStartDate ?? FAR,
  target: (r) => r.devTargetDate ?? FAR,
};

/** Every loaded ticket as a sortable table (sorts the loaded page client-side). */
export function FeedbackList({ rows, loading, onOpen }: {
  rows: FeedbackDashboardRow[];
  loading: boolean;
  onOpen: (row: FeedbackDashboardRow) => void;
}) {
  const [sort, setSort] = useState<{ key: SortKey; dir: 1 | -1 }>({ key: 'target', dir: 1 });
  const sorted = useMemo(() => {
    const v = sortValue[sort.key];
    return [...rows].sort((a, b) => (v(a) > v(b) ? 1 : v(a) < v(b) ? -1 : 0) * sort.dir);
  }, [rows, sort]);

  const th = (key: SortKey, label: string) => (
    <th className="whitespace-nowrap px-3 py-2.5 text-left">
      <button
        type="button"
        className="inline-flex items-center gap-1 text-[11px] font-semibold uppercase tracking-wider text-muted-foreground"
        onClick={() => setSort((s) => ({ key, dir: s.key === key ? (s.dir === 1 ? -1 : 1) : 1 }))}
      >
        {label}
        {sort.key === key && (sort.dir === 1 ? <ArrowUp className="h-3 w-3" /> : <ArrowDown className="h-3 w-3" />)}
      </button>
    </th>
  );

  return (
    <div className="overflow-x-auto pb-6">
      <table className="w-full min-w-[900px] overflow-hidden rounded-xl border bg-card text-sm">
        <thead className="bg-muted/40">
          <tr>
            {th('title', 'Feedback')}{th('status', 'Status')}{th('type', 'Type')}{th('priority', 'Priority')}
            {th('assignee', 'Assignee')}{th('start', 'Started')}{th('target', 'Due')}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r) => {
            const due = deadlineLabel(r);
            return (
              <tr
                key={r.id}
                tabIndex={0}
                onClick={() => onOpen(r)}
                onKeyDown={(e) => { if (e.key === 'Enter') onOpen(r); }}
                className="cursor-pointer border-t hover:bg-muted/40"
              >
                <td className="max-w-[340px] px-3 py-2.5">
                  <span className="font-mono text-[11px] text-muted-foreground">{ticketId(r)}</span>
                  {r.caseCount > 1 && <span className="ml-2 text-[11px] text-muted-foreground">{r.caseCount} cases</span>}
                  <p className="font-medium">{r.title}</p>
                </td>
                <td className="px-3 py-2.5">
                  <span className="inline-flex items-center gap-1.5 whitespace-nowrap rounded-full border bg-muted/40 px-2 py-0.5 text-xs font-medium">
                    <span className={cn('h-1.5 w-1.5 rounded-full', STATUS_META[r.devStatus].dot)} />
                    {STATUS_META[r.devStatus].label}
                  </span>
                </td>
                <td className="px-3 py-2.5"><TypeBadge row={r} /></td>
                <td className="px-3 py-2.5">
                  <span className="inline-flex items-center gap-1 text-xs">
                    <i className={cn('inline-block h-2 w-2 rounded-sm', PRIORITY_META[r.priority].swatch)} />
                    {PRIORITY_META[r.priority].label}
                  </span>
                </td>
                <td className="px-3 py-2.5">
                  <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
                    <Avatar name={r.assigneeName} />
                    {r.assigneeName ?? <span className="text-muted-foreground">Unassigned</span>}
                  </span>
                </td>
                <td className="whitespace-nowrap px-3 py-2.5 tabular-nums">
                  {r.devStartDate ? shortDate(r.devStartDate) : <span className="text-muted-foreground">–</span>}
                </td>
                <td className={cn(
                  'whitespace-nowrap px-3 py-2.5 tabular-nums',
                  due?.tone === 'over' && 'font-semibold text-rose-600',
                  due?.tone === 'soon' && 'font-semibold text-amber-600',
                )}
                >
                  {due?.text ?? <span className="text-muted-foreground">–</span>}
                </td>
              </tr>
            );
          })}
          {!loading && sorted.length === 0 && (
            <tr><td colSpan={7} className="p-8 text-center text-muted-foreground">No feedback matches these filters.</td></tr>
          )}
          {loading && sorted.length === 0 && (
            <tr><td colSpan={7} className="p-8 text-center text-muted-foreground">Loading…</td></tr>
          )}
        </tbody>
      </table>
    </div>
  );
}
