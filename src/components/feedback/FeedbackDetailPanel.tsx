import { useState } from 'react';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  feedbackApi, gmailApi,
  type FeedbackDashboardRow, type ReplayCallSite,
  type ReplayDetectedCommitment,
  type ReplayResult, type ReplayPriorityScore, type OrgchartReplayResult,
} from '@/lib/api';
import { queryKeys } from '@/lib/queryClient';
import { Badge } from '@/components/ui/badge';
import { Separator } from '@/components/ui/separator';
import { Button } from '@/components/ui/button';
import {
  Select, SelectContent, SelectItem, SelectTrigger, SelectValue,
} from '@/components/ui/select';
import {
  Collapsible, CollapsibleContent, CollapsibleTrigger,
} from '@/components/ui/collapsible';
import {
  ChevronDown, Copy, Mail,
  User as UserIcon, Tag, Loader2, Sparkles,
} from 'lucide-react';
import { cn } from '@/lib/utils';

const STAGE_STYLE: Record<string, string> = {
  kill_filter: 'bg-slate-100 text-slate-700 border-slate-200',
  detection: 'bg-orange-100 text-orange-800 border-orange-200',
  scoring: 'bg-blue-100 text-blue-800 border-blue-200',
  dedup: 'bg-teal-100 text-teal-800 border-teal-200',
  unknown: 'bg-muted text-muted-foreground',
};

/** The engineering view of a feedback row (raw type / stage, edit diff, Togi's original
 *  suggestion, source email, org-chart and model replays). Shown collapsed inside the
 *  ticket panel (TicketPanel.tsx). */
export function FeedbackEngineeringDetails({ row }: { row: FeedbackDashboardRow }) {
  const stageStyle = row.failureStage ? STAGE_STYLE[row.failureStage] : null;
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-1.5">
        <Badge variant="outline">{row.feedbackType}</Badge>
        {row.pipeline && <Badge variant="outline">{row.pipeline}</Badge>}
        {row.failureStage && (
          <Badge variant="outline" className={cn('gap-1', stageStyle)}>
            <Tag className="w-3 h-3" />
            {row.failureStage}
          </Badge>
        )}
        {row.reasonCategory && <Badge variant="secondary">{row.reasonCategory}</Badge>}
        <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
          <UserIcon className="w-3 h-3" />
          {row.userName || row.userEmail}
        </span>
      </div>

      {row.editDiff && Object.keys(row.editDiff).length > 0 && (
        <Section title="What the user changed">
          <div className="space-y-3">
            {Object.entries(row.editDiff).map(([field, delta]) => (
              <EditDiffRow key={field} field={field} before={delta.before} after={delta.after} />
            ))}
          </div>
        </Section>
      )}

      {row.originalSuggestion && (
        <Section title="AI's original suggestion">
          <OriginalSuggestionCard suggestion={row.originalSuggestion} />
        </Section>
      )}

      {row.flags && row.flags.length > 0 && (
        <Section title="Detection flags">
          <div className="flex flex-wrap gap-1.5">
            {row.flags.map((f) => (
              <Badge key={f} variant="outline" className="bg-amber-50">{f}</Badge>
            ))}
          </div>
        </Section>
      )}

      {row.email && (
        <Section title="Source email">
          <EmailHeader email={row.email} />
          {row.email.threadId && <EmailThreadPreview threadId={row.email.threadId} />}
        </Section>
      )}

      {row.meeting && (
        <Section title="Source meeting">
          <div className="text-sm">
            <p className="font-medium">{row.meeting.meetingName}</p>
            <p className="text-muted-foreground text-xs mt-0.5">Meeting ID: {row.meeting.meetingId}</p>
          </div>
        </Section>
      )}

      <Separator />

      {row.reasonCategory === 'not_mine' && (
        <>
          <OrgchartReplaySection feedbackId={row.id} />
          <Separator />
        </>
      )}

      <ModelComparisonSection feedbackId={row.id} />
    </div>
  );
}

// =====================================================================
// Org-chart validation: re-run THIS feedback row's prompt with the v2.3
// ORG MEMBERS DIRECTORY block injected and see whether the user_commitment
// misfire is suppressed. Only relevant for not_mine rows — gated above.
// =====================================================================

