/**
 * Context grid (spec "Context grid (2 cols)", 1fr 132px):
 *   row 1  Project ▾            | Area (letter tile; tag icon + grey "Area" when unset)
 *   row 2  Source · n ↗         | Link (one URL, inline edit)
 *   row 3  yours: Due | Estimate    WOO: Expected (+ proj. date) | Nudge
 * Project / area selects and the nudge date need backend fields that land in P7; until
 * then those cells are read-only.
 */
import { useState } from 'react';
import { Briefcase, Calendar, Link2, Mail, Megaphone, Tag, Timer } from 'lucide-react';
import type { Kind } from './model';
import { DatePicker } from '../ui/DatePicker';
import { Caret, Input, Placeholder, Row } from '../ui/primitives';
import { C, R, areaColor, fmtDate, fmtMinutes, hexAlpha, isPast, parseEstimate } from '../ui/tokens';

const ICON = { size: 14, color: C.icon, strokeWidth: 1.75 } as const;
const cell = { minWidth: 0, fontSize: 12, color: C.text, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' } as const;

interface GridValues {
  project: string;
  area?: string | null;
  sourceSubject?: string | null;
  sourceCount?: number | null;
  link: string;
  /** YYYY-MM-DD or '' — due (yours) / expected reply (WOO). */
  due: string;
  estimateMinutes: number | null;
  projectDue?: string | null;
  nudgeDate?: string | null;
}

export function ContextGrid({
  kind, v, onLink, onDue, onEstimate, onJumpToSource, onProjectClick, onAreaClick, onNudgeClick,
}: {
  kind: Kind;
  v: GridValues;
  onLink: (url: string) => void;
  onDue: (yyyyMmDd: string | null) => void;
  onEstimate: (minutes: number | null) => void;
  onJumpToSource?: () => void;
  onProjectClick?: (anchor: HTMLElement) => void;
  onAreaClick?: (anchor: HTMLElement) => void;
  onNudgeClick?: (anchor: HTMLElement) => void;
}) {
  const [editing, setEditing] = useState<null | 'link' | 'estimate'>(null);
  const [linkDraft, setLinkDraft] = useState(v.link);
  const [estDraft, setEstDraft] = useState('');
  const [cal, setCal] = useState<HTMLElement | null>(null);

  const commitLink = () => { setEditing(null); const u = linkDraft.trim(); if (u !== v.link) onLink(u); };
  const commitEstimate = () => {
    setEditing(null);
    const t = estDraft.trim();
    if (!t) return;
    const m = parseEstimate(t);
    if (m != null && m !== v.estimateMinutes) onEstimate(m);
  };

  const duePast = isPast(v.due);
  return (
    <div style={{ display: 'grid', gridTemplateColumns: '1fr 132px', gap: '0 6px', padding: '0 6px' }}>
      {/* Row 1 — Project | Area */}
      <Row icon={<Briefcase {...ICON} />} title="Project" onClick={onProjectClick ? (e) => onProjectClick(e.currentTarget) : undefined}>
        {v.project ? <span style={cell}>{v.project}</span> : <Placeholder>No project</Placeholder>}
        {onProjectClick && <Caret />}
      </Row>
      <Row
        icon={v.area
          ? <span style={{ width: 14, height: 14, borderRadius: R.tile, background: hexAlpha(areaColor(v.area), 0.15), color: areaColor(v.area), fontSize: 9, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 'none' }}>{v.area[0].toUpperCase()}</span>
          : <Tag {...ICON} color={C.muted2} />}
        title="Area"
        onClick={onAreaClick ? (e) => onAreaClick(e.currentTarget) : undefined}
      >
        {v.area ? <span style={cell}>{v.area}</span> : <span style={{ fontSize: 12, color: C.muted2 }}>Area</span>}
      </Row>

      {/* Row 2 — Source | Link */}
      <Row icon={<Mail {...ICON} />} title="Source email — opens the thread" onClick={onJumpToSource} interactive={!!onJumpToSource}>
        <span style={{ ...cell, flex: 1 }}>{v.sourceSubject || 'Source email'}</span>
        {v.sourceCount != null && v.sourceCount > 0 && (
          <span style={{ flex: 'none', fontSize: 10, color: C.muted, border: `1px solid ${C.border}`, borderRadius: R.chip, padding: '0 5px', lineHeight: '14px' }}>{v.sourceCount}</span>
        )}
        {onJumpToSource && <span title="Open the source thread" style={{ flex: 'none', fontSize: 11, color: C.violet }}>↗</span>}
      </Row>
      <Row icon={<Link2 {...ICON} />} title="Link" onClick={() => { if (editing !== 'link') { setLinkDraft(v.link); setEditing('link'); } }}>
        {editing === 'link' ? (
          <Input value={linkDraft} onChange={setLinkDraft} onCommit={commitLink} onCancel={() => setLinkDraft(v.link)} placeholder="https://…" />
        ) : v.link ? (
          <a href={v.link} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()} style={{ ...cell, color: C.violet, textDecoration: 'none' }}>{v.link.replace(/^https?:\/\//, '')}</a>
        ) : (
          <Placeholder>Add link</Placeholder>
        )}
      </Row>

      {/* Row 3 — yours: Due | Estimate · WOO: Expected | Nudge */}
        <Row icon={<Calendar {...ICON} />} title={kind === 'woo' ? 'Expected reply' : 'Due — your deadline for this commitment'} onClick={(e) => setCal(e.currentTarget)}>
          {v.due ? (
            <span style={{ fontSize: 12, color: duePast ? C.red : C.text, whiteSpace: 'nowrap' }}>{fmtDate(v.due)}</span>
          ) : (
            <Placeholder>{kind === 'woo' ? 'Expected…' : 'Due…'}</Placeholder>
          )}
          {kind === 'woo' && v.projectDue && (
            <span style={{ marginLeft: 'auto', fontSize: 10, color: C.muted2, whiteSpace: 'nowrap' }}>proj. {fmtDate(v.projectDue)}</span>
          )}
        </Row>
      {kind === 'woo' ? (
        <Row icon={<Megaphone {...ICON} />} title="Auto-nudge if no reply by this date" onClick={onNudgeClick ? (e) => onNudgeClick(e.currentTarget) : undefined} interactive={!!onNudgeClick}>
          {v.nudgeDate ? <span style={cell}>Nudge {fmtDate(v.nudgeDate)}</span> : <Placeholder>Nudge…</Placeholder>}
        </Row>
      ) : (
        <Row icon={<Timer {...ICON} />} title="Estimated completion time" onClick={() => { if (editing !== 'estimate') { setEstDraft(v.estimateMinutes ? String(v.estimateMinutes) : ''); setEditing('estimate'); } }}>
          {editing === 'estimate' ? (
            <Input value={estDraft} onChange={setEstDraft} onCommit={commitEstimate} placeholder="20 min" style={{ width: 70 }} />
          ) : v.estimateMinutes ? (
            <span style={cell}>{fmtMinutes(v.estimateMinutes)}</span>
          ) : (
            <Placeholder>Estimate</Placeholder>
          )}
        </Row>
      )}

      {cal && (
        <DatePicker anchor={cal} value={v.due || null} onSelect={(d) => onDue(d)} onClose={() => setCal(null)} />
      )}
    </div>
  );
}
