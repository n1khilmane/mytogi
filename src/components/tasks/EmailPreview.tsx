import { useState, useRef, useEffect, useCallback, Fragment } from 'react';
import { createPortal } from 'react-dom';
import { format } from 'date-fns';
import { Mail, Maximize2, X, ChevronDown, Loader2, AlertCircle } from 'lucide-react';
import { cn } from '@/lib/utils';
import { EmailMessage } from '@/data/mockEmailThreads';
import { useEmailThread } from '@/hooks/useApi';
import { motion, AnimatePresence } from 'framer-motion';

const LINK_PATTERN = /(?<=^|[\n\r])([A-Za-z][A-Za-z0-9 &@'\-]{0,58}?)\s*\(\s*(https?:\/\/[^\s)]+)\s*\)|(https?:\/\/[^\s<>"')]+)/g;

function shortenUrl(url: string, max = 48): string {
  if (url.length <= max) return url;
  try {
    const u = new URL(url);
    const host = u.host.replace(/^www\./, '');
    const path = u.pathname + u.search + u.hash;
    if (host.length + 1 >= max) return host + '/…';
    const keep = max - host.length - 2;
    return `${host}${path.length > keep ? path.slice(0, keep) + '…' : path}`;
  } catch {
    return url.slice(0, max - 1) + '…';
  }
}

function buildIframeDoc(html: string): string {
  return `<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<base target="_blank">
<style>
  html, body { margin: 0; padding: 0; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    color: #1E293B;
    font-size: 14px;
    line-height: 1.55;
    padding: 12px 4px;
    overflow-wrap: anywhere;
    word-wrap: break-word;
    background: transparent;
  }
  img, video, iframe { max-width: 100% !important; height: auto !important; }
  table { max-width: 100% !important; }
  a { color: #7C5CFC; text-decoration: underline; }
  blockquote { border-left: 3px solid #E2E8F0; margin: 0 0 0 8px; padding-left: 12px; color: #64748B; }
  pre, code { white-space: pre-wrap; word-break: break-word; }
</style>
</head>
<body>${html}</body>
</html>`;
}

function EmailHtmlBody({ html, maxHeight = 400 }: { html: string; maxHeight?: number }) {
  return (
    <iframe
      title="Email body"
      srcDoc={buildIframeDoc(html)}
      sandbox="allow-popups allow-popups-to-escape-sandbox"
      referrerPolicy="no-referrer"
      style={{
        width: '100%',
        height: maxHeight,
        border: 'none',
        display: 'block',
        background: 'transparent',
      }}
    />
  );
}

