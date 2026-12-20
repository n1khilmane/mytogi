/**
 * § YOUR COMMITMENTS (rollout 06 P3 — extracted from Sidebar.tsx, behaviour
 * unchanged): cross-thread confirm prompts, the post-reply tray, accepted cards, the
 * completed toggle, follow-up drafts, and the pending list (merge mode + source groups).
 * Section-local UI state (merge selection, show-completed) lives here; mutations that
 * touch the thread payload arrive as handlers from Sidebar under their original names.
 */
import { useCallback, useEffect, useState } from 'react';
import { Merge } from 'lucide-react';
import type { BackendCommitment, CompletionPrompt, DismissPayload, PeopleBody, ProjectRef, ReplyTrackingEntry } from '../../lib/api';
import { acceptCommitment, dismissCommitment, mergeCommitments, splitCommitment } from '../../lib/api';
import { scrollToMessage } from '../../content/gmail';
import type { LoadedThreadState } from '../hooks/useThreadData';
import type { MissedCompletionTarget } from '../SidebarDialogs';
import { ConfirmCompletionCard } from '../ConfirmCompletionCard';
import { EmptyState } from '../EmptyState';
import { FollowupDraftCard } from '../FollowupDraftCard';
import { SourceGroup } from '../SourceGroup';
import { SuggestionCard } from '../SuggestionCard';
import { CommitmentCard } from '../cards/CommitmentCard';
import { CheckingStrip } from '../cards/CheckingStrip';
import { cardKey, sortAccepted } from '../cards/model';
import type { Me } from '../cards/model';
import { C } from '../ui/tokens';

interface Props {
  state: LoadedThreadState;
  messageId: string | null;
  threadId: string | null;
  load: (msgId: string | null) => Promise<void>;
  pendingSuggestions: BackendCommitment[];
  acceptedSuggestions: BackendCommitment[];
  completedSuggestions: BackendCommitment[];
  activeTrayEntries: ReplyTrackingEntry[];
  handlePromptConfirm: (prompt: CompletionPrompt) => Promise<void>;
  handlePromptDismiss: (prompt: CompletionPrompt, payload?: DismissPayload) => Promise<void>;
  handlePromptViewed: (prompt: CompletionPrompt) => Promise<void>;
  handleTrayConfirm: (prompt: CompletionPrompt, entry: ReplyTrackingEntry) => Promise<void>;
  handleTrayDismiss: (threadId: string) => void;
  handleComplete: (id: string) => Promise<string | null>;
  handleReopen: (id: string, payload?: DismissPayload) => Promise<void>;
  setMissedCompletionFor: (v: MissedCompletionTarget | null) => void;
  handleFollowupCompose: (draftId: string) => Promise<void>;
  handleFollowupMarkSent: (draftId: string) => Promise<void>;
  handleFollowupReject: (draftId: string, reason: string) => Promise<void>;
  handleFollowupSave: (draftId: string, subject: string, body: string) => Promise<void>;
  /** Rollout 06: render the v14 CommitmentCard instead of SuggestionCard. */
  uiV14: boolean;
  me: Me | null;
  onEditCommitment: (c: BackendCommitment) => void;
  onOpenInApp: (taskId: string | null) => void;
  /** P7: who-strip / hand off / back to me; projects for the Project ▾. */
  onPeopleChange: (id: string, body: PeopleBody) => Promise<BackendCommitment | null>;
  projects: ProjectRef[];
  /** "Checking…" (scan running on this thread) / "Nothing new" (finished, no delta). */
  detection: 'running' | 'idle';
  nothingNew: boolean;
  /** Owned by Sidebar so the toggle survives the section unmounting while loading. */
  showCompleted: boolean;
  onToggleCompleted: () => void;
}

