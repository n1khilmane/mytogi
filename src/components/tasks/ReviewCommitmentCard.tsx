import { useEffect, useCallback, useState, useRef } from 'react';
import { AISuggestion } from '@/types/task';
import { motion, AnimatePresence } from 'framer-motion';
import { Check, Clock, Trash2, Mail, Video, Calendar } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { format, isToday, isTomorrow, isThisWeek } from 'date-fns';
import { triageDealValues, triageKitEligible } from '@/data/mockTriageCommitments';

interface ReviewCommitmentCardProps {
  suggestion: AISuggestion;
  onAccept: (suggestion: AISuggestion) => void;
  onSnooze: (id: string) => void;
  onDismiss: (id: string) => void;
  onExitReview: () => void;
  /** Persist a new title for this commitment (e.g. write to React Query cache). */
  onTitleChange?: (id: string, newTitle: string) => void;
  isExiting?: boolean;
}

function getScoreColor(score: number): string {
  if (score > 85) return '#EF4444';
  if (score >= 60) return '#F59E0B';
  return '#10B981';
}

function formatDueDate(date: Date | undefined): string {
  if (!date) return '';
  if (isToday(date)) return 'Today';
  if (isTomorrow(date)) return 'Tmr';
  if (isThisWeek(date)) return format(date, 'EEE');
  return format(date, 'M/d');
}

function formatTimeAgo(date: Date): string {
  const diffMs = Date.now() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  if (diffMins < 1) return 'just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  const diffHours = Math.floor(diffMins / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  return `${diffDays}d ago`;
}

