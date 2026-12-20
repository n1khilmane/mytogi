import { useEffect, useRef } from 'react';
import { toast } from 'sonner';
import type { Task } from '@/types/task';

const ACK_KEY = 'togi_reminded_ids';

function loadAcked(): Set<string> {
  try {
    const raw = localStorage.getItem(ACK_KEY);
    return new Set(raw ? (JSON.parse(raw) as string[]) : []);
  } catch {
    return new Set();
  }
}

function saveAcked(ids: Set<string>) {
  try {
    localStorage.setItem(ACK_KEY, JSON.stringify([...ids]));
  } catch {
    /* ignore quota / serialization errors */
  }
}

/**
 * In-app reminder surfacing (no background/email dispatch — per product decision).
 * While the dashboard is open, any task whose `reminderDate` has passed and isn't
 * completed fires a one-time toast. Shown ids are persisted to localStorage so a
 * reminder isn't repeated on every reload.
 */
export function useDueReminders(tasks: Task[] | undefined) {
  const acked = useRef<Set<string>>(loadAcked());

  useEffect(() => {
    if (!tasks?.length) return;
    const now = Date.now();
    let changed = false;
    for (const t of tasks) {
      if (!t.reminderDate || t.status === 'completed') continue;
      const due = t.reminderDate.getTime();
      if (Number.isNaN(due) || due > now) continue;
      if (acked.current.has(t.id)) continue;
      acked.current.add(t.id);
      changed = true;
      toast(`⏰ Reminder: ${t.title}`, {
        description: t.dueDate ? `Due ${t.dueDate.toLocaleDateString()}` : undefined,
        duration: 8000,
      });
    }
    if (changed) saveAcked(acked.current);
  }, [tasks]);
}
