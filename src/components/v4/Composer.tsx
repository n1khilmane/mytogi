/**
 * v4 quick-add bar (40px, split from search). Enter creates the commitment at #1.
 * Quick-field chips:
 * - person: "Owed to" (My commitments, Me first) / "Who" (Waiting on others) — anyone:
 *   org chart, or a typed name/email (Enter adds a new person).
 * - Where: domain › initiative cascade. Initiatives are the user's projects (contexts,
 *   the same list the panel's Project picker uses); "Create …" makes a new one.
 * - Due presets.
 * "More options ↗" creates it and opens the detail panel for the rest. With an empty bar, the
 * leading "+" and "More options" open a blank commitment in the panel ("What needs to be done?");
 * `pages/Index` deletes it again if the panel closes while it is still untitled.
 */
import { useMemo, useState, type ReactNode } from 'react';
import { ArrowUpRight, Calendar, ChevronLeft, ChevronRight, MapPin, Plus, User } from 'lucide-react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { MenuItem } from '@/components/commitment/primitives';
import { useContexts, useOrgchart } from '@/hooks/useApi';
import { DUE_PRESETS, presetDate } from './rules';
import { DOMAIN_NAMES, domainOf, T } from './tokens';

export interface ComposerPerson { name: string; email?: string; isMe: boolean }
/** id null = create a new initiative with this name. */
export interface ComposerInitiative { id: string | null; name: string }
export interface ComposerValue {
  title: string;
  area?: string;
  initiative?: ComposerInitiative;
  person?: ComposerPerson;
  dueDate?: Date;
}

