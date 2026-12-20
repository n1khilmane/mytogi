import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import {
  tasksApi, suggestionsApi, commitmentsApi, integrationsApi, gmailApi, feedbackApi, draftsApi,
  contextsApi, orgchartApi, counterpartyFollowupApi, analyticsApi, type PersonInput,
  type BulkImportRow,
  type FeedbackDashboardFilters,
  type AcceptCommitmentPayload, type DismissCommitmentPayload,
  type CompleteCommitmentPayload,
  type GraduateDraftPayload,
} from '@/lib/api';
import type { EmailThread } from '@/data/mockEmailThreads';
import { queryKeys } from '@/lib/queryClient';
import {
  backendTaskToUI,
  backendSuggestionToUI,
  backendCommitmentToUI,
  backendDraftToUI,
  uiTaskToBackendUpdate,
  numberToBackendPriority,
  uiStatusToBackend,
  parseDealValue,
} from '@/lib/mappers';
import type { Task, AISuggestion } from '@/types/task';
import { toast } from 'sonner';

// Tasks hooks
export function useTasks() {
  return useQuery({
    queryKey: queryKeys.tasks,
    queryFn: async () => {
      const backendTasks = await tasksApi.getAll();
      return backendTasks.map(backendTaskToUI);
    },
  });
}

/** Awaiting (paused) task sidebar: project history + follow-ups + escalations. */
export function useAwaitingDetail(taskId: string | null) {
  return useQuery({
    queryKey: queryKeys.awaitingDetail(taskId ?? ''),
    queryFn: () => tasksApi.getAwaitingDetail(taskId!),
    enabled: !!taskId,
    staleTime: 30_000,
  });
}

// ── Rollout 06: v14 detail panel ─────────────────────────────────────────────
// Enriched commitment row (holder/owner, project, nudge date, closure, thread count).
// null when the backend flag is off — the panel then renders Task-only fields.
export function useCommitmentDisplay(commitmentId: string | null | undefined) {
  return useQuery({
    queryKey: queryKeys.commitmentDisplay(commitmentId ?? ''),
    queryFn: () => commitmentsApi.getDisplay(commitmentId!),
    enabled: !!commitmentId,
    staleTime: 30_000,
  });
}

export function useContexts(enabled = true) {
  return useQuery({ queryKey: queryKeys.contexts, queryFn: contextsApi.getAll, enabled, staleTime: 5 * 60_000 });
}

export function useOrgchart(enabled = true) {
  return useQuery({ queryKey: queryKeys.orgchart, queryFn: orgchartApi.getMembers, enabled, staleTime: 10 * 60_000 });
}

/** Hand off / back to me / owner change. The Task flips server-side (pending ↔
 *  needs_attention), so the task list and the display row are both refetched. */
export function useSetPeople() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ commitmentId, body }: { commitmentId: string; taskId?: string; body: { holder?: PersonInput; owner?: PersonInput; owedTo?: PersonInput; holders?: PersonInput[] } }) =>
      commitmentsApi.setPeople(commitmentId, body),
    onSuccess: (_data, { commitmentId, taskId }) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.commitmentDisplay(commitmentId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
      if (taskId) queryClient.invalidateQueries({ queryKey: queryKeys.awaitingDetail(taskId) });
    },
    onError: (err) => { toast.error((err as { response?: { data?: { detail?: string } } })?.response?.data?.detail || 'Failed to change people'); },
  });
}

/** Project (primaryContextId) change from the panel grid — PATCH /commitments/{id}. */
export function useSetCommitmentProject() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ commitmentId, primaryContextId }: { commitmentId: string; primaryContextId: string | null }) =>
      commitmentsApi.update(commitmentId, { primaryContextId }),
    onSuccess: (_data, { commitmentId }) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.commitmentDisplay(commitmentId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
    onError: () => { toast.error('Failed to change project'); },
  });
}

