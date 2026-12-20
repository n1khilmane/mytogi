/**
 * ReorderWheel — pick where a detected commitment lands in the agenda, then
 * accept it there.
 *
 * A scrollable, drag-to-place list: the whole agenda is shown (full task names),
 * with the current commitment as a highlighted, draggable card. Grab it and drag
 * up/down; a purple drop-line shows exactly where it will land, the surrounding
 * numbers update live, and the list auto-scrolls when you drag near an edge so you
 * can reach any position. Confirm → accept at #K (backend shifts everyone >= K).
 *
 * Built with raw pointer events (no drag lib in the extension) and rendered through
 * getDialogOverlayMount() so it escapes the sidebar list's overflow clip. All rows
 * are absolutely positioned by index so repositioning is a smooth CSS `top`
 * transition rather than reflow, and text selection is fully suppressed while dragging.
 */
import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { X, GripVertical } from 'lucide-react';
import type { AgendaItem } from '../lib/api';
import { getDialogOverlayMount } from '../lib/dialogOverlay';

interface Props {
  agenda: AgendaItem[];
  commitmentTitle: string;
  onConfirm: (position: number) => Promise<void> | void;
  onCancel: () => void;
}

const ROW_H = 54;
const GAP = 6;
const SLOT = ROW_H + GAP;
const PURPLE = '#7C5CFC';
const MAX_LIST_H = 360;

