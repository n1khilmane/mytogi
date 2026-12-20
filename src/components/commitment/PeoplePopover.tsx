/**
 * People select for the who-strip and the Hand off / Back to me actions (rollout 06).
 * Candidates: you · the card's current people · the awaiting party · org-chart members
 * (GET /api/orgchart; 404 = no chart). Picking posts PATCH /commitments/{id}/people
 * through the caller.
 */
import { useMemo, useState, type ReactNode } from 'react';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { useOrgchart } from '@/hooks/useApi';
import type { PersonInput } from '@/lib/api';
import { Avatar, MenuItem } from './primitives';
import { C, initials, type Person } from './v14';

interface Candidate { name: string; email?: string | null; isMe: boolean }

export function PeoplePopover({
  children, title, me, extra, exclude, onPick, open, onOpenChange, align = 'end',
}: {
  children: ReactNode;
  title: string;
  me: Person;
  /** People already on the card (holder/owner/awaiting party) — listed after you. */
  extra: Person[];
  /** Hide this person (e.g. the current holder when picking a new one). */
  exclude?: Person | null;
  onPick: (p: PersonInput & { isMe: boolean }) => void;
  open?: boolean;
  onOpenChange?: (o: boolean) => void;
  align?: 'start' | 'end';
}) {
  const [internalOpen, setInternalOpen] = useState(false);
  const isOpen = open ?? internalOpen;
  const setOpen = onOpenChange ?? setInternalOpen;
  const [q, setQ] = useState('');
  const { data: members } = useOrgchart(isOpen);

  const list = useMemo(() => {
    const seen = new Set<string>();
    const out: Candidate[] = [];
    const push = (c: Candidate) => {
      const key = (c.email || c.name).toLowerCase();
      if (!key || seen.has(key)) return;
      seen.add(key);
      out.push(c);
    };
    push({ name: me.name, email: me.email, isMe: true });
    extra.filter((p) => !p.isMe).forEach((p) => push({ name: p.name, email: p.email, isMe: false }));
    (members ?? []).forEach((m) => push({ name: m.name, email: m.email, isMe: false }));
    const needle = q.trim().toLowerCase();
    return out.filter((c) => {
      if (exclude && ((exclude.email && c.email && exclude.email.toLowerCase() === c.email.toLowerCase()) || (!exclude.email && exclude.name === c.name))) return false;
      return !needle || c.name.toLowerCase().includes(needle) || (c.email ?? '').toLowerCase().includes(needle);
    });
  }, [me, extra, members, q, exclude]);

  const typedEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(q.trim()) ? q.trim() : null;

  return (
    <Popover open={isOpen} onOpenChange={(o) => { setOpen(o); if (!o) setQ(''); }}>
      <PopoverTrigger asChild>{children}</PopoverTrigger>
      <PopoverContent align={align} className="p-1 w-64" onOpenAutoFocus={(e) => e.preventDefault()}>
        <div style={{ fontSize: 11, fontWeight: 600, color: C.muted, letterSpacing: '.05em', textTransform: 'uppercase', padding: '4px 8px' }}>{title}</div>
        <input
          autoFocus
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder="Search or type an email…"
          style={{ width: '100%', height: 26, fontSize: 12, border: `1px solid ${C.border}`, borderRadius: 4, padding: '0 8px', margin: '2px 0 4px', outline: 'none' }}
          onKeyDown={(e) => { if (e.key === 'Enter' && typedEmail) { onPick({ email: typedEmail, name: typedEmail.split('@')[0], isMe: false }); setOpen(false); } }}
        />
        <div style={{ maxHeight: 220, overflowY: 'auto' }}>
          {list.map((c) => (
            <MenuItem key={(c.email || c.name).toLowerCase()} onClick={() => { onPick({ name: c.name, email: c.email ?? null, isMe: c.isMe }); setOpen(false); }}>
              <Avatar initials={c.isMe ? me.initials : initials(c.name, c.email)} me={c.isMe} size={20} />
              <span style={{ minWidth: 0, flex: 1, overflow: 'hidden' }}>
                <span style={{ display: 'block', fontSize: 13, color: C.text, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{c.isMe ? 'You' : c.name}</span>
                {c.email && <span style={{ display: 'block', fontSize: 11, color: C.muted2, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{c.email}</span>}
              </span>
            </MenuItem>
          ))}
          {typedEmail && !list.some((c) => (c.email ?? '').toLowerCase() === typedEmail.toLowerCase()) && (
            <MenuItem onClick={() => { onPick({ email: typedEmail, name: typedEmail.split('@')[0], isMe: false }); setOpen(false); }}>
              <Avatar initials={initials(null, typedEmail)} me={false} size={20} />
              <span style={{ fontSize: 13, color: C.text }}>Use “{typedEmail}”</span>
            </MenuItem>
          )}
          {list.length === 0 && !typedEmail && <div style={{ fontSize: 12, color: C.muted2, padding: '6px 8px' }}>No one found — type an email.</div>}
        </div>
      </PopoverContent>
    </Popover>
  );
}
