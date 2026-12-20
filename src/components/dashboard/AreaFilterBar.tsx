import { cn } from '@/lib/utils';
import { X } from 'lucide-react';
import { DEFAULT_AREAS, getAreaColor } from '@/data/areas';
import type { Task } from '@/types/task';

interface AreaFilterBarProps {
  /** Tasks used to compute live per-area counts (open tasks only). */
  tasks: Task[];
  selected: Set<string>;
  onToggle: (area: string) => void;
  /** Optional clear-all handler. When provided and at least one area is
   *  selected, a small × button is shown at the right end of the pill group. */
  onClearAll?: () => void;
  /** Right-align the pill group within the bar. */
  align?: 'left' | 'right';
}

/**
 * Multi-select area pills. Inactive = thin outline + muted text; active = 10%
 * tint of the area's own color with full-color dot and colored text.
 * Quiet, sits beneath the Today's Focus header.
 */
export function AreaFilterBar({ tasks, selected, onToggle, onClearAll, align = 'left' }: AreaFilterBarProps) {
  const countFor = (area: string) =>
    tasks.filter((t) => t.area === area && t.status !== 'completed').length;

  return (
    <div
      className={cn(
        'flex items-center gap-1.5 flex-wrap py-0',
        align === 'right' && 'justify-end',
      )}
      // ~16px spacing reserved on the right edge so the pill group lines up
      // visually under the eye icon in the header above.
      style={align === 'right' ? { paddingRight: 16 } : undefined}
    >
      {DEFAULT_AREAS.map((area) => {
        const isActive = selected.has(area);
        const color = getAreaColor(area);
        const count = countFor(area);
        const isEmpty = count === 0;
        return (
          <button
            key={area}
            onClick={() => { if (!isEmpty) onToggle(area); }}
            disabled={isEmpty}
            className={cn(
              'inline-flex items-center gap-1.5 px-2 py-1 rounded-full text-[11.5px] leading-none transition-colors',
              isEmpty && 'opacity-50 cursor-not-allowed',
              !isEmpty && !isActive && 'hover:bg-muted/60',
            )}
            style={
              isActive
                ? {
                    background: `${color}1A`, // 10% tint
                    color,
                  }
                : {
                    background: 'transparent',
                    color: 'hsl(var(--muted-foreground))',
                  }
            }
          >
            <span
              className="inline-block rounded-full shrink-0"
              style={{
                width: 6,
                height: 6,
                background: color,
                opacity: isActive ? 1 : 0.55,
              }}
            />
            <span className="tabular-nums">{count}</span>
            <span>{area}</span>
          </button>
        );
      })}
      {onClearAll && selected.size > 0 && (
        <button
          onClick={onClearAll}
          className="inline-flex items-center justify-center rounded-full text-muted-foreground/60 hover:text-foreground transition-colors ml-0.5"
          style={{ width: 16, height: 16 }}
          aria-label="Clear area filters"
          title="Clear area filters"
        >
          <X className="w-3 h-3" />
        </button>
      )}
    </div>
  );
}