/** Project due ("proj. Sep 24") — PATCH /contexts/{id}. */
export function useSetContextDue() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ contextId, dueDate }: { contextId: string; dueDate: string | null; commitmentId?: string }) =>
      contextsApi.update(contextId, { dueDate }),
    onSuccess: (_data, { commitmentId }) => {
      if (commitmentId) queryClient.invalidateQueries({ queryKey: queryKeys.commitmentDisplay(commitmentId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.contexts });
    },
    onError: () => { toast.error('Failed to set project due'); },
  });
}

// ── Completion-confirm prompts (Ch2/Ch3) ────────────────────────────────────
// One shared fetch; task cards look up their own commitmentId and render a nested
// confirm strip (spec: low-confidence completions attach to the task, not standalone).
export function useCompletionPrompts() {
  return useQuery({
    queryKey: queryKeys.completionPrompts,
    queryFn: () => gmailApi.getCompletionPromptsAll(),
    staleTime: 30_000,
  });
}

export function useConfirmCompletionPrompt() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ commitmentId, payload }: { commitmentId: string; payload?: CompleteCommitmentPayload }) =>
      commitmentsApi.complete(commitmentId, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.completionPrompts });
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
    onError: () => toast.error('Could not confirm completion.'),
  });
}

export function useDismissCompletionPrompt() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (commitmentId: string) => commitmentsApi.dismissCompletionPrompt(commitmentId),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.completionPrompts });
    },
    onError: () => toast.error('Could not dismiss.'),
  });
}

export function useCreateTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (task: { title: string; description?: string; priority?: number; status: string; estimatedMinutes?: number; dueDate?: string; reminderDate?: string; parentId?: string | null; childPosition?: number; dealValue?: string; dealId?: string | null; notes?: string; link?: string; linkLabel?: string; area?: string; /** no success toast (v4 composer places the row itself) */ silent?: boolean }) => {
      return tasksApi.create({
        title: task.title,
        description: task.description ?? null,
        // Priority scoring is off; manual adds no longer collect it. Send the neutral
        // default so ordering (by agendaOrder) is unaffected.
        priority: numberToBackendPriority(task.priority ?? 50),
        status: uiStatusToBackend(task.status as Task['status']),
        estimatedMinutes: task.estimatedMinutes ?? null,
        dueDate: task.dueDate ?? null,
        reminderDate: task.reminderDate ?? null,
        ...(task.notes !== undefined ? { notes: task.notes } : {}),
        ...(task.link !== undefined ? { link: task.link } : {}),
        ...(task.linkLabel !== undefined ? { linkLabel: task.linkLabel } : {}),
        ...(task.area !== undefined ? { category: task.area } : {}),
        ...(task.parentId !== undefined ? { parentId: task.parentId } : {}),
        ...(task.childPosition !== undefined ? { childPosition: task.childPosition } : {}),
        ...(task.dealValue !== undefined ? { dealValue: parseDealValue(task.dealValue) } : {}),
        ...(task.dealId !== undefined ? { dealId: task.dealId } : {}),
      });
    },
    onSuccess: (_data, variables) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
      if (!variables.silent) toast.success(variables.parentId ? 'Subtask created' : 'Task created successfully');
    },
    onError: (_err, variables) => {
      toast.error(variables.parentId ? 'Failed to create subtask' : 'Failed to create task');
    },
  });
}

export function useUpdateTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, updates }: { id: string; updates: Partial<Task> }) =>
      tasksApi.update(id, uiTaskToBackendUpdate(updates) as any),
    onMutate: async ({ id, updates }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.tasks });
      const previousTasks = queryClient.getQueryData<Task[]>(queryKeys.tasks);

      if (previousTasks) {
        queryClient.setQueryData<Task[]>(
          queryKeys.tasks,
          previousTasks.map((task) =>
            task.id === id ? { ...task, ...updates } : task
          )
        );
      }

      return { previousTasks };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
    onError: (_error, _variables, context) => {
      if (context?.previousTasks) {
        queryClient.setQueryData(queryKeys.tasks, context.previousTasks);
      }
    },
  });
}

