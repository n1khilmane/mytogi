/**
 * Dismiss ▾ (spec "Actions · suggested"): three reasons that post negative feedback,
 * plus a muted "Just clearing it" that keeps today's trash semantics (no dev ticket).
 */
import { MenuItem, Popover } from '../ui/Popover';
import type { DismissPayload } from '../../lib/api';

const DISMISS_REASONS: { value: string; label: string; muted?: boolean }[] = [
  { value: 'not_a_commitment', label: 'Not a commitment' },
  { value: 'spam', label: 'Spam / promotional' },
  { value: 'not_mine', label: 'Not mine' },
  { value: 'duplicate', label: 'Duplicate' },
  { value: 'no_dev_attention', label: 'Just clearing it', muted: true },
];

export function DismissMenu({
  anchor, onPick, onClose,
}: { anchor: HTMLElement | null; onPick: (payload: DismissPayload) => void; onClose: () => void }) {
  return (
    <Popover anchor={anchor} onClose={onClose} width={168}>
      {DISMISS_REASONS.map((r) => (
        <MenuItem key={r.value} label={r.label} muted={r.muted} onClick={() => { onClose(); onPick({ reasonCategory: r.value }); }} />
      ))}
    </Popover>
  );
}