function OrgchartReplaySection({ feedbackId }: { feedbackId: string }) {
  const [result, setResult] = useState<OrgchartReplayResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  const mutation = useMutation({
    mutationFn: () => feedbackApi.runOrgchartReplay(feedbackId),
    onSuccess: (data) => { setResult(data); setError(null); },
    onError: (e: any) => {
      setError(e?.response?.data?.detail || e?.message || 'Replay failed');
      setResult(null);
    },
  });

  const beforeCount = result ? countUserCommitments(result.before) : null;
  const afterCount = result ? countUserCommitments(result.after) : null;

  return (
    <section className="space-y-3">
      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
        Org-chart validation
      </h3>
      <p className="text-xs text-muted-foreground">
        Re-runs the captured detection prompt with the feedback owner's uploaded org chart applied. Confirms whether the v2.3 Gate 2 rules suppress this <code>not_mine</code> misfire.
      </p>

      <Button
        size="sm"
        variant="default"
        disabled={mutation.isPending}
        onClick={() => mutation.mutate()}
        className="h-9"
      >
        {mutation.isPending ? (
          <><Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> Running…</>
        ) : (
          <><Sparkles className="w-3.5 h-3.5 mr-1.5" /> Re-run with org chart</>
        )}
      </Button>

      {error && <p className="text-xs text-rose-600">{error}</p>}

      {result && (
        <div className="space-y-2 rounded-md border p-3 bg-muted/30">
          <div className="flex items-center gap-2 text-xs">
            <Badge variant={result.stillEmitsUserCommitment ? 'destructive' : 'default'}>
              {result.stillEmitsUserCommitment ? 'Still misfires' : 'Suppressed'}
            </Badge>
            <span className="text-muted-foreground">
              user_commitments: {beforeCount} → {afterCount}
              · chart members: {result.orgchartMemberCount}
            </span>
          </div>
          <div className="grid grid-cols-2 gap-3 mt-2">
            <ReplayMiniColumn label="Before (prod)" result={result.before} />
            <ReplayMiniColumn label="After (orgchart)" result={result.after} />
          </div>
        </div>
      )}
    </section>
  );
}

function countUserCommitments(r: ReplayResult): number {
  const list = r.parsed.commitments ?? [];
  return list.filter((c) => {
    const oc = (c as { output_class?: string }).output_class;
    if (oc === 'user_commitment') return true;
    if (oc == null && c.direction === 'made') return true;
    return false;
  }).length;
}