export function YourCommitmentsSection({
  state, messageId, threadId, load,
  pendingSuggestions, acceptedSuggestions, completedSuggestions, activeTrayEntries,
  handlePromptConfirm, handlePromptDismiss, handlePromptViewed,
  handleTrayConfirm, handleTrayDismiss, handleComplete, handleReopen, setMissedCompletionFor,
  handleFollowupCompose, handleFollowupMarkSent, handleFollowupReject, handleFollowupSave,
  uiV14, me, onEditCommitment, onOpenInApp, onPeopleChange, projects, detection, nothingNew,
  showCompleted, onToggleCompleted,
}: Props) {
  // v2.2: merge-mode multi-select state. When mergeMode is true, cards render
  // checkboxes in lieu of the inline accept/edit/dismiss action row.
  const [mergeMode, setMergeMode] = useState(false);
  const [selectedIds, setSelectedIds] = useState<Set<string>>(new Set());
  const [mergeError, setMergeError] = useState<string | null>(null);

  // Reset merge selection whenever the message changes.
  useEffect(() => {
    setSelectedIds(new Set());
    setMergeMode(false);
    setMergeError(null);
  }, [messageId]);

  const toggleSelect = useCallback((id: string) => {
    setSelectedIds((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
    setMergeError(null);
  }, []);

  // v2.2: client-side R1+R2 check so we surface validation errors before the
  // round-trip. Server still authoritatively re-checks (HTTP 400 on mismatch).
  const eligibleForMerge = useCallback((selected: BackendCommitment[]): string | null => {
    if (selected.length < 2) return 'Select at least two items to merge.';
    const sourceIds = new Set(selected.map((c) => c.sourceId ?? ''));
    if (sourceIds.size > 1 || sourceIds.has('')) {
      return 'Merge requires all items to share the same source message (R1).';
    }
    const cps = new Set(selected.map((c) => (c.counterpartyEmailOrDomain ?? '').toLowerCase()));
    if (cps.size > 1) {
      return 'Merge requires the same counterparty (R2).';
    }
    return null;
  }, []);

  async function handleMerge() {
    const selected = state.suggestions.filter((c) => selectedIds.has(c.id));
    const validationError = eligibleForMerge(selected);
    if (validationError) {
      setMergeError(validationError);
      return;
    }
    try {
      await mergeCommitments(selected.map((c) => c.id));
      setSelectedIds(new Set());
      setMergeMode(false);
      setMergeError(null);
      await load(messageId);
    } catch (err) {
      setMergeError(err instanceof Error ? err.message : 'Merge failed.');
    }
  }

  async function handleSplit(id: string) {
    try {
      await splitCommitment(id);
      await load(messageId);
    } catch (err) {
      console.error('[togi] split failed', err);
    }
  }

  // Render a commitment's pending completion-confirm prompt(s) attached directly under its
  // card — spec: low-confidence completions belong ON the original task, not as alien items.
  const attachedPromptsFor = (commitmentId: string, accepted: boolean) => {
    const mine = state.prompts.filter((p) => p.commitmentId === commitmentId);
    if (mine.length === 0) return null;
    return (
      <div style={{ marginLeft: 10, marginTop: -2, display: 'flex', flexDirection: 'column', gap: 6 }}>
        {mine.map((prompt) => (
          <ConfirmCompletionCard
            key={prompt.eventId}
            prompt={prompt}
            isParentAccepted={accepted}
            onConfirm={() => handlePromptConfirm(prompt)}
            onDismiss={(payload) => handlePromptDismiss(prompt, payload)}
            onViewed={() => handlePromptViewed(prompt)}
            onJumpToEmail={prompt.artifactId ? () => scrollToMessage(prompt.artifactId!) : undefined}
          />
        ))}
      </div>
    );
  };

  // Is the open thread's just-sent reply still being scanned? Drives the accepted
  // card's "Checking… your last reply" strip (v14) and the legacy tray placeholder.
  const thisEntry = activeTrayEntries.find((e) => e.threadId === threadId);
  const replyProcessing = !!thisEntry && thisEntry.status === 'processing' &&
    thisEntry.confirmPrompts.length === 0 && thisEntry.autoCompleted.length === 0 && thisEntry.counterparty.length === 0;

  const jumpToSource = (s: BackendCommitment) =>
    s.sourceId && s.sourceType !== 'meeting' ? () => { void scrollToMessage(s.sourceId!); } : undefined;
  const jumpToCompletion = (s: BackendCommitment) =>
    s.closureArtifactId
      ? () => {
          // Try the current thread first; if the completing email lives elsewhere,
          // navigate Gmail to its thread.
          void scrollToMessage(s.closureArtifactId!).then((found) => {
            if (!found && s.closureThreadId) {
              try { window.location.hash = `#all/${s.closureThreadId}`; } catch { /* not in a Gmail tab */ }
            }
          });
        }
      : undefined;
  const v14Card = (s: BackendCommitment, opts: { pending?: boolean } = {}) => (
    <CommitmentCard
      key={cardKey(s)}
      c={s}
      me={me}
      onAccept={(overrides) => acceptCommitment(s.id, overrides)}
      onDismiss={(payload) => dismissCommitment(s.id, payload)}
      onComplete={() => handleComplete(s.id)}
      onReopen={(payload) => handleReopen(s.id, payload)}
      onMissedCompletion={threadId ? () => setMissedCompletionFor({ id: s.id, title: s.title }) : undefined}
      onEdit={opts.pending ? () => onEditCommitment(s) : undefined}
      onJumpToSource={jumpToSource(s)}
      onJumpToCompletion={jumpToCompletion(s)}
      onOpenInApp={onOpenInApp}
      onSplit={opts.pending ? () => handleSplit(s.id) : undefined}
      selectMode={opts.pending ? mergeMode : undefined}
      selected={opts.pending ? selectedIds.has(s.id) : undefined}
      onToggleSelect={opts.pending ? () => toggleSelect(s.id) : undefined}
      checkingReply={replyProcessing || detection === 'running'}
      threadId={threadId}
      onPeopleChange={(body) => onPeopleChange(s.id, body)}
      projects={projects}
    />
  );
  const noCards = pendingSuggestions.length === 0 && acceptedSuggestions.length === 0 && completedSuggestions.length === 0;
  // Section strip (spec "Checking strips"): only when there is nothing else to show.
  const sectionStrip = !uiV14 || !noCards ? null
    : (replyProcessing || detection === 'running') ? <CheckingStrip kind="checking" />
    : nothingNew ? <CheckingStrip kind="nothing" />
    : null;

  return (
    <>
      {/* ── § YOUR COMMITMENTS ─────────────────────────────── */}
      <div
        style={{
          fontSize: 11,
          fontWeight: 600,
          color: C.muted,
          letterSpacing: '0.05em',
          textTransform: 'uppercase',
          marginBottom: 2,
        }}
      >
        Your Commitments
      </div>

      {/* Completion confirm prompts whose commitment ISN'T rendered as a card on
          this panel (cross-thread residuals). On-panel ones attach under their own
          card via attachedPromptsFor, so they're never alien. */}
      {state.prompts
        .filter((prompt) =>
          !pendingSuggestions.some((s) => s.id === prompt.commitmentId) &&
          !acceptedSuggestions.some((s) => s.id === prompt.commitmentId)
        )
        .map((prompt) => (
        <ConfirmCompletionCard
          key={prompt.eventId}
          prompt={prompt}
          isParentAccepted={state.suggestions.some((s) => s.id === prompt.commitmentId && !!s.acceptedAt)}
          onConfirm={() => handlePromptConfirm(prompt)}
          onDismiss={(payload) => handlePromptDismiss(prompt, payload)}
          onViewed={() => handlePromptViewed(prompt)}
          onJumpToEmail={prompt.artifactId ? () => scrollToMessage(prompt.artifactId!) : undefined}
        />
      ))}

      {/* Current-thread tray confirm prompts (from reply just sent) */}
      {(() => {
        const thisEntry = activeTrayEntries.find((e) => e.threadId === threadId);
        if (!thisEntry) return null;
        // Once the loaded thread state reflects the reply (the confirm prompt
        // surfaced in § Your Commitments above, or the commitment now shows as
        // completed), the tray's own rows are duplicates — suppress them, keeping
        // the tray only as a fallback while the re-fetch is still in flight.
        const loadedPromptIds = new Set(state.prompts.map((p) => p.eventId));
        const loadedCompletedIds = new Set(
          state.suggestions.filter((s) => s.status === 'completed').map((s) => s.id)
        );
        const trayPrompts = thisEntry.confirmPrompts.filter((p) => !loadedPromptIds.has(p.eventId));
        const trayAutoCompleted = thisEntry.autoCompleted.filter((c) => !loadedCompletedIds.has(c.id));
        const isProcessing =
          thisEntry.status === 'processing' &&
          thisEntry.confirmPrompts.length === 0 &&
          thisEntry.autoCompleted.length === 0 &&
          thisEntry.counterparty.length === 0;
        return (
          <>
            {isProcessing && uiV14 && <CheckingStrip kind="checking" detail="your last reply" />}
            {isProcessing && !uiV14 && (
              <div style={{
                display: 'flex', alignItems: 'center', gap: 8,
                padding: '8px 10px',
                background: 'rgba(124,92,252,0.04)',
                border: '1px solid rgba(124,92,252,0.15)',
                borderRadius: 8, marginBottom: 6,
              }}>
                <span style={{
                  display: 'inline-block', width: 14, height: 14,
                  color: '#7C5CFC',
                  animation: 'togi-pulse 1s ease-in-out infinite', flexShrink: 0,
                }}>
                  <svg viewBox="0 0 24 24" fill="currentColor" style={{ width: '100%', height: '100%' }}>
                    <circle cx="12" cy="12" r="6" />
                  </svg>
                </span>
                <div>
                  <div style={{ fontSize: 12, fontWeight: 500, color: '#111' }}>Checking your reply…</div>
                  <div style={{ fontSize: 11, color: '#9CA3AF', marginTop: 1 }}>Running in the background.</div>
                </div>
              </div>
            )}
            {trayPrompts.map((prompt) => (
              <ConfirmCompletionCard
                key={prompt.eventId}
                prompt={prompt}
                isParentAccepted={state.suggestions.some((s) => s.id === prompt.commitmentId && !!s.acceptedAt)}
                onConfirm={() => handleTrayConfirm(prompt, thisEntry)}
                onDismiss={async () => handleTrayDismiss(thisEntry.threadId)}
                onViewed={async () => {}}
                onJumpToEmail={prompt.artifactId ? () => scrollToMessage(prompt.artifactId!) : undefined}
              />
            ))}
            {trayAutoCompleted.map((c) => (
              <div key={c.id} style={{
                display: 'flex', alignItems: 'center', gap: 8,
                padding: '8px 10px',
                background: 'rgba(16,185,129,0.04)',
                border: '1px solid rgba(16,185,129,0.2)',
                borderRadius: 8, marginBottom: 6,
              }}>
                <span style={{ fontSize: 12, fontWeight: 500, flex: 1, overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap', textDecoration: 'line-through', color: '#6B7280' }}>
                  {c.title}
                </span>
                <span style={{ fontSize: 10, color: '#10B981', fontWeight: 600, flexShrink: 0 }}>✓ Completed</span>
              </div>
            ))}
          </>
        );
      })()}

      {/* Accepted user commitments (open — completed ones live under the toggle below) */}
      {(uiV14 ? sortAccepted(acceptedSuggestions) : acceptedSuggestions).map((s) => (
        <div key={`accepted-${s.id}`} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
        {uiV14 ? v14Card(s) : (
        <SuggestionCard
          suggestion={s}
          onAccept={() => Promise.resolve()}
          onDismiss={(payload) => dismissCommitment(s.id, payload)}
          onComplete={() => handleComplete(s.id)}
          onReopen={(payload) => handleReopen(s.id, payload)}
          onMissedCompletion={threadId ? () => setMissedCompletionFor({ id: s.id, title: s.title }) : undefined}
          onJumpToSource={
            s.sourceId && s.sourceType !== 'meeting'
              ? () => scrollToMessage(s.sourceId!)
              : undefined
          }
        />
        )}
        {attachedPromptsFor(s.id, true)}
        </div>
      ))}

      {/* Past-completed commitments — hidden by default, revealed via toggle */}
      {completedSuggestions.length > 0 && (
        <div style={{ marginTop: 2, marginBottom: 6 }}>
          <button
            onClick={onToggleCompleted}
            style={{
              background: 'none', border: 'none', padding: '2px 0', cursor: 'pointer',
              color: '#9CA3AF', fontSize: 11, fontWeight: 600, display: 'inline-flex',
              alignItems: 'center', gap: 4, letterSpacing: '0.02em',
            }}
          >
            {showCompleted ? '▾' : '▸'} {showCompleted ? 'Hide' : 'Show'} completed ({completedSuggestions.length})
          </button>
          {showCompleted && (
            <div style={{ marginTop: 6, display: 'flex', flexDirection: 'column', gap: 8 }}>
              {completedSuggestions.map((s) => uiV14 ? (
                <div key={`completed-${s.id}`}>{v14Card(s)}</div>
              ) : (
                <SuggestionCard
                  key={`completed-${s.id}`}
                  suggestion={s}
                  onAccept={() => Promise.resolve()}
                  onDismiss={(payload) => dismissCommitment(s.id, payload)}
                  onReopen={(payload) => handleReopen(s.id, payload)}
                  onJumpToCompletion={
                    s.closureArtifactId
                      ? () => {
                          // Try the current thread first; if the completing email
                          // lives elsewhere, navigate Gmail to its thread.
                          void scrollToMessage(s.closureArtifactId!).then((found) => {
                            if (!found && s.closureThreadId) {
                              try { window.location.hash = `#all/${s.closureThreadId}`; }
                              catch { /* not in a Gmail tab */ }
                            }
                          });
                        }
                      : undefined
                  }
                />
              ))}
            </div>
          )}
        </div>
      )}

      {/* Counterparty closure cards moved to § WAITING ON OTHERS (below). */}

      {/* Follow-up Execution (Spec 5) */}
      {state.followups.drafts.map((draft) => (
        <FollowupDraftCard
          key={`followup-${draft.id}`}
          draft={draft}
          onCompose={() => handleFollowupCompose(draft.id)}
          onMarkSent={() => handleFollowupMarkSent(draft.id)}
          onReject={(reason) => handleFollowupReject(draft.id, reason)}
          onSave={(subject, body) => handleFollowupSave(draft.id, subject, body)}
        />
      ))}

      {sectionStrip}
      {/* Empty state OR pending suggestion list */}
      {pendingSuggestions.length === 0 && state.prompts.length === 0 &&
        state.followups.drafts.length === 0 &&
        acceptedSuggestions.length === 0 &&
        completedSuggestions.length === 0 ? (
        sectionStrip ? null : <EmptyState />
      ) : (
        <>
          {/* v2.2: merge-mode toolbar */}
          {pendingSuggestions.filter((c) => c.compositionOrigin !== 'composed' && c.compositionOrigin !== 'manual_merge').length >= 2 && (
            <div style={{
              display: 'flex',
              alignItems: 'center',
              gap: 8,
              padding: '6px 8px',
              marginBottom: 8,
              background: mergeMode ? C.violetTint : 'transparent',
              border: mergeMode ? `1px solid ${C.violetTintBorder}` : `1px dashed ${C.border}`,
              borderRadius: 6,
              fontSize: 12,
            }}>
              <button
                onClick={() => { setMergeMode(!mergeMode); setSelectedIds(new Set()); setMergeError(null); }}
                style={{
                  display: 'flex', alignItems: 'center', gap: 4,
                  background: mergeMode ? C.violet : 'white',
                  color: mergeMode ? 'white' : C.violet,
                  border: `1px solid ${C.violet}`,
                  borderRadius: 4,
                  padding: '3px 8px',
                  cursor: 'pointer',
                  fontSize: 11,
                  fontWeight: 500,
                }}
              >
                <Merge style={{ width: 12, height: 12 }} />
                {mergeMode ? 'Cancel' : 'Merge mode'}
              </button>
              {mergeMode && (
                <>
                  <span style={{ color: '#6B7280' }}>
                    {selectedIds.size} selected
                  </span>
                  <button
                    onClick={handleMerge}
                    disabled={selectedIds.size < 2}
                    style={{
                      marginLeft: 'auto',
                      background: selectedIds.size < 2 ? '#E5E7EB' : '#16a34a',
                      color: selectedIds.size < 2 ? '#9CA3AF' : 'white',
                      border: 'none',
                      borderRadius: 4,
                      padding: '3px 10px',
                      cursor: selectedIds.size < 2 ? 'not-allowed' : 'pointer',
                      fontSize: 11,
                      fontWeight: 500,
                    }}
                  >
                    Merge {selectedIds.size > 0 ? `(${selectedIds.size})` : ''}
                  </button>
                </>
              )}
            </div>
          )}
          {mergeError && (
            <div style={{
              background: '#FEF2F2',
              border: '1px solid #FECACA',
              color: '#991B1B',
              padding: '6px 8px',
              borderRadius: 4,
              fontSize: 11,
              marginBottom: 8,
            }}>
              {mergeError}
            </div>
          )}
          {(() => {
            const sorted = [...pendingSuggestions].sort(
              (a, b) => (b.suggestedPriority ?? 50) - (a.suggestedPriority ?? 50)
            );
            const rankById = new Map<string, number>();
            sorted.forEach((s, i) => rankById.set(s.id, i + 1));

            const groupMap = new Map<string, BackendCommitment[]>();
            for (const s of sorted) {
              const key = s.sourceId || '__none__';
              const arr = groupMap.get(key);
              if (arr) arr.push(s);
              else groupMap.set(key, [s]);
            }

            const groups = Array.from(groupMap.entries())
              .map(([key, items]) => ({
                key,
                items,
                maxPriority: Math.max(...items.map((it) => it.suggestedPriority ?? 50)),
              }))
              .sort((a, b) => b.maxPriority - a.maxPriority);

            const showGroupHeaders = groups.length > 1;

            const renderCard = (suggestion: BackendCommitment) => (
              <div key={suggestion.id} style={{ display: 'flex', flexDirection: 'column', gap: 8 }}>
              {uiV14 ? v14Card(suggestion, { pending: true }) : (
              <SuggestionCard
                suggestion={suggestion}
                secondary={(rankById.get(suggestion.id) ?? 1) > 1}
                onAccept={(overrides) => acceptCommitment(suggestion.id, overrides)}
                onDismiss={(payload) => dismissCommitment(suggestion.id, payload)}
                onComplete={() => handleComplete(suggestion.id)}
                onReopen={(payload) => handleReopen(suggestion.id, payload)}
                onMissedCompletion={threadId ? () => setMissedCompletionFor({ id: suggestion.id, title: suggestion.title }) : undefined}
                onSplit={() => handleSplit(suggestion.id)}
                selectMode={mergeMode}
                selected={selectedIds.has(suggestion.id)}
                onToggleSelect={() => toggleSelect(suggestion.id)}
                onJumpToSource={
                  suggestion.sourceId && suggestion.sourceType !== 'meeting'
                    ? () => scrollToMessage(suggestion.sourceId!)
                    : undefined
                }
              />
              )}
              {attachedPromptsFor(suggestion.id, !!suggestion.acceptedAt)}
              </div>
            );

            if (!showGroupHeaders) {
              return sorted.map(renderCard);
            }

            return groups.map((g) => {
              const head = g.items[0];
              const noSource = g.key === '__none__';
              return (
                <SourceGroup
                  key={g.key}
                  sourceId={noSource ? null : g.key}
                  sourceSender={noSource ? null : head.sourceSender ?? null}
                  sourceRef={noSource ? null : head.sourceRef ?? null}
                  sourceType={noSource ? null : head.sourceType ?? 'email'}
                  itemCount={g.items.length}
                  onJumpToSource={(id) => scrollToMessage(id)}
                >
                  {g.items.map(renderCard)}
                </SourceGroup>
              );
            });
          })()}
        </>
      )}
    </>
  );
}
