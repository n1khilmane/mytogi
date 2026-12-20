import { useState } from 'react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { DEFAULT_AREAS, getAreaColor } from '@/data/areas';
import { cn } from '@/lib/utils';
import { useMetaPrefs } from '@/hooks/useMetaPrefs';

interface AreaPillProps {
  area?: string;
  onChange: (area: string | undefined) => void;
  /** When false, render nothing for unassigned tasks and use the dot-only style. */
  visible?: boolean;
}

export function AreaPill({ area, onChange, visible = true }: AreaPillProps) {
  const [open, setOpen] = useState(false);
  const [prefs] = useMetaPrefs();
  const color = getAreaColor(area);

  if (!visible || !prefs.areaIndicator) return null;

  // Unassigned: render a faint placeholder dot that still opens the picker so
  // the user can always (re-)assign an area.
  if (!area) {
    return (
      <Popover open={open} onOpenChange={setOpen}>
        <PopoverTrigger asChild>
          <button
            onClick={(e) => e.stopPropagation()}
            className="inline-flex items-center justify-center px-1 py-0.5 rounded hover:bg-muted/60 transition-colors"
            title="Assign area"
            aria-label="Assign area"
          >
            <span
              className="inline-block rounded-full"
              style={{
                width: 6,
                height: 6,
                background: 'hsl(var(--muted-foreground))',
                opacity: 0.25,
              }}
            />
          </button>
        </PopoverTrigger>
        <PopoverContent
          align="start"
          className="p-1 w-44"
          onClick={(e) => e.stopPropagation()}
        >
          <div className="flex flex-col">
            {DEFAULT_AREAS.map((a) => (
              <button
                key={a}
                onClick={() => {
                  onChange(a);
                  setOpen(false);
                }}
                className="flex items-center gap-2 px-2 py-1.5 rounded text-[12px] text-left hover:bg-muted/40 transition-colors"
              >
                <span
                  className="inline-block rounded-full shrink-0"
                  style={{ width: 8, height: 8, background: getAreaColor(a) }}
                />
                {a}
              </button>
            ))}
          </div>
        </PopoverContent>
      </Popover>
    );
  }

  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          onClick={(e) => e.stopPropagation()}
          className="inline-flex items-center justify-center px-1 py-0.5 rounded hover:bg-muted/60 transition-colors"
          title={area}
          aria-label={`Area: ${area}`}
        >
          <span
            className="tabular-nums font-semibold leading-none"
            style={{
              fontSize: 11,
              color,
              fontFamily: 'ui-monospace, SFMono-Regular, Menlo, monospace',
              width: 8,
              textAlign: 'center',
              display: 'inline-block',
            }}
          >
            {area.charAt(0).toUpperCase()}
          </span>
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        className="p-1 w-44"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex flex-col">
          {DEFAULT_AREAS.map((a) => {
            const isActive = a === area;
            return (
              <button
                key={a}
                onClick={() => {
                  onChange(a);
                  setOpen(false);
                }}
                className={cn(
                  'flex items-center gap-2 px-2 py-1.5 rounded text-[12px] text-left transition-colors',
                  isActive ? 'bg-muted/60 font-medium' : 'hover:bg-muted/40'
                )}
              >
                <span
                  className="inline-block rounded-full shrink-0"
                  style={{ width: 8, height: 8, background: getAreaColor(a) }}
                />
                {a}
              </button>
            );
          })}
          <div className="my-1 h-px bg-border/60" />
          <button
            onClick={() => {
              onChange(undefined);
              setOpen(false);
            }}
            className="flex items-center gap-2 px-2 py-1.5 rounded text-[12px] text-left text-muted-foreground hover:bg-muted/40 transition-colors"
          >
            <span
              className="inline-block rounded-full border border-muted-foreground/30 shrink-0"
              style={{ width: 8, height: 8 }}
            />
            None
          </button>
        </div>
      </PopoverContent>
    </Popover>
  );
}
