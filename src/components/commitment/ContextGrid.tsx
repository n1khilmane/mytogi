/**
 * Context grid (rollout 06, 1fr/132px, 32px rows):
 *   row 1  Project ▾ (contexts)   | Area (letter tile ▾)
 *   row 2  Source · n ↗           | Link (inline edit)
 *   row 3  yours: Due | Estimate      WOO: exp. | Nudge | proj.
 * then the Note row. Task fields persist through the host's onUpdate (PATCH /tasks);
 * project / nudge / project-due go to the commitment endpoints via the hooks.
 */
import { useState } from 'react';
import { Briefcase, Calendar, Link2, Mail, Megaphone, PenLine, Tag, Timer } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { Calendar as CalendarWidget } from '@/components/ui/calendar';
import { DEFAULT_AREAS, getAreaColor } from '@/data/areas';
import type { BackendContext } from '@/lib/api';
import { autosizeTextarea } from '@/components/tasks/fields/InlineFields';
import { Caret, Divider, InlineInput, MenuItem, Placeholder, Row } from './primitives';
import { C, ICON, cellText, fmtDate, fmtMinutes, hexAlpha, isPast, parseEstimate, type Kind } from './v14';

interface GridValues {
  project: string;
  projectId?: string | null;
  area?: string;
  sourceSubject?: string;
  sourceCount?: number | null;
  link?: string;
  linkLabel?: string;
  due?: Date;
  estimateMinutes?: number;
  projectDue?: string | null;
  nudgeDate?: string | null;
  note?: string;
}

/** Calendar popover around a grid row; `extra` = quick actions above the calendar. */
function DateRow({ children, value, onChange, extra, ...row }: {
  children: React.ReactNode; value?: Date; onChange: (d?: Date) => void; extra?: React.ReactNode;
  icon: React.ReactNode; title: string;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <div><Row {...row} interactive>{children}</Row></div>
      </PopoverTrigger>
      <PopoverContent className="w-auto p-0" align="start" collisionPadding={12}>
        {extra && <div style={{ display: 'flex', flexWrap: 'wrap', gap: 4, padding: '8px 8px 0' }}>{extra}</div>}
        <CalendarWidget mode="single" selected={value} onSelect={(d) => { onChange(d ?? undefined); setOpen(false); }} className="p-3 pointer-events-auto" />
        {value && (
          <button type="button" onClick={() => { onChange(undefined); setOpen(false); }} className="w-full text-[11px] text-muted-foreground hover:text-foreground py-1.5 border-t border-border">
            Clear
          </button>
        )}
      </PopoverContent>
    </Popover>
  );
}

function QuickBtn({ label, onClick }: { label: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} className="hover:bg-[#f3f4f6]" style={{ height: 22, padding: '0 8px', fontSize: 11, border: `1px solid ${C.border}`, borderRadius: 4, background: '#fff', color: C.text2, cursor: 'pointer' }}>
      {label}
    </button>
  );
}

