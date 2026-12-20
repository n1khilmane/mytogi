import { useCallback, useEffect, useState, useRef } from 'react';
import { DraftCommitment } from '@/data/mockDrafts';
import { motion, AnimatePresence } from 'framer-motion';
import { Check, Clock, Trash2, Pencil, Mail, Calendar } from 'lucide-react';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';
import { toast } from 'sonner';
import { getPriorityStyle } from '@/lib/priorityStyle';

export interface EnrichmentGraduationData {
  score: number;
  fieldValues: Record<string, string>;
}

interface EnrichmentCardProps {
  draft: DraftCommitment;
  onComplete: (id: string, data: EnrichmentGraduationData) => void;
  onSkip: (id: string) => void;
  onDismiss: (id: string) => void;
  onExitEnrich: () => void;
  isActive?: boolean;
  isExiting?: boolean;
  isGraduating?: boolean;
}

function getAgeDays(date: Date): number {
  return Math.floor((Date.now() - date.getTime()) / (24 * 60 * 60 * 1000));
}

export function EnrichmentCard({
  draft,
  onComplete,
  onSkip,
  onDismiss,
  onExitEnrich,
  isActive = false,
  isExiting = false,
  isGraduating = false,
}: EnrichmentCardProps) {
  const ageDays = getAgeDays(draft.addedAt);
  const [fieldValues, setFieldValues] = useState<Record<string, string>>({});
  const [editingField, setEditingField] = useState<string | null>(null);
  const [editingScore, setEditingScore] = useState(false);
  const [manualScore, setManualScore] = useState<string>('');
  const [togiSuggested, setTogiSuggested] = useState(false);
  const [shaking] = useState(false);
  const [trashConfirm, setTrashConfirm] = useState(false);
  const trashTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  // Determine criticality of missing fields
  const isDealCritical = draft.isCustomerFacing === true;
  const isDeadlineCritical = draft.hasTemporalLanguage === true;

  const filledDeal = draft.filledFields.deal || (fieldValues.deal?.trim());
  const filledDeadline = draft.filledFields.deadline || (fieldValues.deadline?.trim());

  // Togi auto-suggest: when deal is filled and no manual score yet
  useEffect(() => {
    if (filledDeal && !manualScore && !togiSuggested) {
      const suggestedScore = 72; // Mock Togi suggestion
      setManualScore(String(suggestedScore));
      setTogiSuggested(true);
    }
  }, [filledDeal, manualScore, togiSuggested]);

  const scoreNum = manualScore ? parseInt(manualScore) || null : null;
  const scoreStyle = scoreNum ? getPriorityStyle(scoreNum) : null;
  const isTogiSuggestion = togiSuggested && !editingScore;

  // Togi auto-score: compute from available context signals
  const computeTogiScore = useCallback((): number => {
    let score = 50; // default when insufficient context
    let signals = 0;

    // Deal value signal
    const dealVal = draft.filledFields.deal?.value || fieldValues.deal?.trim();
    if (dealVal) {
      const numeric = parseFloat(dealVal.replace(/[^0-9.]/g, ''));
      if (!isNaN(numeric)) {
        if (numeric >= 500000) score += 15;
        else if (numeric >= 100000) score += 10;
        else if (numeric >= 50000) score += 5;
        signals++;
      }
    }

    // Deadline / temporal pressure signal
    if (filledDeadline || draft.hasTemporalLanguage) {
      score += 8;
      signals++;
    }

    // Age signal — older drafts get a nudge
    if (ageDays >= 7) { score += 6; signals++; }
    else if (ageDays >= 3) { score += 3; signals++; }

    // Customer-facing / external party signal
    if (draft.isCustomerFacing) { score += 7; signals++; }
    if (draft.hasExternalParty) { score += 4; signals++; }

    // If no meaningful signals, stay at default 50
    if (signals === 0) return 50;

    return Math.min(99, Math.max(1, score));
  }, [draft, fieldValues, filledDeadline, ageDays]);

  const handleComplete = useCallback(() => {
    let finalScore = scoreNum;
    if (!finalScore) {
      // Auto-assign score from context
      finalScore = computeTogiScore();
      setManualScore(String(finalScore));
      setTogiSuggested(true);
    }
    onComplete(draft.id, { score: finalScore, fieldValues });
  }, [onComplete, draft.id, scoreNum, fieldValues, computeTogiScore]);
  

  const handleSkip = useCallback(() => { onSkip(draft.id); }, [onSkip, draft.id]);

  const handleDismiss = useCallback(() => {
    if (!trashConfirm) {
      // First click: enter confirmation state
      setTrashConfirm(true);
      trashTimerRef.current = setTimeout(() => setTrashConfirm(false), 3000);
      return;
    }
    // Second click: actually dismiss
    if (trashTimerRef.current) clearTimeout(trashTimerRef.current);
    setTrashConfirm(false);
    toast('Draft deleted', {
      duration: 5000,
      action: { label: 'Undo', onClick: () => {} },
    });
    onDismiss(draft.id);
  }, [onDismiss, draft.id, trashConfirm]);

  // Cleanup trash timer
  useEffect(() => {
    return () => { if (trashTimerRef.current) clearTimeout(trashTimerRef.current); };
  }, []);

  useEffect(() => {
    if (!isActive) return;
    const handler = (e: KeyboardEvent) => {
      if (e.target instanceof HTMLInputElement || e.target instanceof HTMLTextAreaElement) return;
      switch (e.key.toLowerCase()) {
        case 'a': handleComplete(); break;
        case 's': handleSkip(); break;
        case 'd': handleDismiss(); break;
        case 'escape': onExitEnrich(); break;
      }
    };
    window.addEventListener('keydown', handler);
    return () => window.removeEventListener('keydown', handler);
  }, [isActive, handleComplete, handleSkip, handleDismiss, onExitEnrich]);

  const dealDisplay = draft.filledFields.deal?.value
    ?? (fieldValues.deal?.trim() || null);

  const deadlineDisplay = draft.filledFields.deadline
    ?? (fieldValues.deadline?.trim() || null);

  // Score circle colors
  const circleStyle = (() => {
    if (editingScore) {
      const previewScore = parseInt(manualScore) || null;
      if (previewScore) {
        const s = getPriorityStyle(previewScore);
        return { border: `1.5px dashed ${s.borderColor}`, color: s.borderColor };
      }
      return { border: '1.5px dashed #94A3B8', color: '#94A3B8' };
    }
    if (scoreNum && isTogiSuggestion) {
      return { border: '1.5px dashed #7C5CFC', color: '#7C5CFC' };
    }
    if (scoreNum && scoreStyle) {
      return { border: `1.5px dashed ${scoreStyle.borderColor}`, color: scoreStyle.borderColor };
    }
    return { border: '1.5px dashed #94A3B8', color: '#94A3B8' };
  })();

  return (
    <AnimatePresence mode="wait">
      {!isExiting && (
        <motion.div
          key={draft.id}
          initial={{ opacity: 0, y: 6 }}
          animate={isGraduating
            ? { opacity: 0, y: -6, transition: { duration: 0.3, ease: 'easeOut' } }
            : { opacity: 1, y: 0 }
          }
          exit={{ opacity: 0, y: -6, transition: { duration: 0.15 } }}
          transition={{ duration: 0.15, ease: 'easeOut' }}
        >
          <div
            className={shaking ? 'animate-shake' : ''}
            style={{
              position: 'relative',
              borderRadius: 8,
              overflow: 'hidden',
              background: '#FFFFFF',
              border: trashConfirm ? '1px solid #EF4444' : '1px solid #E2E8F0',
              borderLeftWidth: 3,
              borderLeftStyle: isGraduating ? 'solid' : 'dashed',
              borderLeftColor: trashConfirm
                ? '#EF4444'
                : isGraduating && scoreStyle
                  ? scoreStyle.borderColor
                  : scoreNum && scoreStyle
                    ? scoreStyle.borderColor
                    : '#94A3B8',
              boxShadow: isActive ? '0 0 0 1px rgba(148, 163, 184, 0.15)' : undefined,
              padding: '8px 12px',
              transition: 'border-color 300ms ease, border-left-style 300ms ease',
            }}
          >
            {isActive && !isGraduating && (
              <motion.div
                className="absolute left-0 top-0 bottom-0"
                style={{ width: 3, background: 'rgba(148, 163, 184, 0.3)' }}
                animate={{ opacity: [0.3, 0.7, 0.3] }}
                transition={{ duration: 2, repeat: Infinity, ease: 'easeInOut' }}
              />
            )}

            {/* LINE 1 */}
            <div className="flex items-center gap-3">
              {/* Action icons */}
              <div className="flex items-center flex-shrink-0" style={{ gap: 0 }}>
                <Tooltip>
                  <TooltipTrigger asChild>
                    <button onClick={handleComplete} className="transition-all duration-150 cursor-pointer hover:scale-110" style={{ color: '#10B981', padding: '0 2px' }}>
                      <Check style={{ width: 15, height: 15 }} />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-xs">Accept draft</TooltipContent>
                </Tooltip>

                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      onClick={handleSkip}
                      className="transition-colors duration-150 cursor-pointer"
                      style={{ color: '#94A3B8', padding: '0 1.5px' }}
                      onMouseEnter={(e) => { (e.currentTarget as HTMLElement).style.color = '#64748B'; }}
                      onMouseLeave={(e) => { (e.currentTarget as HTMLElement).style.color = '#94A3B8'; }}
                    >
                      <Clock style={{ width: 13, height: 13 }} />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-xs">Snooze — enrich later</TooltipContent>
                </Tooltip>

                <Tooltip>
                  <TooltipTrigger asChild>
                    <button
                      onClick={handleDismiss}
                      className="transition-colors duration-150 cursor-pointer"
                      style={{
                        color: trashConfirm ? '#EF4444' : '#94A3B8',
                        padding: '0 1.5px',
                      }}
                      onMouseEnter={(e) => {
                        if (!trashConfirm) (e.currentTarget as HTMLElement).style.color = '#EF4444';
                      }}
                      onMouseLeave={(e) => {
                        if (!trashConfirm) (e.currentTarget as HTMLElement).style.color = '#94A3B8';
                      }}
                    >
                      <Trash2 style={{ width: 13, height: 13 }} />
                    </button>
                  </TooltipTrigger>
                  <TooltipContent side="bottom" className="text-xs">
                    {trashConfirm ? 'Click again to confirm delete' : 'Dismiss draft'}
                  </TooltipContent>
                </Tooltip>
              </div>

              {/* Score circle */}
              {editingScore ? (
                <div className="flex-shrink-0 inline-flex items-center justify-center rounded-full" style={{ width: 18, height: 18 }}>
                  <input
                    autoFocus
                    type="text"
                    value={manualScore}
                    onChange={(e) => {
                      const val = e.target.value.replace(/[^0-9]/g, '').slice(0, 3);
                      setManualScore(val);
                      if (val) setTogiSuggested(false);
                    }}
                    onKeyDown={(e) => { if (e.key === 'Enter' || e.key === 'Escape') setEditingScore(false); }}
                    onBlur={() => setEditingScore(false)}
                    className="w-[18px] h-[18px] text-center text-[9px] font-bold rounded-full outline-none bg-transparent tabular-nums"
                    style={circleStyle}
                  />
                </div>
              ) : scoreNum ? (
                <button
                  onClick={() => isActive && setEditingScore(true)}
                  className="flex-shrink-0 inline-flex items-center justify-center rounded-full cursor-pointer transition-all duration-300"
                  style={{
                    width: 18, height: 18,
                    ...circleStyle,
                  }}
                >
                  <span style={{ fontSize: 9, fontWeight: 700, lineHeight: 1 }} className="tabular-nums">{scoreNum}</span>
                </button>
              ) : (
                <button
                  onClick={() => isActive && setEditingScore(true)}
                  className={`flex-shrink-0 inline-flex items-center justify-center rounded-full cursor-pointer ${shaking ? 'ring-2 ring-amber-500' : ''}`}
                  style={{
                    width: 18, height: 18,
                    border: shaking ? '1.5px dashed #D97706' : '1.5px dashed #94A3B8',
                    color: shaking ? '#D97706' : '#94A3B8',
                    transition: 'border-color 500ms, color 500ms',
                  }}
                >
                  <Pencil style={{ width: 10, height: 10 }} />
                </button>
              )}

              {/* Title + inline age */}
              <h3 className="flex-1 min-w-0 truncate text-sm font-medium text-foreground leading-snug">
                {draft.title}
                <span style={{ fontSize: 10, fontWeight: 400, color: '#CBD5E1', marginLeft: 6 }}>
                  · {ageDays === 0 ? '<1d' : `${ageDays}d`} ago
                </span>
              </h3>

              {/* Metadata strip — 232px with gap 8 */}
              <div className="flex items-center shrink-0" style={{ width: 232, gap: 8 }}>
                {/* Deal Value — 56px */}
                <div style={{ width: 56, display: 'flex', justifyContent: 'flex-end', flexShrink: 0 }}>
                  {dealDisplay ? (
                    <span style={{ fontSize: 11, fontWeight: 600, color: '#64748B', whiteSpace: 'nowrap' }}>
                      {dealDisplay}
                    </span>
                  ) : editingField === 'deal' ? (
                    <input
                      autoFocus
                      type="text"
                      placeholder="deal"
                      value={fieldValues.deal || ''}
                      onChange={(e) => setFieldValues(p => ({ ...p, deal: e.target.value }))}
                      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === 'Escape') setEditingField(null); }}
                      onBlur={() => setEditingField(null)}
                      className="w-full text-[11px] border-b outline-none bg-transparent text-right"
                      style={{ borderColor: '#CBD5E1', color: '#1E293B' }}
                    />
                  ) : (
                    <button
                      onClick={() => isActive && setEditingField('deal')}
                      className="cursor-pointer hover:underline transition-colors inline-flex items-center"
                      style={{ fontSize: 11, gap: 3, color: isDealCritical ? '#F59E0B' : '#CBD5E1' }}
                    >
                      {isDealCritical && (
                        <span style={{ width: 6, height: 6, borderRadius: '50%', background: '#F59E0B', flexShrink: 0 }} />
                      )}
                      —
                    </button>
                  )}
                </div>

                {/* Source Icon — 20px */}
                <div style={{ width: 20, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
                  <Mail style={{ width: 14, height: 14, color: '#94A3B8', opacity: 0.6 }} />
                </div>

                {/* AI Reasoning spacer — 20px */}
                <div style={{ width: 20, flexShrink: 0 }} />

                {/* Kit — 20px */}
                <div style={{ width: 20, display: 'flex', justifyContent: 'center', flexShrink: 0 }}>
                  <svg viewBox="0 0 16 16" fill="none" style={{ width: 14, height: 14, opacity: 0.15 }}>
                    <path d="M4 13C4 13 5 8 8 6C11 4 14 3 14 3C14 3 12 7 10 9C8 11 4 13 4 13Z" fill="#F97316" />
                  </svg>
                </div>

                {/* Reminder — 20px */}
                <div style={{ width: 20, flexShrink: 0 }} />

                {/* Due Date — 56px */}
                <div style={{ width: 56, display: 'flex', justifyContent: 'flex-start', flexShrink: 0 }}>
                  {deadlineDisplay ? (
                    <span className="inline-flex items-center" style={{ gap: 2 }}>
                      <Calendar style={{ width: 14, height: 14, color: '#94A3B8', opacity: 0.6 }} />
                      <span style={{ fontSize: 11, fontWeight: 400, color: '#64748B', whiteSpace: 'nowrap' }}>
                        {deadlineDisplay}
                      </span>
                    </span>
                  ) : editingField === 'deadline' ? (
                    <input
                      autoFocus
                      type="text"
                      placeholder="date"
                      value={fieldValues.deadline || ''}
                      onChange={(e) => setFieldValues(p => ({ ...p, deadline: e.target.value }))}
                      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === 'Escape') setEditingField(null); }}
                      onBlur={() => setEditingField(null)}
                      className="w-full text-[11px] border-b outline-none bg-transparent"
                      style={{ borderColor: '#CBD5E1', color: '#1E293B' }}
                    />
                  ) : (
                    <button
                      onClick={() => isActive && setEditingField('deadline')}
                      className="cursor-pointer hover:underline transition-colors inline-flex items-center"
                      style={{ fontSize: 11, gap: 3, color: isDeadlineCritical ? '#F59E0B' : '#CBD5E1' }}
                    >
                      <Calendar style={{ width: 14, height: 14, opacity: isDeadlineCritical ? 0.8 : 0.4, color: isDeadlineCritical ? '#F59E0B' : undefined }} />
                      {isDeadlineCritical && (
                        <span style={{ width: 6, height: 6, borderRadius: '50%', background: '#F59E0B', flexShrink: 0 }} />
                      )}
                      —
                    </button>
                  )}
                </div>
              </div>
            </div>
          </div>
        </motion.div>
      )}
    </AnimatePresence>
  );
}
