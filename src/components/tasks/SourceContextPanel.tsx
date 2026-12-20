import { useState, useRef, useEffect, useCallback } from 'react';
import { createPortal } from 'react-dom';
import { Mail, Video, Calendar } from 'lucide-react';
import { formatDistanceToNow } from 'date-fns';
import { AISuggestion } from '@/types/task';
import { mockEmailThreads } from '@/data/mockEmailThreads';

interface SourceContextPanelProps {
  suggestion: AISuggestion;
  children: React.ReactNode;
}

export function SourceContextPanel({ suggestion, children }: SourceContextPanelProps) {
  const [open, setOpen] = useState(false);
  const triggerRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [pos, setPos] = useState({ top: 0, left: 0 });

  const updatePos = useCallback(() => {
    if (!triggerRef.current) return;
    const rect = triggerRef.current.getBoundingClientRect();
    const spaceBelow = window.innerHeight - rect.bottom;
    setPos({
      top: spaceBelow > 220 ? rect.bottom + 6 : rect.top - 6,
      left: Math.min(rect.left - 80, window.innerWidth - 340),
    });
  }, []);

  const handleEnter = useCallback(() => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => {
      updatePos();
      setOpen(true);
    }, 200);
  }, [updatePos]);

  const handleLeave = useCallback(() => {
    if (timerRef.current) clearTimeout(timerRef.current);
    timerRef.current = setTimeout(() => setOpen(false), 150);
  }, []);

  const handlePanelEnter = useCallback(() => {
    if (timerRef.current) clearTimeout(timerRef.current);
  }, []);

  useEffect(() => {
    return () => { if (timerRef.current) clearTimeout(timerRef.current); };
  }, []);

  const isEmail = suggestion.source === 'email';
  const thread = isEmail && suggestion.sourceRef ? mockEmailThreads[suggestion.sourceRef] : null;
  const lastMessage = thread?.messages.filter(m => !m.isFromUser).pop() || thread?.messages[thread.messages.length - 1];

  const spaceBelow = triggerRef.current
    ? window.innerHeight - triggerRef.current.getBoundingClientRect().bottom
    : 400;
  const openUpward = spaceBelow < 220;

  return (
    <>
      <div
        ref={triggerRef}
        onMouseEnter={handleEnter}
        onMouseLeave={handleLeave}
        className="inline-flex"
      >
        {children}
      </div>

      {open && createPortal(
        <div
          ref={panelRef}
          onMouseEnter={handlePanelEnter}
          onMouseLeave={handleLeave}
          className="fixed z-[9999] w-[300px] rounded-lg border bg-popover shadow-lg"
          style={{
            top: openUpward ? undefined : pos.top,
            bottom: openUpward ? `${window.innerHeight - pos.top}px` : undefined,
            left: pos.left,
            borderColor: 'hsl(var(--border))',
          }}
        >
          <div className="p-3 space-y-2">
            {isEmail && thread && lastMessage ? (
              <>
                {/* Email context */}
                <div className="flex items-center gap-2">
                  <Mail className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                  <span className="text-xs font-medium text-foreground truncate">
                    {thread.subject}
                  </span>
                </div>
                <div className="flex items-center gap-2 text-xs text-muted-foreground">
                  <span className="font-medium text-foreground/80">{lastMessage.from.name}</span>
                  <span>·</span>
                  <span>{formatDistanceToNow(lastMessage.date, { addSuffix: true })}</span>
                </div>
                {suggestion.sourceExcerpt && (
                  <p className="text-xs leading-relaxed text-foreground/70 border-l-2 border-muted-foreground/20 pl-2">
                    {suggestion.sourceExcerpt.length > 160
                      ? suggestion.sourceExcerpt.slice(0, 160) + '…'
                      : suggestion.sourceExcerpt}
                  </p>
                )}
              </>
            ) : (
              <>
                {/* Meeting context */}
                <div className="flex items-center gap-2">
                  <Video className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
                  <span className="text-xs font-medium text-foreground truncate">
                    {suggestion.sourceRef}
                  </span>
                </div>
                <div className="flex items-center gap-1.5 text-xs text-muted-foreground">
                  <Calendar className="w-3 h-3" />
                  <span>{formatDistanceToNow(suggestion.createdAt, { addSuffix: true })}</span>
                </div>
                {suggestion.sourceExcerpt && (
                  <p className="text-xs leading-relaxed text-foreground/70 border-l-2 border-muted-foreground/20 pl-2">
                    {suggestion.sourceExcerpt.length > 160
                      ? suggestion.sourceExcerpt.slice(0, 160) + '…'
                      : suggestion.sourceExcerpt}
                  </p>
                )}
                <p className="text-[10px] text-muted-foreground/50">
                  From meeting notes
                </p>
              </>
            )}
          </div>
        </div>,
        document.body
      )}
    </>
  );
}