export function useCompleteTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: tasksApi.complete,
    onMutate: async (id) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.tasks });
      const previousTasks = queryClient.getQueryData<Task[]>(queryKeys.tasks);

      if (previousTasks) {
        queryClient.setQueryData<Task[]>(
          queryKeys.tasks,
          previousTasks.map((task) =>
            task.id === id
              ? {
                  ...task,
                  status: task.status === 'completed' ? 'not-categorized' as const : 'completed' as const,
                  completedAt: task.status === 'completed' ? undefined : new Date(),
                }
              : task
          )
        );
      }

      return { previousTasks };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
    onError: (_error, _variables, context) => {
      if (context?.previousTasks) {
        queryClient.setQueryData(queryKeys.tasks, context.previousTasks);
      }
    },
  });
}

export function useDeleteTask({ silent = false }: { silent?: boolean } = {}) {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: tasksApi.delete,
    onMutate: async (id) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.tasks });
      const previousTasks = queryClient.getQueryData<Task[]>(queryKeys.tasks);

      if (previousTasks) {
        queryClient.setQueryData<Task[]>(
          queryKeys.tasks,
          previousTasks.filter((task) => task.id !== id)
        );
      }

      return { previousTasks };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
      if (!silent) toast.success('Task deleted');
    },
    onError: (_error, _variables, context) => {
      if (context?.previousTasks) {
        queryClient.setQueryData(queryKeys.tasks, context.previousTasks);
      }
    },
  });
}

export function useReorderTasks() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ taskIds, status, parentId }: { taskIds: string[]; status?: string; parentId?: string }) =>
      tasksApi.reorder(taskIds, status, parentId),
    onMutate: async ({ taskIds }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.tasks });
      const previousTasks = queryClient.getQueryData<Task[]>(queryKeys.tasks);

      if (previousTasks) {
        const positionByid = new Map<string, number>();
        taskIds.forEach((id, idx) => positionByid.set(id, idx));
        queryClient.setQueryData<Task[]>(
          queryKeys.tasks,
          previousTasks.map((task) =>
            positionByid.has(task.id)
              ? { ...task, childPosition: positionByid.get(task.id) }
              : task
          )
        );
      }

      return { previousTasks };
    },
    onError: (_error, _variables, context) => {
      if (context?.previousTasks) {
        queryClient.setQueryData(queryKeys.tasks, context.previousTasks);
      }
    },
    onSettled: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
  });
}

// Agenda ordering: renumber the whole agenda (agendaOrder = index+1).
export function useReorderAgenda() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ orderedTaskIds }: { orderedTaskIds: string[] }) =>
      tasksApi.reorderAgenda(orderedTaskIds),
    onMutate: async ({ orderedTaskIds }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.tasks });
      const previousTasks = queryClient.getQueryData<Task[]>(queryKeys.tasks);
      if (previousTasks) {
        const orderById = new Map<string, number>();
        orderedTaskIds.forEach((id, idx) => orderById.set(id, idx + 1));
        queryClient.setQueryData<Task[]>(
          queryKeys.tasks,
          previousTasks.map((task) =>
            orderById.has(task.id) ? { ...task, agendaOrder: orderById.get(task.id)! } : task
          )
        );
      }
      return { previousTasks };
    },
    onError: (_e, _v, context) => {
      if (context?.previousTasks) queryClient.setQueryData(queryKeys.tasks, context.previousTasks);
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.tasks }),
  });
}

