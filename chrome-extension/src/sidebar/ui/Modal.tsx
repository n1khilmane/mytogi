/**
 * The one modal shell (rollout 06 P8). Portals into the viewport overlay host (Gmail
 * transforms <body>, so a fixed backdrop inside it would mis-centre), dims the page,
 * and renders title / subtitle / ✕ + the dialog's own body and footer. Esc closes by
 * default; dialogs with their own rule (the reason dialog refuses Esc once something
 * is typed) pass closeOnEsc={false}.
 */
import { useEffect, useRef } from 'react';
import type { CSSProperties, ReactNode } from 'react';
import { createPortal } from 'react-dom';
import { X } from 'lucide-react';
import { getDialogOverlayMount } from '../../lib/dialogOverlay';
import { C, FONT } from './tokens';
import { useHover } from './useHover';

export function Modal({
  title, subtitle, onClose, closeOnBackdrop = true, closeOnEsc = true, width = 320, scroll, children, footer, bodyStyle,
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  onClose: () => void;
  /** Off for dialogs where an accidental click must not discard typed input. */
  closeOnBackdrop?: boolean;
  /** Built-in document-level Esc → onClose. Off when the dialog owns its Esc rule. */
  closeOnEsc?: boolean;
  width?: number;
  /** Body scrolls inside a capped panel (long lists / forms). */
  scroll?: boolean;
  children: ReactNode;
  footer?: ReactNode;
  bodyStyle?: CSSProperties;
}) {
  const panelRef = useRef<HTMLDivElement>(null);
  // Initial focus: only when nothing inside the dialog took it already (inputs with
  // autoFocus focus during commit, before this effect). ShadowRoot.activeElement, not
  // document.activeElement, which only sees the shadow host.
  useEffect(() => {
    const el = panelRef.current;
    if (!el) return;
    const root = el.getRootNode() as Document | ShadowRoot;
    const active = root.activeElement;
    if (!active || !el.contains(active)) el.focus();
  }, []);
  useEffect(() => {
    if (!closeOnEsc) return;
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose(); };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [closeOnEsc, onClose]);
  const overlay = (
    <div
      onClick={closeOnBackdrop ? onClose : undefined}
      style={{
        position: 'fixed', inset: 0, background: 'rgba(15,23,41,.45)',
        display: 'flex', alignItems: 'center', justifyContent: 'center', zIndex: 10000, pointerEvents: 'auto',
        fontFamily: FONT,
      }}
    >
      <div
        ref={panelRef} role="dialog" aria-modal="true" tabIndex={-1}
        onClick={(e) => e.stopPropagation()}
        style={{
          outline: 'none', width, maxWidth: '92%', maxHeight: scroll ? '90vh' : undefined,
          display: 'flex', flexDirection: 'column',
          background: C.white, borderRadius: 12, boxShadow: '0 12px 32px rgba(15,23,41,.16)',
          color: C.text, fontSize: 14, lineHeight: 1.5,
        }}
      >
        <div style={{ flexShrink: 0, display: 'flex', alignItems: 'flex-start', justifyContent: 'space-between', gap: 8, padding: '16px 16px 0' }}>
          <div style={{ minWidth: 0 }}>
            <p style={{ margin: 0, fontSize: 13, fontWeight: 600, color: C.text }}>{title}</p>
            {subtitle && <p style={{ margin: '2px 0 0 0', fontSize: 11, color: C.muted, lineHeight: 1.4 }}>{subtitle}</p>}
          </div>
          <button onClick={onClose} title="Close" style={{ background: 'none', border: 'none', padding: 2, cursor: 'pointer', color: C.muted2, display: 'flex', flex: 'none' }}>
            <X style={{ width: 16, height: 16 }} />
          </button>
        </div>
        <div style={{ flex: 1, minHeight: 0, overflowY: scroll ? 'auto' : 'visible', padding: '0 16px', ...bodyStyle }}>
          {children}
        </div>
        {footer && (
          <div style={{ flexShrink: 0, display: 'flex', gap: 8, justifyContent: 'flex-end', padding: '12px 16px 16px' }}>
            {footer}
          </div>
        )}
      </div>
    </div>
  );
  const mount = getDialogOverlayMount();
  return mount ? createPortal(overlay, mount) : overlay;
}

/** Footer button: primary = violet, ghost = outlined, green = confirm-complete. */
export function DialogButton({
  children, onClick, disabled, tone = 'ghost', title,
}: { children: ReactNode; onClick?: () => void; disabled?: boolean; tone?: 'primary' | 'ghost' | 'green'; title?: string }) {
  const [hover, hp] = useHover();
  const styles: Record<string, CSSProperties> = {
    primary: { background: disabled ? C.violet300 : hover ? C.violetHover : C.violet, color: C.white, border: 'none' },
    green: { background: disabled ? '#a7f3d0' : hover ? '#15803d' : C.green, color: C.white, border: 'none' },
    ghost: { background: hover ? C.hoverStrong : 'none', color: C.muted, border: `1px solid ${C.border}` },
  };
  return (
    <button
      type="button"
      title={title}
      onClick={onClick}
      disabled={disabled}
      {...hp}
      style={{
        display: 'inline-flex', alignItems: 'center', gap: 6, padding: '6px 14px', borderRadius: 6, fontSize: 12, fontWeight: 500,
        cursor: disabled ? 'not-allowed' : 'pointer', opacity: disabled ? 0.7 : 1, fontFamily: 'inherit', ...styles[tone],
      }}
    >
      {children}
    </button>
  );
}