export function ReorderWheel({ agenda, commitmentTitle, onConfirm, onCancel }: Props) {
  const total = agenda.length;
  const [k, setK] = useState(1); // 1-based insertion position (1..total+1)
  const [dragging, setDragging] = useState(false);
  const [floatY, setFloatY] = useState(0); // fixed-position top of the floating card while dragging
  const [submitting, setSubmitting] = useState(false);

  const listRef = useRef<HTMLDivElement>(null);
  const grabOffset = useRef(0); // where inside the card the finger grabbed
  const listRect = useRef<DOMRect | null>(null);
  const lastClientY = useRef(0);
  const autoVel = useRef(0); // auto-scroll velocity px/frame
  const rafId = useRef<number | null>(null);

  const contentH = (total + 1) * SLOT;

  // Insertion gap (0..total) under a given viewport Y.
  function gapFromClientY(clientY: number): number {
    const el = listRef.current;
    if (!el) return k - 1;
    const rect = el.getBoundingClientRect();
    const y = clientY - rect.top + el.scrollTop;
    return Math.max(0, Math.min(total, Math.round(y / SLOT)));
  }

  function startDrag(e: React.PointerEvent) {
    e.preventDefault();
    const row = (e.currentTarget as HTMLElement).closest('[data-current-row]') as HTMLElement | null;
    const rect = (row ?? (e.currentTarget as HTMLElement)).getBoundingClientRect();
    grabOffset.current = e.clientY - rect.top;
    listRect.current = listRef.current?.getBoundingClientRect() ?? null;
    lastClientY.current = e.clientY;
    setFloatY(rect.top);
    setDragging(true);
  }

  // Pointer move / up while dragging.
  useEffect(() => {
    if (!dragging) return;
    function move(e: PointerEvent) {
      e.preventDefault();
      lastClientY.current = e.clientY;
      setFloatY(e.clientY - grabOffset.current);
      setK(gapFromClientY(e.clientY) + 1);
      const el = listRef.current;
      if (el) {
        const rect = el.getBoundingClientRect();
        const EDGE = 48;
        if (e.clientY < rect.top + EDGE) autoVel.current = -Math.min(16, (rect.top + EDGE - e.clientY) / 3);
        else if (e.clientY > rect.bottom - EDGE) autoVel.current = Math.min(16, (e.clientY - (rect.bottom - EDGE)) / 3);
        else autoVel.current = 0;
      }
    }
    function up() { setDragging(false); autoVel.current = 0; }
    window.addEventListener('pointermove', move, { passive: false });
    window.addEventListener('pointerup', up);
    return () => {
      window.removeEventListener('pointermove', move);
      window.removeEventListener('pointerup', up);
    };
  }, [dragging, total]);

  // Auto-scroll loop while dragging near an edge; re-derive K as the list scrolls.
  useEffect(() => {
    if (!dragging) return;
    const tick = () => {
      const el = listRef.current;
      if (el && autoVel.current !== 0) {
        const before = el.scrollTop;
        el.scrollTop = Math.max(0, Math.min(el.scrollHeight - el.clientHeight, el.scrollTop + autoVel.current));
        if (el.scrollTop !== before) setK(gapFromClientY(lastClientY.current) + 1);
      }
      rafId.current = requestAnimationFrame(tick);
    };
    rafId.current = requestAnimationFrame(tick);
    return () => { if (rafId.current) cancelAnimationFrame(rafId.current); };
  }, [dragging]);

  async function handleConfirm() {
    if (submitting) return;
    setSubmitting(true);
    try { await onConfirm(k); } finally { setSubmitting(false); }
  }

  // Preview index (0-based slot) for each agenda item given the current insertion K.
  const currentSlot = k - 1;
  const previewIndexOf = (agendaIdx: number) => (agendaIdx < currentSlot ? agendaIdx : agendaIdx + 1);

  const row = (label: string, num: number, current: boolean, key: string) => (
    <div
      key={key}
      data-current-row={current ? '' : undefined}
      onPointerDown={current ? startDrag : undefined}
      style={{
        height: ROW_H, display: 'flex', alignItems: 'center', gap: 10,
        padding: '0 10px', boxSizing: 'border-box', borderRadius: 10,
        background: current ? 'rgba(124,92,252,0.06)' : 'white',
        border: current ? `2px solid ${PURPLE}` : '1px solid #eef0f4',
        boxShadow: current ? '0 4px 14px rgba(124,92,252,0.28)' : '0 1px 2px rgba(0,0,0,0.04)',
        cursor: current ? (dragging ? 'grabbing' : 'grab') : 'default',
        touchAction: current ? 'none' : undefined,
        zIndex: current ? 3 : 1,
        transition: dragging ? 'none' : 'top 160ms cubic-bezier(0.2,0.8,0.2,1)',
        userSelect: 'none',
      }}
    >
      <span
        style={{
          flexShrink: 0, width: current ? 30 : 26, height: current ? 30 : 26, borderRadius: '50%',
          display: 'flex', alignItems: 'center', justifyContent: 'center',
          fontSize: current ? 13 : 11, fontWeight: 700, fontVariantNumeric: 'tabular-nums',
          color: current ? 'white' : '#64748b',
          background: current ? PURPLE : '#f1f5f9', border: current ? 'none' : '1px solid #e5e7eb',
        }}
      >
        {num}
      </span>
      <span
        style={{
          flex: 1, minWidth: 0, fontSize: current ? 13.5 : 12.5,
          fontWeight: current ? 600 : 400, color: current ? '#111' : '#475569',
          lineHeight: 1.25, display: '-webkit-box', WebkitLineClamp: 2, WebkitBoxOrient: 'vertical',
          overflow: 'hidden', wordBreak: 'break-word',
        }}
      >
        {label}
      </span>
      {current && <GripVertical style={{ width: 16, height: 16, color: PURPLE, flexShrink: 0 }} />}
    </div>
  );

  const overlay = (
    <div
      style={{
        position: 'fixed', inset: 0, background: 'rgba(0,0,0,0.35)',
        display: 'flex', alignItems: 'center', justifyContent: 'center',
        zIndex: 10000, pointerEvents: 'auto', userSelect: 'none', WebkitUserSelect: 'none',
      }}
    >
      <div
        onClick={(e) => e.stopPropagation()}
        style={{ width: 360, maxWidth: '94%', background: 'white', borderRadius: 12, boxShadow: '0 10px 30px rgba(0,0,0,0.25)', padding: 16 }}
      >
        <div style={{ display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 8, marginBottom: 4 }}>
          <div>
            <p style={{ margin: 0, fontSize: 13, fontWeight: 600, color: '#111' }}>Where in your agenda?</p>
            <p style={{ margin: '2px 0 0 0', fontSize: 11, color: '#6b7280' }}>
              Drag the highlighted card. It will become <strong style={{ color: PURPLE }}>#{k}</strong>.
            </p>
          </div>
          <button onClick={onCancel} style={{ background: 'none', border: 'none', padding: 2, cursor: 'pointer', color: '#9ca3af', display: 'flex' }}>
            <X style={{ width: 16, height: 16 }} />
          </button>
        </div>

        {/* Scrollable agenda. Rows are absolutely positioned by slot so they glide
            to their new spot as K changes, and the list scrolls to reach any position. */}
        <div
          ref={listRef}
          style={{ position: 'relative', maxHeight: MAX_LIST_H, overflowY: 'auto', overflowX: 'hidden', margin: '10px 0', padding: '2px 0' }}
        >
          <div style={{ position: 'relative', height: contentH }}>
            {/* Drop indicator line at the target gap (only while dragging) */}
            {dragging && (
              <div
                style={{
                  position: 'absolute', left: 2, right: 2, top: currentSlot * SLOT - GAP / 2, height: 3,
                  background: PURPLE, borderRadius: 2, boxShadow: `0 0 0 3px rgba(124,92,252,0.18)`, zIndex: 2,
                }}
              />
            )}
            {/* Existing agenda items */}
            {agenda.map((item, i) => {
              const pIdx = previewIndexOf(i);
              return (
                <div key={item.id} style={{ position: 'absolute', left: 0, right: 0, top: pIdx * SLOT, transition: dragging ? 'top 160ms cubic-bezier(0.2,0.8,0.2,1)' : 'top 160ms cubic-bezier(0.2,0.8,0.2,1)' }}>
                  {row(item.title, pIdx + 1, false, `item-${item.id}`)}
                </div>
              );
            })}
            {/* The current commitment: inline at its slot, or floating while dragging */}
            {!dragging && (
              <div style={{ position: 'absolute', left: 0, right: 0, top: currentSlot * SLOT, transition: 'top 160ms cubic-bezier(0.2,0.8,0.2,1)' }}>
                {row(commitmentTitle, k, true, 'current-inline')}
              </div>
            )}
          </div>
        </div>

        {/* Floating drag clone (fixed to the viewport, follows the finger) */}
        {dragging && listRect.current && (
          <div style={{ position: 'fixed', top: floatY, left: listRect.current.left + 2, width: listRect.current.width - 4, pointerEvents: 'none', zIndex: 10001 }}>
            <div style={{ position: 'relative', height: ROW_H }}>
              {row(commitmentTitle, k, true, 'current-float')}
            </div>
          </div>
        )}

        <div style={{ display: 'flex', gap: 8, justifyContent: 'flex-end', marginTop: 4 }}>
          <button onClick={onCancel} disabled={submitting} style={{ background: 'none', border: '1px solid #e5e7eb', color: '#6b7280', padding: '6px 12px', borderRadius: 6, fontSize: 12, cursor: submitting ? 'not-allowed' : 'pointer' }}>
            Cancel
          </button>
          <button onClick={handleConfirm} disabled={submitting} style={{ background: PURPLE, color: 'white', border: 'none', padding: '6px 14px', borderRadius: 6, fontSize: 12, fontWeight: 600, cursor: submitting ? 'not-allowed' : 'pointer' }}>
            Accept as #{k}
          </button>
        </div>
      </div>
    </div>
  );

  const mount = getDialogOverlayMount();
  return mount ? createPortal(overlay, mount) : overlay;
}
