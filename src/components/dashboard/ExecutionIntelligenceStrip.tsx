import { useMemo } from 'react';
import { Task } from '@/types/task';
import { ChevronDown, ChevronUp, Pencil, ArrowUpDown, AlertCircle, Hourglass } from 'lucide-react';
import { motion, AnimatePresence } from 'framer-motion';
import { cn } from '@/lib/utils';
import { needsFollowUp, isLate, isActionable } from '@/lib/awaiting';
import togiLogo from '@/assets/togi-logo.png';

export type TriageMode = 'idle' | 'reviewing' | 'enriching' | 'ordering';

interface ExecutionIntelligenceStripProps {
  tasks: Task[];
  newCount?: number;
  unscoredCount?: number;
  unscoredAgingCount?: number;
  draftsCount?: number;
  draftsAgingCount?: number;
  onStartReview?: () => void;
  onExitReview?: () => void;
  onStartEnrich?: () => void;
  onExitEnrich?: () => void;
  /** "To order" queue — count of unordered tasks (no agenda #) + entry point. */
  orderCount?: number;
  onStartOrdering?: () => void;
  onExitOrdering?: () => void;
  onOpenPending?: (filter?: 'all' | 'nudge' | 'late') => void;
  onOpenToday?: (mode?: 'all' | 'due' | 'late') => void;
  isPendingActive?: boolean;
  isTodayActive?: boolean;
  triageMode?: TriageMode;
  reviewCurrent?: number;
  reviewTotal?: number;
  enrichCurrent?: number;
  enrichTotal?: number;
  collapsed?: boolean;
  onCollapsedChange?: (collapsed: boolean) => void;
}

