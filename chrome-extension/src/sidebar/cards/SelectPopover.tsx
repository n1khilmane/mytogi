/** Small list select in a Popover — project and area pickers on the card. */
import type { ReactNode } from 'react';
import { MenuItem, Popover } from '../ui/Popover';
import { C } from '../ui/tokens';

interface SelectItem { id: string; label: string; icon?: ReactNode }

export function SelectPopover({
  anchor, title, items, selectedId, onPick, onClose, noneLabel, width = 220,
}: {
  anchor: HTMLElement | null;
  title: string;
  items: SelectItem[];
  selectedId?: string | null;
  onPick: (id: string | null) => void;
  onClose: () => void;
  /** When set, a muted "none" row clears the value. */
  noneLabel?: string;
  width?: number;
}) {
  return (
    <Popover anchor={anchor} onClose={onClose} width={width}>
      <div style={{ padding: '4px 6px 6px', fontSize: 11, fontWeight: 600, color: C.muted, letterSpacing: '.04em', textTransform: 'uppercase' }}>{title}</div>
      <div style={{ maxHeight: 240, overflowY: 'auto' }}>
        {items.map((it) => (
          <MenuItem key={it.id} label={it.label} icon={it.icon} selected={it.id === selectedId} onClick={() => { onClose(); onPick(it.id); }} />
        ))}
        {items.length === 0 && <div style={{ padding: '6px 10px', fontSize: 11, color: C.muted2 }}>Nothing to pick yet</div>}
        {noneLabel && <MenuItem label={noneLabel} muted onClick={() => { onClose(); onPick(null); }} />}
      </div>
    </Popover>
  );
}
