/**
 * Inline-style primitives for the v14 cards (rollout 06). Deliberately tiny: a
 * handful of shapes the spec repeats, nothing more. Hover is state-driven because
 * inline styles cannot express :hover inside the Shadow DOM.
 */
import type { CSSProperties, ReactNode, MouseEvent, KeyboardEvent } from 'react';
import { C, R, SHADOW } from './tokens';
import { useHover } from './useHover';

/** ▾ glyph the spec uses for every select affordance. */
export function Caret({ color = C.muted2 }: { color?: string }) {
  return <span style={{ fontSize: 11, lineHeight: 1, color, fontFamily: 'system-ui, sans-serif', flex: 'none' }}>▾</span>;
}

export function Divider({ margin = '2px 12px 4px' }: { margin?: string }) {
  return <div style={{ height: 1, background: C.border, margin }} />;
}

/** Card frame. Suggested = dashed violet, no bar. Accepted = solid + 3px urgency bar.
 *  Completed = green tint, no bar. */
export function Card({
  variant, bar, children, style, onKeyDown, tabIndex,
}: {
  variant: 'suggested' | 'accepted' | 'completed';
  /** Urgency bar colour (accepted only). */
  bar?: string | null;
  children: ReactNode;
  style?: CSSProperties;
  onKeyDown?: (e: KeyboardEvent<HTMLDivElement>) => void;
  tabIndex?: number;
}) {
  const frame: CSSProperties =
    variant === 'suggested'
      ? { background: C.white, border: `1px dashed ${C.violetDash}` }
      : variant === 'completed'
        ? { background: C.greenFill, border: `1px solid ${C.greenBorder}` }
        : { background: C.white, border: `1px solid ${C.border}` };
  return (
    <div
      tabIndex={tabIndex}
      onKeyDown={onKeyDown}
      style={{
        position: 'relative', width: '100%', borderRadius: R.card, boxShadow: SHADOW,
        display: 'flex', flexDirection: 'column', outline: 'none', ...frame, ...style,
      }}
    >
      {variant === 'accepted' && bar && (
        <div style={{ position: 'absolute', left: -1, top: -1, bottom: -1, width: 3, borderRadius: '8px 0 0 8px', background: bar }} />
      )}
      {children}
    </div>
  );
}

/** Enter / Space activate a span-as-button. */
function onActivate(fn: () => void) {
  return (e: KeyboardEvent<HTMLElement>) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); fn(); } };
}

/** Stage pill (header left): icon + label, outlined in its own colour. */
export function Pill({
  icon, label, color, border, onClick, title, caret, size = 22,
}: {
  icon?: ReactNode; label: string; color: string; border: string;
  onClick?: () => void; title?: string; caret?: boolean; size?: number;
}) {
  return (
    <span
      title={title}
      onClick={onClick}
      {...(onClick ? { role: 'button', tabIndex: 0, onKeyDown: onActivate(onClick) } : {})}
      style={{
        display: 'flex', alignItems: 'center', gap: 4, height: size, padding: '0 7px 0 5px',
        borderRadius: R.chip, background: C.white, border: `1px solid ${border}`, flex: 'none',
        cursor: onClick ? 'pointer' : 'default',
      }}
    >
      {icon}
      <span style={{ fontSize: 11, fontWeight: 500, color, whiteSpace: 'nowrap' }}>{label}</span>
      {caret && <Caret />}
    </span>
  );
}

/** Initials avatar. Indigo = the current user. */
export function Avatar({ initials, me, size = 18 }: { initials: string; me?: boolean; size?: number }) {
  return (
    <span
      style={{
        width: size, height: size, borderRadius: '50%', flex: 'none',
        background: me ? C.indigo : C.avatarBg, color: me ? C.white : C.text3,
        fontSize: 7, fontWeight: 600, display: 'flex', alignItems: 'center', justifyContent: 'center',
      }}
    >
      {initials}
    </span>
  );
}

/** Context-grid row: icon + content, 26px, hover tint when interactive. */
export function Row({
  icon, title, onClick, children, style, interactive = !!onClick,
}: {
  icon: ReactNode; title?: string; onClick?: (e: MouseEvent<HTMLDivElement>) => void;
  children: ReactNode; style?: CSSProperties; interactive?: boolean;
}) {
  const [hover, hp] = useHover();
  return (
    <div
      title={title}
      onClick={onClick}
      {...(interactive ? hp : {})}
      style={{
        display: 'flex', alignItems: 'center', gap: 6, height: 26, padding: '0 6px', borderRadius: R.row,
        minWidth: 0, overflow: 'hidden', cursor: interactive ? 'pointer' : 'default',
        background: interactive && hover ? C.hover : 'transparent', ...style,
      }}
    >
      {icon}
      {children}
    </div>
  );
}

