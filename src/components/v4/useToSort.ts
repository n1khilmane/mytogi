/**
 * "To sort" tray state, shared by My commitments and Waiting on others: the queue of unplaced
 * items (user-pulled first, then oldest), the one being placed (purple card), the hover zone
 * on the target under the mouse, pull / skip / move-all / exit, and the auto-close a second
 * after the queue empties. Placement itself is injected per page (`place` in `targetProps`):
 * My commitments ranks rows and nests subtasks, Waiting on others ranks cards (no nesting).
 */
import { useCallback, useEffect, useMemo, useState, type MouseEvent } from 'react';
import { toast } from 'sonner';
import type { Task } from '@/types/task';
import { trackUiEvent } from '@/lib/uiEvents';
import { useMoveAllToTop } from '@/hooks/useApi';
import { orderQueue, zoneOf, type Zone } from './rules';

export interface ToSortOptions {
  /** Telemetry: which page's tray (`v4.sort.*` events carry it). */
  page: 'mine' | 'woo';
  /** Middle of a target = "Add as subtask" (My commitments only). */
  allowNest?: boolean;
  /** Called when the tray opens (the host closes its detail panel). */
  onOpen?: () => void;
}

export function useToSort(unsorted: Task[], { page, allowNest = true, onOpen }: ToSortOptions) {
  const moveAll = useMoveAllToTop();
  const [sorting, setSorting] = useState(false);
  const [order, setOrder] = useState<string[]>([]);
  const [total, setTotal] = useState(0);
  const [hover, setHover] = useState<{ id: string; zone: Zone } | null>(null);
  const queue = useMemo(() => orderQueue(unsorted, order), [unsorted, order]);
  const placing: Task | undefined = queue[0];

  const start = () => { trackUiEvent('v4.sort.open', { page, n: unsorted.length }); onOpen?.(); setOrder([]); setTotal(unsorted.length); setSorting(true); setHover(null); };
  const exit = useCallback(() => { trackUiEvent('v4.sort.exit', { page }); setSorting(false); setHover(null); }, [page]);
  // The tray closes a second after the queue empties.
  useEffect(() => {
    if (!sorting || queue.length) return;
    const id = setTimeout(exit, 1000);
    return () => clearTimeout(id);
  }, [sorting, queue.length, exit]);

  const reorderQueue = (id: string, toFront: boolean) => {
    const ids = queue.map((t) => t.id).filter((x) => x !== id);
    trackUiEvent(toFront ? 'v4.sort.pull' : 'v4.sort.skip', { page });
    setOrder(toFront ? [id, ...ids] : [...ids, id]);
  };
  const moveAllTop = () => {
    const ids = queue.map((t) => t.id);
    trackUiEvent('v4.sort.move_all_top', { page, n: ids.length });
    // The queue keeps its order at the top; the cache updates at once, requests follow.
    moveAll.mutate(ids);
    toast(`Moved ${ids.length} to the top`);
  };
  const zoneAt = (e: MouseEvent<HTMLElement>): Zone => {
    const r = e.currentTarget.getBoundingClientRect();
    return zoneOf((e.clientY - r.top) / Math.max(1, r.height), allowNest);
  };
  /** Hover + click-capture handlers for a placement target; `place` receives the item being placed. */
  const targetProps = (id: string, place: (item: Task, zone: Zone) => void) => (sorting && placing ? {
    onMouseMove: (e: MouseEvent<HTMLElement>) => { const zone = zoneAt(e); if (hover?.id !== id || hover.zone !== zone) setHover({ id, zone }); },
    onMouseLeave: () => setHover(null),
    onClickCapture: (e: MouseEvent<HTMLElement>) => { e.stopPropagation(); e.preventDefault(); place(placing, zoneAt(e)); setHover(null); },
  } : {});
  /** The zone shown on target `id` (insert line / nest frame), or null. */
  const zoneOn = (id: string): Zone | null => (sorting && hover?.id === id ? hover.zone : null);

  return {
    sorting, queue, placing, total,
    start, exit, toggle: () => (sorting ? exit() : start()),
    pull: (id: string) => reorderQueue(id, true),
    skip: (id: string) => reorderQueue(id, false),
    moveAllTop, targetProps, zoneOn,
  };
}
