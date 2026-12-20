import { Search, Plus, BarChart3, PieChart, Clock, Calendar, Bell, X, Check, ChevronLeft, Upload, Settings as SettingsIcon, LogOut } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '@/contexts/AuthContext';
import { DropdownMenuSeparator } from '@/components/ui/dropdown-menu';
import { Button } from '@/components/ui/button';
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from '@/components/ui/dropdown-menu';
import { KeyboardShortcutsTooltip } from '@/components/ui/keyboard-shortcuts-tooltip';
import { ThemeToggle } from '@/components/ui/theme-toggle';
import { cn } from '@/lib/utils';
import {
  DndContext,
  DragEndEvent,
  DragOverEvent,
  closestCenter,
  PointerSensor,
  useSensor,
  useSensors,
  useDroppable,
} from '@dnd-kit/core';
import {
  SortableContext,
  horizontalListSortingStrategy,
  arrayMove,
  useSortable,
} from '@dnd-kit/sortable';
import { CSS } from '@dnd-kit/utilities';
import { useState, useRef, useEffect, useCallback } from 'react';
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from '@/components/ui/tooltip';
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from '@/components/ui/popover';
import { Calendar as CalendarComponent } from '@/components/ui/calendar';
import { motion } from 'framer-motion';
import { addDays, addHours, nextMonday, setHours, setMinutes, startOfDay } from 'date-fns';

export type StatCardId = 'activity' | 'priority' | 'time-queued';
const ALL_STAT_CARDS: StatCardId[] = ['activity', 'priority', 'time-queued'];

interface HeaderProps {
  onAddTask: () => void;
  onImportCsv?: () => void;
  onQuickAddCommitment?: (title: string, meta?: { dueDate?: Date; reminder?: Date }) => void;
  onSearch?: (query: string) => void;
  statsOrder: StatCardId[];
  onStatsOrderChange: (order: StatCardId[]) => void;
}

const statCardMeta: Record<StatCardId, { icon: React.ElementType; label: string }> = {
  activity: { icon: BarChart3, label: 'Activity' },
  priority: { icon: PieChart, label: 'Priority' },
  'time-queued': { icon: Clock, label: 'Time Queued' },
};

function SortableStatChip({ id }: { id: StatCardId }) {
  const { attributes, listeners, setNodeRef, transform, transition, isDragging } = useSortable({ id });
  const meta = statCardMeta[id];
  const Icon = meta.icon;
  const style: React.CSSProperties = { transform: CSS.Transform.toString(transform), transition, zIndex: isDragging ? 50 : undefined };

  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <div ref={setNodeRef} style={style} {...attributes} {...listeners}
          className={cn('flex items-center justify-center w-9 h-9 rounded-lg border border-border bg-card/80 cursor-grab active:cursor-grabbing select-none transition-all duration-150', 'hover:border-togi-violet/30 hover:bg-togi-violet/5', isDragging && 'opacity-50 shadow-lg scale-105')}>
          <Icon className="w-4 h-4 text-muted-foreground" />
        </div>
      </TooltipTrigger>
      <TooltipContent><p>{meta.label}</p></TooltipContent>
    </Tooltip>
  );
}

function HiddenStatChip({ id, onRestore }: { id: StatCardId; onRestore: (id: StatCardId) => void }) {
  const meta = statCardMeta[id];
  const Icon = meta.icon;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <button onClick={() => onRestore(id)} className="flex items-center justify-center w-9 h-9 rounded-lg border border-dashed border-muted-foreground/20 bg-muted/30 hover:bg-muted/50 hover:border-muted-foreground/40 transition-all duration-150">
          <Icon className="w-4 h-4 text-muted-foreground/40" />
        </button>
      </TooltipTrigger>
      <TooltipContent><p>Show {meta.label}</p></TooltipContent>
    </Tooltip>
  );
}

function RemoveDropZone({ isOver }: { isOver: boolean }) {
  return (
    <div className={cn('flex items-center justify-center w-9 h-9 rounded-lg border-2 border-dashed transition-all duration-200', isOver ? 'border-destructive bg-destructive/10 scale-110' : 'border-muted-foreground/20 bg-muted/20')}>
      <X className={cn('w-4 h-4 transition-colors', isOver ? 'text-destructive' : 'text-muted-foreground/30')} />
    </div>
  );
}

