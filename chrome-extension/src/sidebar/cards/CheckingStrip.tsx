/**
 * Violet one-line strips (spec "Checking strips"): dot + "Checking…" while Togi is
 * computing, dash + "Nothing new" when it finished with no delta. `inset` renders the
 * strip as the top band of an accepted card ("Checking… your last reply, for completion").
 */
import { C } from '../ui/tokens';

export function CheckingStrip({
  kind, detail, inset,
}: { kind: 'checking' | 'nothing'; detail?: string; inset?: boolean }) {
  const dot = kind === 'checking'
    ? <span style={{ width: 6, height: 6, borderRadius: '50%', background: C.violet300, flex: 'none', animation: 'togi-pulse 1.2s ease-in-out infinite' }} />
    : <span style={{ width: 10, height: 2, borderRadius: 1, background: C.violet300, flex: 'none' }} />;
  const title = kind === 'checking' ? 'Togi is computing — results replace this strip' : 'Togi finished — no change on this thread';
  return (
    <div
      title={title}
      style={{
        width: '100%', boxSizing: 'border-box', display: 'flex', alignItems: 'center', gap: 8,
        padding: inset ? '5px 12px' : '6px 12px', background: C.violetTint,
        border: inset ? 'none' : `1px solid ${C.violetTintBorder}`, borderRadius: inset ? '8px 8px 0 0' : 8,
        fontSize: 11, color: C.violetText, whiteSpace: 'nowrap', overflow: 'hidden',
      }}
    >
      {dot}
      <span style={{ flex: 'none' }}>{kind === 'checking' ? 'Checking…' : 'Nothing new'}</span>
      {detail && <span style={{ color: C.muted2, minWidth: 0, overflow: 'hidden', textOverflow: 'ellipsis' }}>{detail}</span>}
    </div>
  );
}
