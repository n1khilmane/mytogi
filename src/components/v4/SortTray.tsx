/**
 * v4 "To sort" tray: a full-height white panel beside the list (takes the detail-panel
 * slot). The first card — purple — is the one being placed: click between rows in the list
 * to place it, or on the middle of a row to make it a subtask. Clicking any other card pulls
 * it to the top. "Move all to #1" places the whole queue at the top. Esc exits. Cards show the
 * prototype's details: AI line, initiative, area, owed-to / holder, long date, source.
 */
import { useEffect } from 'react';
import { ArrowUpToLine, Briefcase, Calendar, Mail, X } from 'lucide-react';
import type { Task } from '@/types/task';
import { pickReasoning } from '@/lib/mappers';
import { initials } from '@/components/commitment/v14';
import { AreaBadge } from './CommitmentRow';
import { daysUntil } from './rules';
import { domainOf, T } from './tokens';

/** Per-card facts the page knows and the task doesn't (from the commitment index). */
export interface TrayMeta { initiative?: string | null; person: string; personLabel: string }
const NO_META: TrayMeta = { initiative: null, person: 'Me', personLabel: 'Owed to' };

const longDate = (d?: Date) => (d ? d.toLocaleDateString(undefined, { weekday: 'short', month: 'short', day: 'numeric' }) : 'No due date');
const CELL = { display: 'flex', alignItems: 'center', gap: 6, minWidth: 0 } as const;
const CLIP = { whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' } as const;

function TrayCard({ t, meta, placing, onClick, onSkip }: { t: Task; meta: TrayMeta; placing?: boolean; onClick?: () => void; onSkip?: () => void }) {
  const why = pickReasoning(t.contextReasoning, t.description, t.title);
  const n = daysUntil(t.dueDate);
  const late = n != null && n < 0;
  const source = t.sourceSubject || t.linkLabel || t.link || 'Added manually';
  const me = meta.person === 'Me';
  return (
    <div
      data-testid={placing ? 'placing' : undefined}
      role={onClick ? 'button' : undefined}
      tabIndex={onClick ? 0 : undefined}
      title={onClick ? 'Place this one next' : undefined}
      onClick={onClick}
      onKeyDown={onClick ? (e) => { if (e.key === 'Enter' && e.target === e.currentTarget) onClick(); } : undefined}
      className={onClick ? 'hover:bg-[#f9fafb]' : undefined}
      style={{ background: '#fff', border: placing ? `1.5px solid ${T.brand}` : `1px solid ${T.border}`, boxShadow: placing ? '0 0 0 3px rgba(102,77,230,.12)' : 'none', borderRadius: 8, padding: '10px 12px', display: 'flex', flexDirection: 'column', gap: 6, cursor: onClick ? 'pointer' : 'default', flex: 'none' }}
    >
      {placing && <span style={{ fontSize: 11, fontWeight: 600, letterSpacing: '.06em', color: T.brand }}>PLACING</span>}
      <span style={{ fontSize: 14, fontWeight: 500, color: T.navy, lineHeight: 1.3, display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical', overflow: 'hidden' }}>{t.title}</span>
      {why && <span title="AI reasoning" style={{ fontSize: 12, color: T.brand, ...CLIP }}>{why}</span>}
      <span style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '4px 14px', fontSize: 12, color: T.text2 }}>
        <span style={CELL} title="Initiative"><Briefcase size={13} strokeWidth={1.75} color={T.icon} /><span style={CLIP}>{meta.initiative || 'No initiative'}</span></span>
        <span style={CELL} title="Area"><AreaBadge area={t.area} /><span style={CLIP}>{domainOf(t.area)?.short ?? 'No area'}</span></span>
        <span style={CELL} title={meta.personLabel}>
          <span style={{ width: 16, height: 16, borderRadius: 8, flex: 'none', background: me ? T.me : T.hairline, color: me ? '#fff' : '#3b4456', fontSize: 8, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center' }}>{initials(meta.person)}</span>
          <span style={CLIP}>{meta.person}</span>
        </span>
        <span style={CELL} title="Due"><Calendar size={13} strokeWidth={1.75} color={late ? T.red : T.icon} /><span style={{ ...CLIP, color: late ? T.red : t.dueDate ? T.text2 : T.muted, fontWeight: late ? 600 : 400 }}>{longDate(t.dueDate)}</span></span>
        <span style={{ ...CELL, gridColumn: '1 / -1' }} title="Source">
          <Mail size={13} strokeWidth={1.75} color={T.icon} />
          {t.link
            ? <a href={t.link} target="_blank" rel="noreferrer" onClick={(e) => e.stopPropagation()} style={{ ...CLIP, color: T.brand }}>{source} ↗</a>
            : <span style={CLIP}>{source}</span>}
        </span>
      </span>
      {onSkip && (
        <span style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <button type="button" onClick={onSkip} style={{ height: 22, padding: '0 8px', fontSize: 12, borderRadius: 6, border: `1px solid ${T.border}`, background: '#fff', color: T.text2, cursor: 'pointer' }}>Skip</button>
        </span>
      )}
    </div>
  );
}

export function SortTray({ queue, total, meta, onPull, onSkip, onMoveAllTop, onExit }: {
  queue: Task[];
  /** Queue size when the tray opened — drives "n of m". */
  total: number;
  /** Initiative / person for a card (from the page's commitment index). */
  meta?: (t: Task) => TrayMeta;
  onPull: (id: string) => void;
  onSkip: (id: string) => void;
  onMoveAllTop: () => void;
  onExit: () => void;
}) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onExit(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [onExit]);

  const [placing, ...rest] = queue;
  const done = Math.max(0, total - queue.length);
  const metaOf = meta ?? (() => NO_META);

  return (
    // Full page height (minus the content padding) and sticky, so the panel looks the same however many cards are left.
    <aside aria-label="To sort" style={{ width: 'clamp(320px, 34vw, 400px)', flex: 'none', position: 'sticky', top: 24, height: 'calc(100vh - 48px)', display: 'flex', flexDirection: 'column', minHeight: 0 }}>
      <div style={{ background: '#fff', border: `1px solid ${T.border}`, borderRadius: 8, boxShadow: '0 1px 2px rgba(15,23,41,.05)', display: 'flex', flexDirection: 'column', flex: 1, minHeight: 0, overflow: 'hidden' }}>
        <div style={{ padding: '12px 14px 0', display: 'flex', flexDirection: 'column', gap: 8 }}>
          <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
            <span style={{ fontSize: 14, fontWeight: 600, color: T.navy }}>To sort</span>
            <span style={{ fontSize: 12, color: T.text2 }}>{Math.min(done + 1, total)} of {total}</span>
            <span style={{ flex: 1 }} />
            {queue.length > 0 && (
              <button type="button" onClick={onMoveAllTop} title="Place every commitment in the queue at the top" style={{ height: 24, padding: '0 8px', fontSize: 12, borderRadius: 6, border: `1px solid ${T.selectedBorder}`, background: '#fff', color: T.brand, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4 }}>
                <ArrowUpToLine size={12} strokeWidth={1.75} /> Move all to #1
              </button>
            )}
            <button type="button" onClick={onExit} title="Done (Esc)" style={{ height: 24, padding: '0 8px', fontSize: 12, borderRadius: 6, border: 'none', background: T.brand, color: '#fff', cursor: 'pointer' }}>Done</button>
          </div>
          <div style={{ fontSize: 12, color: T.text2 }}>Click between rows to place · middle of a row = subtask · Esc to exit</div>
        </div>

        <div style={{ flex: 1, minHeight: 0, overflowY: 'auto', padding: '10px 14px 14px', display: 'flex', flexDirection: 'column', gap: 10 }}>
          {!placing && <div style={{ fontSize: 13, color: T.muted, padding: '16px 0', textAlign: 'center' }}>All sorted</div>}
          {placing && <TrayCard t={placing} meta={metaOf(placing)} placing onSkip={() => onSkip(placing.id)} />}
          {rest.map((t) => <TrayCard key={t.id} t={t} meta={metaOf(t)} onClick={() => onPull(t.id)} />)}
          {queue.length === 0 && (
            <button type="button" onClick={onExit} style={{ alignSelf: 'center', border: 'none', background: 'transparent', color: T.text2, cursor: 'pointer', display: 'flex', alignItems: 'center', gap: 4, fontSize: 12 }}>
              <X size={12} /> Close
            </button>
          )}
        </div>
      </div>
    </aside>
  );
}
