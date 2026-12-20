/**
 * People the who-strip can pick from: the open thread's participants (senders +
 * first To) and the user's org chart. Both are fetched lazily on first open and
 * memoised per thread for a minute — the thread call is a live Gmail fetch.
 */
import { useEffect, useState } from 'react';
import { fetchOrgchart, fetchThreadMessages } from '../../lib/api';

export interface Candidate { name: string; email: string; source: 'me' | 'thread' | 'org' }

const TTL_MS = 60_000;
const threadCache = new Map<string, { at: number; people: Candidate[] }>();
let orgCache: { at: number; people: Candidate[] } | null = null;

async function threadPeople(threadId: string): Promise<Candidate[]> {
  const hit = threadCache.get(threadId);
  if (hit && Date.now() - hit.at < TTL_MS) return hit.people;
  const seen = new Map<string, Candidate>();
  try {
    for (const m of await fetchThreadMessages(threadId)) {
      for (const [name, email] of [[m.senderName, m.senderEmail], [m.toName ?? '', m.toEmail ?? '']]) {
        const e = (email || '').trim().toLowerCase();
        if (e && !seen.has(e)) seen.set(e, { name: (name || '').trim(), email: e, source: 'thread' });
      }
    }
  } catch { /* no thread access — org chart still works */ }
  const people = [...seen.values()];
  threadCache.set(threadId, { at: Date.now(), people });
  return people;
}

async function orgPeople(): Promise<Candidate[]> {
  if (orgCache && Date.now() - orgCache.at < TTL_MS) return orgCache.people;
  let people: Candidate[] = [];
  try {
    people = (await fetchOrgchart()).map((m) => ({ name: m.name, email: m.email.toLowerCase(), source: 'org' as const }));
  } catch { /* no org chart uploaded */ }
  orgCache = { at: Date.now(), people };
  return people;
}

export function usePeopleCandidates(threadId: string | null) {
  const [candidates, setCandidates] = useState<Candidate[]>([]);
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    let cancelled = false;
    Promise.all([threadId ? threadPeople(threadId) : Promise.resolve([]), orgPeople()]).then(([t, o]) => {
      if (cancelled) return;
      const seen = new Set(t.map((c) => c.email));
      setCandidates([...t, ...o.filter((c) => !seen.has(c.email))]);
      setLoading(false);
    });
    return () => { cancelled = true; };
  }, [threadId]);
  return { candidates, loading };
}
