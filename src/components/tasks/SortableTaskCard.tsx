import { useSortable } from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { cn } from '@/lib/utils';
import { Task, AISuggestion } from '@/types/task';
import { getPriorityStyle } from '@/lib/priorityStyle';
import {
  Clock,
  Mail,
  Video,
  ChevronDown,
  ChevronRight,
  Check,
  Calendar,
  GripVertical,
  Brain,
  Wand2,
  X,
  ArrowUp,
  ArrowDown,
  Pencil,
  Bell,
  Eye,
  Circle,
  Link2,
} from 'lucide-react';
import { LinkEditorForm } from './LinkEditorForm';
import { AreaPill } from './AreaPill';
import { useMetaPrefs } from '@/hooks/useMetaPrefs';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { motion, AnimatePresence, useMotionValue, useTransform, useSpring } from 'framer-motion';
import { format, isToday, isTomorrow, isThisWeek, isPast, startOfDay, addDays } from 'date-fns';
import { HoverEditPopover } from './HoverEditPopover';
import { DueDatePicker } from './DueDatePicker';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import { ReprioritizationSuggestion } from './ContextTooltip';
import { WhyThisTaskDialog } from './WhyThisTaskDialog';
import { EmailPreview } from './EmailPreview';
import { BlockerLine } from './BlockerLine';
import { PendingNudge } from './PendingNudge';
import { MetaTooltip } from './MetaTooltip';
import { KitHoverPreview } from './KitHoverPreview';
import { mockKitPlans } from '@/data/mockKitPlans';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { SourceContextPanel } from './SourceContextPanel';

import { Calendar as CalendarComponent } from '@/components/ui/calendar';
import { memo, useState, useRef, useEffect, useCallback } from 'react';
import { useUpdateSubtask } from '@/hooks/useApi';
import { toast } from 'sonner';

// ── Ghost card state machine ──────────────────────────────────────────────────
type GhostCardState = 'ghost' | 'editing' | 'solidifying' | 'solid' | 'dismissing';

interface SortableTaskCardProps {
  task: Task;
  onComplete: (id: string) => void;
  onEdit: (task: Task) => void;
  onUpdate?: (task: Task) => void;
  className?: string;
  isFocused?: boolean;
  isMisprioritized?: boolean;
  reprioritizationSuggestion?: ReprioritizationSuggestion;
  onAcceptReprioritization?: () => void;
  onRejectReprioritization?: () => void;
  forceShowScore?: boolean;
  onDismissNudge?: (taskId: string) => void;
  /** Contiguous per-scope agenda number to display in the circle (roots ranked by
   *  agendaOrder, children within their parent). Falls back to raw agendaOrder/
   *  childPosition when not provided. */
  displayNumber?: number;
  // Ghost mode — same card, same position, toggled visual treatment
  ghostMode?: boolean;
  ghostSuggestion?: AISuggestion;
  onGhostAccept?: (suggestion: AISuggestion) => void;
  onGhostDismiss?: (id: string) => void;
  onGhostMoveUp?: () => void;
  onGhostMoveDown?: () => void;
  isGhostFirst?: boolean;
  isGhostLast?: boolean;
  /** When true, hides the ghost controls row (used during sequential review for non-active cards) */
  hideGhostControls?: boolean;
  /** Called when the AI-placed indicator should be cleared on the task (implicit acknowledgment) */
  onClearAiPlaced?: () => void;
  /** Whether AI Review Mode is active — dims non-review normal cards */
  isInReviewMode?: boolean;
  /** Position within the focus cluster (1-indexed). Items 1-3 show inline AI reasoning. */
  focusRank?: number;
  /** Whether this card is highlighted as a nest target */
  isNestTarget?: boolean;
  /** Nesting depth (0 = root, 1 = child, etc.) */
  nestDepth?: number;
  /** Whether this task has child tasks */
  hasChildren?: boolean;
  /** Whether children are collapsed */
  isCollapsed?: boolean;
  /** Toggle collapse/expand of children */
  onToggleCollapse?: () => void;
}

const formatDueDate = (date: Date | undefined): string => {
  if (!date) return '';
  if (!isToday(date) && isPast(startOfDay(date))) return 'Overdue';
  if (isToday(date)) return 'Today';
  if (isTomorrow(date)) return 'Tmr';
  if (isThisWeek(date)) return format(date, 'EEE');
  return format(date, 'M/d');
};

const isOverdue = (date: Date | undefined): boolean => {
  if (!date) return false;
  return !isToday(date) && isPast(startOfDay(date));
};

const formatTimeAgo = (date: Date): string => {
  const diffMs = Date.now() - date.getTime();
  const diffMins = Math.floor(diffMs / 60000);
  if (diffMins < 1) return 'just now';
  if (diffMins < 60) return `${diffMins}m ago`;
  const diffHours = Math.floor(diffMins / 60);
  if (diffHours < 24) return `${diffHours}h ago`;
  const diffDays = Math.floor(diffHours / 24);
  return `${diffDays}d ago`;
};
const SWIPE_THRESHOLD = 100;