// Agenda ordering: insert/move a single task to 1-based position K (queue "set #").
export function useSetAgendaPosition() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, position }: { id: string; position: number }) =>
      tasksApi.setAgendaPosition(id, position),
    // Optimistic: place the task at K and renumber the agenda locally (same clamp +
    // contiguous renumber as place_task_at_agenda_rank server-side), so the queue
    // card leaves and the agenda updates instantly instead of after the round-trip
    // plus refetch, which read as a hang or a glitch.
    onMutate: async ({ id, position }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.tasks });
      const previousTasks = queryClient.getQueryData<Task[]>(queryKeys.tasks);
      if (previousTasks) {
        // Two lanes share agendaOrder (backend `agenda_lane`): pending (waiting on
        // others) ranks among pending roots, everything else among non-pending.
        const moved = previousTasks.find((t) => t.id === id);
        const woo = moved?.status === 'pending';
        const agendaIds = previousTasks
          .filter((t) => t.id !== id && t.status !== 'completed' && (t.status === 'pending') === woo && !t.parentId && t.agendaOrder != null)
          .sort((a, b) => (a.agendaOrder ?? Infinity) - (b.agendaOrder ?? Infinity))
          .map((t) => t.id);
        const k = Math.max(1, Math.min(position, agendaIds.length + 1));
        agendaIds.splice(k - 1, 0, id);
        const orderById = new Map(agendaIds.map((tid, idx) => [tid, idx + 1]));
        queryClient.setQueryData<Task[]>(
          queryKeys.tasks,
          previousTasks.map((task) =>
            orderById.has(task.id) ? { ...task, agendaOrder: orderById.get(task.id)! } : task
          )
        );
      }
      return { previousTasks };
    },
    onError: (_e, _v, context) => {
      if (context?.previousTasks) queryClient.setQueryData(queryKeys.tasks, context.previousTasks);
      toast.error('Could not set the position. Try again.');
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.tasks }),
  });
}

/**
 * "Move all to #1": put `ids` (in order) at the top of the agenda. One optimistic cache write
 * for the whole batch (the list repopulates instantly), requests sent one by one because the
 * server renumbers the lane on every call, and a single refetch at the end (not one per id).
 */
export function useMoveAllToTop() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: async (ids: string[]) => {
      // Reverse so the first id ends up at #1.
      for (const id of [...ids].reverse()) await tasksApi.setAgendaPosition(id, 1);
    },
    onMutate: async (ids: string[]) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.tasks });
      const previousTasks = queryClient.getQueryData<Task[]>(queryKeys.tasks);
      if (previousTasks && ids.length) {
        const moved = new Set(ids);
        const woo = previousTasks.find((t) => t.id === ids[0])?.status === 'pending';
        const others = previousTasks
          .filter((t) => !moved.has(t.id) && t.status !== 'completed' && (t.status === 'pending') === woo && !t.parentId && t.agendaOrder != null)
          .sort((a, b) => (a.agendaOrder ?? Infinity) - (b.agendaOrder ?? Infinity))
          .map((t) => t.id);
        const orderById = new Map([...ids, ...others].map((tid, idx) => [tid, idx + 1]));
        queryClient.setQueryData<Task[]>(
          queryKeys.tasks,
          previousTasks.map((task) => (orderById.has(task.id) ? { ...task, agendaOrder: orderById.get(task.id)! } : task)),
        );
      }
      return { previousTasks };
    },
    onError: (_e, _v, context) => {
      if (context?.previousTasks) queryClient.setQueryData(queryKeys.tasks, context.previousTasks);
      toast.error('Could not move them to the top. Try again.');
    },
    onSettled: () => queryClient.invalidateQueries({ queryKey: queryKeys.tasks }),
  });
}

// Nest/unnest task hook
export function useNestTask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ taskId, parentId, childPosition }: { taskId: string; parentId: string | null; childPosition: number; optimisticPriority?: number }) =>
      tasksApi.nestTask(taskId, { parentId, childPosition }),
    onMutate: async ({ taskId, parentId, optimisticPriority }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.tasks });
      const previousTasks = queryClient.getQueryData<Task[]>(queryKeys.tasks);

      if (previousTasks) {
        queryClient.setQueryData<Task[]>(
          queryKeys.tasks,
          previousTasks.map((task) =>
            task.id === taskId
              ? { ...task, parentId, ...(optimisticPriority !== undefined ? { priority: optimisticPriority } : {}) }
              : task
          )
        );
      }

      return { previousTasks };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
    onError: (_error, _variables, context) => {
      if (context?.previousTasks) {
        queryClient.setQueryData(queryKeys.tasks, context.previousTasks);
      }
      toast.error('Failed to nest task');
    },
  });
}

// Subtasks hooks
export function useUpdateSubtask() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, updates }: { id: string; updates: { title?: string; completed?: boolean } }) =>
      tasksApi.updateSubtask(id, updates),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
  });
}