function ReplayMiniColumn({ label, result }: { label: string; result: ReplayResult }) {
  const commitments = result.parsed.commitments ?? [];
  return (
    <div className="space-y-1.5">
      <p className="text-[10px] font-medium uppercase tracking-wide text-muted-foreground">{label}</p>
      {commitments.length === 0 ? (
        <p className="text-xs italic text-muted-foreground">no commitments emitted</p>
      ) : (
        <ul className="space-y-1">
          {commitments.map((c, i) => (
            <li key={i} className="text-xs">
              <span className="font-medium">{c.title || c.description}</span>
              <span className="text-muted-foreground"> · {c.type}/{c.direction}</span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

// =====================================================================
// Model comparison: replay the same prompt against alternate Gemini models,
// surface the original prompt + raw response in collapsibles for non-technical
// readers. Defaults to detect_commitments — see backend route for the toggle.
// =====================================================================

const REPLAY_CALL_SITE: ReplayCallSite = 'detect_commitments';

function ModelComparisonSection({ feedbackId }: { feedbackId: string }) {
  const queryClient = useQueryClient();
  const [selectedModel, setSelectedModel] = useState<string>('');

  const replaysQuery = useQuery({
    queryKey: queryKeys.feedbackReplays(feedbackId, REPLAY_CALL_SITE),
    queryFn: () => feedbackApi.listReplays(feedbackId, REPLAY_CALL_SITE),
    staleTime: 1000 * 60,
  });

  const modelsQuery = useQuery({
    queryKey: queryKeys.feedbackReplayModels(),
    queryFn: () => feedbackApi.listReplayModels(),
    staleTime: 1000 * 60 * 30,
  });

  const replayMutation = useMutation({
    mutationFn: (model: string) =>
      feedbackApi.runReplay(feedbackId, model, REPLAY_CALL_SITE, false),
    onSuccess: () => {
      queryClient.invalidateQueries({
        queryKey: queryKeys.feedbackReplays(feedbackId, REPLAY_CALL_SITE),
      });
    },
  });

  const parent = replaysQuery.data?.parent ?? null;
  const replays = replaysQuery.data?.replays ?? [];
  const models = modelsQuery.data ?? [];
  const isParentMissing = !replaysQuery.isLoading && parent === null;

  return (
    <section className="space-y-4">
      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground">
        Compare across models
      </h3>

      {isParentMissing && (
        <p className="text-xs text-muted-foreground italic">
          No captured prompt for this feedback row. Capture began on 2026-05-03;
          older feedback has no replayable prompt.
        </p>
      )}

      {parent && (
        <>
          <div className="flex items-center gap-2">
            <Select value={selectedModel} onValueChange={setSelectedModel} disabled={models.length === 0}>
              <SelectTrigger className="h-9 w-56 text-xs">
                <SelectValue placeholder="Pick a model…" />
              </SelectTrigger>
              <SelectContent>
                {models.map((m) => (
                  <SelectItem key={m} value={m} className="text-xs">{m}</SelectItem>
                ))}
              </SelectContent>
            </Select>
            <Button
              size="sm"
              variant="default"
              disabled={!selectedModel || replayMutation.isPending}
              onClick={() => replayMutation.mutate(selectedModel)}
              className="h-9"
            >
              {replayMutation.isPending ? (
                <><Loader2 className="w-3.5 h-3.5 mr-1.5 animate-spin" /> Running…</>
              ) : (
                <><Sparkles className="w-3.5 h-3.5 mr-1.5" /> Re-run prompt</>
              )}
            </Button>
          </div>

          {replayMutation.isError && (
            <p className="text-xs text-rose-600">
              Replay failed. {(replayMutation.error as Error)?.message ?? ''}
            </p>
          )}

          {replays.length > 0 && (
            <div className="space-y-3">
              <p className="text-[11px] text-muted-foreground">
                Same prompt, different models. Earlier runs are cached.
              </p>
              {replays.map((r) => (
                <ReplayCard key={r.invocation.id} result={r} />
              ))}
            </div>
          )}

          <Collapsible>
            <CollapsibleTrigger className="group flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground">
              <ChevronDown className="w-3.5 h-3.5 transition-transform group-data-[state=open]:rotate-180" />
              Prompt sent to model
              <span className="text-[10px] text-muted-foreground/70 font-normal ml-1">
                · {parent.invocation.modelName ?? '?'}
                · {parent.invocation.promptVersion}
                {parent.invocation.latencyMs != null && ` · ${(parent.invocation.latencyMs / 1000).toFixed(1)}s`}
              </span>
            </CollapsibleTrigger>
            <CollapsibleContent className="mt-2">
              <CodeBlock content={parent.promptText} />
            </CollapsibleContent>
          </Collapsible>

          <Collapsible>
            <CollapsibleTrigger className="group flex items-center gap-1.5 text-xs font-medium text-muted-foreground hover:text-foreground">
              <ChevronDown className="w-3.5 h-3.5 transition-transform group-data-[state=open]:rotate-180" />
              Raw model response
            </CollapsibleTrigger>
            <CollapsibleContent className="mt-2">
              <CodeBlock content={parent.responseText ?? '(no response — call failed)'} />
            </CollapsibleContent>
          </Collapsible>
        </>
      )}
    </section>
  );
}

function ReplayCard({ result }: { result: ReplayResult }) {
  const { invocation, parsed } = result;
  const commitments = parsed.commitments ?? [];

  return (
    <div className="rounded-md border bg-background p-3 space-y-3">
      <div className="flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Badge variant="outline" className="bg-indigo-50 text-indigo-700 border-indigo-200 text-[10px]">
            {invocation.modelName ?? '?'}
          </Badge>
          {invocation.runType !== 'production' && (
            <Badge variant="outline" className="text-[10px]">{invocation.runType}</Badge>
          )}
          {!invocation.success && (
            <Badge variant="outline" className="bg-rose-50 text-rose-700 border-rose-200 text-[10px]">
              error
            </Badge>
          )}
        </div>
        <span className="text-[10px] text-muted-foreground">
          {invocation.latencyMs != null ? `${(invocation.latencyMs / 1000).toFixed(1)}s` : ''}
        </span>
      </div>

      {invocation.errorMessage && (
        <p className="text-xs text-rose-600">{invocation.errorMessage}</p>
      )}

      {/* detect_commitments shape */}
      {invocation.callSite === 'detect_commitments' && (
        <div className="space-y-2">
          {commitments.length === 0 ? (
            <p className="text-xs text-muted-foreground italic">No commitments detected.</p>
          ) : (
            commitments.map((c, i) => <DetectedCommitmentCard key={i} commitment={c} />)
          )}
        </div>
      )}

      {/* score_commitment shape */}
      {invocation.callSite === 'score_commitment' && parsed.composite_score !== undefined && (
        <PriorityScoreCard score={parsed as ReplayPriorityScore} />
      )}
    </div>
  );
}

function DetectedCommitmentCard({ commitment }: { commitment: ReplayDetectedCommitment }) {
  return (
    <div className="rounded border bg-muted/20 p-2.5 text-sm">
      <div className="flex items-start justify-between gap-2">
        <p className="font-medium text-foreground">{commitment.title || commitment.description.slice(0, 80)}</p>
        <div className="flex items-center gap-1 flex-shrink-0">
          <Badge variant="outline" className="text-[10px]">{commitment.type}</Badge>
          {commitment.confidence?.composite && (
            <Badge variant="outline" className="text-[10px]">{commitment.confidence.composite}</Badge>
          )}
        </div>
      </div>
      {commitment.description !== commitment.title && (
        <p className="text-xs text-muted-foreground mt-1">{commitment.description}</p>
      )}
      {commitment.flags && commitment.flags.length > 0 && (
        <div className="flex gap-1 mt-1.5">
          {commitment.flags.map((f) => (
            <span key={f} className="text-[10px] text-amber-700 bg-amber-50 border border-amber-200 rounded px-1.5 py-0.5">
              {f}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function PriorityScoreCard({ score }: { score: ReplayPriorityScore }) {
  return (
    <div className="space-y-2 text-sm">
      <div className="flex items-center gap-3">
        <div>
          <span className="text-[10px] uppercase text-muted-foreground">Final</span>
          <p className="font-semibold text-base">{score.final_score}</p>
        </div>
        <div>
          <span className="text-[10px] uppercase text-muted-foreground">Penalty</span>
          <p className="font-medium">{score.penalty_score}/10</p>
        </div>
        <div>
          <span className="text-[10px] uppercase text-muted-foreground">Return</span>
          <p className="font-medium">{score.return_score}/10</p>
        </div>
      </div>
      {score.ai_reasoning_line && (
        <p className="text-xs text-muted-foreground italic">{score.ai_reasoning_line}</p>
      )}
    </div>
  );
}

function CodeBlock({ content }: { content: string }) {
  const [copied, setCopied] = useState(false);
  const onCopy = () => {
    navigator.clipboard.writeText(content).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 1200);
    });
  };
  return (
    <div className="relative">
      <Button
        variant="ghost"
        size="sm"
        className="absolute top-1.5 right-1.5 h-6 px-2 text-[10px]"
        onClick={onCopy}
      >
        <Copy className="w-3 h-3 mr-1" />
        {copied ? 'copied' : 'copy'}
      </Button>
      <pre className="bg-muted/40 border rounded-md p-3 pr-16 text-[11px] leading-relaxed font-mono whitespace-pre-wrap break-words max-h-96 overflow-auto">
        {content}
      </pre>
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section>
      <h3 className="text-[11px] font-semibold uppercase tracking-wider text-muted-foreground mb-2">
        {title}
      </h3>
      {children}
    </section>
  );
}

function EditDiffRow({ field, before, after }: { field: string; before: unknown; after: unknown }) {
  return (
    <div className="rounded-md border bg-background">
      <div className="px-3 py-1.5 border-b bg-muted/40 text-[11px] font-medium text-muted-foreground uppercase tracking-wide">
        {field}
      </div>
      <div className="grid grid-cols-2 text-sm">
        <div className="px-3 py-2 border-r">
          <div className="text-[10px] font-semibold uppercase text-rose-600 mb-1">Before (AI)</div>
          <div className="text-foreground break-words">{renderValue(before)}</div>
        </div>
        <div className="px-3 py-2">
          <div className="text-[10px] font-semibold uppercase text-emerald-600 mb-1">After (user)</div>
          <div className="text-foreground break-words">{renderValue(after)}</div>
        </div>
      </div>
    </div>
  );
}

function renderValue(v: unknown): React.ReactNode {
  if (v === null || v === undefined) return <span className="text-muted-foreground italic">none</span>;
  if (typeof v === 'string') return v || <span className="text-muted-foreground italic">(empty)</span>;
  if (typeof v === 'number' || typeof v === 'boolean') return String(v);
  return <pre className="text-xs whitespace-pre-wrap">{JSON.stringify(v, null, 2)}</pre>;
}

function OriginalSuggestionCard({ suggestion }: { suggestion: Record<string, unknown> }) {
  const title = String(suggestion.title ?? '(no title)');
  const description = suggestion.description ? String(suggestion.description) : null;
  const priority = suggestion.suggestedPriority;
  const estMinutes = suggestion.estimatedMinutes;
  const dueDate = suggestion.suggestedDueDate ? String(suggestion.suggestedDueDate) : null;
  const commitmentType = suggestion.commitmentType ? String(suggestion.commitmentType) : null;
  const priorityLevel = suggestion.priorityLevel ? String(suggestion.priorityLevel) : null;

  return (
    <div className="rounded-md border bg-background p-4 space-y-2">
      <div className="flex items-start justify-between gap-3">
        <p className="font-medium text-sm">{title}</p>
        <div className="flex items-center gap-1.5 flex-shrink-0">
          {priorityLevel && <Badge variant="outline">{priorityLevel}</Badge>}
          {commitmentType && <Badge variant="secondary" className="text-[10px]">{commitmentType}</Badge>}
        </div>
      </div>
      {description && (
        <p className="text-sm text-muted-foreground leading-relaxed">{description}</p>
      )}
      <div className="flex flex-wrap gap-3 text-xs text-muted-foreground pt-1">
        {typeof priority === 'number' && (
          <span>Priority: <span className="font-medium text-foreground">{priority}</span></span>
        )}
        {typeof estMinutes === 'number' && (
          <span>Est: <span className="font-medium text-foreground">{estMinutes} min</span></span>
        )}
        {dueDate && (
          <span>Due: <span className="font-medium text-foreground">{new Date(dueDate).toLocaleDateString()}</span></span>
        )}
      </div>
    </div>
  );
}

function EmailHeader({ email }: { email: NonNullable<FeedbackDashboardRow['email']> }) {
  return (
    <div className="rounded-md border bg-background p-3 text-sm space-y-1">
      <div className="flex items-center gap-2">
        <Mail className="w-3.5 h-3.5 text-muted-foreground" />
        <span className="font-medium truncate">{email.subject || '(no subject)'}</span>
      </div>
      <div className="text-xs text-muted-foreground ml-5">From: {email.from}</div>
    </div>
  );
}

function EmailThreadPreview({ threadId }: { threadId: string }) {
  const { data, isLoading, error } = useQuery({
    queryKey: queryKeys.emailThread(threadId),
    queryFn: () => gmailApi.getThread(threadId),
    staleTime: 1000 * 60 * 5,
  });

  if (isLoading) {
    return (
      <div className="mt-2 flex items-center gap-2 text-xs text-muted-foreground">
        <Loader2 className="w-3 h-3 animate-spin" />
        Loading email…
      </div>
    );
  }

  if (error || !data) {
    return (
      <p className="mt-2 text-xs text-muted-foreground italic">
        Could not load email thread.
      </p>
    );
  }

  return (
    <div className="mt-2 space-y-2">
      {data.messages.slice(0, 3).map((msg) => (
        <div key={msg.id} className="rounded border bg-background/50 p-3 text-xs">
          <div className="flex items-center justify-between mb-1.5 text-muted-foreground">
            <span className="font-medium text-foreground truncate">
              {msg.from.name || msg.from.email}
            </span>
            <span className="flex-shrink-0 ml-2">
              {new Date(msg.date).toLocaleDateString()}
            </span>
          </div>
          <p className="whitespace-pre-wrap leading-relaxed line-clamp-6">
            {msg.body}
          </p>
        </div>
      ))}
      {data.messages.length > 3 && (
        <p className="text-[11px] text-muted-foreground text-center italic">
          +{data.messages.length - 3} more {data.messages.length - 3 === 1 ? 'message' : 'messages'}
        </p>
      )}
    </div>
  );
}
