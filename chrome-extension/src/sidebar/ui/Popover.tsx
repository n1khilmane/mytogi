/**
 * Anchored popover, portaled into the viewport overlay host so Gmail's transformed
 * <body> cannot mis-anchor it (the old InlineDatePicker / OwnershipInfo were not
 * portaled and could clip or drift). Positioned from the anchor's rect at open time;
 * closes on Esc or a click outside.
 */
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import type { CSSProperties, ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { getDialogOverlayMount } from '../../lib/dialogOverlay';
import { C, FONT, R } from './tokens';

export function Popover({
  anchor, onClose, children, align = 'left', width, style,
}: {
  anchor: HTMLElement | null;
  onClose: () => void;
  children: ReactNode;
  align?: 'left' | 'right';
  width?: number;
  style?: CSSProperties;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ top: number; left: number } | null>(null);

  useLayoutEffect(() => {
    if (!anchor) return;
    const r = anchor.getBoundingClientRect();
    const w = ref.current?.offsetWidth ?? width ?? 200;
    const h = ref.current?.offsetHeight ?? 0;
    let left = align === 'right' ? r.right - w : r.left;
    left = Math.max(8, Math.min(left, window.innerWidth - w - 8));
    let top = r.bottom + 4;
    if (h && top + h > window.innerHeight - 8) top = Math.max(8, r.top - h - 4);
    setPos({ top, left });
    ref.current?.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
  }, [anchor, align, width]);

  useEffect(() => {
    function onKey(e: KeyboardEvent) {
      if (e.key === 'Escape') { e.stopPropagation(); onClose(); }
    }
    document.addEventListener('keydown', onKey, true);
    return () => document.removeEventListener('keydown', onKey, true);
  }, [onClose]);

  const mount = getDialogOverlayMount() ?? document.body;
  return createPortal(
    <div
      onMouseDown={onClose}
      style={{ position: 'fixed', inset: 0, pointerEvents: 'auto', zIndex: 10000 }}
    >
      <div
        ref={ref}
        onMouseDown={(e) => e.stopPropagation()}
        onClick={(e) => e.stopPropagation()}
        style={{
          position: 'fixed', top: pos?.top ?? -9999, left: pos?.left ?? -9999, width,
          background: C.white, border: `1px solid ${C.border}`, borderRadius: R.card,
          boxShadow: '0 4px 12px rgba(15,23,41,.10)', padding: 4, fontFamily: FONT, fontSize: 12, color: C.text,
          visibility: pos ? 'visible' : 'hidden', ...style,
        }}
      >
        {children}
      </div>
    </div>,
    mount
  );
}

/** Menu item for popovers (dismiss reasons, complete ▾, status menus). */
export function MenuItem({
  label, onClick, muted, icon, selected,
}: { label: string; onClick: () => void; muted?: boolean; icon?: ReactNode; selected?: boolean }) {
  const [hover, setHover] = useState(false);
  return (
    <div
      role="menuitem" tabIndex={0}
      onClick={onClick}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onClick(); } }}
      onMouseEnter={() => setHover(true)}
      onMouseLeave={() => setHover(false)}
      style={{
        display: 'flex', alignItems: 'center', gap: 8, height: 28, padding: '0 10px', borderRadius: R.chip,
        fontSize: 12, color: muted ? C.muted2 : C.text, background: hover || selected ? C.hoverStrong : 'transparent',
        cursor: 'pointer', whiteSpace: 'nowrap',
      }}
    >
      {icon}
      <span style={{ flex: 1 }}>{label}</span>
      {selected && <span style={{ color: C.violet, fontSize: 11 }}>✓</span>}
    </div>
  );
}