// Suggestions hooks
export function useSuggestions() {
  return useQuery({
    queryKey: queryKeys.suggestions,
    queryFn: async () => {
      const backendSuggestions = await suggestionsApi.getAll();
      return backendSuggestions.map(backendSuggestionToUI);
    },
  });
}

// === New Commitment hooks ===
// Render commitments with the same UI components by mapping to AISuggestion shape.

/** Active Togi follow-up drafts (ready + awaiting) — v4 prefills its inline draft from these. */
export function usePendingFollowupDrafts(enabled = true) {
  return useQuery({
    queryKey: queryKeys.followupDrafts,
    queryFn: () => counterpartyFollowupApi.getPendingDrafts(),
    enabled,
    refetchOnWindowFocus: false,
  });
}

/** v4 Waiting on others Send: create the Gmail draft from the user's text. Errors toast via
 *  the shared interceptor (it surfaces the backend `detail`). */
export function useComposeFollowup() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ commitmentId, body }: { commitmentId: string; taskId: string; body: string }) =>
      counterpartyFollowupApi.composeForCommitment(commitmentId, { body }),
    onSuccess: (_d, { taskId }) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.awaitingDetail(taskId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.followupDrafts });
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
  });
}

/** v4 Waiting on others: open commitments keyed by their task id. */
export function useCommitmentIndex(enabled = true) {
  return useQuery({
    queryKey: [...queryKeys.commitments, 'open-index'],
    queryFn: async () => {
      const rows = await commitmentsApi.getOpenIndex();
      return new Map(rows.filter((c) => c.taskId).map((c) => [c.taskId as string, c]));
    },
    enabled,
    staleTime: 60_000,
  });
}

export function useCommitments() {
  return useQuery({
    queryKey: queryKeys.commitments,
    queryFn: async () => {
      const backendCommitments = await commitmentsApi.getAll('detected');
      return backendCommitments.map(backendCommitmentToUI);
    },
  });
}

export function useAcceptCommitment() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, payload }: { id: string; payload?: AcceptCommitmentPayload }) =>
      commitmentsApi.accept(id, payload),
    onMutate: async ({ id }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.commitments });
      const previous = queryClient.getQueryData<AISuggestion[]>(queryKeys.commitments);
      if (previous) {
        queryClient.setQueryData<AISuggestion[]>(
          queryKeys.commitments,
          previous.filter((c) => c.id !== id)
        );
      }
      return { previous };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
      toast.success('Added to your tasks');
    },
    onError: (_error, _variables, context) => {
      if (context?.previous) {
        queryClient.setQueryData(queryKeys.commitments, context.previous);
      }
      toast.error('Failed to accept');
    },
  });
}

export function useDismissCommitment() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, payload }: { id: string; payload?: DismissCommitmentPayload }) =>
      commitmentsApi.dismiss(id, payload),
    onMutate: async ({ id }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.commitments });
      const previous = queryClient.getQueryData<AISuggestion[]>(queryKeys.commitments);
      if (previous) {
        queryClient.setQueryData<AISuggestion[]>(
          queryKeys.commitments,
          previous.filter((c) => c.id !== id)
        );
      }
      return { previous };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
      toast.success('Commitment dismissed');
    },
    onError: (_error, _variables, context) => {
      if (context?.previous) {
        queryClient.setQueryData(queryKeys.commitments, context.previous);
      }
      toast.error('Failed to dismiss');
    },
  });
}

export function useUpdateCommitment() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: { title?: string; description?: string | null } }) =>
      commitmentsApi.update(id, payload),
    onMutate: async ({ id, payload }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.commitments });
      const previous = queryClient.getQueryData<AISuggestion[]>(queryKeys.commitments);
      if (previous) {
        queryClient.setQueryData<AISuggestion[]>(
          queryKeys.commitments,
          previous.map((c) => (c.id === id
            ? { ...c, ...(payload.title !== undefined ? { title: payload.title } : {}), ...(payload.description !== undefined ? { description: payload.description ?? undefined } : {}) }
            : c))
        );
      }
      return { previous };
    },
    onError: (_err, _vars, ctx) => {
      if (ctx?.previous) queryClient.setQueryData(queryKeys.commitments, ctx.previous);
      toast.error('Failed to save');
    },
  });
}

