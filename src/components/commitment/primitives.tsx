/**
 * Panel primitives (rollout 06): the 32px grid row, pill, avatar, action-bar button,
 * placeholder text, caret, divider. Inline styles for the fixed geometry; Tailwind only
 * for hover states.
 */
import { forwardRef } from 'react';
import type { ButtonHTMLAttributes, CSSProperties, MouseEvent, ReactNode } from 'react';
import { C } from './v14';

export function Row({
  icon, title, onClick, children, interactive = !!onClick, wide, style,
}: {
  icon: ReactNode; title: string; onClick?: (e: MouseEvent<HTMLDivElement>) => void;
  children: ReactNode; interactive?: boolean; wide?: boolean; style?: CSSProperties;
}) {
  return (
    <div
      title={title}
      onClick={onClick}
      className={interactive ? 'hover:bg-[#f9fafb]' : undefined}
      style={{
        display: 'flex', alignItems: 'center', gap: wide ? 10 : 8, height: 32, padding: wide ? '0 12px' : '0 8px',
        borderRadius: 4, minWidth: 0, overflow: 'hidden', cursor: interactive ? 'pointer' : 'default', ...style,
      }}
    >
      {icon != null && <span style={{ flex: 'none', display: 'flex' }}>{icon}</span>}
      {children}
    </div>
  );
}

export function Placeholder({ children }: { children: ReactNode }) {
  return <span style={{ fontSize: 13, fontStyle: 'italic', color: C.muted2, whiteSpace: 'nowrap' }}>{children}</span>;
}

export function Caret() {
  return <span style={{ fontSize: 11, lineHeight: 1, color: C.muted2, fontFamily: 'system-ui, sans-serif', flex: 'none' }}>▾</span>;
}

export function Divider({ inset = 12, top = 6, bottom = 6 }: { inset?: number; top?: number; bottom?: number }) {
  return <div style={{ height: 1, background: C.border, margin: `${top}px 12px ${bottom}px ${inset}px` }} />;
}

export function Pill({ icon, label, color, border, title, caret = true }: {
  icon: ReactNode; label: string; color: string; border: string; title?: string; caret?: boolean;
}) {
  return (
    <span title={title} style={{ display: 'flex', alignItems: 'center', gap: 5, height: 24, padding: '0 8px 0 6px', borderRadius: 6, background: '#fff', border: `1px solid ${border}`, flex: 'none', cursor: 'pointer' }}>
      {icon}
      <span style={{ fontSize: 12, fontWeight: 500, color, whiteSpace: 'nowrap' }}>{label}</span>
      {caret && <Caret />}
    </span>
  );
}

export function Avatar({ initials, me, size = 18 }: { initials: string; me: boolean; size?: number }) {
  return (
    <span style={{ width: size, height: size, borderRadius: '50%', background: me ? C.indigo : C.avatarBg, color: me ? '#fff' : C.text3, fontSize: Math.round(size * 0.4), fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center', flex: 'none' }}>
      {initials}
    </span>
  );
}

/** Action-bar button: 28px, 13px/500, ghost. `tone` = text colour family. */
export const ActionBtn = forwardRef<HTMLButtonElement, {
  icon?: ReactNode; label?: string; title?: string; onClick?: (e: MouseEvent<HTMLButtonElement>) => void;
  tone?: 'ghost' | 'green' | 'chip'; style?: CSSProperties;
} & Omit<ButtonHTMLAttributes<HTMLButtonElement>, 'style' | 'title'>>(function ActionBtn(
  { icon, label, title, onClick, tone = 'ghost', disabled, style, ...rest }, ref,
) {
  const color = tone === 'green' ? C.greenText : tone === 'chip' ? C.violet : C.text2;
  return (
    <button
      type="button"
      title={title}
      disabled={disabled}
      className="hover:bg-[#f3f4f6] disabled:opacity-60"
      style={{
        display: 'flex', alignItems: 'center', gap: tone === 'chip' ? 3 : 6, height: tone === 'chip' ? 26 : 28, padding: tone === 'chip' ? '0 8px' : '0 10px',
        borderRadius: 6, fontSize: tone === 'chip' ? 12 : 13, fontWeight: tone === 'chip' ? 600 : 500, color, background: '#fff',
        border: tone === 'chip' ? `1px solid ${C.border}` : 'none', cursor: disabled ? 'default' : 'pointer', whiteSpace: 'nowrap', ...style,
      }}
      {...rest}
      ref={ref}
      onClick={onClick}
    >
      {icon}
      {label}
    </button>
  );
});

/** Popover list item (project / area / people / status menus). */
export function MenuItem({ children, onClick, active, muted }: { children: ReactNode; onClick: () => void; active?: boolean; muted?: boolean }) {
  return (
    <button
      type="button"
      onClick={onClick}
      className="hover:bg-[#f3f4f6]"
      style={{ display: 'flex', alignItems: 'center', gap: 8, width: '100%', textAlign: 'left', padding: '6px 8px', borderRadius: 4, fontSize: 13, color: muted ? C.muted2 : C.text, background: active ? C.violetSoft : 'transparent', border: 'none', cursor: 'pointer' }}
    >
      {children}
    </button>
  );
}

const inputStyle: CSSProperties = { flex: 1, minWidth: 0, height: 24, fontSize: 13, color: C.text, border: `1px solid ${C.border}`, borderRadius: 4, padding: '0 6px', outline: 'none', background: '#fff' };

/** Single-line inline editor: Enter commits, Esc cancels, blur commits. */
export function InlineInput({ value, onChange, onCommit, onCancel, placeholder, style }: {
  value: string; onChange: (v: string) => void; onCommit: () => void; onCancel?: () => void; placeholder?: string; style?: CSSProperties;
}) {
  return (
    <input
      autoFocus
      value={value}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value)}
      onClick={(e) => e.stopPropagation()}
      onBlur={onCommit}
      onKeyDown={(e) => {
        if (e.key === 'Enter') { e.preventDefault(); onCommit(); }
        if (e.key === 'Escape') { e.preventDefault(); onCancel?.(); }
      }}
      style={{ ...inputStyle, ...style }}
    />
  );
}
