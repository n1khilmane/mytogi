import { useState, type ReactNode } from 'react';
import { ChevronDown, ChevronRight, ExternalLink, Mail, Calendar } from 'lucide-react';
import { C, R, hexAlpha } from './ui/tokens';

interface Props {
  sourceId: string | null;
  sourceSender: string | null;
  sourceRef: string | null;
  sourceType: 'email' | 'meeting' | null;
  extraSourceCount?: number;
  itemCount: number;
  children: ReactNode;
  onJumpToSource?: (sourceId: string) => void;
}

function shortenSender(sender: string | null): string {
  if (!sender) return 'Unknown sender';
  const nameMatch = sender.match(/^([^<]+)<.*>$/);
  if (nameMatch) return nameMatch[1].trim().replace(/^["']|["']$/g, '');
  const emailMatch = sender.match(/<([^>]+)>/);
  if (emailMatch) return emailMatch[1];
  return sender;
}

export function SourceGroup({
  sourceId,
  sourceSender,
  sourceRef,
  sourceType,
  extraSourceCount = 0,
  itemCount,
  children,
  onJumpToSource,
}: Props) {
  const [expanded, setExpanded] = useState(true);

  const isMeeting = sourceType === 'meeting';
  const hasNoSource = !sourceId;
  const canJump = !!sourceId && !isMeeting && !!onJumpToSource;

  const displaySender = hasNoSource
    ? 'Other'
    : isMeeting
    ? 'From meeting'
    : shortenSender(sourceSender);

  const tooltip = [sourceSender, sourceRef].filter(Boolean).join(' — ');
  const iconBtn: React.CSSProperties = { background: 'none', border: 'none', padding: 0, cursor: 'pointer', color: C.icon, display: 'flex', alignItems: 'center', flexShrink: 0 };

  return (
    <div style={{ marginBottom: 10 }}>
      <div
        title={tooltip || undefined}
        style={{
          display: 'flex',
          alignItems: 'center',
          gap: 6,
          padding: '6px 8px',
          background: C.hover,
          border: `1px solid ${C.border}`,
          borderRadius: R.chip,
          marginBottom: 6,
          fontSize: 11,
          color: C.text3,
        }}
      >
        <button onClick={() => setExpanded(!expanded)} title={expanded ? 'Collapse' : 'Expand'} style={iconBtn}>
          {expanded ? <ChevronDown style={{ width: 14, height: 14 }} /> : <ChevronRight style={{ width: 14, height: 14 }} />}
        </button>

        {isMeeting ? (
          <Calendar style={{ width: 12, height: 12, color: C.icon, flexShrink: 0 }} />
        ) : (
          <Mail style={{ width: 12, height: 12, color: C.icon, flexShrink: 0 }} />
        )}

        <span style={{ fontWeight: 600, color: C.text, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', flexShrink: 0, maxWidth: 110 }}>
          {displaySender}
        </span>

        {sourceRef && (
          <span style={{ color: C.muted, fontWeight: 400, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', flex: 1, minWidth: 0 }}>
            · {sourceRef}
          </span>
        )}

        {extraSourceCount > 0 && (
          <span
            title={`Also drawn from ${extraSourceCount} other source${extraSourceCount > 1 ? 's' : ''}`}
            style={{ fontSize: 10, color: C.violet, background: hexAlpha(C.violet, 0.08), padding: '1px 5px', borderRadius: 4, flexShrink: 0, fontWeight: 500 }}
          >
            +{extraSourceCount}
          </span>
        )}

        <span style={{ color: C.muted2, flexShrink: 0, fontSize: 10 }}>
          {itemCount}
        </span>

        {canJump && (
          <button
            onClick={() => sourceId && onJumpToSource?.(sourceId)}
            title="Scroll to source email"
            style={{ ...iconBtn, padding: 2 }}
            onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = C.violet; }}
            onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = C.icon; }}
          >
            <ExternalLink style={{ width: 12, height: 12 }} />
          </button>
        )}
      </div>

      {expanded && (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
          {children}
        </div>
      )}
    </div>
  );
}