export function ContextGrid({
  kind, v, contexts, onProject, onArea, onLink, onDue, onEstimate, onNudge, onProjectDue, onNote, onOpenSource, sourceAnchorRef,
}: {
  kind: Kind;
  v: GridValues;
  contexts?: BackendContext[];
  onProject?: (contextId: string | null) => void;
  onArea: (area?: string) => void;
  onLink: (url?: string) => void;
  onDue: (d?: Date) => void;
  onEstimate: (minutes?: number) => void;
  /** WOO: auto-nudge date. undefined = resume now. */
  onNudge?: (d?: Date) => void;
  onProjectDue?: (d?: Date) => void;
  onNote: (note?: string) => void;
  onOpenSource?: () => void;
  sourceAnchorRef?: React.RefObject<HTMLDivElement>;
}) {
  const [editing, setEditing] = useState<null | 'link' | 'estimate' | 'note'>(null);
  const [draft, setDraft] = useState('');
  const [projectOpen, setProjectOpen] = useState(false);
  const [areaOpen, setAreaOpen] = useState(false);

  const start = (what: 'link' | 'estimate' | 'note', initial: string) => { setDraft(initial); setEditing(what); };
  const commit = () => {
    const what = editing; setEditing(null);
    const t = draft.trim();
    if (what === 'link') { if (t !== (v.link ?? '')) onLink(t || undefined); }
    if (what === 'estimate') { const m = t ? parseEstimate(t) : null; if (t === '' ? v.estimateMinutes != null : m != null && m !== v.estimateMinutes) onEstimate(m ?? undefined); }
    if (what === 'note') { if (t !== (v.note ?? '')) onNote(t || undefined); }
  };

  const duePast = isPast(v.due);
  const areaColor = v.area ? getAreaColor(v.area) : null;
  const nudgeLabel = v.nudgeDate ? fmtDate(v.nudgeDate) : null;

  return (
    <>
      <div style={{ display: 'grid', gridTemplateColumns: '1fr 132px', gap: '0 4px', padding: '0 4px' }}>
        {/* Row 1 — Project | Area */}
        {!onProject ? (
          <Row icon={<Briefcase {...ICON} />} title="Project" interactive={false}>
            {v.project ? <span style={cellText}>{v.project}</span> : <Placeholder>No project</Placeholder>}
          </Row>
        ) : (
        <Popover open={projectOpen} onOpenChange={setProjectOpen}>
          <PopoverTrigger asChild>
            <div><Row icon={<Briefcase {...ICON} />} title="Project" interactive>
              {v.project ? <span style={cellText}>{v.project}</span> : <Placeholder>No project</Placeholder>}
              <Caret />
            </Row></div>
          </PopoverTrigger>
          <PopoverContent align="start" className="p-1 w-64">
            <div style={{ maxHeight: 240, overflowY: 'auto' }}>
              {(contexts ?? []).map((c) => (
                <MenuItem key={c.id} active={c.id === v.projectId} onClick={() => { setProjectOpen(false); onProject(c.id); }}>
                  <span style={{ ...cellText, flex: 1 }}>{c.name}</span>
                  <span style={{ fontSize: 10, color: C.muted2, textTransform: 'capitalize' }}>{c.type}</span>
                </MenuItem>
              ))}
              {contexts && contexts.length === 0 && <div style={{ fontSize: 12, color: C.muted2, padding: '6px 8px' }}>No projects yet.</div>}
              {!contexts && <div style={{ fontSize: 12, color: C.muted2, padding: '6px 8px' }}>Loading…</div>}
            </div>
            {v.projectId && <>
              <div style={{ height: 1, background: C.border, margin: '4px 0' }} />
              <MenuItem muted onClick={() => { setProjectOpen(false); onProject(null); }}>No project</MenuItem>
            </>}
          </PopoverContent>
        </Popover>
        )}
        <Popover open={areaOpen} onOpenChange={setAreaOpen}>
          <PopoverTrigger asChild>
            <div><Row
              icon={areaColor
                ? <span style={{ width: 16, height: 16, borderRadius: 3, background: hexAlpha(areaColor, 0.15), color: areaColor, fontSize: 10, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 'none' }}>{v.area![0].toUpperCase()}</span>
                : <Tag {...ICON} color={C.muted2} />}
              title="Area"
              interactive
            >
              {v.area ? <span style={cellText}>{v.area}</span> : <span style={{ fontSize: 13, color: C.muted2 }}>Area</span>}
            </Row></div>
          </PopoverTrigger>
          <PopoverContent align="end" className="p-1 w-44">
            {DEFAULT_AREAS.map((a) => (
              <MenuItem key={a} active={a === v.area} onClick={() => { setAreaOpen(false); onArea(a); }}>
                <span style={{ width: 8, height: 8, borderRadius: '50%', background: getAreaColor(a), flex: 'none' }} />
                {a}
              </MenuItem>
            ))}
            <div style={{ height: 1, background: C.border, margin: '4px 0' }} />
            <MenuItem muted onClick={() => { setAreaOpen(false); onArea(undefined); }}>None</MenuItem>
          </PopoverContent>
        </Popover>

        {/* Row 2 — Source | Link */}
        <div ref={sourceAnchorRef}>
          <Row icon={<Mail {...ICON} />} title="Open the source email thread" onClick={onOpenSource} interactive={!!onOpenSource}>
            <span style={{ ...cellText, flex: 1 }}>{v.sourceSubject || 'Source email'}</span>
            {v.sourceCount != null && v.sourceCount > 0 && (
              <span title={`${v.sourceCount} message${v.sourceCount === 1 ? '' : 's'} in the source email thread`} style={{ flex: 'none', fontSize: 11, color: C.muted, border: `1px solid ${C.border}`, borderRadius: 6, padding: '0 6px', lineHeight: '16px', whiteSpace: 'nowrap' }}>{v.sourceCount} {v.sourceCount === 1 ? 'email' : 'emails'}</span>
            )}
            {onOpenSource && <span title="Open the source thread" style={{ flex: 'none', fontSize: 12, color: C.violet }}>↗</span>}
          </Row>
        </div>
        <Row icon={<Link2 {...ICON} />} title="Link" interactive onClick={() => { if (editing !== 'link') start('link', v.link ?? ''); }}>
          {editing === 'link' ? (
            <InlineInput value={draft} onChange={setDraft} onCommit={commit} onCancel={() => setEditing(null)} placeholder="https://…" />
          ) : v.link ? (
            <a href={v.link} target="_blank" rel="noopener noreferrer" onClick={(e) => e.stopPropagation()} style={{ ...cellText, color: C.violet, textDecoration: 'none' }} title={v.link}>
              {v.linkLabel || v.link.replace(/^https?:\/\//, '')}
            </a>
          ) : (
            <Placeholder>Add link</Placeholder>
          )}
        </Row>
      </div>

      <Divider />

      {/* Row 3 — yours: Due | Estimate · WOO: exp. | Nudge | proj. */}
      <div style={{ display: 'grid', gridTemplateColumns: kind === 'woo' ? '1fr 1fr 1fr' : '1fr 1fr', gap: '0 4px', padding: '0 4px' }}>
        <DateRow icon={<Calendar {...ICON} />} title={kind === 'woo' ? 'Expected reply' : 'Due — your deadline for this commitment'} value={v.due} onChange={onDue}>
          <span style={{ fontSize: 11, color: C.muted2 }}>{kind === 'woo' ? 'exp.' : 'due'}</span>
          {v.due ? <span style={{ fontSize: 13, color: duePast ? C.red : C.text, whiteSpace: 'nowrap' }}>{fmtDate(v.due)}</span> : <Placeholder>{kind === 'woo' ? 'Expected…' : 'Set…'}</Placeholder>}
        </DateRow>

        {kind === 'woo' ? (
          <>
            <DateRow
              icon={<Megaphone {...ICON} />}
              title="Auto-nudge if no reply by"
              value={v.nudgeDate ? new Date(v.nudgeDate) : undefined}
              onChange={(d) => onNudge?.(d)}
              extra={<>
                <QuickBtn label="Tomorrow" onClick={() => { const d = new Date(); d.setDate(d.getDate() + 1); onNudge?.(d); }} />
                <QuickBtn label="In a week" onClick={() => { const d = new Date(); d.setDate(d.getDate() + 7); onNudge?.(d); }} />
              </>}
            >
              {nudgeLabel ? <span style={cellText}>{nudgeLabel}</span> : <Placeholder>Nudge…</Placeholder>}
            </DateRow>
            {onProjectDue ? (
              <DateRow icon={<Calendar {...ICON} />} title="Project due" value={v.projectDue ? new Date(v.projectDue) : undefined} onChange={onProjectDue}>
                <span style={{ fontSize: 11, color: C.muted2 }}>proj.</span>
                {v.projectDue ? <span style={cellText}>{fmtDate(v.projectDue)}</span> : <Placeholder>—</Placeholder>}
              </DateRow>
            ) : (
              <Row icon={<Calendar {...ICON} />} title="Project due" interactive={false}>
                <span style={{ fontSize: 11, color: C.muted2 }}>proj.</span>
                {v.projectDue ? <span style={cellText}>{fmtDate(v.projectDue)}</span> : <Placeholder>—</Placeholder>}
              </Row>
            )}
          </>
        ) : (
          <Row icon={<Timer {...ICON} />} title="Estimated completion time" interactive onClick={() => { if (editing !== 'estimate') start('estimate', v.estimateMinutes ? String(v.estimateMinutes) : ''); }}>
            {editing === 'estimate' ? (
              <InlineInput value={draft} onChange={setDraft} onCommit={commit} onCancel={() => setEditing(null)} placeholder="20 min" style={{ width: 80, flex: 'none' }} />
            ) : v.estimateMinutes ? (
              <span style={cellText}>{fmtMinutes(v.estimateMinutes)}</span>
            ) : (
              <Placeholder>Estimate</Placeholder>
            )}
          </Row>
        )}
      </div>

      {/* Note */}
      <Row icon={<PenLine {...ICON} />} title="Note" wide interactive onClick={() => { if (editing !== 'note') start('note', v.note ?? ''); }} style={{ borderRadius: 0, height: 'auto', minHeight: 32, padding: '4px 12px' }}>
        {editing === 'note' ? (
          <textarea
            autoFocus
            ref={(el) => autosizeTextarea(el)}
            value={draft}
            rows={3}
            onChange={(e) => { setDraft(e.target.value); autosizeTextarea(e.target); }}
            onClick={(e) => e.stopPropagation()}
            onBlur={commit}
            onKeyDown={(e) => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) commit(); if (e.key === 'Escape') setEditing(null); }}
            placeholder="Add note"
            style={{ flex: 1, minWidth: 0, fontSize: 13, color: C.text, border: `1px solid ${C.border}`, borderRadius: 4, padding: '4px 6px', outline: 'none', resize: 'vertical', lineHeight: 1.45, maxHeight: '50vh', overflow: 'auto' }}
          />
        ) : v.note ? (
          <span style={{ fontSize: 13, color: C.text, whiteSpace: 'pre-wrap', wordBreak: 'break-word', lineHeight: 1.45 }}>{v.note}</span>
        ) : (
          <Placeholder>Add note</Placeholder>
        )}
      </Row>
    </>
  );
}
