import { Search, Mail, Calendar, Users, FileText } from 'lucide-react';
import { cn } from '@/lib/utils';

const TOOL_META: Record<string, { icon: React.ElementType; label: string }> = {
  get_deal_context: { icon: FileText, label: 'Loading deal context' },
  list_tasks: { icon: Search, label: 'Searching tasks' },
  search_contacts: { icon: Users, label: 'Searching contacts' },
  get_email_thread: { icon: Mail, label: 'Reading email thread' },
  get_thread_summary: { icon: FileText, label: 'Loading thread' },
  draft_email: { icon: Mail, label: 'Preparing draft' },
  get_calendar_availability: { icon: Calendar, label: 'Checking calendar' },
  list_upcoming_meetings: { icon: Calendar, label: 'Loading meetings' },
};

interface ToolCallIndicatorProps {
  toolName: string;
  className?: string;
}

export function ToolCallIndicator({ toolName, className }: ToolCallIndicatorProps) {
  const meta = TOOL_META[toolName] || { icon: Search, label: toolName };
  const Icon = meta.icon;

  return (
    <div className={cn('flex items-center gap-2 px-4 py-1', className)}>
      <div className="flex items-center gap-1.5 text-xs text-muted-foreground/70">
        <div className="relative flex items-center justify-center w-3.5 h-3.5">
          <Icon className="w-3 h-3" />
          <div className="absolute inset-0 rounded-full border border-muted-foreground/20 animate-ping" />
        </div>
        <span>{meta.label}</span>
        <span className="inline-flex gap-0.5 ml-0.5">
          <span className="w-1 h-1 rounded-full bg-muted-foreground/30 animate-bounce" style={{ animationDelay: '0ms' }} />
          <span className="w-1 h-1 rounded-full bg-muted-foreground/30 animate-bounce" style={{ animationDelay: '100ms' }} />
          <span className="w-1 h-1 rounded-full bg-muted-foreground/30 animate-bounce" style={{ animationDelay: '200ms' }} />
        </span>
      </div>
    </div>
  );
}