type BarMode = 'add' | 'search';

const TOGI_PURPLE = '#7C5CFC';

interface ReminderOption {
  label: string;
  getDate: () => Date;
}

const REMINDER_PRESETS: ReminderOption[] = [
  { label: 'In 1 hour', getDate: () => addHours(new Date(), 1) },
  { label: 'Tomorrow 9 AM', getDate: () => setHours(setMinutes(addDays(startOfDay(new Date()), 1), 0), 9) },
  { label: 'In 2 days', getDate: () => addDays(new Date(), 2) },
  { label: 'Next Monday 9 AM', getDate: () => setHours(setMinutes(nextMonday(new Date()), 0), 9) },
];

export function Header({ onAddTask, onImportCsv, onQuickAddCommitment, onSearch, statsOrder, onStatsOrderChange }: HeaderProps) {
  const navigate = useNavigate();
  const { logout } = useAuth();
  const [isDraggingChip, setIsDraggingChip] = useState(false);
  const [isOverRemove, setIsOverRemove] = useState(false);
  const [mode, setMode] = useState<BarMode>('add');
  const [isFocused, setIsFocused] = useState(false);
  const [inputValue, setInputValue] = useState('');
  const inputRef = useRef<HTMLInputElement>(null);

  // Quick-add metadata state
  const [quickDueDate, setQuickDueDate] = useState<Date | null>(null);
  const [dueDateHour, setDueDateHour] = useState(11);
  const [dueDateMinute, setDueDateMinute] = useState(59);
  const [dueDateAmPm, setDueDateAmPm] = useState<'AM' | 'PM'>('PM');
  const [quickReminder, setQuickReminder] = useState<Date | null>(null);

  // Popover open states — only one at a time
  const [calendarOpen, setCalendarOpen] = useState(false);
  const [reminderOpen, setReminderOpen] = useState(false);
  const [reminderCustom, setReminderCustom] = useState(false);
  const [customReminderDate, setCustomReminderDate] = useState<Date | undefined>(undefined);
  const [customHour, setCustomHour] = useState(9);
  const [customMinute, setCustomMinute] = useState(0);
  const [customAmPm, setCustomAmPm] = useState<'AM' | 'PM'>('AM');

  const buildDateWithTime = (date: Date, hour: number, minute: number, ampm: 'AM' | 'PM') => {
    const h = ampm === 'PM' && hour < 12 ? hour + 12 : ampm === 'AM' && hour === 12 ? 0 : hour;
    return setHours(setMinutes(date, minute), h);
  };

  const { setNodeRef: removeRef } = useDroppable({ id: 'remove-stat' });
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 5 } }));
  const hiddenCards = ALL_STAT_CARDS.filter((id) => !statsOrder.includes(id));

  const closeAllPopovers = useCallback(() => {
    setCalendarOpen(false);
    setReminderOpen(false);
    setReminderCustom(false);
  }, []);

  const resetMeta = useCallback(() => {
    setQuickDueDate(null);
    setQuickReminder(null);
    closeAllPopovers();
  }, [closeAllPopovers]);

  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      const tag = (e.target as HTMLElement)?.tagName;
      const isInput = tag === 'INPUT' || tag === 'TEXTAREA' || (e.target as HTMLElement)?.isContentEditable;
      if (e.key === '/' && !e.ctrlKey && !e.metaKey && !e.altKey && !isInput) {
        e.preventDefault();
        setMode('add');
        inputRef.current?.focus();
      }
      if (e.key === 'k' && (e.metaKey || e.ctrlKey)) {
        e.preventDefault();
        setMode('search');
        inputRef.current?.focus();
      }
    };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, []);

  const switchMode = useCallback((newMode: BarMode) => {
    setMode(newMode);
    setInputValue('');
    if (newMode === 'add') onSearch?.('');
    closeAllPopovers();
    inputRef.current?.focus();
  }, [closeAllPopovers, onSearch]);

  const handleKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    if (e.key === 'Enter' && mode === 'add') {
      const val = inputValue.trim();
      if (val && onQuickAddCommitment) {
        const dueDateWithTime = quickDueDate
          ? buildDateWithTime(quickDueDate, dueDateHour, dueDateMinute, dueDateAmPm)
          : undefined;
        onQuickAddCommitment(val, {
          dueDate: dueDateWithTime,
          reminder: quickReminder || undefined,
        });
        setInputValue('');
        resetMeta();
      }
    }
    if (e.key === 'Escape') {
      setInputValue('');
      resetMeta();
      setMode('add');
      onSearch?.('');
      inputRef.current?.blur();
    }
  };

  const handleBlur = () => {
    // Don't blur if a popover is open
    if (calendarOpen || reminderOpen) return;
    setIsFocused(false);
    setTimeout(() => {
      if (calendarOpen || reminderOpen) return;
      // Bug 9: in search mode, KEEP the query across blur. Only switch back
      // to "add" mode when the user has explicitly cleared the search.
      if (mode === 'search') {
        if (!inputValue) setMode('add');
        return;
      }
      setMode('add');
      if (!inputValue) resetMeta();
    }, 200);
  };

  const handleDragStart = () => setIsDraggingChip(true);
  const handleDragOver = (event: DragOverEvent) => { setIsOverRemove(event.over?.id === 'remove-stat'); };
  const handleDragEnd = (event: DragEndEvent) => {
    const { active, over } = event;
    setIsDraggingChip(false);
    setIsOverRemove(false);
    if (!over) return;
    if (over.id === 'remove-stat') { onStatsOrderChange(statsOrder.filter((id) => id !== active.id)); return; }
    if (active.id === over.id) return;
    const oldIndex = statsOrder.indexOf(active.id as StatCardId);
    const newIndex = statsOrder.indexOf(over.id as StatCardId);
    if (oldIndex === -1 || newIndex === -1) return;
    onStatsOrderChange(arrayMove(statsOrder, oldIndex, newIndex));
  };
  const handleRestore = (id: StatCardId) => { onStatsOrderChange([...statsOrder, id]); };

  const isAdd = mode === 'add';
  const showIcons = (isFocused || !!inputValue) && isAdd;

  // Icon colors based on set values
  const calendarIconColor = quickDueDate ? TOGI_PURPLE : undefined;
  const bellIconColor = quickReminder ? TOGI_PURPLE : undefined;

  return (
    <header className="h-14 bg-card/50 backdrop-blur-sm border-b border-border sticky top-0 z-40">
      <div className="h-full px-6 flex items-center justify-between gap-4">
        {/* Left: Draggable stat card chips */}
        <DndContext sensors={sensors} collisionDetection={closestCenter} onDragStart={handleDragStart} onDragOver={handleDragOver} onDragEnd={handleDragEnd}>
          <SortableContext items={statsOrder} strategy={horizontalListSortingStrategy}>
            <div className="flex items-center gap-1.5">
              {statsOrder.map((id) => (<SortableStatChip key={id} id={id} />))}
              {isDraggingChip && (<div ref={removeRef}><RemoveDropZone isOver={isOverRemove} /></div>)}
              {hiddenCards.map((id) => (<HiddenStatChip key={id} id={id} onRestore={handleRestore} />))}
            </div>
          </SortableContext>
        </DndContext>

        {/* Center: Dual-mode Add/Search bar */}
        <div className="flex-1 max-w-md">
          <div className="relative">
            {/* Left icons — swap positions based on mode */}
            <div className="absolute left-3 top-1/2 -translate-y-1/2 z-10 flex items-center gap-1.5"
              style={{ flexDirection: isAdd ? 'row' : 'row-reverse' }}>
              <motion.button layout layoutId="bar-icon-search" className="cursor-pointer flex items-center justify-center"
                onClick={() => switchMode(isAdd ? 'search' : 'add')} onMouseDown={(e) => e.preventDefault()} tabIndex={-1} type="button" transition={{ duration: 0.15 }}>
                <Search className={cn('w-4 h-4 text-muted-foreground transition-opacity duration-150', isAdd ? 'opacity-35 hover:opacity-70' : 'opacity-100')} />
              </motion.button>
              <motion.button layout layoutId="bar-icon-plus" className="cursor-pointer flex items-center justify-center"
                onClick={() => { if (!isAdd) switchMode('add'); }} onMouseDown={(e) => e.preventDefault()} tabIndex={-1} type="button" transition={{ duration: 0.15 }}>
                <Plus className={cn('w-4 h-4 text-muted-foreground transition-opacity duration-150', isAdd ? 'opacity-100' : 'opacity-35 hover:opacity-70')} />
              </motion.button>
            </div>

            <input
              ref={inputRef}
              type="text"
              value={inputValue}
              onChange={(e) => {
                setInputValue(e.target.value);
                if (mode === 'search') onSearch?.(e.target.value);
              }}
              onKeyDown={handleKeyDown}
              onFocus={() => setIsFocused(true)}
              onBlur={handleBlur}
              placeholder={isAdd ? 'Add a commitment…' : 'Search tasks, emails, meetings…'}
              className={cn(
                'flex h-10 w-full rounded-md border pl-14 py-2 text-sm ring-offset-background transition-colors',
                'placeholder:text-muted-foreground/50 focus-visible:outline-none',
                isFocused ? 'border-primary/20 bg-card' : 'bg-secondary/50 border-transparent',
                showIcons ? 'pr-[120px]' : 'pr-8'
              )}
            />

            {/* Right-side metadata icons inside the bar */}
            <div
              className={cn(
                'absolute right-3 top-1/2 -translate-y-1/2 flex items-center gap-2 transition-all duration-150',
                showIcons ? 'opacity-100 pointer-events-auto' : 'opacity-0 pointer-events-none'
              )}
            >
              {/* Calendar icon */}
              <Popover open={calendarOpen} onOpenChange={(open) => {
                if (open) { setReminderOpen(false); }
                setCalendarOpen(open);
                if (open) { setIsFocused(true); }
              }}>
                <PopoverTrigger asChild>
                  <button type="button" className="transition-colors duration-150 hover:opacity-80"
                    style={{ color: calendarIconColor || '#94A3B8' }}
                    onMouseDown={(e) => e.preventDefault()}>
                    <Calendar size={16} />
                  </button>
                </PopoverTrigger>
                <PopoverContent className="w-auto p-0" align="end" sideOffset={6}
                  style={{ borderRadius: 12, boxShadow: '0 4px 16px rgba(0,0,0,0.08), 0 1px 4px rgba(0,0,0,0.04)' }}
                  onOpenAutoFocus={(e) => e.preventDefault()}>
                  <div className="p-3">
                    <CalendarComponent
                      mode="single"
                      selected={quickDueDate || undefined}
                      onSelect={(date) => { setQuickDueDate(date || null); }}
                      className="p-0 pointer-events-auto"
                    />
                    {/* Time picker */}
                    <div className="flex items-center gap-2 pt-2 mt-2 border-t border-border">
                      <select value={dueDateHour} onChange={(e) => setDueDateHour(parseInt(e.target.value))}
                        className="flex-1 p-1.5 text-[11px] bg-muted rounded-md border border-border outline-none">
                        {Array.from({ length: 12 }, (_, i) => i + 1).map((h) => (
                          <option key={h} value={h}>{h}</option>
                        ))}
                      </select>
                      <span className="text-muted-foreground text-xs">:</span>
                      <select value={dueDateMinute} onChange={(e) => setDueDateMinute(parseInt(e.target.value))}
                        className="flex-1 p-1.5 text-[11px] bg-muted rounded-md border border-border outline-none">
                        {[0, 15, 30, 45].map((m) => (
                          <option key={m} value={m}>{m.toString().padStart(2, '0')}</option>
                        ))}
                      </select>
                      <div className="flex rounded-md overflow-hidden border border-border">
                        <button type="button" onClick={() => setDueDateAmPm('AM')}
                          className={cn('px-2 py-1 text-[10px] font-medium transition-colors', dueDateAmPm === 'AM' ? 'bg-primary text-primary-foreground' : 'bg-card text-muted-foreground')}>
                          AM
                        </button>
                        <button type="button" onClick={() => setDueDateAmPm('PM')}
                          className={cn('px-2 py-1 text-[10px] font-medium transition-colors', dueDateAmPm === 'PM' ? 'bg-primary text-primary-foreground' : 'bg-card text-muted-foreground')}>
                          PM
                        </button>
                      </div>
                    </div>
                    <div className="flex items-center gap-3 mt-2 pt-2 border-t border-border">
                      <button type="button"
                        className="text-[12px] font-semibold transition-colors"
                        style={{ color: TOGI_PURPLE }}
                        onClick={() => { setQuickDueDate(new Date()); setCalendarOpen(false); inputRef.current?.focus(); }}>
                        Today
                      </button>
                      {quickDueDate && (
                        <button type="button"
                          className="text-[12px] font-semibold transition-colors"
                          style={{ color: '#94A3B8' }}
                          onClick={() => { setQuickDueDate(null); setCalendarOpen(false); inputRef.current?.focus(); }}>
                          Clear
                        </button>
                      )}
                      {quickDueDate && (
                        <button type="button"
                          className="ml-auto text-[12px] font-semibold transition-colors text-white px-2.5 py-1 rounded-md"
                          style={{ background: TOGI_PURPLE }}
                          onClick={() => { setCalendarOpen(false); inputRef.current?.focus(); }}>
                          Done
                        </button>
                      )}
                    </div>
                  </div>
                </PopoverContent>
              </Popover>

              {/* Bell icon */}
              <Popover open={reminderOpen} onOpenChange={(open) => {
                if (open) { setCalendarOpen(false); setReminderCustom(false); }
                setReminderOpen(open);
                if (open) { setIsFocused(true); }
              }}>
                <PopoverTrigger asChild>
                  <button type="button" className="transition-colors duration-150 hover:opacity-80"
                    style={{ color: bellIconColor || '#94A3B8' }}
                    onMouseDown={(e) => e.preventDefault()}>
                    <Bell size={16} />
                  </button>
                </PopoverTrigger>
                <PopoverContent className={cn(reminderCustom ? 'w-auto' : 'w-[200px]', 'p-2')} align="end" sideOffset={6}
                  style={{ borderRadius: 12, boxShadow: '0 4px 16px rgba(0,0,0,0.08), 0 1px 4px rgba(0,0,0,0.04)' }}
                  onOpenAutoFocus={(e) => e.preventDefault()}>
                  {!reminderCustom ? (
                    <div className="flex flex-col gap-0.5">
                      {REMINDER_PRESETS.map((opt) => {
                        const isSelected = quickReminder && opt.getDate().getTime() === quickReminder.getTime();
                        return (
                          <button key={opt.label} type="button"
                            className="flex items-center justify-between h-9 px-2.5 rounded-lg text-[13px] font-medium transition-colors"
                            style={{
                              color: isSelected ? TOGI_PURPLE : '#334155',
                              fontWeight: isSelected ? 600 : 500,
                              background: isSelected ? `rgba(124, 92, 252, 0.06)` : undefined,
                            }}
                            onMouseEnter={(e) => { if (!isSelected) e.currentTarget.style.background = 'rgba(124, 92, 252, 0.06)'; }}
                            onMouseLeave={(e) => { if (!isSelected) e.currentTarget.style.background = 'transparent'; }}
                            onClick={() => { setQuickReminder(opt.getDate()); setReminderOpen(false); inputRef.current?.focus(); }}>
                            <span>{opt.label}</span>
                            {isSelected && <Check size={14} style={{ color: TOGI_PURPLE }} />}
                          </button>
                        );
                      })}
                      <button type="button"
                        className="flex items-center h-9 px-2.5 rounded-lg text-[13px] font-medium transition-colors"
                        style={{ color: '#64748B' }}
                        onMouseEnter={(e) => { e.currentTarget.style.background = 'rgba(124, 92, 252, 0.06)'; }}
                        onMouseLeave={(e) => { e.currentTarget.style.background = 'transparent'; }}
                        onClick={() => setReminderCustom(true)}>
                        Custom…
                      </button>
                      {quickReminder && (
                        <div className="pt-2 mt-1 border-t" style={{ borderColor: '#F1F5F9' }}>
                          <button type="button" className="text-[12px] font-semibold px-2.5" style={{ color: '#94A3B8' }}
                            onClick={() => { setQuickReminder(null); setReminderOpen(false); inputRef.current?.focus(); }}>
                            Clear
                          </button>
                        </div>
                      )}
                    </div>
                  ) : (
                    <div className="space-y-2">
                      <button type="button" className="text-[12px] flex items-center gap-1 mb-1" style={{ color: '#94A3B8' }}
                        onClick={() => setReminderCustom(false)}>
                        <ChevronLeft size={12} /> Back
                      </button>
                      <CalendarComponent
                        mode="single"
                        selected={customReminderDate}
                        onSelect={setCustomReminderDate}
                        className="p-0 pointer-events-auto"
                      />
                      <div className="flex items-center gap-2 pt-2 border-t border-border">
                        <select value={customHour} onChange={(e) => setCustomHour(parseInt(e.target.value))}
                          className="flex-1 p-1.5 text-[11px] bg-muted rounded-md border-none">
                          {Array.from({ length: 12 }, (_, i) => i + 1).map((h) => (
                            <option key={h} value={h}>{h}</option>
                          ))}
                        </select>
                        <span className="text-muted-foreground text-xs">:</span>
                        <select value={customMinute} onChange={(e) => setCustomMinute(parseInt(e.target.value))}
                          className="flex-1 p-1.5 text-[11px] bg-muted rounded-md border-none">
                          {[0, 15, 30, 45].map((m) => (
                            <option key={m} value={m}>{m.toString().padStart(2, '0')}</option>
                          ))}
                        </select>
                        <div className="flex rounded-md overflow-hidden border border-border">
                          <button type="button" onClick={() => setCustomAmPm('AM')}
                            className={cn('px-2 py-1 text-[10px] font-medium transition-colors', customAmPm === 'AM' ? 'bg-primary text-primary-foreground' : 'bg-card text-muted-foreground')}>
                            AM
                          </button>
                          <button type="button" onClick={() => setCustomAmPm('PM')}
                            className={cn('px-2 py-1 text-[10px] font-medium transition-colors', customAmPm === 'PM' ? 'bg-primary text-primary-foreground' : 'bg-card text-muted-foreground')}>
                            PM
                          </button>
                        </div>
                      </div>
                      <button type="button"
                        className="w-full py-2 rounded-lg text-[13px] font-semibold text-white transition-colors"
                        style={{ background: TOGI_PURPLE }}
                        onClick={() => {
                          if (customReminderDate) {
                            const h = customAmPm === 'PM' && customHour < 12 ? customHour + 12 : customAmPm === 'AM' && customHour === 12 ? 0 : customHour;
                            const d = setHours(setMinutes(customReminderDate, customMinute), h);
                            setQuickReminder(d);
                          }
                          setReminderOpen(false);
                          setReminderCustom(false);
                          inputRef.current?.focus();
                        }}>
                        Set
                      </button>
                    </div>
                  )}
                </PopoverContent>
              </Popover>

            </div>

            {/* Keyboard hint — only when unfocused in add mode */}
            {!isFocused && isAdd && !inputValue && (
              <span className="absolute right-3 top-1/2 -translate-y-1/2 text-[11px] text-muted-foreground/25 font-mono pointer-events-none">/</span>
            )}
          </div>
        </div>

        {/* Right: Actions */}
        <div className="flex items-center gap-1">
          <ThemeToggle />
          <KeyboardShortcutsTooltip />
          <Button
            size="icon"
            className="h-9 w-9 ml-1"
            onClick={() => onAddTask()}
            title="New task"
          >
            <Plus className="w-4 h-4" />
          </Button>
          <DropdownMenu>
            <DropdownMenuTrigger asChild>
              <button
                type="button"
                className="w-9 h-9 rounded-full bg-gradient-to-br from-togi-violet to-togi-sky flex items-center justify-center text-white text-sm font-medium ml-1 cursor-pointer transition-shadow hover:shadow-md focus:outline-none focus:ring-2 focus:ring-togi-violet/40"
                aria-label="Account menu"
              >
                AJ
              </button>
            </DropdownMenuTrigger>
            <DropdownMenuContent align="end" className="w-52">
              <DropdownMenuItem onSelect={() => navigate('/settings')}>
                <SettingsIcon className="w-4 h-4 mr-2" />
                Settings
              </DropdownMenuItem>
              {onImportCsv && (
                <DropdownMenuItem onSelect={() => onImportCsv()}>
                  <Upload className="w-4 h-4 mr-2" />
                  Import from CSV…
                </DropdownMenuItem>
              )}
              <DropdownMenuSeparator />
              <DropdownMenuItem onSelect={() => logout()} className="text-destructive focus:text-destructive">
                <LogOut className="w-4 h-4 mr-2" />
                Log out
              </DropdownMenuItem>
            </DropdownMenuContent>
          </DropdownMenu>
        </div>
      </div>
    </header>
  );
}
