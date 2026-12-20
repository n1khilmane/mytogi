import { toast } from 'sonner';

interface UndoToastOptions {
  message: string;
  onUndo: () => void;
  duration?: number;
}

export function showUndoToast({ message, onUndo, duration = 5000 }: UndoToastOptions) {
  toast(message, {
    duration,
    action: {
      label: 'Undo',
      onClick: onUndo,
    },
    className: 'undo-toast',
  });
}

// Utility functions for common undo scenarios
export function showTaskCompletedToast(taskTitle: string, onUndo: () => void) {
  showUndoToast({
    message: `"${taskTitle.slice(0, 30)}${taskTitle.length > 30 ? '...' : ''}" completed`,
    onUndo,
  });
}

export function showTaskDismissedToast(onUndo: () => void) {
  showUndoToast({
    message: 'Task dismissed',
    onUndo,
  });
}

export function showSuggestionDismissedToast(onUndo: () => void) {
  showUndoToast({
    message: 'Suggestion dismissed',
    onUndo,
  });
}

export function showSuggestionAcceptedToast(title: string, onUndo: () => void) {
  showUndoToast({
    message: `Added "${title.slice(0, 25)}${title.length > 25 ? '...' : ''}" to tasks`,
    onUndo,
  });
}