/** Italic grey placeholder ("Add link", "Nudge…"). */
export function Placeholder({ children }: { children: ReactNode }) {
  return <span style={{ fontSize: 12, fontStyle: 'italic', color: C.muted2, whiteSpace: 'nowrap' }}>{children}</span>;
}

/** Action-bar button. ghost = grey text, primary = filled violet, green = complete. */
export function Btn({
  icon, label, onClick, tone = 'ghost', title, disabled, style, caret,
}: {
  icon?: ReactNode; label?: string; onClick?: (e: MouseEvent<HTMLSpanElement>) => void;
  tone?: 'ghost' | 'muted' | 'primary' | 'green' | 'outline'; title?: string; disabled?: boolean;
  style?: CSSProperties; caret?: boolean;
}) {
  const [hover, hp] = useHover();
  const tones: Record<string, CSSProperties> = {
    ghost: { color: C.text2, background: hover ? C.hoverStrong : 'transparent' },
    muted: { color: C.muted2, background: hover ? C.hoverStrong : 'transparent' },
    green: { color: C.greenText, background: hover ? C.hoverStrong : 'transparent' },
    primary: { color: C.white, background: hover ? C.violetHover : C.violet },
    outline: { color: C.text3, background: hover ? C.hoverStrong : C.white, border: `1px solid ${C.border}`, height: 22, fontSize: 11 },
  };
  return (
    <span
      role="button"
      tabIndex={disabled ? -1 : 0}
      onKeyDown={(e) => { if (!disabled && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); (e.currentTarget as HTMLElement).click(); } }}
      title={title}
      onClick={disabled ? undefined : onClick}
      {...hp}
      style={{
        display: 'flex', alignItems: 'center', gap: 5, height: 26, padding: label ? '0 8px' : '0 6px',
        borderRadius: R.chip, fontSize: 12, fontWeight: 500, cursor: disabled ? 'not-allowed' : 'pointer',
        whiteSpace: 'nowrap', opacity: disabled ? 0.5 : 1, userSelect: 'none', ...tones[tone], ...style,
      }}
    >
      {icon}
      {label}
      {caret && <Caret color={tone === 'primary' ? C.white : C.muted2} />}
    </span>
  );
}

/** One-line inset hanging under a card (accept tray, "#3 of 5" tray). */
export function Tray({ children, dashed, style }: { children: ReactNode; dashed?: boolean; style?: CSSProperties }) {
  return (
    <div
      style={{
        margin: '0 10px', boxSizing: 'border-box', padding: '6px 10px', background: C.white,
        border: `1px ${dashed ? 'dashed' : 'solid'} ${dashed ? C.violetDash : C.border}`, borderTop: 'none',
        // ~250px of content width in Gmail's panel: "#10 of 12 · Pin as #1 · Choose position…" wraps rather than overflows.
        borderRadius: '0 0 8px 8px', display: 'flex', flexWrap: 'wrap', alignItems: 'center', gap: 6, rowGap: 4, fontSize: 11, color: C.muted2, ...style,
      }}
    >
      {children}
    </div>
  );
}

/** Text input that keeps Gmail's keyboard shortcuts out and matches the row type. */
export function Input({
  value, onChange, onCommit, onCancel, placeholder, autoFocus = true, style, type = 'text',
}: {
  value: string; onChange: (v: string) => void; onCommit: () => void; onCancel?: () => void;
  placeholder?: string; autoFocus?: boolean; style?: CSSProperties; type?: string;
}) {
  return (
    <input
      type={type}
      autoFocus={autoFocus}
      value={value}
      placeholder={placeholder}
      onChange={(e) => onChange(e.target.value)}
      onBlur={onCommit}
      onKeyDown={(e) => {
        e.stopPropagation();
        if (e.key === 'Enter') (e.currentTarget as HTMLInputElement).blur();
        if (e.key === 'Escape') { onCancel?.(); (e.currentTarget as HTMLInputElement).blur(); }
      }}
      onClick={(e) => e.stopPropagation()}
      style={{
        flex: 1, minWidth: 0, fontSize: 12, color: C.text, border: `1px solid ${C.violet}`, borderRadius: R.row,
        padding: '2px 6px', outline: 'none', background: C.white, fontFamily: 'inherit', ...style,
      }}
    />
  );
}
