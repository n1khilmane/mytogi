/**
 * "Checking…" signal (rollout 06 P7). Seeded by thread-context.detection; while
 * running, polls GET /gmail/detection-status every 3 s (cap ~90 s) and fires
 * `onIdle` once the scan finishes so the sidebar refetches and the strip is
 * replaced by the new cards — or by "Nothing new".
 */
import { useEffect, useRef, useState } from 'react';
import { fetchDetectionStatus } from '../../lib/api';

type DetectionStatus = 'running' | 'idle';

const POLL_MS = 3000;
const MAX_POLLS = 30;

export function useDetectionStatus(args: {
  enabled: boolean;
  messageId: string | null;
  threadId: string | null;
  /** From the last thread-context payload (null = unknown / flag off server-side). */
  initial: DetectionStatus | null;
  onIdle: (messageId: string) => void;
}): DetectionStatus {
  const { enabled, messageId, threadId, initial, onIdle } = args;
  // Running = the server said so for this message and the poll has not seen it finish.
  const [finishedFor, setFinishedFor] = useState<string | null>(null);
  // A later re-detect flips the seed idle -> running again: forget the earlier finish.
  const [prevInitial, setPrevInitial] = useState(initial);
  if (prevInitial !== initial) {
    setPrevInitial(initial);
    if (initial === 'running') setFinishedFor(null);
  }
  const onIdleRef = useRef(onIdle);
  useEffect(() => { onIdleRef.current = onIdle; });

  const seed = enabled && !!messageId && initial === 'running';
  const running = seed && finishedFor !== messageId;
  useEffect(() => {
    if (!running || !messageId) return;
    let polls = 0;
    let cancelled = false;
    let timer: number | undefined;
    // setTimeout chain: the next tick is scheduled only after the previous fetch resolved.
    const tick = () => {
      polls += 1;
      fetchDetectionStatus(messageId, threadId)
        .catch((): DetectionStatus => 'idle') // treat errors as idle
        .then((status) => {
          if (cancelled) return;
          if (status === 'running' && polls < MAX_POLLS) { timer = window.setTimeout(tick, POLL_MS); return; }
          setFinishedFor(messageId);
          onIdleRef.current(messageId);
        });
    };
    timer = window.setTimeout(tick, POLL_MS);
    return () => { cancelled = true; window.clearTimeout(timer); };
  }, [running, messageId, threadId]);

  return running ? 'running' : 'idle';
}
