import { useState, useRef, useEffect } from 'react';
import { createPortal } from 'react-dom';
import { KitSubtask } from './ExecutionPlan';

const KIT_ORANGE = '#F97316';

function FoxTailIconSmall({ size = 14, opacity = 0.6 }: { size?: number; opacity?: number }) {
  return (
    <svg viewBox="0 0 16 16" fill="none" style={{ width: size, height: size }}>
      <path
        d="M4 13C4 13 5 8 8 6C11 4 14 3 14 3C14 3 12 7 10 9C8 11 4 13 4 13Z"
        fill={KIT_ORANGE}
        opacity={opacity}
      />
    </svg>
  );
}

function FoxIconHeader() {
  return (
    <svg viewBox="0 0 24 24" fill="none" style={{ width: 16, height: 16 }}>
      <path d="M4 3L7 10L4 17H8L12 10L16 17H20L17 10L20 3H16L12 7L8 3H4Z" fill={KIT_ORANGE} />
      <path d="M10 13L12 17L14 13" stroke={KIT_ORANGE} strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" fill="none" />
    </svg>
  );
}

function getStatusColor(status: KitSubtask['status']): string {
  switch (status) {
    case 'done': return '#10B981';
    case 'running': case 'approved': return KIT_ORANGE;
    case 'review': return '#3B82F6';
    case 'pending': return '#CBD5E1';
    default: return '#CBD5E1';
  }
}

interface KitHoverPreviewProps {
  subtasks: KitSubtask[];
  onOpenDetail?: () => void;
  children: React.ReactNode;
}

export function KitHoverPreview({ subtasks, onOpenDetail, children }: KitHoverPreviewProps) {
  const [show, setShow] = useState(false);
  const [pos, setPos] = useState({ top: 0, left: 0, placeAbove: false });
  const triggerRef = useRef<HTMLDivElement>(null);
  const cardRef = useRef<HTMLDivElement>(null);
  const enterTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const leaveTimer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const updatePosition = () => {
    if (!triggerRef.current) return;
    const rect = triggerRef.current.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;
    const placeAbove = spaceBelow < 280;
    setPos({
      top: placeAbove ? rect.top - 4 : rect.bottom + 4,
      left: rect.left + rect.width / 2,
      placeAbove,
    });
  };

  const handleEnter = () => {
    if (leaveTimer.current) clearTimeout(leaveTimer.current);
    enterTimer.current = setTimeout(() => {
      updatePosition();
      setShow(true);
    }, 200);
  };

  const handleLeave = () => {
    if (enterTimer.current) clearTimeout(enterTimer.current);
    leaveTimer.current = setTimeout(() => setShow(false), 150);
  };

  const handleCardEnter = () => {
    if (leaveTimer.current) clearTimeout(leaveTimer.current);
  };

  const handleCardLeave = () => {
    leaveTimer.current = setTimeout(() => setShow(false), 150);
  };

  // Clamp horizontal position after render to stay within viewport
  useEffect(() => {
    if (!show || !cardRef.current) return;
    const rect = cardRef.current.getBoundingClientRect();
    const vw = window.innerWidth;
    const margin = 8;
    if (rect.right > vw - margin) {
      setPos(prev => ({ ...prev, left: prev.left - (rect.right - (vw - margin)) }));
    } else if (rect.left < margin) {
      setPos(prev => ({ ...prev, left: prev.left + (margin - rect.left) }));
    }
  }, [show]);

  useEffect(() => {
    return () => {
      if (enterTimer.current) clearTimeout(enterTimer.current);
      if (leaveTimer.current) clearTimeout(leaveTimer.current);
    };
  }, []);

  const completed = subtasks.filter(s => s.completed || s.status === 'done').length;
  const total = subtasks.length;
  const visibleSubtasks = subtasks.slice(0, 5);
  const remaining = total - 5;

  return (
    <>
      <div
        ref={triggerRef}
        onMouseEnter={handleEnter}
        onMouseLeave={handleLeave}
        style={{ cursor: 'pointer' }}
      >
        {children}
      </div>
      {show && createPortal(
        <div
            ref={cardRef}
            className="fixed"
            style={{
              top: pos.placeAbove ? undefined : pos.top,
              bottom: pos.placeAbove ? `${window.innerHeight - pos.top}px` : undefined,
              left: pos.left,
              transform: 'translateX(-50%)',
              width: 280,
              background: 'hsl(var(--popover))',
              border: '1px solid hsl(var(--border))',
              borderRadius: 12,
              boxShadow: '0 8px 24px rgba(0, 0, 0, 0.15), 0 2px 8px rgba(0, 0, 0, 0.08)',
              padding: 12,
              zIndex: 99999,
            }}
            onMouseEnter={handleCardEnter}
            onMouseLeave={handleCardLeave}
            onClick={(e) => {
              e.stopPropagation();
              onOpenDetail?.();
            }}
          >
            {/* Header */}
            <div className="flex items-center justify-between" style={{ marginBottom: 8 }}>
              <div className="flex items-center" style={{ gap: 6 }}>
                <FoxIconHeader />
                <span style={{ fontSize: 11, fontWeight: 600, color: 'hsl(var(--foreground))' }}>
                  Kit's Execution Plan
                </span>
              </div>
              <span style={{ fontSize: 10, color: 'hsl(var(--muted-foreground))' }}>
                {completed} of {total} complete
              </span>
            </div>

            {/* Subtask list */}
            <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
              {visibleSubtasks.map((st) => (
                <div
                  key={st.id}
                  className="flex items-center"
                  style={{ height: 24, gap: 8 }}
                >
                  <span
                    style={{
                      width: 6,
                      height: 6,
                      borderRadius: '50%',
                      backgroundColor: getStatusColor(st.status),
                      flexShrink: 0,
                    }}
                  />
                  <span
                    style={{
                      fontSize: 11,
                      color: 'hsl(var(--foreground))',
                      flex: 1,
                      minWidth: 0,
                      overflow: 'hidden',
                      textOverflow: 'ellipsis',
                      whiteSpace: 'nowrap',
                    }}
                  >
                    {st.title}
                  </span>
                  {st.executor === 'agent' && (
                    <FoxTailIconSmall size={10} opacity={0.5} />
                  )}
                </div>
              ))}
              {remaining > 0 && (
                <span style={{ fontSize: 10, color: 'hsl(var(--muted-foreground))', paddingLeft: 14 }}>
                  +{remaining} more
                </span>
              )}
            </div>

            {/* Footer */}
            <div
              style={{
                borderTop: '1px solid hsl(var(--border))',
                paddingTop: 8,
                marginTop: 8,
              }}
            >
              <span style={{ fontSize: 10, color: 'hsl(var(--muted-foreground))', fontStyle: 'italic' }}>
                Click to open full details
              </span>
            </div>
          </div>,
        document.body
      )}
    </>
  );
}