function renderEmailBody(body: string) {
  const cleaned = body
    .replace(/\n\s*\(\s*(https?:\/\/)/g, ' ($1')
    .replace(/\n{3,}/g, '\n\n');

  const nodes: React.ReactNode[] = [];
  let lastIndex = 0;
  let key = 0;
  let m: RegExpExecArray | null;
  LINK_PATTERN.lastIndex = 0;
  while ((m = LINK_PATTERN.exec(cleaned)) !== null) {
    if (m.index > lastIndex) {
      nodes.push(<Fragment key={key++}>{cleaned.slice(lastIndex, m.index)}</Fragment>);
    }
    const linkClass = 'text-accent underline underline-offset-2 hover:opacity-80 transition-opacity';
    if (m[1] && m[2]) {
      nodes.push(
        <a key={key++} href={m[2]} target="_blank" rel="noopener noreferrer" className={linkClass} title={m[2]}>
          {m[1].trim()}
        </a>
      );
    } else if (m[3]) {
      nodes.push(
        <a key={key++} href={m[3]} target="_blank" rel="noopener noreferrer" className={`${linkClass} break-all`} title={m[3]}>
          {shortenUrl(m[3])}
        </a>
      );
    }
    lastIndex = LINK_PATTERN.lastIndex;
  }
  if (lastIndex < cleaned.length) {
    nodes.push(<Fragment key={key++}>{cleaned.slice(lastIndex)}</Fragment>);
  }
  return nodes;
}
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';

interface EmailPreviewProps {
  threadId: string | null;
  /** Fallback caption shown before the thread resolves (e.g. email subject from the task). */
  sourceRef?: string;
  anchorRef: React.RefObject<HTMLElement>;
  open: boolean;
  onClose: () => void;
  /** Open directly in full-thread dialog mode. Used by TaskDetailPanel. */
  initialFullThread?: boolean;
}

function EmailMessageCard({ message }: { message: EmailMessage }) {
  return (
    <div
      className={cn(
        'rounded-lg border border-border p-4 space-y-2',
        message.isFromUser ? 'bg-accent/5 border-accent/20' : 'bg-card'
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="flex items-center gap-2 min-w-0">
          <div
            className={cn(
              'w-7 h-7 rounded-full flex items-center justify-center text-[10px] font-medium shrink-0',
              message.isFromUser
                ? 'bg-gradient-to-br from-togi-violet to-togi-sky text-white'
                : 'bg-secondary text-foreground'
            )}
          >
            {message.from.name
              .split(' ')
              .map((n) => n[0])
              .join('')
              .slice(0, 2)}
          </div>
          <div className="min-w-0">
            <p className="text-sm font-medium text-foreground truncate">
              {message.from.name}
              {message.isFromUser && (
                <span className="text-xs font-normal text-muted-foreground ml-1">(you)</span>
              )}
            </p>
            <p className="text-[11px] text-muted-foreground truncate">
              to {message.to.map((t) => t.name).join(', ')}
            </p>
          </div>
        </div>
        <span className="text-[11px] text-muted-foreground whitespace-nowrap shrink-0">
          {format(message.date, 'MMM d, h:mm a')}
        </span>
      </div>
      <div className="pl-9">
        {message.html ? (
          <EmailHtmlBody html={message.html} maxHeight={420} />
        ) : (
          <p className="text-sm text-foreground whitespace-pre-line leading-relaxed break-words [overflow-wrap:anywhere]">
            {renderEmailBody(message.body)}
          </p>
        )}
      </div>
    </div>
  );
}

export function EmailPreview({ threadId, sourceRef, anchorRef, open, onClose, initialFullThread = false }: EmailPreviewProps) {
  const [showFullThread, setShowFullThread] = useState(initialFullThread);
  const popoverRef = useRef<HTMLDivElement>(null);
  const [position, setPosition] = useState<{ top: number; left: number }>({ top: 0, left: 0 });

  const { data: thread, isLoading, isError } = useEmailThread(open ? threadId : null);

  const relevantMessage = thread
    ? thread.messages.filter((m) => !m.isFromUser).pop() || thread.messages[thread.messages.length - 1]
    : null;

  const updatePosition = useCallback(() => {
    if (!anchorRef.current) return;
    const rect = anchorRef.current.getBoundingClientRect();
    const viewportHeight = window.innerHeight;
    const spaceBelow = viewportHeight - rect.bottom;

    setPosition({
      top: spaceBelow > 320 ? rect.bottom + 8 : rect.top - 8,
      left: Math.min(rect.left, window.innerWidth - 400),
    });
  }, [anchorRef]);

  useEffect(() => {
    if (open) {
      updatePosition();
      setShowFullThread(initialFullThread);
    }
  }, [open, updatePosition, initialFullThread]);

  useEffect(() => {
    if (!open) return;
    const handleClick = (e: MouseEvent) => {
      if (
        popoverRef.current && !popoverRef.current.contains(e.target as Node) &&
        anchorRef.current && !anchorRef.current.contains(e.target as Node)
      ) {
        onClose();
      }
    };
    const handleEscape = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('mousedown', handleClick);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleClick);
      document.removeEventListener('keydown', handleEscape);
    };
  }, [open, onClose, anchorRef]);

  if (!open || !threadId) return null;

  const spaceBelow = anchorRef.current
    ? window.innerHeight - anchorRef.current.getBoundingClientRect().bottom
    : 400;
  const openUpward = spaceBelow < 320;
  const messageCount = thread?.messages.length ?? 0;
  const canExpand = messageCount > 0;
  const subject = thread?.subject || sourceRef || 'Email thread';

  if (!showFullThread) {
    return createPortal(
      <AnimatePresence>
        <motion.div
          ref={popoverRef}
          initial={{ opacity: 0, scale: 0.95, y: openUpward ? 8 : -8 }}
          animate={{ opacity: 1, scale: 1, y: 0 }}
          exit={{ opacity: 0, scale: 0.95, y: openUpward ? 8 : -8 }}
          transition={{ duration: 0.18, ease: [0.2, 0.8, 0.2, 1] }}
          className="fixed z-[9999] w-[380px] rounded-xl border border-border bg-popover shadow-xl"
          style={{
            top: openUpward ? undefined : position.top,
            bottom: openUpward ? `${window.innerHeight - position.top}px` : undefined,
            left: position.left,
          }}
          onClick={(e) => e.stopPropagation()}
        >
          <div className="flex items-center justify-between px-4 py-3 border-b border-border">
            <div className="flex items-center gap-2 min-w-0">
              <Mail className="w-3.5 h-3.5 text-muted-foreground shrink-0" />
              <span className="text-sm font-medium text-foreground truncate">
                {subject}
              </span>
            </div>
            <div className="flex items-center gap-1 shrink-0">
              {canExpand && (
                <button
                  onClick={() => setShowFullThread(true)}
                  className="flex items-center gap-1 px-2 py-1 rounded-md text-xs text-muted-foreground hover:text-foreground hover:bg-accent/10 transition-colors"
                  title="View full thread"
                >
                  <Maximize2 className="w-3 h-3" />
                  <span>{messageCount} msg{messageCount !== 1 ? 's' : ''}</span>
                </button>
              )}
              <button
                onClick={onClose}
                className="p-1 rounded-md text-muted-foreground hover:text-foreground hover:bg-accent/10 transition-colors"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            </div>
          </div>

          <div className="p-4 max-h-[280px] overflow-y-auto">
            {isLoading && (
              <div className="flex items-center justify-center gap-2 py-8 text-muted-foreground">
                <Loader2 className="w-4 h-4 animate-spin" />
                <span className="text-sm">Loading thread…</span>
              </div>
            )}
            {isError && (
              <div className="flex items-center gap-2 py-6 text-destructive">
                <AlertCircle className="w-4 h-4 shrink-0" />
                <span className="text-sm">Could not load email from Gmail.</span>
              </div>
            )}
            {relevantMessage && (
              <>
                <div className="flex items-center gap-2 mb-3">
                  <div
                    className={cn(
                      'w-7 h-7 rounded-full flex items-center justify-center text-[10px] font-medium shrink-0',
                      relevantMessage.isFromUser
                        ? 'bg-gradient-to-br from-togi-violet to-togi-sky text-white'
                        : 'bg-secondary text-foreground'
                    )}
                  >
                    {relevantMessage.from.name
                      .split(' ')
                      .map((n) => n[0])
                      .join('')
                      .slice(0, 2)}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-sm font-medium text-foreground truncate">
                      {relevantMessage.from.name}
                      {relevantMessage.isFromUser && (
                        <span className="text-xs font-normal text-muted-foreground ml-1">(you)</span>
                      )}
                    </p>
                    <p className="text-[11px] text-muted-foreground">
                      {format(relevantMessage.date, 'MMM d, h:mm a')}
                    </p>
                  </div>
                </div>
                {relevantMessage.html ? (
                  <EmailHtmlBody html={relevantMessage.html} maxHeight={220} />
                ) : (
                  <p className="text-sm text-foreground whitespace-pre-line leading-relaxed break-words [overflow-wrap:anywhere]">
                    {renderEmailBody(relevantMessage.body)}
                  </p>
                )}
              </>
            )}
          </div>

          {canExpand && (
            <button
              onClick={() => setShowFullThread(true)}
              className="w-full flex items-center justify-center gap-1.5 px-4 py-2.5 border-t border-border text-xs text-muted-foreground hover:text-foreground hover:bg-accent/5 transition-colors"
            >
              <ChevronDown className="w-3 h-3" />
              View full thread ({messageCount} message{messageCount !== 1 ? 's' : ''})
            </button>
          )}
        </motion.div>
      </AnimatePresence>,
      document.body
    );
  }

  return (
    <Dialog open onOpenChange={(v) => { if (!v) { setShowFullThread(false); onClose(); } }}>
      <DialogContent className="max-w-2xl max-h-[80vh] overflow-hidden flex flex-col p-0 gap-0">
        <DialogHeader className="px-6 py-4 border-b border-border shrink-0">
          <div className="flex items-center gap-2">
            <Mail className="w-4 h-4 text-muted-foreground" />
            <DialogTitle className="text-base font-semibold">
              {subject}
            </DialogTitle>
          </div>
          {thread && (
            <p className="text-xs text-muted-foreground mt-1">
              {thread.messages.length} message{thread.messages.length !== 1 ? 's' : ''}
            </p>
          )}
        </DialogHeader>
        <div className="flex-1 overflow-y-auto px-6 py-4 space-y-3">
          {isLoading && (
            <div className="flex items-center justify-center gap-2 py-12 text-muted-foreground">
              <Loader2 className="w-5 h-5 animate-spin" />
              <span className="text-sm">Loading thread…</span>
            </div>
          )}
          {isError && (
            <div className="flex items-center gap-2 py-8 text-destructive">
              <AlertCircle className="w-5 h-5 shrink-0" />
              <span className="text-sm">Could not load thread from Gmail.</span>
            </div>
          )}
          {thread?.messages.map((message) => (
            <EmailMessageCard key={message.id} message={message} />
          ))}
        </div>
      </DialogContent>
    </Dialog>
  );
}