export function useSnoozeCommitment() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, until }: { id: string; until?: string }) =>
      commitmentsApi.snooze(id, until),
    onMutate: async ({ id }) => {
      await queryClient.cancelQueries({ queryKey: queryKeys.commitments });
      const previous = queryClient.getQueryData<AISuggestion[]>(queryKeys.commitments);
      if (previous) {
        queryClient.setQueryData<AISuggestion[]>(
          queryKeys.commitments,
          previous.filter((c) => c.id !== id)
        );
      }
      return { previous };
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
      toast.success('Snoozed until tomorrow 8am');
    },
    onError: (_error, _variables, context) => {
      if (context?.previous) {
        queryClient.setQueryData(queryKeys.commitments, context.previous);
      }
      toast.error('Failed to snooze');
    },
  });
}

/** Mute a waiting-on's follow-up nudge until a date (keeps it visible in Awaiting). */
export function useSnoozeFollowup() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ commitmentId, until, mode }: { commitmentId: string; taskId?: string; until: string; mode?: 'date' | 'until_reply' }) =>
      commitmentsApi.snoozeFollowup(commitmentId, until, mode),
    onSuccess: (_data, { taskId, commitmentId }) => {
      if (taskId) queryClient.invalidateQueries({ queryKey: queryKeys.awaitingDetail(taskId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.commitmentDisplay(commitmentId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
    onError: () => { toast.error('Failed to snooze follow-up'); },
  });
}

export function useUnsnoozeFollowup() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ commitmentId }: { commitmentId: string; taskId?: string }) =>
      commitmentsApi.unsnoozeFollowup(commitmentId),
    onSuccess: (_data, { taskId, commitmentId }) => {
      if (taskId) queryClient.invalidateQueries({ queryKey: queryKeys.awaitingDetail(taskId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.commitmentDisplay(commitmentId) });
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
    onError: () => { toast.error('Failed to unsnooze'); },
  });
}

// v2.2 Composition Layer — manual Split / Merge mutations.

/** Merge duplicate waiting-on (counterparty) commitments. Invalidates tasks too — the
 *  awaiting list is task-based, and merged-away sources' tasks are deleted server-side. */
export function useMergeWaitingOn() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: (commitmentIds: string[]) => commitmentsApi.mergeWaitingOn(commitmentIds),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
      queryClient.invalidateQueries({ queryKey: queryKeys.commitments });
      toast.success('Merged into one waiting-on commitment');
    },
    onError: (err: unknown) => {
      const detail = (err as { response?: { data?: { detail?: string } } })?.response?.data?.detail;
      const msg = detail || (err instanceof Error && err.message) || 'Failed to merge';
      toast.error(msg);
    },
  });
}

/** Toggle done / edit the label of a composed WOO sub-action (atomicRecord entry).
 *  Returns the updated atomicRecord. Invalidates tasks so other views pick it up. */
export function useUpdateSubAction() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: ({ commitmentId, index, patch }: {
      commitmentId: string; index: number; patch: { done?: boolean; title?: string };
    }) => commitmentsApi.updateSubAction(commitmentId, index, patch),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
    onError: () => { toast.error('Failed to update sub-action'); },
  });
}

// Drafts hooks

export function useDrafts() {
  return useQuery({
    queryKey: queryKeys.drafts,
    queryFn: async () => {
      const rows = await draftsApi.getAll();
      return rows.map(backendDraftToUI);
    },
  });
}

export function useGraduateDraft() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: GraduateDraftPayload }) =>
      draftsApi.graduate(id, payload),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.drafts });
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
    },
    onError: () => {
      toast.error('Failed to graduate draft');
    },
  });
}

export function useDismissDraft() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: (id: string) => draftsApi.dismiss(id),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.drafts });
    },
    onError: () => {
      toast.error('Failed to dismiss draft');
    },
  });
}

export function useSnoozeDraft() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: ({ id, until }: { id: string; until?: string }) =>
      draftsApi.snooze(id, until),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: queryKeys.drafts });
    },
    onError: () => {
      toast.error('Failed to snooze draft');
    },
  });
}