export function ExecutionIntelligenceStrip({
  tasks,
  newCount = 0,
  draftsCount = 3,
  onStartReview,
  onExitReview,
  onStartEnrich,
  onExitEnrich,
  orderCount = 0,
  onStartOrdering,
  onExitOrdering,
  onOpenPending,
  onOpenToday,
  isPendingActive = false,
  isTodayActive = false,
  triageMode = 'idle',
  reviewCurrent = 1,
  reviewTotal = 5,
  collapsed = false,
  onCollapsedChange,
}: ExecutionIntelligenceStripProps) {
  const NOW = Date.now();

  const pending = useMemo(
    () => tasks.filter((t) => t.status === 'pending'),
    [tasks]
  );

  const actionable = useMemo(() => tasks.filter(isActionable), [tasks]);

  // Today cell — real counts from task due dates.
  const { totalDueToday, totalOverdue } = useMemo(() => {
    const startOfToday = new Date();
    startOfToday.setHours(0, 0, 0, 0);
    const endOfToday = new Date(startOfToday);
    endOfToday.setDate(endOfToday.getDate() + 1);
    return {
      totalDueToday: actionable.filter(
        (t) => t.dueDate && t.dueDate >= startOfToday && t.dueDate < endOfToday
      ).length,
      totalOverdue: actionable.filter(
        (t) => t.dueDate && t.dueDate < startOfToday
      ).length,
    };
  }, [actionable]);

  const oldestPendingMs = pending.reduce((max, t) => {
    const age = NOW - (t.pendingSince ?? t.createdAt).getTime();
    return Math.max(max, age);
  }, 0);
  const oldestDays = Math.round(oldestPendingMs / (24 * 60 * 60 * 1000));

  // "To nudge" — shares the exact rule the Awaiting "Follow up required" filter
  // uses (@/lib/awaiting), so this count always equals the rows shown there.
  const followUpRequired = pending.filter((t) => needsFollowUp(t, NOW));

  // Awaiting items already past their due date.
  // "Late" — calendar-day overdue (an item due *today* is not late), matching the
  // Awaiting "Late" filter. Shared rule so this count agrees with the rows shown.
  const awaitingLate = pending.filter((t) => isLate(t)).length;

  const isReviewing = triageMode === 'reviewing';
  const isEnriching = triageMode === 'enriching';

  return (
    <div className="w-full overflow-hidden transition-all duration-300">
      <AnimatePresence initial={false}>
        {collapsed ? (
          <motion.div
            key="collapsed"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.2, ease: 'easeOut' }}
            className="flex items-center gap-2 select-none"
          >
            {(() => {
              const allZero = newCount === 0 && draftsCount === 0 && totalDueToday === 0 && totalOverdue === 0 && pending.length === 0;
              if (allZero) {
                return <span className="text-[13px] font-semibold text-emerald-500">✓</span>;
              }
              const items: React.ReactNode[] = [];
              if (newCount > 0) {
                items.push(
                  <button
                    key="ai"
                    onClick={(e) => { e.stopPropagation(); onStartReview?.(); }}
                    className="flex items-center gap-1 cursor-pointer hover:opacity-80 transition-opacity"
                  >
                    <img src={togiLogo} alt="Togi" className="w-3 h-3 object-contain" />
                    <span className="text-[13px] font-semibold text-[hsl(var(--togi-violet))]">{newCount}</span>
                  </button>
                );
              }
              if (draftsCount > 0) {
                if (items.length > 0) items.push(<span key="d1" className="text-[11px] text-muted-foreground/40">·</span>);
                items.push(
                  <button
                    key="drafts"
                    onClick={(e) => { e.stopPropagation(); onStartEnrich?.(); }}
                    className="flex items-center gap-1 cursor-pointer hover:opacity-80 transition-opacity"
                  >
                    <Pencil className="w-3 h-3 text-muted-foreground" />
                    <span className="text-[13px] font-semibold text-foreground">{draftsCount}</span>
                  </button>
                );
              }
              const todayTotal = totalDueToday + totalOverdue;
              if (todayTotal > 0) {
                if (items.length > 0) items.push(<span key="d2" className="text-[11px] text-muted-foreground/40">·</span>);
                items.push(
                  <span key="today" className="flex items-center gap-1">
                    <AlertCircle className="w-3 h-3 text-destructive" />
                    <span className="text-[13px] font-semibold text-destructive">{todayTotal}</span>
                  </span>
                );
              }
              if (pending.length > 0) {
                if (items.length > 0) items.push(<span key="d3" className="text-[11px] text-muted-foreground/40">·</span>);
                const awaitingTotal = followUpRequired.length + awaitingLate;
                items.push(
                  <span key="awaiting" className="flex items-center gap-1">
                    <Hourglass className="w-3 h-3 text-muted-foreground" />
                    <span className="text-[13px] font-semibold text-foreground">{awaitingTotal || pending.length}</span>
                  </span>
                );
              }
              return items;
            })()}
            <button
              onClick={() => onCollapsedChange?.(false)}
              className="text-[12px] cursor-pointer hover:opacity-80 transition-opacity ml-0.5 text-muted-foreground"
              aria-label="Expand stats bar"
            >
              <ChevronDown className="w-3 h-3" />
            </button>
          </motion.div>
        ) : (
          <motion.div
            key="expanded"
            initial={{ opacity: 0 }}
            animate={{ opacity: 1 }}
            exit={{ opacity: 0 }}
            transition={{ duration: 0.22, ease: 'easeOut' }}
            className="relative stats-strip-shell bg-card rounded-xl border border-border shadow-sm"
            style={{ padding: 0, position: 'relative' as const }}
          >
            {/* Collapse caret — always top-right */}
            <button
              onClick={() => onCollapsedChange?.(true)}
              className="absolute top-1 right-2 z-10 text-muted-foreground/40 hover:text-muted-foreground/70 transition-colors"
              aria-label="Collapse strip"
            >
              <ChevronUp className="w-3.5 h-3.5" />
            </button>

            <div className="stats-bar-grid" style={{ display: 'grid', gap: 0 }}>

              {/* ── Cell 1: AI-detected ──────────────── */}
              <div
                className="stats-cell-ai stats-cell-close-container flex flex-col gap-1 relative transition-opacity duration-200"
                style={{
                  background: 'linear-gradient(to right, rgba(124, 92, 252, 0.05) 70%, rgba(124, 92, 252, 0.02) 100%)',
                  padding: '14px 20px',
                  opacity: isEnriching ? 0.5 : 1,
                  borderTopLeftRadius: 11,
                }}
              >
                {/* Line 1 */}
                <div className="flex items-center gap-1.5 leading-none">
                  <img src={togiLogo} alt="Togi" className="w-4 h-4 object-contain shrink-0" />
                  <span className="text-[14px] font-semibold shrink-0 text-[hsl(var(--togi-violet))]">
                    {newCount} new
                  </span>
                  {isReviewing && (
                    <>
                      <span className="text-[12px] font-normal shrink-0 hidden stats-abbrev:hidden stats-full:inline text-muted-foreground">
                        (reviewing {reviewCurrent}/{reviewTotal})
                      </span>
                      <span className="text-[12px] font-normal shrink-0 stats-abbrev:inline stats-full:hidden hidden text-muted-foreground">
                        (rev {reviewCurrent}/{reviewTotal})
                      </span>
                    </>
                  )}
                </div>
                {/* Line 2 */}
                {isReviewing ? (
                  <button
                    onClick={onExitReview}
                    className="text-[12px] font-normal cursor-pointer transition-colors text-left leading-none text-muted-foreground hover:text-foreground"
                  >
                    <span className="stats-close-long hidden">Close review ✕</span>
                    <span className="stats-close-short">Close ✕</span>
                  </button>
                ) : (
                  <button
                    onClick={() => {
                      if (isEnriching) onExitEnrich?.();
                      onStartReview?.();
                    }}
                    className="text-[12px] font-normal cursor-pointer hover:underline text-left leading-none text-[hsl(var(--togi-violet))]"
                  >
                    Review →
                  </button>
                )}
              </div>

              {/* ── Cell 2: To order (unordered tasks awaiting an agenda #) ─── */}
              <div
                className="stats-cell-drafts stats-cell-close-container flex flex-col gap-1 relative transition-opacity duration-200"
                style={{
                  padding: '14px 20px',
                  opacity: isReviewing ? 0.5 : 1,
                }}
              >
                {/* Line 1 */}
                <div className="flex items-center gap-1.5 leading-none">
                  <ArrowUpDown className="w-3.5 h-3.5 shrink-0 text-muted-foreground" />
                  {orderCount === 0 ? (
                    <span className="text-[14px] font-normal text-muted-foreground">
                      All ordered
                    </span>
                  ) : (
                    <span className="text-[14px] font-semibold text-foreground">
                      {orderCount} to order
                    </span>
                  )}
                </div>
                {/* Line 2 */}
                {triageMode === 'ordering' ? (
                  <button
                    onClick={onExitOrdering}
                    className="text-[12px] font-normal cursor-pointer transition-colors text-left leading-none text-muted-foreground hover:text-foreground"
                  >
                    <span className="stats-close-long hidden">Close ordering ✕</span>
                    <span className="stats-close-short">Close ✕</span>
                  </button>
                ) : orderCount > 0 ? (
                  <button
                    onClick={() => {
                      if (isReviewing) onExitReview?.();
                      if (isEnriching) onExitEnrich?.();
                      onStartOrdering?.();
                    }}
                    className="text-[12px] font-normal cursor-pointer hover:underline text-left leading-none text-muted-foreground"
                  >
                    Order →
                  </button>
                ) : null}
              </div>

              {/* ── Cell 3: Today (due + late) — clickable ──────────────── */}
              <div
                role="button"
                tabIndex={0}
                onClick={() => onOpenToday?.('all')}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpenToday?.('all'); } }}
                className={cn(
                  "stats-cell-health flex-1 min-w-0 flex flex-col gap-1 text-left cursor-pointer transition-colors",
                  isTodayActive ? "bg-foreground/[0.02]" : "hover:bg-foreground/[0.01]"
                )}
                style={{ padding: '14px 20px' }}
              >
                {/* Line 1 */}
                <div className="flex items-center gap-1.5 leading-none">
                  <AlertCircle className="w-3.5 h-3.5 shrink-0 text-destructive" />
                  <span className="text-[14px] font-semibold text-foreground">
                    {totalDueToday + totalOverdue} today
                  </span>
                </div>
                {/* Line 2 — clickable sub-counts */}
                <div className="flex items-center gap-1.5 text-[12px] leading-none">
                  {totalDueToday === 0 && totalOverdue === 0 ? (
                    <span className="text-muted-foreground">All clear</span>
                  ) : (
                    <>
                      {totalDueToday > 0 && (
                        <button
                          onClick={(e) => { e.stopPropagation(); onOpenToday?.('due'); }}
                          className="hover:underline"
                        >
                          <span className="font-bold text-foreground">{totalDueToday}</span>
                          <span className="text-muted-foreground"> due</span>
                        </button>
                      )}
                      {totalDueToday > 0 && totalOverdue > 0 && (
                        <span className="text-muted-foreground/40">·</span>
                      )}
                      {totalOverdue > 0 && (
                        <button
                          onClick={(e) => { e.stopPropagation(); onOpenToday?.('late'); }}
                          className="hover:underline"
                        >
                          <span className="font-bold text-destructive">{totalOverdue}</span>
                          <span className="text-muted-foreground"> late</span>
                        </button>
                      )}
                    </>
                  )}
                </div>
              </div>

              {/* ── Cell 4: Awaiting — clickable ──────────────── */}
              <div
                role="button"
                tabIndex={0}
                onClick={() => onOpenPending?.('all')}
                onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onOpenPending?.('all'); } }}
                className={cn(
                  "stats-cell-awaiting min-w-0 flex flex-col gap-1 text-left transition-colors cursor-pointer",
                  isPendingActive ? "bg-foreground/[0.02]" : "hover:bg-foreground/[0.01]"
                )}
                style={{ padding: '14px 20px' }}
              >
                {/* Line 1 */}
                <div className="flex items-center gap-1.5 leading-none">
                  <Hourglass className="w-3.5 h-3.5 shrink-0 text-muted-foreground" />
                  <span className="text-[14px] font-semibold text-foreground">
                    {pending.length} awaiting
                  </span>
                </div>
                {/* Line 2 — "N to nudge · N late" (fallback: oldest age), clickable sub-counts */}
                <p className="text-[12px] font-normal leading-none flex items-center gap-1.5 text-muted-foreground">
                  {(() => {
                    const fu = followUpRequired.length;
                    const segs: React.ReactNode[] = [];
                    if (fu > 0) {
                      segs.push(
                        <button key="fu" onClick={(e) => { e.stopPropagation(); onOpenPending?.('nudge'); }} className="hover:underline">
                          <span className="font-bold text-foreground">{fu}</span>
                          <span className="text-muted-foreground"> to nudge</span>
                        </button>,
                      );
                    }
                    if (awaitingLate > 0) {
                      segs.push(
                        <button key="od" onClick={(e) => { e.stopPropagation(); onOpenPending?.('late'); }} className="hover:underline">
                          <span className="font-bold text-destructive">{awaitingLate}</span>
                          <span className="text-muted-foreground"> late</span>
                        </button>,
                      );
                    }
                    if (segs.length === 0) {
                      if (pending.length === 0) return null;
                      return <span>Oldest: {oldestDays > 0 ? `${oldestDays}d` : '<1d'}</span>;
                    }
                    return segs.flatMap((s, i) =>
                      i === 0 ? [s] : [<span key={`d${i}`} className="text-muted-foreground/40">·</span>, s],
                    );
                  })()}
                </p>
              </div>

              {/* ── Dividers (row mode only) ──────────────── */}
              <div className="stats-divider-ai-drafts" />
              <div className="stats-divider-triage-health" />
              <div className="stats-divider-health-awaiting" />
            </div>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
