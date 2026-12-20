import { Task, AISuggestion } from '@/types/task';
import { Sun, ListChecks, Sparkles, ArrowRight, Zap } from 'lucide-react';
import { Button } from '@/components/ui/button';

interface MorningRecapProps {
  tasks: Task[];
  suggestions: AISuggestion[];
  onViewTasks: () => void;
  onViewSuggestions: () => void;
  visible: boolean;
  onDismiss: () => void;
}

export function MorningRecap({
  tasks,
  suggestions,
  onViewTasks,
  onViewSuggestions,
  visible,
  onDismiss,
}: MorningRecapProps) {
  if (!visible) return null;

  const todaysTasks = tasks.filter((t) => {
    if (!t.dueDate) return false;
    const today = new Date();
    const due = new Date(t.dueDate);
    return (
      due.getDate() === today.getDate() &&
      due.getMonth() === today.getMonth() &&
      due.getFullYear() === today.getFullYear()
    );
  });

  const criticalTasks = tasks.filter((t) => t.priority >= 75 && t.status !== 'completed');
  const quickSuggestions = suggestions.filter((s) => s.isQuickTask);

  return (
    <div className="fixed inset-0 bg-foreground/20 backdrop-blur-sm flex items-center justify-center z-50 p-4">
      <div className="w-full max-w-2xl bg-card rounded-2xl shadow-lifted overflow-hidden animate-slide-up">
        {/* Header */}
        <div className="gradient-primary p-6 text-white">
          <div className="flex items-center gap-3 mb-2">
            <Sun className="w-8 h-8" />
            <div>
              <h2 className="text-2xl font-bold">Good morning, Alex</h2>
              <p className="text-white/80">
                {new Date().toLocaleDateString('en-US', {
                  weekday: 'long',
                  month: 'long',
                  day: 'numeric',
                })}
              </p>
            </div>
          </div>
        </div>

        {/* Content */}
        <div className="p-6 space-y-6">
          {/* Today's Focus */}
          <div className="space-y-3">
            <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
              <ListChecks className="w-4 h-4 text-togi-coral" />
              Today's Focus
            </h3>
            <div className="grid gap-2">
              {criticalTasks.slice(0, 3).map((task) => (
                <div
                  key={task.id}
                  className="flex items-center gap-3 p-3 bg-secondary/50 rounded-lg"
                >
                  <div className="w-2 h-2 rounded-full bg-togi-coral" />
                  <span className="text-sm text-foreground flex-1">{task.title}</span>
                  {task.estimatedMinutes && (
                    <span className="text-xs text-muted-foreground">
                      ~{task.estimatedMinutes}m
                    </span>
                  )}
                </div>
              ))}
              {criticalTasks.length === 0 && (
                <p className="text-sm text-muted-foreground py-2">
                  No critical tasks for today. Great job staying on top!
                </p>
              )}
            </div>
          </div>

          {/* New Suggestions */}
          {suggestions.length > 0 && (
            <div className="space-y-3">
              <h3 className="flex items-center gap-2 text-sm font-semibold text-foreground">
                <Sparkles className="w-4 h-4 text-togi-violet" />
                New AI Suggestions
              </h3>
              <div className="p-4 bg-gradient-to-r from-togi-violet/5 to-togi-sky/5 border border-togi-violet/20 rounded-lg">
                <p className="text-sm text-foreground">
                  <span className="font-semibold text-togi-violet">{suggestions.length}</span> new
                  action items detected from your emails and meetings
                </p>
                {quickSuggestions.length > 0 && (
                  <p className="text-sm text-muted-foreground mt-1 flex items-center gap-1">
                    <Zap className="w-3 h-3 text-accent" />
                    {quickSuggestions.length} can be completed in under 3 minutes
                  </p>
                )}
              </div>
            </div>
          )}

          {/* Stats */}
          <div className="grid grid-cols-3 gap-4">
            <div className="text-center p-4 bg-secondary/30 rounded-lg">
              <p className="text-2xl font-bold text-foreground">{todaysTasks.length}</p>
              <p className="text-xs text-muted-foreground">Due Today</p>
            </div>
            <div className="text-center p-4 bg-secondary/30 rounded-lg">
              <p className="text-2xl font-bold text-foreground">{criticalTasks.length}</p>
              <p className="text-xs text-muted-foreground">Critical</p>
            </div>
            <div className="text-center p-4 bg-secondary/30 rounded-lg">
              <p className="text-2xl font-bold text-togi-violet">{suggestions.length}</p>
              <p className="text-xs text-muted-foreground">Suggestions</p>
            </div>
          </div>
        </div>

        {/* Footer */}
        <div className="px-6 py-4 border-t border-border flex items-center justify-between">
          <Button variant="ghost" onClick={onDismiss}>
            Dismiss
          </Button>
          <div className="flex items-center gap-2">
            {suggestions.length > 0 && (
              <Button
                variant="outline"
                onClick={() => {
                  onDismiss();
                  onViewSuggestions();
                }}
                className="gap-1"
              >
                <Sparkles className="w-4 h-4" />
                Review Suggestions
              </Button>
            )}
            <Button
              onClick={() => {
                onDismiss();
                onViewTasks();
              }}
              className="gap-1"
            >
              Start Your Day
              <ArrowRight className="w-4 h-4" />
            </Button>
          </div>
        </div>
      </div>
    </div>
  );
}