// Dashboard hooks (team-wide feedback view)

export function useFeedbackDashboard(filters: FeedbackDashboardFilters) {
  return useQuery({
    queryKey: queryKeys.feedbackDashboard(filters as unknown as Record<string, unknown>),
    queryFn: () => feedbackApi.listDashboard(filters),
    placeholderData: (prev) => prev,
  });
}

export function useFeedbackStats(since?: string, until?: string, enabled = true) {
  return useQuery({
    queryKey: queryKeys.feedbackDashboardStats(since, until),
    queryFn: () => feedbackApi.getStats(since, until),
    enabled,
  });
}

/** Is the caller on the feedback team allowlist? Membership rarely changes. */
export function useFeedbackAccess() {
  return useQuery({
    queryKey: queryKeys.feedbackAccess(),
    queryFn: () => feedbackApi.getAccess(),
    staleTime: 10 * 60 * 1000,
  });
}

export function useFeedbackTeam(enabled = true) {
  return useQuery({
    queryKey: queryKeys.feedbackTeam(),
    queryFn: () => feedbackApi.listTeam(),
    staleTime: 10 * 60 * 1000,
    enabled,
  });
}

export function useFeedbackUsers() {
  return useQuery({
    queryKey: queryKeys.feedbackDashboardUsers(),
    queryFn: () => feedbackApi.listUsers(),
  });
}

// Integrations hooks
export function useScanGmail() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: integrationsApi.scanGmail,
    onSuccess: () => {
      toast.success('Gmail scan started');
      setTimeout(() => {
        queryClient.invalidateQueries({ queryKey: queryKeys.suggestions });
      }, 5000);
    },
  });
}

export function useMeetings(weekStart?: string) {
  return useQuery({
    queryKey: queryKeys.meetings(weekStart),
    queryFn: () => integrationsApi.getMeetings(weekStart),
    staleTime: 1000 * 60 * 5, // 5 minutes
  });
}

export function useScanMeetings() {
  const queryClient = useQueryClient();

  return useMutation({
    mutationFn: integrationsApi.scanMeetings,
    onSuccess: () => {
      toast.success('Meeting scan started');
      setTimeout(() => {
        queryClient.invalidateQueries({ queryKey: queryKeys.suggestions });
      }, 5000);
    },
  });
}

export function useImportTasks() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async ({ rows, sourcePlatform }: { rows: BulkImportRow[]; sourcePlatform?: string }) => {
      return tasksApi.importBulk(rows, sourcePlatform);
    },
    onSuccess: (result) => {
      queryClient.invalidateQueries({ queryKey: queryKeys.tasks });
      if (result.skipped === 0) {
        toast.success(`Imported ${result.imported} task${result.imported === 1 ? '' : 's'}`);
      } else {
        toast.success(
          `Imported ${result.imported} task${result.imported === 1 ? '' : 's'} — ${result.skipped} skipped`
        );
      }
    },
    onError: () => {
      toast.error('Import failed. Please try again.');
    },
  });
}

export function useEmailThread(threadId: string | null | undefined) {
  return useQuery<EmailThread>({
    queryKey: queryKeys.emailThread(threadId ?? ''),
    queryFn: async () => {
      const raw = await gmailApi.getThread(threadId as string);
      return {
        id: raw.id,
        subject: raw.subject,
        messages: raw.messages.map((m) => ({
          id: m.id,
          from: m.from,
          to: m.to,
          date: new Date(m.date),
          subject: m.subject,
          body: m.body,
          html: m.html ?? undefined,
          isFromUser: m.isFromUser,
        })),
      };
    },
    enabled: !!threadId,
    staleTime: 1000 * 60 * 5,
  });
}

/** UI v4 Analytics page: every widget in one response, in the browser's time zone. */
export function useAnalytics(weeks: 4 | 8) {
  return useQuery({
    queryKey: queryKeys.analytics(weeks),
    queryFn: () => analyticsApi.get(weeks, Intl.DateTimeFormat().resolvedOptions().timeZone),
    staleTime: 5 * 60_000,
    refetchOnWindowFocus: false,
    retry: false,
  });
}