function SortableTaskCardInner({
  task,
  onComplete,
  onEdit,
  onUpdate,
  className,
  isFocused,
  isMisprioritized,
  forceShowScore,
  onDismissNudge,
  displayNumber,
  ghostMode = false,
  ghostSuggestion,
  onGhostAccept,
  onGhostDismiss,
  onGhostMoveUp,
  onGhostMoveDown,
  isGhostFirst = false,
  isGhostLast = false,
  hideGhostControls = false,
  onClearAiPlaced,
  isInReviewMode = false,
  isNestTarget = false,
  hasChildren = false,
  isCollapsed = false,
  onToggleCollapse,
}: SortableTaskCardProps) {
  const [expanded, setExpanded] = useState(false);
  const [isEditingTitle, setIsEditingTitle] = useState(false);
  const [editedTitle, setEditedTitle] = useState(task.title);
  const [isHovered, setIsHovered] = useState(false);
  const [isExiting, setIsExiting] = useState(false);
  const [showStrikethrough, setShowStrikethrough] = useState(false);
  const [showCompletedSubtasks, setShowCompletedSubtasks] = useState(false);
  const updateSubtaskMutation = useUpdateSubtask();

  // Reminder time state (separate from the date to allow independent editing)
  const [reminderHour, setReminderHour] = useState(() => {
    if (task.reminderDate) { const h = task.reminderDate.getHours() % 12; return h === 0 ? 12 : h; }
    return 9;
  });
  const [reminderMinute, setReminderMinute] = useState(() => task.reminderDate ? task.reminderDate.getMinutes() : 0);
  const [reminderAmPm, setReminderAmPm] = useState<'AM' | 'PM'>(() =>
    task.reminderDate ? (task.reminderDate.getHours() >= 12 ? 'PM' : 'AM') : 'AM'
  );

  const buildReminderDate = (base: Date, h: number, m: number, ampm: 'AM' | 'PM') => {
    const hour = ampm === 'PM' && h < 12 ? h + 12 : ampm === 'AM' && h === 12 ? 0 : h;
    const d = new Date(base);
    d.setHours(hour, m, 0, 0);
    return d;
  };
  const emailIconRef = useRef<HTMLButtonElement>(null);
  const [showWhyDialog, setShowWhyDialog] = useState(false);
  const [showEmailThread, setShowEmailThread] = useState(false);
  const [linkPopoverOpen, setLinkPopoverOpen] = useState(false);
  const titleInputRef = useRef<HTMLInputElement>(null);
  const brainIconRef = useRef<HTMLButtonElement>(null);

  // ── AI-placed indicator lifecycle ────────────────────────────────────────────
  // Initialise from task.aiPlaced; dismissed on any interaction or 24h expiry
  const [showAiBadge, setShowAiBadge] = useState<boolean>(() => {
    if (!task.aiPlaced || !task.aiPlacedAt) return false;
    const age = Date.now() - task.aiPlacedAt.getTime();
    return age < 24 * 60 * 60 * 1000;
  });

  // Clear after 24h from placement
  useEffect(() => {
    if (!showAiBadge || !task.aiPlacedAt) return;
    const remaining = 24 * 60 * 60 * 1000 - (Date.now() - task.aiPlacedAt.getTime());
    if (remaining <= 0) { setShowAiBadge(false); return; }
    const t = setTimeout(() => setShowAiBadge(false), remaining);
    return () => clearTimeout(t);
  }, [showAiBadge, task.aiPlacedAt]);

  const dismissAiBadge = useCallback(() => {
    if (!showAiBadge) return;
    setShowAiBadge(false);
    onClearAiPlaced?.();
  }, [showAiBadge, onClearAiPlaced]);

  // ── Ghost mode state ────────────────────────────────────────────────────────
  const ghostCardRef = useRef<HTMLDivElement>(null);
  const [ghostState, setGhostState] = useState<GhostCardState>('ghost');
  const [ghostEditTitle, setGhostEditTitle] = useState(ghostSuggestion?.title ?? task.title);
  const [ghostEditMinutes, setGhostEditMinutes] = useState(String(ghostSuggestion?.estimatedMinutes ?? task.estimatedMinutes ?? 30));
  const [ghostEditDueDate, setGhostEditDueDate] = useState(
    ghostSuggestion?.suggestedDueDate ? format(ghostSuggestion.suggestedDueDate, 'yyyy-MM-dd') : ''
  );
  const ghostTitleInputRef = useRef<HTMLInputElement>(null);

  const isGhostSolidifying = ghostState === 'solidifying';
  const isGhostSolid = ghostState === 'solid';
  const isGhostEditing = ghostState === 'editing';
  const isGhostDismissing = ghostState === 'dismissing';

  useEffect(() => {
    if (isGhostEditing && ghostTitleInputRef.current) {
      ghostTitleInputRef.current.focus();
      ghostTitleInputRef.current.select();
    }
  }, [isGhostEditing]);

  const triggerGhostAccept = useCallback((overrides?: Partial<AISuggestion>) => {
    if (!ghostSuggestion) return;
    setGhostState('solidifying');
    setTimeout(() => {
      setGhostState('solid');
      setTimeout(() => {
        onGhostAccept?.({ ...ghostSuggestion, ...overrides });
      }, 120);
    }, 380);
  }, [ghostSuggestion, onGhostAccept]);

  const triggerGhostDismiss = useCallback(() => {
    if (!ghostSuggestion) return;
    setGhostState('dismissing');
    setTimeout(() => {
      onGhostDismiss?.(ghostSuggestion.id);
    }, 220);
  }, [ghostSuggestion, onGhostDismiss]);

  const handleGhostSaveAndAccept = useCallback(() => {
    if (!ghostSuggestion) return;
    const parsedMinutes = parseInt(ghostEditMinutes) || ghostSuggestion.estimatedMinutes;
    const parsedDue = ghostEditDueDate ? new Date(ghostEditDueDate) : ghostSuggestion.suggestedDueDate;
    triggerGhostAccept({
      title: ghostEditTitle.trim() || ghostSuggestion.title,
      estimatedMinutes: parsedMinutes,
      suggestedDueDate: parsedDue,
    });
  }, [ghostSuggestion, ghostEditMinutes, ghostEditDueDate, ghostEditTitle, triggerGhostAccept]);

  // Trackpad scroll gesture state
  const cumulativeScrollX = useRef(0);
  const scrollDecayTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const hasTriggeredAction = useRef(false);

  const x = useMotionValue(0);
  const springX = useSpring(x, { stiffness: 400, damping: 30 });

  const background = useTransform(
    springX,
    [-100, 0, 100],
    [
      'hsl(var(--togi-amber))',
      'transparent',
      'hsl(var(--accent))',
    ]
  );

  const rightOpacity = useTransform(springX, [0, 60], [0, 1]);

  const {
    attributes,
    listeners,
    setNodeRef,
    setActivatorNodeRef,
    transform,
    transition,
    isDragging,
  } = useSortable({
    id: task.id,
  });

  // Tree DnD: keep list still during drag — verticalListSortingStrategy's
  // neighbor-shift breaks across hierarchy boundaries and causes overlaps.
  // The drop line + nest highlight communicate landing position instead.
  const style: React.CSSProperties = {
    transform: undefined,
    transition: undefined,
    zIndex: isDragging ? 50 : undefined,
    position: 'relative',
    opacity: isDragging ? 0.4 : undefined,
  };
  // Suppress unused-import warning for CSS / transform / transition while shift is disabled
  void transform; void transition; void CSS;

  // Use kit plan subtasks if available, fall back to task.subtasks
  const kitSubs = mockKitPlans[task.id] || [];
  const useKit = kitSubs.length > 0;

  const getKitState = (st: typeof kitSubs[0]) => {
    if (st.status === 'done' || st.completed) return 'done';
    if (st.status === 'review') return 'review';
    if (st.status === 'running' || st.status === 'approved') return 'running';
    if (st.executor === 'agent' && st.status === 'pending') return 'proposed';
    return 'manual';
  };

  const kitActive = useKit ? kitSubs.filter(s => getKitState(s) !== 'done') : [];
  const kitDone = useKit ? kitSubs.filter(s => getKitState(s) === 'done') : [];

  const completedSubtasks = useKit ? kitDone.length : task.subtasks.filter((s) => s.completed).length;
  const totalSubtasks = useKit ? kitSubs.length : task.subtasks.length;
  const hasSubtasks = totalSubtasks > 0;
  const priorityStyle = getPriorityStyle(task.priority);
  // Manual agenda position shown in the circle. Numbering restarts per level:
  // root tasks show their agenda # (agendaOrder); child tasks show their 1-based
  // position within their parent (childPosition+1); ghost/unordered show "N/A".
  const positionLabel = ghostMode
    ? 'N/A'
    : displayNumber != null
      ? String(displayNumber)
      : task.parentId != null
        ? String((task.childPosition ?? 0) + 1)
        : (task.agendaOrder != null ? String(task.agendaOrder) : 'N/A');
  // Row metadata visibility prefs (eye icon "Show on rows" popover).
  const [metaPrefs] = useMetaPrefs();
  const badgeVisible = (forceShowScore || isHovered) && metaPrefs.priority;

  // Meta strip width = sum of visible fixed slots + 8px gaps, so the strip
  // hugs the right edge and rows stay aligned for any pref combination.
  const metaSlotWidths = [
    metaPrefs.dealValue ? 56 : 0,
    metaPrefs.link ? 20 : 0,
    metaPrefs.areaIndicator ? 16 : 0,
    metaPrefs.source ? 20 : 0,
    20, // AI reasoning (always visible)
    20, // Kit status (always visible)
    metaPrefs.notifications ? 20 : 0,
    metaPrefs.dueDate ? 56 : 0,
  ].filter(Boolean);
  const metaStripWidth =
    metaSlotWidths.reduce((s, w) => s + w, 0) + Math.max(0, metaSlotWidths.length - 1) * 8;

  useEffect(() => {
    if (isEditingTitle && titleInputRef.current) {
      titleInputRef.current.focus();
      titleInputRef.current.select();
    }
  }, [isEditingTitle]);

  // Cleanup scroll timer on unmount
  useEffect(() => {
    return () => {
      if (scrollDecayTimer.current) {
        clearTimeout(scrollDecayTimer.current);
      }
    };
  }, []);

  // Handle hover for general card state
  const handleMouseEnter = useCallback(() => {
    setIsHovered(true);
  }, []);

  const handleMouseLeave = useCallback(() => {
    setIsHovered(false);
  }, []);

  const handleTitleClick = () => {
    if (task.status !== 'completed') {
      setIsEditingTitle(true);
    }
  };

  const handleTitleSave = () => {
    setIsEditingTitle(false);
    if (editedTitle.trim() && editedTitle !== task.title && onUpdate) {
      onUpdate({ ...task, title: editedTitle.trim() });
    } else {
      setEditedTitle(task.title);
    }
  };

  const handleTitleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === 'Enter') handleTitleSave();
    else if (e.key === 'Escape') {
      setEditedTitle(task.title);
      setIsEditingTitle(false);
    }
  };

  const triggerComplete = useCallback(() => {
    setShowStrikethrough(true);
    setTimeout(() => {
      setIsExiting(true);
      setTimeout(() => {
        onComplete(task.id);
      }, 300);
    }, 400);
  }, [onComplete, task.id]);

  // Handle trackpad horizontal scroll gesture
  const handleWheel = useCallback((e: React.WheelEvent) => {
    // Only respond to horizontal scroll (trackpad swipe)
    if (Math.abs(e.deltaY) > Math.abs(e.deltaX) * 1.5) {
      return;
    }
    
    if (Math.abs(e.deltaX) < 2) {
      return;
    }

    e.preventDefault();
    e.stopPropagation();

    if (scrollDecayTimer.current) {
      clearTimeout(scrollDecayTimer.current);
    }

    // Accumulate scroll (invert direction for natural feel)
    cumulativeScrollX.current -= e.deltaX;
    
    // Clamp to reasonable bounds - only allow right swipe (complete)
    const clampedX = Math.max(0, Math.min(150, cumulativeScrollX.current));
    x.set(clampedX);

    // Trigger complete at threshold
    if (!hasTriggeredAction.current && clampedX > SWIPE_THRESHOLD) {
      hasTriggeredAction.current = true;
      triggerComplete();
    }

    // Decay timer to reset position after pause
    scrollDecayTimer.current = setTimeout(() => {
      cumulativeScrollX.current = 0;
      hasTriggeredAction.current = false;
      x.set(0);
    }, 150);
  }, [x, triggerComplete]);

  // ── Auto-scroll ghost card to viewport center on mount ───────────────────────
  useEffect(() => {
    if (!ghostMode || !ghostCardRef.current) return;
    const el = ghostCardRef.current;
    const timer = setTimeout(() => {
      el.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }, 80);
    return () => clearTimeout(timer);
  // We only want this to fire when ghostMode first becomes true (on mount of ghost card)
   
  }, [ghostMode]);

  // Ghost-specific derived values — always solid left border only
  // Content opacity applied to inner content wrapper only (not container)
  const ghostContentOpacity = ghostMode
    ? isGhostSolidifying || isGhostSolid ? 1 : isGhostDismissing ? 0 : 0.75
    : 1;

  if (isExiting) {
    return (
      <motion.div
        initial={{ opacity: 1, x: 0 }}
        animate={{ opacity: 0, x: 300 }}
        transition={{ duration: 0.3, ease: 'easeOut' }}
        className="overflow-hidden"
      />
    );
  }

  return (
    <AnimatePresence>
      {(!ghostMode || !isGhostDismissing) && (
    <div
      ref={(node) => { setNodeRef(node); (ghostCardRef as React.MutableRefObject<HTMLDivElement | null>).current = node; }}
      style={{
        ...style,
      ...(ghostMode && !isGhostSolidifying && !isGhostSolid ? {
          // Ghost elevation: deeper shadow + 1px indigo spread under 6% opacity
          boxShadow: '0 8px 24px rgba(0,0,0,0.10), 0 2px 6px rgba(0,0,0,0.06), 0 0 0 1px rgba(79,70,229,0.04)',
          marginTop: '8px',
          marginBottom: '8px',
        } : {}),
      // Dim non-review cards during review mode
      ...(!ghostMode && isInReviewMode ? {
          opacity: 0.45,
          filter: 'saturate(0.7)',
          pointerEvents: 'none' as const,
          transition: 'opacity 300ms ease, filter 300ms ease',
        } : {}),
      }}
      data-task-card
      className={cn(
        'relative rounded-xl touch-manipulation',
        isDragging && 'cursor-grabbing',
      )}
      onMouseEnter={handleMouseEnter}
      onMouseLeave={handleMouseLeave}
      onClick={dismissAiBadge}
      onDoubleClick={(e) => {
        if (ghostMode || isInReviewMode) return;
        e.stopPropagation();
        onEdit(task);
      }}
    >
      {/* Swipeable inner wrapper */}
      <div 
        className="relative overflow-hidden rounded-xl"
        onWheel={ghostMode ? undefined : handleWheel}
      >
      {/* Background action revealed on swipe — hidden in ghost mode */}
      {!ghostMode && (
      <motion.div
        className="absolute inset-0 flex items-center justify-end px-6 rounded-xl"
        style={{ background }}
      >
        <motion.div
          className="flex items-center gap-2 text-white font-medium"
          style={{ opacity: rightOpacity }}
        >
          <Check className="w-5 h-5" />
          Complete
        </motion.div>
      </motion.div>
      )}

        <motion.div
          className={cn(
            'relative group border border-transparent rounded-lg px-3 py-2 overflow-hidden',
            isFocused && !ghostMode && 'ring-2 ring-togi-violet ring-offset-2 ring-offset-background',
            isDragging && !ghostMode && 'cursor-grabbing',
            className
          )}
           animate={ghostMode ? {
            background: 'hsl(260 60% 98%)',
          } : undefined}
          style={ghostMode ? {
            borderLeftWidth: '3px',
            borderLeftColor: (isGhostSolidifying || isGhostSolid) ? 'hsl(var(--accent))' : 'hsl(260 50% 80%)',
            borderLeftStyle: 'solid' as const,
            background: 'hsl(260 60% 98%)',
            border: '1px solid hsl(260 30% 90%)',
            borderLeft: `3px solid ${(isGhostSolidifying || isGhostSolid) ? 'hsl(var(--accent))' : 'hsl(260 50% 80%)'}`,
          } : {
            x: springX,
            borderLeftWidth: '3px',
            borderLeftColor: priorityStyle.borderColor,
            borderLeftStyle: 'solid',
            background: isNestTarget ? 'rgba(124, 92, 252, 0.12)' : 'hsl(var(--card))',
            border: isNestTarget ? '2px solid rgba(124, 92, 252, 0.5)' : '1px solid hsl(var(--border))',
            borderLeft: isNestTarget ? '4px solid rgba(124, 92, 252, 0.8)' : `3px solid ${priorityStyle.borderColor}`,
            boxShadow: isNestTarget ? '0 0 0 1px rgba(124, 92, 252, 0.15), 0 2px 8px rgba(124, 92, 252, 0.1)' : '0 1px 2px rgba(0,0,0,0.06)',
            transition: 'background 150ms ease, border-color 150ms ease, box-shadow 150ms ease',
          }}
          whileHover={ghostMode ? undefined : { 
            boxShadow: '0 4px 10px rgba(0,0,0,0.08)',
            transition: { duration: 0.2 }
          }}
        >
          {/* Ghost content wrapper — opacity applied to content only, not card container/bg/controls */}
          <div style={ghostMode && !isGhostSolidifying && !isGhostSolid ? { opacity: ghostContentOpacity } : undefined}>
          {/* Score circle + Drag handle — circle replaces dots on hover */}
      <div className="flex items-center gap-3">
        <button
          type="button"
          ref={ghostMode ? undefined : setActivatorNodeRef}
          {...(ghostMode ? {} : attributes)}
          {...(ghostMode ? {} : listeners)}
          onClick={(e) => { e.stopPropagation(); }}
          aria-label={ghostMode ? `Drag ${task.title}` : `Position ${positionLabel} — drag to reorder`}
          className={cn(
            'flex-shrink-0 relative w-[22px] h-[22px] -ml-0.5 flex items-center justify-center rounded-full bg-transparent border-0 p-0 touch-none select-none',
            !ghostMode && 'cursor-grab active:cursor-grabbing'
          )}
        >
          {/* Drag dots — fade out */}
          <div
            className="absolute inset-0 flex items-center justify-center text-muted-foreground/50"
            style={{
              opacity: badgeVisible ? 0 : 1,
              transform: `scale(${badgeVisible ? 0.6 : 1})`,
              transition: badgeVisible
                ? 'opacity 120ms ease-out, transform 120ms ease-out'
                : 'opacity 200ms ease-out 80ms, transform 200ms ease-out 80ms',
            }}
          >
            <GripVertical className="w-3.5 h-3.5" />
          </div>
          {/* Score circle — purple accent for unaccepted ghost cards, standard color otherwise */}
          {(() => {
            const ghostAccepted = ghostMode && (isGhostSolidifying || isGhostSolid);
            // Manual agenda position replaces the AI score. Ordered tasks show
            // their #; unordered / not-yet-accepted (ghost) show "N/A". Neutral
            // color since there's no score gradient anymore.
            const scoreColor = ghostMode && !ghostAccepted ? 'hsl(260 60% 55%)' : 'hsl(var(--muted-foreground))';
            const scoreValue = positionLabel;
            return (
            <div
              className="absolute inset-0 flex items-center justify-center rounded-full"
              style={{
                border: `2px solid ${scoreColor}`,
                backgroundColor: 'hsl(var(--card))',
                color: scoreColor,
                opacity: badgeVisible ? 1 : 0,
                transform: `scale(${badgeVisible ? 1 : 0.3}) rotate(${badgeVisible ? '0deg' : '-90deg'})`,
                transition: badgeVisible
                  ? 'opacity 180ms ease-out 60ms, transform 320ms cubic-bezier(0.34, 1.4, 0.64, 1) 60ms'
                  : 'opacity 120ms ease-in, transform 180ms cubic-bezier(0.4, 0, 0.2, 1)',
              }}
            >
              <span
                className="font-bold tabular-nums leading-none"
                style={{
                  fontSize: scoreValue.length > 2 ? '7px' : '10px',
                  opacity: badgeVisible ? 1 : 0,
                  transition: badgeVisible ? 'opacity 150ms ease-out 200ms' : 'opacity 80ms ease-out',
                }}
              >
                {scoreValue}
              </span>
            </div>
            );
          })()}
        </button>

        {/* Tree collapse chevron — shown when task has child tasks */}
        {hasChildren && !ghostMode && (
          <button
            onClick={(e) => { e.stopPropagation(); onToggleCollapse?.(); }}
            className="w-4 h-4 shrink-0 flex items-center justify-center text-muted-foreground hover:text-foreground transition-colors"
          >
            {isCollapsed ? <ChevronRight className="w-3.5 h-3.5" /> : <ChevronDown className="w-3.5 h-3.5" />}
          </button>
        )}

        {/* Checkbox — only for confirmed (non-ghost) cards */}
        {!ghostMode && (
        <div className="w-4 shrink-0 flex justify-center relative" onClick={(e) => e.stopPropagation()}>
              <div className="relative">
                <Checkbox
                  key="normal-checkbox"
                  checked={task.status === 'completed' || showStrikethrough}
                  onCheckedChange={() => { dismissAiBadge(); !showStrikethrough && triggerComplete(); }}
                  className="w-4 h-4 rounded-full border border-muted-foreground/40 data-[state=checked]:bg-accent data-[state=checked]:border-accent transition-all hover:scale-110 shrink-0"
                  style={{
                    transition: 'box-shadow 300ms ease-out',
                  }}
                />
              </div>
        </div>
        )}

        {/* Content */}
        <div className="flex-1 min-w-0 flex flex-col">
          <div className="flex items-center gap-2">
          {/* Title + Toggle grouped together */}
          <div className="flex items-center gap-0.5 min-w-0 flex-1" onClick={(e) => e.stopPropagation()}>
            {/* Ghost editing mode: title input */}
            {ghostMode && isGhostEditing ? (
              <input
                ref={ghostTitleInputRef}
                type="text"
                value={ghostEditTitle}
                onChange={(e) => setGhostEditTitle(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') handleGhostSaveAndAccept();
                  if (e.key === 'Escape') setGhostState('ghost');
                }}
                className="flex-1 text-sm font-medium bg-transparent border-b border-togi-violet/50 outline-none text-foreground"
              />
            ) : isEditingTitle && !ghostMode ? (
              <input
                ref={titleInputRef}
                type="text"
                value={editedTitle}
                onChange={(e) => setEditedTitle(e.target.value)}
                onBlur={handleTitleSave}
                onKeyDown={handleTitleKeyDown}
                className="flex-1 text-sm font-medium text-foreground bg-transparent border-b-2 border-togi-violet outline-none"
              />
            ) : (
              <>
                <h3
                  onClick={ghostMode ? undefined : handleTitleClick}
                  className={cn(
                    'text-sm leading-snug truncate relative',
                    ghostMode
                      ? 'cursor-default text-foreground font-semibold'
                      : 'text-foreground font-medium cursor-text hover:text-togi-violet transition-all',
                    (task.status === 'completed' || showStrikethrough) && !ghostMode && 'text-muted-foreground cursor-default'
                  )}
                >
                  <span className="relative">
                    {task.title}
                    {!ghostMode && (
                      <span 
                        className={cn(
                          'absolute left-0 top-1/2 h-[2px] bg-muted-foreground transition-all duration-300 ease-out',
                          showStrikethrough ? 'w-full' : 'w-0'
                        )}
                      />
                    )}
                  </span>
                </h3>
                {/* Subtasks Toggle - hidden in ghost mode, only when subtasks exist */}
                {!ghostMode && hasSubtasks && (
                  <button
                    onClick={(e) => {
                      e.stopPropagation();
                      setExpanded(!expanded);
                    }}
                    className="flex items-center gap-0.5 text-xs text-muted-foreground hover:text-foreground transition-colors shrink-0 ml-0.5"
                  >
                    {expanded ? <ChevronDown className="w-3 h-3" /> : <ChevronRight className="w-3 h-3" />}
                    <span className="tabular-nums">{completedSubtasks}/{totalSubtasks}</span>
                  </button>
                )}
              </>
            )}
          </div>
          {/* Inline Meta Icon Strip — fixed-width slots for perfect vertical alignment */}
          {!ghostMode && (
          <div className="flex items-center shrink-0" style={{ width: metaStripWidth, gap: 8 }} onClick={(e) => e.stopPropagation()}>
            {/* 1. Deal Value — fixed 56px slot, empty when no deal */}
            {metaPrefs.dealValue && (
            <div style={{ width: 56, display: 'flex', justifyContent: 'flex-end', flexShrink: 0 }}>
              {task.dealValue && (
                <span style={{ fontSize: 11, fontWeight: 600, color: '#64748B', whiteSpace: 'nowrap' }}>
                  {task.dealValue}
                </span>
              )}
            </div>
            )}

            {/* 1b. Attached Link — fixed 20px slot. Filled = open in new tab; empty = popover to add. */}
            {metaPrefs.link && (
            <div style={{ width: 20, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
              {task.link ? (
                <a
                  href={task.link}
                  target="_blank"
                  rel="noopener noreferrer"
                  title={task.linkLabel || task.link}
                  onClick={(e) => e.stopPropagation()}
                  className="p-0 inline-flex"
                  style={{ cursor: 'pointer', transition: 'opacity 200ms ease' }}
                  onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.opacity = '1'; }}
                  onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.opacity = '0.85'; }}
                >
                  <Link2 style={{ width: 14, height: 14, color: '#7C5CFC', opacity: 0.85 }} />
                </a>
              ) : (
                <Popover open={linkPopoverOpen} onOpenChange={setLinkPopoverOpen}>
                  <PopoverTrigger asChild>
                    <button
                      type="button"
                      title="Add link"
                      className="p-0 bg-transparent border-0"
                      style={{
                        cursor: 'pointer',
                        opacity: isHovered ? 0.7 : 0.3,
                        transition: 'opacity 200ms ease',
                        lineHeight: 0,
                      }}
                    >
                      <Link2 style={{ width: 14, height: 14, color: '#94A3B8' }} />
                    </button>
                  </PopoverTrigger>
                  <PopoverContent
                    align="end"
                    side="bottom"
                    sideOffset={6}
                    className="w-72 p-3"
                    onClick={(e) => e.stopPropagation()}
                  >
                    <LinkEditorForm
                      initialLink={task.link}
                      initialLabel={task.linkLabel}
                      onSave={(link, linkLabel) => {
                        onUpdate?.({ ...task, link, linkLabel });
                        setLinkPopoverOpen(false);
                      }}
                      onCancel={() => setLinkPopoverOpen(false)}
                    />
                  </PopoverContent>
                </Popover>
              )}
            </div>
            )}

            {/* 1c. Area pill — pastel letter chip; click to (re)assign area */}
            {metaPrefs.areaIndicator && (
            <div style={{ width: 16, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
              <AreaPill
                area={task.area}
                onChange={(area) => onUpdate?.({ ...task, area })}
              />
            </div>
            )}

            {/* 2. Source Icon — fixed 20px slot, always active (60% opacity) */}
            {metaPrefs.source && (
            <div style={{ width: 20, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
              <MetaTooltip
                label={
                  task.source === 'email' ? 'Detected from email'
                  : task.source === 'meeting' ? 'Detected from meeting'
                  : task.source === 'slack' ? 'Detected from Slack'
                  : task.source === 'calendar' ? 'Detected from calendar'
                  : 'Manually added'
                }
              >
                {task.source === 'email' ? (
                  <button
                    ref={emailIconRef}
                    onClick={() => {
                      if (task.sourceThreadId) {
                        setShowEmailThread(!showEmailThread);
                      } else if (task.sourceRef) {
                        toast(`Source: ${task.sourceRef}`);
                      }
                    }}
                    className="p-0"
                    style={{
                      cursor: task.sourceThreadId || task.sourceRef ? 'pointer' : 'default',
                      opacity: 0.6,
                      transition: 'opacity 200ms ease',
                    }}
                    onMouseEnter={(e) => { e.currentTarget.style.opacity = '1'; }}
                    onMouseLeave={(e) => { e.currentTarget.style.opacity = '0.6'; }}
                  >
                    <Mail style={{ width: 14, height: 14, color: '#94A3B8' }} />
                  </button>
                ) : task.source === 'meeting' ? (
                  <Video style={{ width: 14, height: 14, color: '#94A3B8', opacity: 0.6 }} />
                ) : task.source === 'slack' ? (
                  <svg viewBox="0 0 16 16" style={{ width: 14, height: 14, opacity: 0.6 }}>
                    <path d="M3.5 10a1.5 1.5 0 1 1 0-3H5v1.5A1.5 1.5 0 0 1 3.5 10zm2.5 0a1.5 1.5 0 0 1 3 0v3.5a1.5 1.5 0 0 1-3 0V10zm1.5-4a1.5 1.5 0 0 1 0-3H11v1.5A1.5 1.5 0 0 1 9.5 6h-2zM6 6a1.5 1.5 0 0 1-3 0V2.5a1.5 1.5 0 0 1 3 0V6zm4 1.5a1.5 1.5 0 1 1 0 3H8.5V9A1.5 1.5 0 0 1 10 7.5zm0-1.5a1.5 1.5 0 0 1 0-3h3.5a1.5 1.5 0 0 1 0 3H10zM6.5 10a1.5 1.5 0 0 1 0 3H3a1.5 1.5 0 0 1 0-3h3.5zm0-4a1.5 1.5 0 0 1 0-3H10a1.5 1.5 0 0 1 0 3H6.5z" fill="#94A3B8" />
                  </svg>
                ) : task.source === 'manual' ? (
                  <Pencil style={{ width: 14, height: 14, color: '#94A3B8', opacity: 0.6 }} />
                ) : task.source === 'calendar' ? (
                  <Calendar style={{ width: 14, height: 14, color: '#94A3B8', opacity: 0.6 }} />
                ) : (
                  <Mail style={{ width: 14, height: 14, color: '#94A3B8', opacity: 0.6 }} />
                )}
              </MetaTooltip>
            </div>
            )}

            {/* 3. AI Reasoning — fixed 20px slot. Click opens "Why this task?" dialog. */}
            <div style={{ width: 20, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
              {task.contextReasoning ? (
                <button
                  ref={brainIconRef}
                  type="button"
                  className="relative cursor-pointer bg-transparent border-0 p-0"
                  onClick={(e) => { e.stopPropagation(); setShowWhyDialog(true); }}
                  aria-label="Why this task?"
                >
                  <motion.div whileHover={{ scale: 1.1 }}>
                    <Brain
                      style={{
                        width: 14,
                        height: 14,
                        color: isMisprioritized ? '#F59E0B' : '#7C5CFC',
                        opacity: isHovered ? 1 : 0.6,
                        transition: 'opacity 200ms ease',
                      }}
                      className={cn(isMisprioritized && 'animate-pulse')}
                    />
                  </motion.div>
                </button>
              ) : (
                <Brain style={{ width: 14, height: 14, color: '#CBD5E1', opacity: 0.15 }} />
              )}
            </div>

            {/* 4. Kit Status — fixed 20px slot */}
            <div style={{ width: 20, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
              {task.subtasks && task.subtasks.length > 0 ? (
                <KitHoverPreview
                  subtasks={task.subtasks.map(st => ({
                    id: st.id,
                    title: st.title,
                    executor: st.subtaskType === 'kit-proposed' ? 'agent' as const : 'manual' as const,
                    status: st.completed ? 'done' as const : 'pending' as const,
                    completed: st.completed,
                  }))}
                  onOpenDetail={() => onEdit(task)}
                >
                  <motion.div whileHover={{ scale: 1.1 }} className="relative" style={{ cursor: 'pointer' }}>
                    <svg viewBox="0 0 16 16" fill="none" style={{ width: 14, height: 14 }}>
                      <path
                        d="M4 13C4 13 5 8 8 6C11 4 14 3 14 3C14 3 12 7 10 9C8 11 4 13 4 13Z"
                        fill="#F97316"
                        opacity={isHovered ? 1 : 0.6}
                        style={{ transition: 'opacity 200ms ease' }}
                      />
                    </svg>
                    {task.kitReviewCount && task.kitReviewCount > 0 && (
                      <span
                        className="absolute"
                        style={{
                          top: -2,
                          right: -2,
                          width: 6,
                          height: 6,
                          borderRadius: '50%',
                          backgroundColor: '#EF4444',
                        }}
                      />
                    )}
                  </motion.div>
                </KitHoverPreview>
              ) : (
                <svg viewBox="0 0 16 16" fill="none" style={{ width: 14, height: 14, opacity: 0.15 }}>
                  <path
                    d="M4 13C4 13 5 8 8 6C11 4 14 3 14 3C14 3 12 7 10 9C8 11 4 13 4 13Z"
                    fill="#F97316"
                  />
                </svg>
              )}
            </div>

            {/* 5. Reminder Bell — fixed 20px slot, clickable to set reminder */}
            {metaPrefs.notifications && (
            <div style={{ width: 20, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
              <HoverEditPopover
                trigger={
                  <Bell
                    style={{
                      width: 14,
                      height: 14,
                      color: task.reminderDate ? '#F59E0B' : '#CBD5E1',
                      fill: 'none',
                      strokeWidth: task.reminderDate ? 1.5 : 1,
                      opacity: 0.6,
                      cursor: 'pointer',
                      transition: 'opacity 200ms ease',
                    }}
                    onMouseEnter={(e) => { (e.currentTarget as SVGElement).style.opacity = '1'; }}
                    onMouseLeave={(e) => { (e.currentTarget as SVGElement).style.opacity = '0.6'; }}
                  />
                }
              >
                <div className="space-y-2">
                  <p className="text-xs font-medium text-foreground">Reminder</p>
                  {task.reminderDate && (
                    <p className="text-xs text-muted-foreground">{format(task.reminderDate, 'MMM d, h:mm a')}</p>
                  )}
                  <div className="flex gap-1 flex-wrap">
                    <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => {
                      const base = addDays(new Date(), 1);
                      onUpdate?.({ ...task, reminderDate: buildReminderDate(base, reminderHour, reminderMinute, reminderAmPm) });
                    }}>Tomorrow</Button>
                    <Button size="sm" variant="outline" className="h-6 px-2 text-xs" onClick={() => {
                      const base = addDays(new Date(), 7);
                      onUpdate?.({ ...task, reminderDate: buildReminderDate(base, reminderHour, reminderMinute, reminderAmPm) });
                    }}>Next week</Button>
                    {task.reminderDate && (
                      <Button size="sm" variant="outline" className="h-6 px-2 text-xs text-destructive" onClick={() => onUpdate?.({ ...task, reminderDate: undefined })}>Clear</Button>
                    )}
                  </div>
                  <CalendarComponent
                    mode="single"
                    selected={task.reminderDate}
                    onSelect={(date) => {
                      if (date) onUpdate?.({ ...task, reminderDate: buildReminderDate(date, reminderHour, reminderMinute, reminderAmPm) });
                    }}
                    className="rounded-md border pointer-events-auto"
                  />
                  {/* Time picker */}
                  <div className="flex items-center gap-2 pt-1 border-t border-border">
                    <select
                      value={reminderHour}
                      onChange={(e) => {
                        const h = parseInt(e.target.value);
                        setReminderHour(h);
                        if (task.reminderDate) onUpdate?.({ ...task, reminderDate: buildReminderDate(task.reminderDate, h, reminderMinute, reminderAmPm) });
                      }}
                      onClick={(e) => e.stopPropagation()}
                      className="flex-1 p-1.5 text-[11px] bg-muted rounded-md border border-border outline-none"
                    >
                      {Array.from({ length: 12 }, (_, i) => i + 1).map((h) => (
                        <option key={h} value={h}>{h}</option>
                      ))}
                    </select>
                    <span className="text-muted-foreground text-xs">:</span>
                    <select
                      value={reminderMinute}
                      onChange={(e) => {
                        const m = parseInt(e.target.value);
                        setReminderMinute(m);
                        if (task.reminderDate) onUpdate?.({ ...task, reminderDate: buildReminderDate(task.reminderDate, reminderHour, m, reminderAmPm) });
                      }}
                      onClick={(e) => e.stopPropagation()}
                      className="flex-1 p-1.5 text-[11px] bg-muted rounded-md border border-border outline-none"
                    >
                      {[0, 15, 30, 45].map((m) => (
                        <option key={m} value={m}>{m.toString().padStart(2, '0')}</option>
                      ))}
                    </select>
                    <div className="flex rounded-md overflow-hidden border border-border">
                      {(['AM', 'PM'] as const).map((ap) => (
                        <button
                          key={ap}
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            setReminderAmPm(ap);
                            if (task.reminderDate) onUpdate?.({ ...task, reminderDate: buildReminderDate(task.reminderDate, reminderHour, reminderMinute, ap) });
                          }}
                          className={`px-2 py-1 text-[10px] font-medium transition-colors ${reminderAmPm === ap ? 'bg-primary text-primary-foreground' : 'bg-card text-muted-foreground'}`}
                        >
                          {ap}
                        </button>
                      ))}
                    </div>
                  </div>
                </div>
              </HoverEditPopover>
            </div>
            )}

            {/* 6. Due Date — fixed 56px slot, anchored right */}
            {metaPrefs.dueDate && (
            <div style={{ width: 56, display: 'flex', justifyContent: 'flex-start', flexShrink: 0 }}>
              <HoverEditPopover
                trigger={
                  <span className="inline-flex items-center cursor-pointer" style={{ gap: 0 }}>
                    <Calendar style={{ width: 14, height: 14, color: '#94A3B8', flexShrink: 0, opacity: 0.6, marginRight: 2 }} />
                    <span style={{
                      fontSize: 11,
                      fontWeight: task.dueDate
                        ? isOverdue(task.dueDate) ? 600
                        : isToday(task.dueDate) ? 700
                        : 400
                        : 400,
                      color: task.dueDate
                        ? isOverdue(task.dueDate) ? '#EF4444'
                        : '#64748B'
                        : '#CBD5E1',
                      whiteSpace: 'nowrap',
                    }}>
                      {task.dueDate ? formatDueDate(task.dueDate) : 'N/A'}
                    </span>
                  </span>
                }
              >
                {(close) => (
                  <DueDatePicker
                    value={task.dueDate}
                    onChange={(d) => onUpdate?.({ ...task, dueDate: d })}
                    onClose={close}
                  />
                )}
              </HoverEditPopover>
            </div>
            )}
          </div>
          )}

          </div>{/* end title + meta row */}
          {/* Inline description — the action detail. Hidden when it just duplicates the
              title (composed rows set title == description), so the card isn't redundant. */}
          {!ghostMode && task.description && task.description.trim() !== (task.title || '').trim() && (
            <div className="mt-1">
              <span
                className="block line-clamp-2"
                style={{ fontSize: 12, lineHeight: '16px', color: 'rgba(124, 92, 252, 0.7)' }}
              >
                {task.description}
              </span>
            </div>
          )}
        </div>{/* end content column */}
      </div>

      {/* Decision band — ghost mode: Accept + source + brain + reasoning + timestamp + secondary actions */}

      </div>{/* end ghost content opacity wrapper */}

      {/* Expanded Description/Subtasks */}
      <AnimatePresence>
        {expanded && hasSubtasks && (
          <motion.div
            initial={{ height: 0, opacity: 0 }}
            animate={{ height: 'auto', opacity: 1 }}
            exit={{ height: 0, opacity: 0 }}
            transition={{ duration: 0.2 }}
            className="mt-2 ml-10 pl-3 border-l-2 border-border overflow-hidden"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Subtask list */}
            {hasSubtasks && (() => {
              if (useKit) {
                return (
                  <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                    {kitActive.map((st) => {
                      const state = getKitState(st);
                      return (
                        <div key={st.id} className="flex items-center" style={{ gap: 8 }}>
                          {state === 'review' && (
                            <Eye style={{ width: 16, height: 16, color: '#D97706', flexShrink: 0 }} />
                          )}
                          {state === 'running' && (
                            <div style={{ width: 16, height: 16, borderRadius: '50%', backgroundColor: '#F97316', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                              <div className="w-1.5 h-1.5 rounded-full bg-white" style={{ animation: 'pulse-dot 1.5s ease-in-out infinite' }} />
                            </div>
                          )}
                          {state === 'proposed' && (
                            <Wand2 style={{ width: 16, height: 16, color: '#F97316', flexShrink: 0 }} />
                          )}
                          {state === 'manual' && (
                            <Circle style={{ width: 16, height: 16, color: '#CBD5E1', flexShrink: 0 }} />
                          )}
                          <span style={{ fontSize: 13, color: '#475569' }}>
                            {st.title}
                          </span>
                        </div>
                      );
                    })}
                    {/* Show completed link */}
                    {kitDone.length > 0 && !showCompletedSubtasks && (
                      <button
                        onClick={() => setShowCompletedSubtasks(true)}
                        style={{ fontSize: 12, color: '#94A3B8', textAlign: 'left', paddingLeft: 24, marginTop: 2 }}
                        className="hover:underline"
                      >
                        Show completed ({kitDone.length})
                      </button>
                    )}
                    {showCompletedSubtasks && kitDone.map((st) => (
                      <div key={st.id} className="flex items-center" style={{ gap: 8 }}>
                        <div style={{ width: 16, height: 16, borderRadius: '50%', backgroundColor: 'rgba(16, 185, 129, 0.25)', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                          <Check style={{ width: 10, height: 10, color: '#10B981' }} />
                        </div>
                        <span style={{ fontSize: 13, color: '#94A3B8', textDecoration: 'line-through' }}>
                          {st.title}
                        </span>
                      </div>
                    ))}
                    {showCompletedSubtasks && kitDone.length > 0 && (
                      <button
                        onClick={() => setShowCompletedSubtasks(false)}
                        style={{ fontSize: 12, color: '#94A3B8', textAlign: 'left', paddingLeft: 24, marginTop: 2 }}
                        className="hover:underline"
                      >
                        Hide completed
                      </button>
                    )}
                  </div>
                );
              }

              const incomplete = task.subtasks.filter((s) => !s.completed);
              const completed = task.subtasks.filter((s) => s.completed);
              return (
                <div style={{ display: 'flex', flexDirection: 'column', gap: 6 }}>
                  {incomplete.map((subtask) => {
                    const type = subtask.subtaskType || 'manual';
                    return (
                      <div key={subtask.id} className="flex items-center" style={{ gap: 8 }}>
                        <button
                          onClick={(e) => { e.stopPropagation(); updateSubtaskMutation.mutate({ id: subtask.id, updates: { completed: true } }); }}
                          className="shrink-0 flex items-center justify-center"
                          style={{ background: 'none', border: 'none', padding: 0, cursor: 'pointer' }}
                        >
                          {type === 'kit-review' ? (
                            <Eye style={{ width: 16, height: 16, color: '#D97706' }} />
                          ) : type === 'kit-proposed' ? (
                            <Wand2 style={{ width: 16, height: 16, color: '#F97316' }} />
                          ) : (
                            <Circle style={{ width: 16, height: 16, color: '#CBD5E1' }} />
                          )}
                        </button>
                        <span style={{ fontSize: 13, color: '#475569' }}>
                          {subtask.title}
                        </span>
                      </div>
                    );
                  })}
                  {completed.length > 0 && !showCompletedSubtasks && (
                    <button
                      onClick={() => setShowCompletedSubtasks(true)}
                      style={{ fontSize: 12, color: '#94A3B8', textAlign: 'left', paddingLeft: 24, marginTop: 2 }}
                      className="hover:underline"
                    >
                      Show completed ({completed.length})
                    </button>
                  )}
                  {showCompletedSubtasks && completed.map((subtask) => (
                    <div key={subtask.id} className="flex items-center" style={{ gap: 8 }}>
                      <div style={{ width: 16, height: 16, borderRadius: '50%', backgroundColor: 'rgba(16, 185, 129, 0.25)', display: 'flex', alignItems: 'center', justifyContent: 'center', flexShrink: 0 }}>
                        <Check style={{ width: 10, height: 10, color: '#10B981' }} />
                      </div>
                      <span style={{ fontSize: 13, color: '#94A3B8', textDecoration: 'line-through' }}>
                        {subtask.title}
                      </span>
                    </div>
                  ))}
                  {showCompletedSubtasks && completed.length > 0 && (
                    <button
                      onClick={() => setShowCompletedSubtasks(false)}
                      style={{ fontSize: 12, color: '#94A3B8', textAlign: 'left', paddingLeft: 24, marginTop: 2 }}
                      className="hover:underline"
                    >
                      Hide completed
                    </button>
                  )}
                </div>
              );
            })()}
          </motion.div>
        )}
      </AnimatePresence>

      {/* Blocker line — only for pending tasks, hidden in ghost mode */}
      {task.status === 'pending' && !ghostMode && (
        <>
          <BlockerLine
            task={task}
            showPrompt={task.showBlockerPrompt}
            onUpdateBlocker={(blocker) => {
              onUpdate?.({
                ...task,
                blocker,
                showBlockerPrompt: false,
              });
            }}
            onPromptDone={() => {
              if (task.showBlockerPrompt) {
                onUpdate?.({ ...task, showBlockerPrompt: false });
              }
            }}
          />
          <PendingNudge
            task={task}
            onSnooze={() => {
              const snoozed = new Date();
              onUpdate?.({ ...task, pendingSince: snoozed });
            }}
            onDismiss={() => onDismissNudge?.(task.id)}
          />
        </>
      )}

      {/* Ghost controls row */}
      {ghostMode && ghostSuggestion && !hideGhostControls && (
        <>
          <AnimatePresence>
            {isGhostEditing && (
              <motion.div
                initial={{ height: 0, opacity: 0 }}
                animate={{ height: 'auto', opacity: 1 }}
                exit={{ height: 0, opacity: 0 }}
                transition={{ duration: 0.2, ease: 'easeOut' }}
                className="overflow-hidden"
              >
                <div className="ml-[58px] mt-2 space-y-2">
                  <div className="flex items-center gap-3">
                    <div className="flex items-center gap-1.5">
                      <Clock className="w-3 h-3 text-muted-foreground/60 shrink-0" />
                      <input
                        type="text"
                        value={ghostEditMinutes}
                        onChange={(e) => setGhostEditMinutes(e.target.value)}
                        placeholder="e.g. 30"
                        className="w-14 text-xs bg-muted/40 border border-border/60 rounded px-1.5 py-0.5 outline-none focus:border-togi-violet/50 text-foreground"
                      />
                      <span className="text-xs text-muted-foreground">min</span>
                    </div>
                    <div className="flex items-center gap-1.5">
                      <Calendar className="w-3 h-3 text-muted-foreground/60 shrink-0" />
                      <input
                        type="date"
                        value={ghostEditDueDate}
                        onChange={(e) => setGhostEditDueDate(e.target.value)}
                        className="text-xs bg-muted/40 border border-border/60 rounded px-1.5 py-0.5 outline-none focus:border-togi-violet/50 text-foreground"
                      />
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      onClick={handleGhostSaveAndAccept}
                      className="flex items-center gap-1 text-xs font-medium px-2.5 py-1 rounded-md bg-togi-sage/15 text-togi-sage hover:bg-togi-sage/25 transition-colors"
                    >
                      <Check className="w-3 h-3" />
                      Save & Accept
                    </button>
                    <button
                      onClick={() => setGhostState('ghost')}
                      className="text-xs text-muted-foreground hover:text-foreground transition-colors"
                    >
                      Cancel
                    </button>
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>

          <AnimatePresence>
            {!isGhostEditing && !isGhostSolidifying && !isGhostSolid && (
              <motion.div
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
                transition={{ duration: 0.18, ease: 'easeOut' }}
                className="overflow-hidden"
              >
                <div className="ml-[34px] mt-1.5 flex items-center gap-2">
                  {/* Accept button */}
                  <button
                    onClick={() => triggerGhostAccept()}
                    className="inline-flex items-center gap-1 text-white font-medium transition-colors duration-150 focus:outline-none shrink-0"
                    style={{
                      fontSize: '11.5px',
                      padding: '3px 10px',
                      borderRadius: '5px',
                      background: 'hsl(var(--togi-sage))',
                    }}
                    onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.background = 'hsl(152 55% 38%)'; }}
                    onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.background = 'hsl(var(--togi-sage))'; }}
                  >
                    <Check style={{ width: '12px', height: '12px' }} />
                    Accept
                  </button>

                  {/* Source icon */}
                  <SourceContextPanel suggestion={ghostSuggestion}>
                    {ghostSuggestion.source === 'email' ? (
                      <Mail className="w-3 h-3 shrink-0 text-muted-foreground" />
                    ) : (
                      <Calendar className="w-3 h-3 shrink-0 text-muted-foreground" />
                    )}
                  </SourceContextPanel>

                  {/* Brain icon */}
                  <Brain className="w-3 h-3 shrink-0" style={{ color: 'hsl(260 50% 65%)' }} />

                  {/* AI reasoning */}
                  {ghostSuggestion.reasoning && (
                    <span className="text-[11px] text-muted-foreground leading-none truncate min-w-0">
                      {ghostSuggestion.reasoning}
                    </span>
                  )}

                  {/* Timestamp */}
                  <span className="text-[11px] text-muted-foreground/40 leading-none shrink-0">
                    {formatTimeAgo(ghostSuggestion.createdAt)}
                  </span>

                  {/* Secondary actions — hover-reveal */}
                  <div
                    className="flex items-center shrink-0 ml-auto"
                    style={{
                      gap: '2px',
                      opacity: isHovered ? 0.45 : 0,
                      transition: 'opacity 150ms ease',
                      pointerEvents: isHovered ? 'auto' : 'none',
                    }}
                  >
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          onClick={isGhostFirst ? undefined : onGhostMoveUp}
                          disabled={isGhostFirst}
                          className="p-0.5 rounded transition-colors"
                          style={{ color: isGhostFirst ? '#d1d5db' : '#9ca3af', cursor: isGhostFirst ? 'not-allowed' : 'pointer' }}
                        >
                          <ArrowUp style={{ width: '12px', height: '12px' }} />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="bottom" className="text-xs">Move up</TooltipContent>
                    </Tooltip>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          onClick={isGhostLast ? undefined : onGhostMoveDown}
                          disabled={isGhostLast}
                          className="p-0.5 rounded transition-colors"
                          style={{ color: isGhostLast ? '#d1d5db' : '#9ca3af', cursor: isGhostLast ? 'not-allowed' : 'pointer' }}
                        >
                          <ArrowDown style={{ width: '12px', height: '12px' }} />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="bottom" className="text-xs">Move down</TooltipContent>
                    </Tooltip>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          onClick={() => setGhostState('editing')}
                          className="p-0.5 rounded transition-colors"
                          style={{ color: '#9ca3af' }}
                        >
                          <Pencil style={{ width: '11px', height: '11px' }} />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="bottom" className="text-xs">Edit</TooltipContent>
                    </Tooltip>
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <button
                          onClick={triggerGhostDismiss}
                          className="p-0.5 rounded transition-colors"
                          style={{ color: '#d1d5db' }}
                          onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#ef4444'; }}
                          onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#d1d5db'; }}
                        >
                          <X style={{ width: '11px', height: '11px' }} />
                        </button>
                      </TooltipTrigger>
                      <TooltipContent side="bottom" className="text-xs">Dismiss</TooltipContent>
                    </Tooltip>
                  </div>
                </div>
              </motion.div>
            )}
          </AnimatePresence>


          {/* Ghost title input (editing mode) */}
          <AnimatePresence>
            {isGhostEditing && (
              <motion.div
                key="ghost-title-edit"
                initial={{ opacity: 0 }}
                animate={{ opacity: 1 }}
                exit={{ opacity: 0 }}
                className="absolute inset-0 pointer-events-none"
              />
            )}
          </AnimatePresence>

          {/* Keyframe animation for dashed border */}
          <style>{`
            @keyframes ghost-border-pulse {
              0%, 100% { opacity: 0.65; }
              50%       { opacity: 1; }
            }
          `}</style>
        </>
      )}
        </motion.div>
      </div>

      {/* Email Preview */}
      {!ghostMode && task.source === 'email' && task.sourceThreadId && (
        <EmailPreview
          threadId={task.sourceThreadId}
          sourceRef={task.sourceSubject ?? task.sourceRef}
          anchorRef={emailIconRef as React.RefObject<HTMLElement>}
          open={showEmailThread}
          onClose={() => setShowEmailThread(false)}
        />
      )}

      {/* Why this task? — opened from the brain icon click */}
      <WhyThisTaskDialog
        task={task}
        open={showWhyDialog}
        onOpenChange={setShowWhyDialog}
      />
    </div>
      )}
    </AnimatePresence>
  );
}

// Rollout 05 P4: the task list re-renders on any task change; memo stops every
// untouched card from re-rendering with it (the optimistic updates in useApi
// already preserve unchanged object references, so the shallow compare works).
export const SortableTaskCard = memo(SortableTaskCardInner);
