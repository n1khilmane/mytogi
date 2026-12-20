import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import {
  feedbackApi,
  type CreateManualFeedback,
  type FeedbackDevStatus,
  type FeedbackStatusExtra,
  type FeedbackTicketPatch,
} from '@/lib/api';
import { queryKeys } from '@/lib/queryClient';

// Feedback tracker (docs/specs/feedback-tracker/): ticket panel data + mutations.
// Every key starts ['feedback','dashboard'], so one invalidation refreshes the
// board, the stats and an open panel together.

const DASHBOARD = ['feedback', 'dashboard'] as const;

function errorDetail(e: unknown, fallback: string): string {
  const detail = (e as { response?: { data?: { detail?: unknown } } })?.response?.data?.detail;
  return typeof detail === 'string' ? detail : fallback;
}

export function useTicketPart<T>(feedbackId: string | null, part: 'cases' | 'comments' | 'events' | 'attachments') {
  const fetchers = {
    cases: feedbackApi.listCases,
    comments: feedbackApi.listComments,
    events: feedbackApi.listEvents,
    attachments: feedbackApi.listAttachments,
  } as const;
  return useQuery({
    queryKey: queryKeys.feedbackTicket(feedbackId ?? '', part),
    queryFn: () => fetchers[part](feedbackId as string) as Promise<T>,
    enabled: !!feedbackId,
  });
}

export function useFeedbackTicketActions() {
  const qc = useQueryClient();
  const refresh = () => qc.invalidateQueries({ queryKey: DASHBOARD });
  const fail = (fallback: string) => (e: unknown) => { toast.error(errorDetail(e, fallback)); };

  const setStatus = useMutation({
    mutationFn: (v: { id: string; devStatus: FeedbackDevStatus; resolutionNote?: string; extra?: FeedbackStatusExtra }) =>
      feedbackApi.setStatus(v.id, v.devStatus, undefined, v.resolutionNote, v.extra),
    onSuccess: refresh,
    onError: fail('Could not change the status'),
  });
  const update = useMutation({
    mutationFn: (v: { id: string; patch: FeedbackTicketPatch }) => feedbackApi.updateTicket(v.id, v.patch),
    onSuccess: refresh,
    onError: fail('Could not save the change'),
  });
  const create = useMutation({
    mutationFn: (body: CreateManualFeedback) => feedbackApi.createManual(body),
    onSuccess: refresh,
    onError: fail('Could not create the ticket'),
  });
  const comment = useMutation({
    mutationFn: (v: { id: string; body: string }) => feedbackApi.addComment(v.id, v.body),
    onSuccess: refresh,
    onError: fail('Could not post the comment'),
  });
  const upload = useMutation({
    mutationFn: (v: { id: string; files: File[] }) => feedbackApi.uploadAttachments(v.id, v.files),
    onSuccess: refresh,
    onError: fail('Upload failed'),
  });
  const moveCase = useMutation({
    mutationFn: (v: { id: string; targetTicketId: string | null }) => feedbackApi.moveCase(v.id, v.targetTicketId),
    onSuccess: refresh,
    onError: fail('Could not move the case'),
  });
  return { setStatus, update, create, comment, upload, moveCase };
}
