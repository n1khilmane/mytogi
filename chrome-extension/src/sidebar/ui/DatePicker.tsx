/**
 * Month-grid date picker inside a Popover. Native <input type="date"> is unreliable
 * inside the InboxSDK sidebar (it does not open in the Shadow DOM for some Chrome
 * builds), so the sidebar keeps a hand-rolled calendar — this one is portaled.
 */
import { useState } from 'react';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { Popover } from './Popover';
import { C, R, parseDate } from './tokens';

const DOW = ['S', 'M', 'T', 'W', 'T', 'F', 'S'];

export function DatePicker({
  anchor, value, onSelect, onClose, align,
}: {
  anchor: HTMLElement | null;
  /** YYYY-MM-DD or ISO datetime or null. */
  value?: string | null;
  onSelect: (yyyyMmDd: string | null) => void;
  onClose: () => void;
  align?: 'left' | 'right';
}) {
  const selected = parseDate(value);
  const today = new Date(); today.setHours(0, 0, 0, 0);
  const [view, setView] = useState(() => {
    const base = selected ?? today;
    return new Date(base.getFullYear(), base.getMonth(), 1);
  });
  const first = new Date(view.getFullYear(), view.getMonth(), 1);
  const daysInMonth = new Date(view.getFullYear(), view.getMonth() + 1, 0).getDate();
  const cells: Array<Date | null> = Array(first.getDay()).fill(null);
  for (let d = 1; d <= daysInMonth; d++) cells.push(new Date(view.getFullYear(), view.getMonth(), d));
  const same = (a: Date | null, b: Date | null) => !!a && !!b && a.getTime() === b.getTime();
  const pad = (n: number) => String(n).padStart(2, '0');
  const ymd = (d: Date) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
  const pick = (d: Date | null) => { onSelect(d ? ymd(d) : null); onClose(); };

  const nav = (delta: number) => setView(new Date(view.getFullYear(), view.getMonth() + delta, 1));
  const btn: React.CSSProperties = { background: 'none', border: 'none', cursor: 'pointer', color: C.icon, display: 'flex', alignItems: 'center', padding: 2 };

  return (
    <Popover anchor={anchor} onClose={onClose} align={align} width={212} style={{ padding: 8 }}>
      <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between', marginBottom: 6 }}>
        <button type="button" onClick={() => nav(-1)} style={btn}><ChevronLeft size={14} /></button>
        <span style={{ fontSize: 12, fontWeight: 600, color: C.text }}>
          {view.toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}
        </span>
        <button type="button" onClick={() => nav(1)} style={btn}><ChevronRight size={14} /></button>
      </div>
      <div style={{ display: 'grid', gridTemplateColumns: 'repeat(7, 1fr)', gap: 2 }}>
        {DOW.map((d, i) => (
          <div key={i} style={{ textAlign: 'center', fontSize: 10, color: C.muted2, fontWeight: 600 }}>{d}</div>
        ))}
        {cells.map((d, i) => {
          const isSel = same(d, selected), isToday = same(d, today);
          return (
            <div
              key={i}
              onClick={() => d && pick(d)}
              style={{
                height: 24, display: 'flex', alignItems: 'center', justifyContent: 'center', borderRadius: R.row,
                fontSize: 11, cursor: d ? 'pointer' : 'default',
                background: isSel ? C.violet : 'transparent',
                color: isSel ? C.white : isToday ? C.violet : C.text,
                fontWeight: isSel || isToday ? 600 : 400,
              }}
            >
              {d ? d.getDate() : ''}
            </div>
          );
        })}
      </div>
      <div style={{ display: 'flex', justifyContent: 'space-between', marginTop: 6, borderTop: `1px solid ${C.border}`, paddingTop: 6 }}>
        <button type="button" onClick={() => pick(null)} style={{ ...btn, fontSize: 11, color: C.red }}>Clear</button>
        <button type="button" onClick={() => pick(today)} style={{ ...btn, fontSize: 11, color: C.violet }}>Today</button>
      </div>
    </Popover>
  );
}