export function ReviewCommitmentCard({
  suggestion,
  onAccept,
  onSnooze,
  onDismiss,
  onExitReview,
  onTitleChange,
  isExiting = false,
}: ReviewCommitmentCardProps) {
  const score = Math.round(suggestion.suggestedPriority);
  const scoreColor = getScoreColor(score);
  const dealValue = triageDealValues[suggestion.id];
  const kitEligible = triageKitEligible[suggestion.id];

  // Inline title editing — click title to edit, Enter/blur saves, Esc cancels.
  const [isEditingTitle, setIsEditingTitle] = useState(false);
  const [editedTitle, setEditedTitle] = useState(suggestion.title);
  const titleInputRef = useRef<HTMLInputElement>(null);
  useEffect(() => {
    setEditedTitle(suggestion.title);
    setIsEditingTitle(false);
  }, [suggestion.id, suggestion.title]);
  const commitTitle = useCallback(() => {
    const next = editedTitle.trim();
    if (next && next !== suggestion.title) {
      onTitleChange?.(suggestion.id, next);
    } else {
      setEditedTitle(suggestion.title);
    }
    setIsEditingTitle(false);
  }, [editedTitle, suggestion.id, suggestion.title, onTitleChange]);

  const handleAccept = useCallback(() => {
    onAccept(suggestion);
  }, [onAccept, suggestion]);

  const handleSnooze = useCallback(() => {
    onSnooze(suggestion.id);
  }, [onSnooze, suggestion.id]);

  // Delegate to the parent's dismiss flow (opens the reason dialog, then the
  // dismiss mutation which owns the success toast + optimistic cache removal).
  // Previously this fired an immediate "dismissed" toast with a no-op Undo, which
  // was misleading because the actual dismiss never persisted.
  const handleDismiss = useCallback(() => {
    onDismiss(suggestion.id);
  }, [onDismiss, suggestion.id]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      switch (e.key.toLowerCase()) {
        case 'a': handleAccept(); break;
        case 's': handleSnooze(); break;
        case 'd': handleDismiss(); break;
        case 'escape': onExitReview(); break;
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [handleAccept, handleSnooze, handleDismiss, onExitReview]);

  return (
    <AnimatePresence mode="wait">
      {!isExiting && (
        <motion.div
          key={suggestion.id}
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          exit={{ opacity: 0, y: -12, transition: { duration: 0.2, ease: 'easeOut' } }}
          transition={{ duration: 0.2, ease: 'easeOut' }}
        >
          <div
            className="relative border rounded-lg px-3 py-2 overflow-hidden"
            style={{
              background: 'rgba(124, 92, 252, 0.04)',
              border: '1px solid rgba(124, 92, 252, 0.08)',
              borderLeftWidth: 3,
              borderLeftColor: '#7C5CFC',
            }}
          >
            {/* LINE 1: Actions + Score + Title + Metadata */}
            <div className="flex items-center gap-3">
              {/* Action icons + score — compact cluster matching grip+checkbox width */}
              <div className="flex items-center flex-shrink-0" style={{ gap: 0 }}>
                {/* Accept */}
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      onClick={handleAccept}
                      className="transition-all duration-150 cursor-pointer hover:scale-110"
                      style={{ color: '#10B981', padding: '0 2px' }}
                    >
                      <Check style={{ width: 15, height: 15 }} />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-xs">Accept</TooltipContent>
                </Tooltip>

                {/* Snooze */}
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      onClick={handleSnooze}
                      className="transition-colors duration-150 cursor-pointer"
                      style={{ color: '#94A3B8', padding: '0 1.5px' }}
                      onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#64748B'; }}
                      onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#94A3B8'; }}
                    >
                      <Clock style={{ width: 13, height: 13 }} />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-xs">Snooze until tomorrow 8am</TooltipContent>
                </Tooltip>

                {/* Dismiss */}
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      onClick={handleDismiss}
                      className="transition-colors duration-150 cursor-pointer"
                      style={{ color: '#94A3B8', padding: '0 1.5px' }}
                      onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#1E293B'; }}
                      onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#94A3B8'; }}
                    >
                      <Trash2 style={{ width: 13, height: 13 }} />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-xs">Dismiss</TooltipContent>
                </Tooltip>
              </div>

              {/* Priority score badge — tight outline circle */}
              <div
                className="flex-shrink-0 inline-flex items-center justify-center rounded-full"
                style={{
                  width: 18,
                  height: 18,
                  border: `1.5px solid ${scoreColor}`,
                  color: scoreColor,
                }}
              >
                <span style={{ fontSize: 9, fontWeight: 700, lineHeight: 1 }} className="tabular-nums">
                  {score}
                </span>
              </div>

              {/* Title — click to edit inline */}
              {isEditingTitle ? (
                <input
                  ref={titleInputRef}
                  autoFocus
                  type="text"
                  value={editedTitle}
                  onChange={(e) => setEditedTitle(e.target.value)}
                  onBlur={commitTitle}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      (e.target as HTMLInputElement).blur();
                    } else if (e.key === 'Escape') {
                      e.preventDefault();
                      setEditedTitle(suggestion.title);
                      setIsEditingTitle(false);
                    }
                  }}
                  className="flex-1 min-w-0 text-sm font-medium text-foreground leading-snug bg-transparent outline-none border-b border-togi-violet/40 focus:border-togi-violet"
                />
              ) : (
                <h3
                  className="flex-1 min-w-0 truncate text-sm font-medium text-foreground leading-snug cursor-text hover:bg-muted/40 rounded px-0.5 -mx-0.5 transition-colors"
                  title="Click to edit"
                  onClick={() => setIsEditingTitle(true)}
                >
                  {editedTitle}
                </h3>
              )}

              {/* Right-aligned metadata strip (232px, matching SortableTaskCard) */}
              <div className="flex items-center shrink-0" style={{ width: 232, gap: 8 }}>
                <div style={{ width: 56, display: 'flex', justifyContent: 'flex-end', flexShrink: 0 }}>
                  {dealValue && (
                    <span style={{ fontSize: 11, fontWeight: 600, color: '#64748B', whiteSpace: 'nowrap' }}>
                      {dealValue}
                    </span>
                  )}
                </div>
                <div style={{ width: 20, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
                  {suggestion.source === 'email' ? (
                    <Mail style={{ width: 14, height: 14, color: '#94A3B8', opacity: 0.6 }} />
                  ) : suggestion.source === 'meeting' ? (
                    <Video style={{ width: 14, height: 14, color: '#94A3B8', opacity: 0.6 }} />
                  ) : null}
                </div>
                <div style={{ width: 20, flexShrink: 0 }} />
                <div style={{ width: 20, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
                  {kitEligible ? (
                    <svg viewBox="0 0 16 16" fill="none" style={{ width: 14, height: 14 }}>
                      <path d="M4 13C4 13 5 8 8 6C11 4 14 3 14 3C14 3 12 7 10 9C8 11 4 13 4 13Z" fill="#F97316" opacity={0.6} />
                    </svg>
                  ) : (
                    <svg viewBox="0 0 16 16" fill="none" style={{ width: 14, height: 14, opacity: 0.15 }}>
                      <path d="M4 13C4 13 5 8 8 6C11 4 14 3 14 3C14 3 12 7 10 9C8 11 4 13 4 13Z" fill="#F97316" />
                    </svg>
                  )}
                </div>
                <div style={{ width: 20, flexShrink: 0 }} />
                <div style={{ width: 56, display: 'flex', justifyContent: 'flex-start', flexShrink: 0 }}>
                  {suggestion.suggestedDueDate ? (
                    <span className="inline-flex items-center" style={{ gap: 2 }}>
                      <Calendar style={{ width: 14, height: 14, color: '#94A3B8', opacity: 0.6 }} />
                      <span style={{ fontSize: 11, fontWeight: 400, color: '#64748B', whiteSpace: 'nowrap' }}>
                        {formatDueDate(suggestion.suggestedDueDate)}
                      </span>
                    </span>
                  ) : (
                    <span style={{ fontSize: 11, color: '#CBD5E1' }}>—</span>
                  )}
                </div>
              </div>
            </div>

            {/* LINE 2: AI reasoning — aligned with title above (same indent as title via matching left elements) */}
            <div className="flex items-center" style={{ marginTop: 2, paddingLeft: 62 }}>
              <div className="flex-1 min-w-0 flex items-center" style={{ gap: 4 }}>
                {suggestion.source === 'email' ? (
                  <Mail style={{ width: 12, height: 12, color: '#7C5CFC', opacity: 0.6, flexShrink: 0 }} />
                ) : suggestion.source === 'meeting' ? (
                  <Video style={{ width: 12, height: 12, color: '#7C5CFC', opacity: 0.6, flexShrink: 0 }} />
                ) : null}
                <span className="truncate" style={{ fontSize: 12, fontWeight: 400, color: '#7C5CFC', lineHeight: '16px' }}>
                  {suggestion.reasoning}
                </span>
                <span className="flex-shrink-0" style={{ fontSize: 11, color: '#94A3B8', whiteSpace: 'nowrap' }}>
                  · {formatTimeAgo(suggestion.createdAt)}
                </span>
              </div>
            </div>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
