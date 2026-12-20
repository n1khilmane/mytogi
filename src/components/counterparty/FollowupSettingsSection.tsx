/**
 * FollowupSettingsSection — global default for the per-counterparty auto-draft
 * preference (Spec 5 — Counterparty-Level Settings); the fallback default (the `__default__` row).
 */
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';

import { cn } from '@/lib/utils';
import { counterpartyFollowupApi } from '@/lib/api';
import type { FollowupAutoDraft } from '@/types/counterparty';
import { queryKeys } from '@/lib/queryClient';

const OPTIONS: { value: FollowupAutoDraft; label: string; desc: string }[] = [
  { value: 'yes', label: 'Auto-draft', desc: 'Draft a follow-up automatically when a counterparty goes overdue.' },
  { value: 'surface_only', label: 'Card only', desc: 'Show a "follow-up needed" prompt, but don’t auto-draft.' },
  { value: 'no', label: 'Off', desc: 'No follow-up drafts or prompts.' },
];

export function FollowupSettingsSection() {
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: queryKeys.followupDefaultPref,
    queryFn: () => counterpartyFollowupApi.getPreference('__default__'),
  });
  const current: FollowupAutoDraft = (data?.auto_draft as FollowupAutoDraft) ?? 'yes';

  const set = useMutation({
    mutationFn: (v: FollowupAutoDraft) => counterpartyFollowupApi.setPreference('__default__', v),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: queryKeys.followupDefaultPref });
      qc.invalidateQueries({ queryKey: queryKeys.counterpartyDashboard });
      toast.success('Default updated');
    },
    onError: () => toast.error('Could not update the default'),
  });

  return (
    <div className="space-y-2">
      {OPTIONS.map((o) => (
        <button
          key={o.value}
          type="button"
          onClick={() => set.mutate(o.value)}
          disabled={set.isPending}
          className={cn(
            'flex w-full items-start gap-3 rounded-lg border p-3 text-left transition-colors',
            current === o.value ? 'border-primary bg-primary/5' : 'hover:bg-muted/50',
          )}
        >
          <span
            className={cn(
              'mt-0.5 h-4 w-4 shrink-0 rounded-full border',
              current === o.value ? 'border-primary bg-primary' : 'border-muted-foreground/40',
            )}
          />
          <span>
            <span className="block text-sm font-medium">{o.label}</span>
            <span className="block text-xs text-muted-foreground">{o.desc}</span>
          </span>
        </button>
      ))}
    </div>
  );
}
