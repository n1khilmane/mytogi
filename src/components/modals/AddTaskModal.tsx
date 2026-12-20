import { useState } from 'react';
import { TaskStatus } from '@/types/task';
import {
  Dialog,
  DialogContent,
  DialogHeader,
  DialogTitle,
} from '@/components/ui/dialog';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { Textarea } from '@/components/ui/textarea';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { DEFAULT_AREAS } from '@/data/areas';

export interface NewTaskInput {
  title: string;
  description?: string;
  status: TaskStatus;
  estimatedMinutes?: number;
  dueDate?: string;
  reminderDate?: string;
  notes?: string;
  link?: string;
  linkLabel?: string;
  area?: string;
}

interface AddTaskModalProps {
  open: boolean;
  onClose: () => void;
  // `place` = the user wants to drop it into a specific agenda spot via the reorder
  // wheel after it's created (vs. landing unordered in the "to order" queue).
  onAdd: (task: NewTaskInput, place?: boolean) => void;
}

export function AddTaskModal({ open, onClose, onAdd }: AddTaskModalProps) {
  const [title, setTitle] = useState('');
  const [description, setDescription] = useState('');
  const [status, setStatus] = useState<TaskStatus>('not-categorized');
  const [estimatedMinutes, setEstimatedMinutes] = useState('');
  const [dueDate, setDueDate] = useState('');
  const [reminderDate, setReminderDate] = useState('');
  const [notes, setNotes] = useState('');
  const [link, setLink] = useState('');
  const [linkLabel, setLinkLabel] = useState('');
  const [area, setArea] = useState('');

  const submit = (place: boolean) => {
    if (!title.trim()) return;

    onAdd(
      {
        title: title.trim(),
        description: description.trim() || undefined,
        status,
        estimatedMinutes: estimatedMinutes ? parseInt(estimatedMinutes) : undefined,
        dueDate: dueDate ? new Date(dueDate + 'T00:00:00').toISOString() : undefined,
        reminderDate: reminderDate ? new Date(reminderDate + 'T00:00:00').toISOString() : undefined,
        notes: notes.trim() || undefined,
        link: link.trim() || undefined,
        linkLabel: link.trim() ? (linkLabel.trim() || undefined) : undefined,
        area: area || undefined,
      },
      place,
    );

    // Reset form
    setTitle('');
    setDescription('');
    setStatus('not-categorized');
    setEstimatedMinutes('');
    setDueDate('');
    setReminderDate('');
    setNotes('');
    setLink('');
    setLinkLabel('');
    setArea('');
    onClose();
  };

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    submit(false);
  };

  return (
    <Dialog open={open} onOpenChange={onClose}>
      {/* Flex column + capped height so a full field set never spills off-screen:
          header + footer stay pinned, only the field body scrolls. */}
      <DialogContent className="sm:max-w-lg p-0 gap-0 flex flex-col max-h-[90vh]">
        <DialogHeader className="shrink-0 px-6 pt-6 pb-3 text-left">
          <DialogTitle>Add New Task</DialogTitle>
        </DialogHeader>

        <form onSubmit={handleSubmit} className="flex flex-col min-h-0 flex-1">
          <div className="flex-1 min-h-0 overflow-y-auto px-6 py-2 space-y-4">
          {/* Title */}
          <div className="space-y-2">
            <Label htmlFor="title">Title</Label>
            <Input
              id="title"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="What needs to be done?"
              autoFocus
            />
          </div>

          {/* Description */}
          <div className="space-y-2">
            <Label htmlFor="description">Description (optional)</Label>
            <Textarea
              id="description"
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              placeholder="Add more details..."
              rows={2}
            />
          </div>

          {/* Status */}
          <div className="space-y-2">
            <Label>Status</Label>
            <Select value={status} onValueChange={(v) => setStatus(v as TaskStatus)}>
              <SelectTrigger>
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="not-categorized">Not Categorized</SelectItem>
                <SelectItem value="needs-attention">Needs Attention</SelectItem>
                <SelectItem value="pending">Pending</SelectItem>
                <SelectItem value="scheduled">Scheduled</SelectItem>
              </SelectContent>
            </Select>
          </div>

          {/* Time Estimate */}
          <div className="space-y-2">
            <Label htmlFor="time">Time Estimate (minutes)</Label>
            <Input
              id="time"
              type="number"
              value={estimatedMinutes}
              onChange={(e) => setEstimatedMinutes(e.target.value)}
              placeholder="e.g., 30"
              min="1"
            />
          </div>

          {/* Due date & Reminder */}
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-2">
              <Label htmlFor="dueDate">Due date</Label>
              <Input
                id="dueDate"
                type="date"
                value={dueDate}
                onChange={(e) => setDueDate(e.target.value)}
              />
            </div>
            <div className="space-y-2">
              <Label htmlFor="reminderDate">Reminder</Label>
              <Input
                id="reminderDate"
                type="date"
                value={reminderDate}
                onChange={(e) => setReminderDate(e.target.value)}
              />
              <p className="text-xs text-muted-foreground">Shown in-app when due.</p>
            </div>
          </div>

          {/* Area & Link */}
          <div className="grid grid-cols-2 gap-4">
            <div className="space-y-2">
              <Label>Area</Label>
              <Select value={area || 'none'} onValueChange={(v) => setArea(v === 'none' ? '' : v)}>
                <SelectTrigger>
                  <SelectValue placeholder="None" />
                </SelectTrigger>
                <SelectContent>
                  <SelectItem value="none">None</SelectItem>
                  {DEFAULT_AREAS.map((a) => (
                    <SelectItem key={a} value={a}>{a}</SelectItem>
                  ))}
                </SelectContent>
              </Select>
            </div>
            <div className="space-y-2">
              <Label htmlFor="link">Link (optional)</Label>
              <Input
                id="link"
                value={link}
                onChange={(e) => setLink(e.target.value)}
                placeholder="https://…"
              />
            </div>
          </div>

          {link.trim() && (
            <div className="space-y-2">
              <Label htmlFor="linkLabel">Link label (optional)</Label>
              <Input
                id="linkLabel"
                value={linkLabel}
                onChange={(e) => setLinkLabel(e.target.value)}
                placeholder="e.g., HubSpot record"
              />
            </div>
          )}

          {/* Notes */}
          <div className="space-y-2">
            <Label htmlFor="notes">Notes (optional)</Label>
            <Textarea
              id="notes"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
              placeholder="Any extra context…"
              rows={2}
            />
          </div>
          </div>{/* end scroll body */}

          {/* Actions — pinned footer, always visible. "Add task" drops it into the
              "to order" queue; "Add & place…" opens the reorder wheel to pick its
              agenda spot right away. */}
          <div className="shrink-0 flex justify-end gap-2 px-6 py-4 border-t border-border bg-background">
            <Button type="button" variant="outline" onClick={onClose}>
              Cancel
            </Button>
            <Button
              type="button"
              variant="outline"
              disabled={!title.trim()}
              onClick={() => submit(true)}
            >
              Add &amp; place…
            </Button>
            <Button type="submit" disabled={!title.trim()}>
              Add Task
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
