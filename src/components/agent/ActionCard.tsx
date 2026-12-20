import { Check, X, Mail, AlertCircle } from 'lucide-react';
import { Button } from '@/components/ui/button';

interface ActionCardProps {
  actionId: string;
  toolName: string;
  toolArgs: Record<string, unknown>;
  onApprove: (actionId: string) => void;
  onReject: (actionId: string) => void;
  isLoading?: boolean;
}

export function ActionCard({
  actionId,
  toolName,
  toolArgs,
  onApprove,
  onReject,
  isLoading,
}: ActionCardProps) {
  if (toolName === 'draft_email') {
    return (
      <ActionCardDraftEmail
        actionId={actionId}
        toolArgs={toolArgs}
        onApprove={onApprove}
        onReject={onReject}
        isLoading={isLoading}
      />
    );
  }

  return (
    <div className="mx-4 my-2 rounded-xl border border-amber-200/60 dark:border-amber-800/40 bg-amber-50/30 dark:bg-amber-950/10 p-3">
      <div className="flex items-center gap-2 text-xs font-medium text-amber-700 dark:text-amber-400 mb-2">
        <AlertCircle className="w-3.5 h-3.5" />
        <span>Approval needed: {toolName}</span>
      </div>
      <pre className="text-[11px] text-muted-foreground mb-3 overflow-auto max-h-28 bg-background/50 rounded-lg p-2 whitespace-pre-wrap break-all">
        {JSON.stringify(toolArgs, null, 2)}
      </pre>
      <ActionButtons
        actionId={actionId}
        onApprove={onApprove}
        onReject={onReject}
        isLoading={isLoading}
      />
    </div>
  );
}

function ActionCardDraftEmail({
  actionId,
  toolArgs,
  onApprove,
  onReject,
  isLoading,
}: Omit<ActionCardProps, 'toolName'>) {
  const to = (toolArgs.to as string[]) || [];
  const subject = (toolArgs.subject as string) || '';
  const body = (toolArgs.body as string) || '';

  return (
    <div className="mx-4 my-2 rounded-xl border border-border/60 bg-card overflow-hidden shadow-sm">
      {/* Header */}
      <div className="flex items-center gap-2 px-3 py-2 bg-muted/30 border-b border-border/40">
        <div className="flex items-center justify-center w-5 h-5 rounded-md bg-blue-500/10">
          <Mail className="w-3 h-3 text-blue-600 dark:text-blue-400" />
        </div>
        <span className="text-xs font-medium">Email Draft</span>
      </div>

      {/* Meta */}
      <div className="px-3 pt-2.5 pb-2 space-y-1">
        <div className="text-[11px] flex gap-1.5">
          <span className="text-muted-foreground shrink-0">To</span>
          <span className="text-foreground truncate">{to.join(', ')}</span>
        </div>
        <div className="text-[11px] flex gap-1.5">
          <span className="text-muted-foreground shrink-0">Re</span>
          <span className="font-medium text-foreground truncate">{subject}</span>
        </div>
      </div>

      {/* Body */}
      <div className="mx-3 mb-2.5 rounded-lg bg-muted/20 border border-border/30 p-2.5 text-[12px] text-foreground/90 whitespace-pre-wrap max-h-36 overflow-auto leading-relaxed">
        {body}
      </div>

      {/* Actions */}
      <div className="px-3 pb-3">
        <ActionButtons
          actionId={actionId}
          onApprove={onApprove}
          onReject={onReject}
          isLoading={isLoading}
          approveLabel="Create Draft"
        />
      </div>
    </div>
  );
}

function ActionButtons({
  actionId,
  onApprove,
  onReject,
  isLoading,
  approveLabel = 'Approve',
}: {
  actionId: string;
  onApprove: (id: string) => void;
  onReject: (id: string) => void;
  isLoading?: boolean;
  approveLabel?: string;
}) {
  return (
    <div className="flex items-center gap-2">
      <Button
        size="sm"
        onClick={() => onApprove(actionId)}
        disabled={isLoading}
        className="h-7 text-xs rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white shadow-sm"
      >
        <Check className="w-3 h-3 mr-1" />
        {approveLabel}
      </Button>
      <Button
        size="sm"
        variant="ghost"
        onClick={() => onReject(actionId)}
        disabled={isLoading}
        className="h-7 text-xs rounded-lg text-muted-foreground hover:text-foreground"
      >
        <X className="w-3 h-3 mr-1" />
        Decline
      </Button>
    </div>
  );
}
