import { useMemo, useState } from 'react';
import { CheckCircle2, X, Mail, MessageSquare } from 'lucide-react';
import { format } from 'date-fns';
import { cn } from '@/lib/utils';
import {
  useCompletionPrompts,
  useConfirmCompletionPrompt,
  useDismissCompletionPrompt,
} from '@/hooks/useApi';
import type { CompletionPrompt } from '@/lib/api';

const CHANNEL_LABEL: Record<CompletionPrompt['channel'], string> = {
  outbound_match: 'You sent an email that may have completed this',
  inbound_implicit: 'A reply suggests this is now done',
};

function fmtDate(iso?: string | null): string {
  if (!iso) return '';
  try { return format(new Date(iso), 'MMM d'); } catch { return ''; }
}

/**
 * A pending Ch2/Ch3 completion-confirm prompt rendered ATTACHED to its task card
 * (spec §User Commitment Detection: low-confidence completions belong on the original
 * task, not as standalone "alien" items). Self-contained — shares one cached prompts
 * fetch and renders null when the task's commitment has no pending prompt.
 */
export function TaskCompletionConfirm({ commitmentId }: { commitmentId?: string | null }) {
  const { data: prompts } = useCompletionPrompts();
  const confirm = useConfirmCompletionPrompt();
  const dismiss = useDismissCompletionPrompt();
  const [done, setDone] = useState(false);

  const prompt = useMemo(
    () => (commitmentId && prompts ? prompts.find((p) => p.commitmentId === commitmentId) : undefined),
    [commitmentId, prompts],
  );
  if (!prompt || done) return null;

  const pct = Math.round(prompt.confidence * 100);
  const busy = confirm.isPending || dismiss.isPending;
  const label = prompt.senderRole === 'third_party'
    ? `${prompt.completedBy ?? 'Someone else'} may have handled this`
    : CHANNEL_LABEL[prompt.channel];

  const onConfirm = () =>
    confirm.mutate(
      {
        commitmentId: prompt.commitmentId,
        payload: {
          channel: prompt.channel,
          confidence: prompt.confidence,
          artifactId: prompt.artifactId ?? undefined,
          coverage: prompt.coverage ?? undefined,
          closureReason: prompt.closureReason ?? undefined,
        },
      },
      { onSuccess: () => setDone(true) },
    );
  const onDismiss = () => dismiss.mutate(prompt.commitmentId, { onSuccess: () => setDone(true) });

  return (
    <div
      onClick={(e) => e.stopPropagation()}
      className={cn(
        'rounded-md border border-blue-500/30 bg-blue-500/[0.06] px-3 py-2 text-xs',
        'border-l-[3px] border-l-blue-500',
      )}
    >
      <div className="flex items-start gap-1.5 mb-1">
        <MessageSquare className="w-3.5 h-3.5 text-blue-600 shrink-0 mt-0.5" />
        <span className="text-blue-700 font-medium leading-snug">
          {label}
          <span className="text-muted-foreground font-normal ml-1.5">· {pct}% confidence</span>
        </span>
      </div>

      {/* Provenance — where it came from, so the prompt is verifiable, not alien. */}
      {(prompt.commitmentSourceSubject || prompt.commitmentCreatedAt) && (
        <p className="text-[11px] text-muted-foreground mb-1.5 leading-snug flex items-center gap-1">
          <Mail className="w-3 h-3 shrink-0" />
          <span>
            From{prompt.commitmentSourceSubject ? ` “${prompt.commitmentSourceSubject}”` : ' an earlier email'}
            {prompt.commitmentCreatedAt ? ` · detected ${fmtDate(prompt.commitmentCreatedAt)}` : ''}
          </span>
        </p>
      )}

      {prompt.reasoning && (
        <p className="text-[11px] text-muted-foreground mb-2 leading-snug">{prompt.reasoning}</p>
      )}

      {prompt.coverage === 'partial' && (
        <p className="text-[11px] text-amber-700 bg-amber-100 border border-amber-200 rounded px-1.5 py-1 mb-2">
          Partial — confirm only if it's fully complete.
        </p>
      )}

      <div className="flex gap-1.5">
        <button
          onClick={onConfirm}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded bg-blue-600 hover:bg-blue-700 disabled:opacity-60 text-white px-2.5 py-1 text-[11px] font-semibold"
        >
          <CheckCircle2 className="w-3 h-3" /> Yes, complete
        </button>
        <button
          onClick={onDismiss}
          disabled={busy}
          className="inline-flex items-center gap-1 rounded border border-border bg-background hover:bg-muted disabled:opacity-60 text-muted-foreground px-2.5 py-1 text-[11px] font-medium"
        >
          <X className="w-3 h-3" /> No
        </button>
      </div>
    </div>
  );
}
