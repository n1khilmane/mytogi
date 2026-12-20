/**
 * WOO panel "Activity" (rollout 06): history + follow-ups from GET /tasks/{id}/awaiting-detail,
 * merged reverse-chronologically. Dot = indigo (you) · amber (them / nudges) · grey (system).
 */
import { useMemo, useState } from 'react';
import { useAwaitingDetail } from '@/hooks/useApi';
import { Caret, Row } from './primitives';
import { C, fmtDate } from './v14';

interface Entry { date: string; text: string; tone: 'you' | 'them' | 'system' }

export function ActivityList({ taskId }: { taskId: string }) {
  const { data, isLoading } = useAwaitingDetail(taskId);
  const [open, setOpen] = useState(true);

  const entries = useMemo<Entry[]>(() => {
    const out: Entry[] = [];
    (data?.history ?? []).forEach((h) => out.push({ date: h.date, text: h.text, tone: h.actor === 'you' ? 'you' : h.actor === 'them' ? 'them' : 'system' }));
    (data?.followUps ?? []).forEach((f) => out.push({
      date: f.date,
      text: f.status === 'sent' ? `Nudged${f.subject ? ` — “${f.subject}”` : ''}` : `Nudge drafted${f.subject ? ` — “${f.subject}”` : ''}`,
      tone: 'them',
    }));
    return out.sort((a, b) => new Date(b.date).getTime() - new Date(a.date).getTime());
  }, [data]);

  const dot = { you: C.indigo, them: C.amberText, system: C.iconDim } as const;

  return (
    <>
      <Row icon={null} title="Activity" wide interactive onClick={() => setOpen((v) => !v)}>
        <span style={{ flex: 1, fontSize: 13, color: C.text3, fontWeight: 500 }}>Activity{entries.length ? ` (${entries.length})` : ''}</span>
        <span style={{ transform: open ? 'none' : 'rotate(-90deg)', display: 'flex' }}><Caret /></span>
      </Row>
      {open && (
        <div style={{ paddingBottom: 4 }}>
          {isLoading && <div style={{ fontSize: 12, color: C.muted2, padding: '3px 12px 3px 15px' }}>Loading…</div>}
          {!isLoading && entries.length === 0 && <div style={{ fontSize: 12, color: C.muted2, padding: '3px 12px 3px 15px' }}>Nothing yet.</div>}
          {entries.map((e, i) => (
            <div key={i} style={{ display: 'flex', alignItems: 'flex-start', gap: 10, padding: '3px 12px 3px 15px' }}>
              <span style={{ width: 6, height: 6, borderRadius: '50%', background: dot[e.tone], marginTop: 6, flex: 'none' }} />
              <span style={{ flex: 1, minWidth: 0, fontSize: 12, lineHeight: 1.45, color: C.text3 }}>{e.text}</span>
              <span style={{ fontSize: 11, color: C.muted2, whiteSpace: 'nowrap', paddingTop: 1 }}>{fmtDate(e.date)}</span>
            </div>
          ))}
        </div>
      )}
    </>
  );
}
