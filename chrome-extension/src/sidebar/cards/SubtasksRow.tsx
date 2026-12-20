/**
 * "▸ Subtasks (n) · + Add" (spec "Panel extras · Subtasks"): the linked Task's
 * children. Collapsed by default; the disclosure only matters when n > 0.
 * Completing every child does not auto-complete the parent.
 */
import { useState } from 'react';
import { ChevronRight } from 'lucide-react';
import type { SubtaskRef } from '../../lib/api';
import { createSubtask, toggleTaskComplete } from '../../lib/api';
import { Divider, Input } from '../ui/primitives';
import { C } from '../ui/tokens';

export function SubtasksRow({ taskId, initial }: { taskId: string; initial: SubtaskRef[] }) {
  const [items, setItems] = useState<SubtaskRef[]>(initial);
  const [open, setOpen] = useState(false);
  const [adding, setAdding] = useState(false);
  const [draft, setDraft] = useState('');

  const add = async () => {
    const title = draft.trim();
    setAdding(false); setDraft('');
    if (!title) return;
    try {
      const r = await createSubtask(taskId, title);
      setItems((prev) => [...prev, { id: r.id, title, completed: false }]);
      setOpen(true);
    } catch (e) { console.error('[togi] add subtask failed', e); }
  };
  const toggle = async (s: SubtaskRef) => {
    setItems((prev) => prev.map((x) => (x.id === s.id ? { ...x, completed: !x.completed } : x)));
    try { await toggleTaskComplete(s.id); } catch (e) { console.error('[togi] toggle subtask failed', e); }
  };

  return (
    <>
      <Divider margin="4px 12px 2px" />
      <div title="Subtasks — break this commitment down" style={{ display: 'flex', alignItems: 'center', gap: 8, height: 26, padding: '0 12px' }}>
        <span onClick={() => items.length && setOpen((v) => !v)} style={{ display: 'flex', alignItems: 'center', gap: 6, cursor: items.length ? 'pointer' : 'default' }}>
          {items.length > 0 && <ChevronRight size={12} color={C.muted2} style={{ transform: open ? 'rotate(90deg)' : 'none', transition: 'transform .12s' }} />}
          <span style={{ fontSize: 12, fontWeight: 500, color: C.text2, whiteSpace: 'nowrap' }}>Subtasks ({items.length})</span>
        </span>
        <span onClick={() => { setAdding(true); setOpen(true); }} title="Add a subtask" style={{ marginLeft: 'auto', fontSize: 11, color: C.violet, cursor: 'pointer', flex: 'none' }}>+ Add</span>
      </div>
      {open && items.map((s) => (
        <div key={s.id} onClick={() => toggle(s)} style={{ display: 'flex', alignItems: 'flex-start', gap: 8, fontSize: 12, color: s.completed ? C.muted2 : C.text, padding: '2px 12px 2px 30px', cursor: 'pointer', textDecoration: s.completed ? 'line-through' : 'none' }}>
          <span style={{ width: 12, height: 12, borderRadius: '50%', border: `1.5px solid ${s.completed ? C.green : C.iconDim}`, background: s.completed ? C.green : 'transparent', flex: 'none', marginTop: 2 }} />
          <span style={{ whiteSpace: 'normal', wordBreak: 'break-word' }}>{s.title}</span>
        </div>
      ))}
      {adding && (
        <div style={{ display: 'flex', padding: '2px 12px 4px 30px' }}>
          <Input value={draft} onChange={setDraft} onCommit={add} onCancel={() => { setAdding(false); setDraft(''); }} placeholder="Subtask…" />
        </div>
      )}
    </>
  );
}
