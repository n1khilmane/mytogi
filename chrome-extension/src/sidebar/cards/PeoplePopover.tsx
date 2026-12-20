/**
 * People select for the who-strip, Hand off and Back to me (spec "Who-strip · ▾ =
 * people select (thread participants + team)"). Candidates: you first, then the
 * thread's participants, then the org chart. Picking posts through PATCH /people.
 */
import { useMemo, useState } from 'react';
import type { Me } from './model';
import { usePeopleCandidates } from '../hooks/usePeopleCandidates';
import type { Candidate } from '../hooks/usePeopleCandidates';
import { Avatar } from '../ui/primitives';
import { MenuItem, Popover } from '../ui/Popover';
import { C, initials } from '../ui/tokens';

export function PeoplePopover({
  anchor, threadId, me, title, onPick, onClose, excludeMe,
}: {
  anchor: HTMLElement | null;
  threadId: string | null;
  me: Me | null;
  title: string;
  onPick: (person: { name?: string | null; email?: string | null; isMe?: boolean }) => void;
  onClose: () => void;
  /** Hand off: "you" is not a valid target. */
  excludeMe?: boolean;
}) {
  const { candidates, loading } = usePeopleCandidates(threadId);
  const [q, setQ] = useState('');
  const list = useMemo(() => {
    const all: Candidate[] = [];
    if (me && !excludeMe) all.push({ name: me.name, email: me.email, source: 'me' });
    for (const c of candidates) if (!me || c.email.toLowerCase() !== me.email.toLowerCase()) all.push(c);
    const needle = q.trim().toLowerCase();
    return needle ? all.filter((c) => (c.name + ' ' + c.email).toLowerCase().includes(needle)) : all;
  }, [candidates, me, q, excludeMe]);
  const typedEmail = /^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(q.trim()) ? q.trim() : null;

  return (
    <Popover anchor={anchor} onClose={onClose} width={240} align="right">
      <div style={{ padding: '4px 6px 6px', fontSize: 11, fontWeight: 600, color: C.muted, letterSpacing: '.04em', textTransform: 'uppercase' }}>{title}</div>
      <input
        autoFocus
        value={q}
        placeholder="Name or email…"
        onChange={(e) => setQ(e.target.value)}
        onKeyDown={(e) => { e.stopPropagation(); if (e.key === 'Enter' && typedEmail) { onClose(); onPick({ email: typedEmail }); } }}
        onClick={(e) => e.stopPropagation()}
        style={{ width: '100%', boxSizing: 'border-box', fontSize: 12, padding: '4px 8px', border: `1px solid ${C.border}`, borderRadius: 6, outline: 'none', marginBottom: 4, fontFamily: 'inherit' }}
      />
      <div style={{ maxHeight: 220, overflowY: 'auto' }}>
        {list.map((c) => (
          <MenuItem
            key={`${c.source}-${c.email}`}
            label={c.source === 'me' ? 'You' : c.name || c.email}
            icon={<Avatar initials={c.source === 'me' ? (me?.initials ?? 'ME') : initials(c.name, c.email)} me={c.source === 'me'} size={16} />}
            onClick={() => { onClose(); onPick(c.source === 'me' ? { name: me?.name, email: me?.email, isMe: true } : { name: c.name, email: c.email }); }}
          />
        ))}
        {typedEmail && !list.some((c) => c.email.toLowerCase() === typedEmail.toLowerCase()) && (
          <MenuItem label={`Use ${typedEmail}`} onClick={() => { onClose(); onPick({ email: typedEmail }); }} />
        )}
        {loading && list.length === 0 && <div style={{ padding: '6px 10px', fontSize: 11, color: C.muted2 }}>Loading people…</div>}
        {!loading && list.length === 0 && !typedEmail && <div style={{ padding: '6px 10px', fontSize: 11, color: C.muted2 }}>Type an email</div>}
      </div>
    </Popover>
  );
}