function Chip({ icon, label, set, children, testId }: { icon: ReactNode; label: string; set: boolean; testId?: string; children: (close: () => void) => ReactNode }) {
  const [open, setOpen] = useState(false);
  return (
    <Popover open={open} onOpenChange={setOpen}>
      <PopoverTrigger asChild>
        <button
          type="button"
          data-testid={testId}
          style={{
            height: 24, padding: '0 8px', borderRadius: 6, border: `1px solid ${set ? T.selectedBorder : T.border}`, flex: 'none', maxWidth: 220,
            background: set ? T.brandSoft : '#fff', color: set ? T.brand : T.text2, fontSize: 12, display: 'flex', alignItems: 'center', gap: 4, cursor: 'pointer',
          }}
        >
          {icon}<span style={{ whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{label}</span>
        </button>
      </PopoverTrigger>
      <PopoverContent align="start" className="p-1 w-64">{children(() => setOpen(false))}</PopoverContent>
    </Popover>
  );
}

const inputStyle = { width: '100%', height: 26, fontSize: 12, border: `1px solid ${T.border}`, borderRadius: 4, padding: '0 8px', outline: 'none', marginBottom: 4 } as const;
const isEmail = (s: string) => /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(s);

/** Me first, then org chart matches; Enter on typed text adds that person. */
export function PersonMenu({ meName, onPick }: { meName: string; onPick: (p: ComposerPerson) => void }) {
  const [q, setQ] = useState('');
  const { data: members } = useOrgchart(true);
  const s = q.trim().toLowerCase();
  const list = useMemo(
    () => (members ?? []).filter((m) => !s || m.name.toLowerCase().includes(s) || m.email.toLowerCase().includes(s)).slice(0, 8),
    [members, s],
  );
  const typed = (): ComposerPerson => (isEmail(q.trim()) ? { name: q.trim().split('@')[0], email: q.trim(), isMe: false } : { name: q.trim(), isMe: false });
  return (
    <>
      <input
        autoFocus
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter' && q.trim()) { e.preventDefault(); onPick(list.length === 1 ? { name: list[0].name, email: list[0].email, isMe: false } : typed()); } }}
        placeholder="Name or email…"
        aria-label="Person"
        style={inputStyle}
      />
      {(!s || 'me'.includes(s) || meName.toLowerCase().includes(s)) && <MenuItem onClick={() => onPick({ name: meName, isMe: true })}>Me</MenuItem>}
      {list.map((m) => (
        <MenuItem key={m.email} onClick={() => onPick({ name: m.name, email: m.email, isMe: false })}>
          <span style={{ fontSize: 13 }}>{m.name}</span> <span style={{ fontSize: 11, color: T.muted }}>{m.email}</span>
        </MenuItem>
      ))}
      {q.trim() && !list.some((m) => m.name.toLowerCase() === s || m.email.toLowerCase() === s) && (
        <MenuItem onClick={() => onPick(typed())}>Add “{q.trim()}”</MenuItem>
      )}
    </>
  );
}

/** Step 1: domain (▸) · step 2: that domain's initiative, or create one. */
export function WhereMenu({ onPick }: { onPick: (area: string, initiative?: ComposerInitiative) => void }) {
  const [domain, setDomain] = useState<string | null>(null);
  const [q, setQ] = useState('');
  const { data: contexts } = useContexts(true);
  const s = q.trim().toLowerCase();
  const initiatives = useMemo(
    () => (contexts ?? []).filter((c) => !s || c.name.toLowerCase().includes(s)).slice(0, 10),
    [contexts, s],
  );
  if (!domain) {
    return (
      <>
        {DOMAIN_NAMES.map((d) => (
          <MenuItem key={d} onClick={() => setDomain(d)}>
            <span style={{ width: 8, height: 8, borderRadius: 4, background: domainOf(d)!.color, flex: 'none' }} />
            <span style={{ flex: 1, fontSize: 13 }}>{d}</span>
            <ChevronRight size={12} color={T.muted} />
          </MenuItem>
        ))}
      </>
    );
  }
  return (
    <>
      <button type="button" onClick={() => { setDomain(null); setQ(''); }} style={{ display: 'flex', alignItems: 'center', gap: 4, border: 'none', background: 'transparent', fontSize: 11, color: T.text2, padding: '2px 4px 6px', cursor: 'pointer' }}>
        <ChevronLeft size={12} /> {domain}
      </button>
      <input
        autoFocus
        value={q}
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => {
          if (e.key !== 'Enter' || !q.trim()) return;
          e.preventDefault();
          const exact = initiatives.find((c) => c.name.toLowerCase() === s);
          onPick(domain, exact ? { id: exact.id, name: exact.name } : { id: null, name: q.trim() });
        }}
        placeholder="Search initiatives…"
        aria-label="Initiative"
        style={inputStyle}
      />
      <MenuItem onClick={() => onPick(domain)}><span style={{ fontSize: 13, color: T.text2 }}>No initiative</span></MenuItem>
      {initiatives.map((c) => (
        <MenuItem key={c.id} onClick={() => onPick(domain, { id: c.id, name: c.name })}><span style={{ fontSize: 13 }}>{c.name}</span></MenuItem>
      ))}
      {q.trim() && !initiatives.some((c) => c.name.toLowerCase() === s) && (
        <MenuItem onClick={() => onPick(domain, { id: null, name: q.trim() })}>Create “{q.trim()}” as a new initiative</MenuItem>
      )}
    </>
  );
}

function whereLabel(area?: string, initiative?: ComposerInitiative): string {
  if (!area) return 'Where';
  const d = domainOf(area)!.short;
  return initiative ? `${d} › ${initiative.name}` : d;
}

export function Composer({ placeholder, personLabel, meName = 'You', dueLabel = 'Due', onCreate }: {
  placeholder: string;
  /** "Owed to" on My commitments, "Who" on Waiting on others. */
  personLabel: string;
  meName?: string;
  /** "Due" on My commitments, "Expected" on Waiting on others. */
  dueLabel?: string;
  onCreate: (v: ComposerValue, openDetail: boolean) => void;
}) {
  const [title, setTitle] = useState('');
  const [area, setArea] = useState<string | undefined>();
  const [initiative, setInitiative] = useState<ComposerInitiative | undefined>();
  const [person, setPerson] = useState<ComposerPerson | undefined>();
  const [due, setDue] = useState<{ label: string; date?: Date } | undefined>();

  const submit = (openDetail: boolean) => {
    const t = title.trim();
    if (!t && !openDetail) return;  // Enter needs a title; "+" / More options may open a blank one
    onCreate({ title: t, area, initiative, person, dueDate: due?.date }, openDetail);
    setTitle(''); setArea(undefined); setInitiative(undefined); setPerson(undefined); setDue(undefined);
  };

  return (
    <div style={{ height: 40, display: 'flex', alignItems: 'center', gap: 8, padding: '0 8px 0 10px', background: '#fff', border: `1px solid ${T.border}`, borderRadius: 10 }}>
      <button type="button" aria-label="New commitment" title="Open a blank commitment in the panel" onClick={() => submit(true)} style={{ width: 22, height: 22, borderRadius: 11, border: 'none', background: 'transparent', color: T.brand, cursor: 'pointer', display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 'none' }}>
        <Plus size={15} strokeWidth={2} />
      </button>
      <input
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        onKeyDown={(e) => { if (e.key === 'Enter') { e.preventDefault(); submit(false); } }}
        placeholder={placeholder}
        aria-label={placeholder}
        style={{ flex: 1, minWidth: 0, border: 'none', outline: 'none', background: 'transparent', fontSize: 14, color: T.navy }}
      />
      <Chip testId="chip-person" icon={<User size={12} strokeWidth={1.75} />} label={person ? (person.isMe ? 'Me' : person.name) : personLabel} set={!!person}>
        {(close) => (
          <>
            <PersonMenu meName={meName} onPick={(p) => { setPerson(p); close(); }} />
            {person && <MenuItem onClick={() => { setPerson(undefined); close(); }}>Clear</MenuItem>}
          </>
        )}
      </Chip>
      <Chip testId="chip-where" icon={<MapPin size={12} strokeWidth={1.75} />} label={whereLabel(area, initiative)} set={!!area}>
        {(close) => (
          <>
            <WhereMenu onPick={(a, i) => { setArea(a); setInitiative(i); close(); }} />
            {area && <MenuItem onClick={() => { setArea(undefined); setInitiative(undefined); close(); }}>Clear</MenuItem>}
          </>
        )}
      </Chip>
      <Chip testId="chip-due" icon={<Calendar size={12} strokeWidth={1.75} />} label={due?.label ?? dueLabel} set={!!due}>
        {(close) => DUE_PRESETS.map(([label, days]) => (
          <MenuItem key={label} active={label === due?.label} onClick={() => { setDue(days == null ? undefined : { label, date: presetDate(days) }); close(); }}>{label}</MenuItem>
        ))}
      </Chip>
      <button
        type="button"
        onClick={() => submit(true)}
        title={title.trim() ? 'Create and open the detail panel' : 'Open a blank commitment in the panel'}
        style={{ height: 24, padding: '0 6px', border: 'none', background: 'transparent', color: title.trim() ? T.brand : T.muted, fontSize: 12, display: 'flex', alignItems: 'center', gap: 2, cursor: 'pointer', flex: 'none' }}
      >
        More options <ArrowUpRight size={12} strokeWidth={1.75} />
      </button>
    </div>
  );
}
