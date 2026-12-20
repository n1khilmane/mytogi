import { useState, useEffect, useCallback } from 'react';
import { Task } from '@/types/task';
import { cn } from '@/lib/utils';
import {
  X,
  Play,
  Pause,
  RotateCcw,
  CheckCircle2,
  Clock,
  ChevronRight,
  ChevronDown,
  MessageSquare,
} from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Checkbox } from '@/components/ui/checkbox';
import { Textarea } from '@/components/ui/textarea';
import { motion, AnimatePresence } from 'framer-motion';

interface FocusModeProps {
  task: Task | null;
  onClose: () => void;
  onComplete: (id: string) => void;
  onUpdate?: (task: Task) => void;
}

export function FocusMode({ task, onClose, onComplete, onUpdate }: FocusModeProps) {
  const [timerSeconds, setTimerSeconds] = useState(0);
  const [isTimerRunning, setIsTimerRunning] = useState(false);
  const [showNotes, setShowNotes] = useState(false);
  const [notes, setNotes] = useState(task?.notes || '');
  const [subtasksExpanded, setSubtasksExpanded] = useState(true);

  useEffect(() => {
    if (task) {
      setTimerSeconds(0);
      setIsTimerRunning(false);
      setNotes(task.notes || '');
    }
  }, [task]);

  useEffect(() => {
    let interval: ReturnType<typeof setInterval>;
    if (isTimerRunning) {
      interval = setInterval(() => {
        setTimerSeconds((prev) => prev + 1);
      }, 1000);
    }
    return () => clearInterval(interval);
  }, [isTimerRunning]);

  const formatTime = useCallback((seconds: number) => {
    const mins = Math.floor(seconds / 60);
    const secs = seconds % 60;
    return `${mins.toString().padStart(2, '0')}:${secs.toString().padStart(2, '0')}`;
  }, []);

  const handleComplete = () => {
    if (task) {
      onComplete(task.id);
      onClose();
    }
  };

  const handleSubtaskToggle = (subtaskId: string) => {
    if (task && onUpdate) {
      const updatedSubtasks = task.subtasks.map((st) =>
        st.id === subtaskId ? { ...st, completed: !st.completed } : st
      );
      onUpdate({ ...task, subtasks: updatedSubtasks });
    }
  };

  const handleNotesBlur = () => {
    if (task && onUpdate && notes !== task.notes) {
      onUpdate({ ...task, notes });
    }
  };

  const completedSubtasks = task?.subtasks.filter((s) => s.completed).length || 0;
  const totalSubtasks = task?.subtasks.length || 0;
  const progress = totalSubtasks > 0 ? (completedSubtasks / totalSubtasks) * 100 : 0;

  return (
    <AnimatePresence>
      {task && (
        <motion.div
          initial={{ opacity: 0 }}
          animate={{ opacity: 1 }}
          exit={{ opacity: 0 }}
          transition={{ duration: 0.2 }}
          className="fixed inset-0 z-50 bg-background/95 backdrop-blur-sm flex items-center justify-center"
          onClick={(e) => {
            if (e.target === e.currentTarget) onClose();
          }}
        >
          <motion.div
            initial={{ opacity: 0, scale: 0.95, y: 20 }}
            animate={{ opacity: 1, scale: 1, y: 0 }}
            exit={{ opacity: 0, scale: 0.95, y: 20 }}
            transition={{ type: 'spring', stiffness: 400, damping: 30 }}
            className="w-full max-w-2xl mx-4 bg-card border border-border rounded-2xl shadow-lifted overflow-hidden"
          >
            {/* Header */}
            <div className="p-6 border-b border-border">
              <div className="flex items-start justify-between">
                <div className="flex-1">
                  <h1 className="text-xl font-semibold text-foreground">{task.title}</h1>
                  {task.description && (
                    <p className="text-sm text-muted-foreground mt-2">{task.description}</p>
                  )}
                </div>
                <Button variant="ghost" size="icon" onClick={onClose}>
                  <X className="w-5 h-5" />
                </Button>
              </div>
            </div>

            {/* Timer Section */}
            <div className="p-8 flex flex-col items-center border-b border-border bg-muted/30">
              <div className="text-6xl font-mono font-bold text-foreground tracking-tight">
                {formatTime(timerSeconds)}
              </div>
              {task.estimatedMinutes && (
                <div className="flex items-center gap-1 text-sm text-muted-foreground mt-2">
                  <Clock className="w-4 h-4" />
                  Estimated: {task.estimatedMinutes}m
                </div>
              )}
              <div className="flex items-center gap-3 mt-6">
                <Button
                  variant="outline"
                  size="icon"
                  className="h-12 w-12 rounded-full"
                  onClick={() => setTimerSeconds(0)}
                >
                  <RotateCcw className="w-5 h-5" />
                </Button>
                <Button
                  size="icon"
                  className={cn(
                    'h-16 w-16 rounded-full transition-all',
                    isTimerRunning
                      ? 'bg-destructive hover:bg-destructive/90'
                      : 'bg-accent hover:bg-accent/90'
                  )}
                  onClick={() => setIsTimerRunning(!isTimerRunning)}
                >
                  {isTimerRunning ? (
                    <Pause className="w-6 h-6" />
                  ) : (
                    <Play className="w-6 h-6 ml-1" />
                  )}
                </Button>
                <Button
                  variant="outline"
                  size="icon"
                  className="h-12 w-12 rounded-full"
                  onClick={handleComplete}
                >
                  <CheckCircle2 className="w-5 h-5" />
                </Button>
              </div>
            </div>

            {/* Subtasks & Notes */}
            <div className="p-6 space-y-4 max-h-[40vh] overflow-y-auto">
              {/* Subtasks */}
              {task.subtasks.length > 0 && (
                <div>
                  <button
                    onClick={() => setSubtasksExpanded(!subtasksExpanded)}
                    className="flex items-center gap-2 text-sm font-medium text-foreground hover:text-togi-violet transition-colors"
                  >
                    {subtasksExpanded ? (
                      <ChevronDown className="w-4 h-4" />
                    ) : (
                      <ChevronRight className="w-4 h-4" />
                    )}
                    Subtasks ({completedSubtasks}/{totalSubtasks})
                  </button>
                  <AnimatePresence>
                    {subtasksExpanded && (
                      <motion.div
                        initial={{ height: 0, opacity: 0 }}
                        animate={{ height: 'auto', opacity: 1 }}
                        exit={{ height: 0, opacity: 0 }}
                        className="mt-3 space-y-2 pl-6 overflow-hidden"
                      >
                        {/* Progress bar */}
                        <div className="w-full h-1.5 bg-muted rounded-full overflow-hidden mb-3">
                          <motion.div
                            className="h-full bg-accent rounded-full"
                            initial={{ width: 0 }}
                            animate={{ width: `${progress}%` }}
                            transition={{ type: 'spring', stiffness: 100, damping: 20 }}
                          />
                        </div>
                        {task.subtasks.map((subtask) => (
                          <motion.div
                            key={subtask.id}
                            className="flex items-center gap-3 group"
                            whileHover={{ x: 4 }}
                          >
                            <Checkbox
                              checked={subtask.completed}
                              onCheckedChange={() => handleSubtaskToggle(subtask.id)}
                              className="w-5 h-5 rounded-full transition-transform group-hover:scale-110"
                            />
                            <span
                              className={cn(
                                'text-sm transition-all',
                                subtask.completed && 'line-through text-muted-foreground'
                              )}
                            >
                              {subtask.title}
                            </span>
                          </motion.div>
                        ))}
                      </motion.div>
                    )}
                  </AnimatePresence>
                </div>
              )}

              {/* Notes Toggle */}
              <div>
                <button
                  onClick={() => setShowNotes(!showNotes)}
                  className="flex items-center gap-2 text-sm font-medium text-foreground hover:text-togi-violet transition-colors"
                >
                  <MessageSquare className="w-4 h-4" />
                  Notes
                  {notes && <span className="w-2 h-2 bg-togi-violet rounded-full" />}
                </button>
                <AnimatePresence>
                  {showNotes && (
                    <motion.div
                      initial={{ height: 0, opacity: 0 }}
                      animate={{ height: 'auto', opacity: 1 }}
                      exit={{ height: 0, opacity: 0 }}
                      className="mt-3 overflow-hidden"
                    >
                      <Textarea
                        value={notes}
                        onChange={(e) => setNotes(e.target.value)}
                        onBlur={handleNotesBlur}
                        placeholder="Add notes about this task..."
                        className="min-h-[100px] resize-none"
                      />
                    </motion.div>
                  )}
                </AnimatePresence>
              </div>
            </div>

            {/* Footer */}
            <div className="p-4 border-t border-border flex justify-between items-center bg-muted/30">
              <Button variant="ghost" onClick={onClose}>
                Close
              </Button>
              <Button onClick={handleComplete} className="gap-2">
                <CheckCircle2 className="w-4 h-4" />
                Mark Complete
              </Button>
            </div>
          </motion.div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
