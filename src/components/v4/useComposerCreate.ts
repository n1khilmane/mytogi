/**
 * Composer → create sequence: create the task (yours: place it at #1), then — only if a
 * person or initiative was picked — create the initiative when new and give the task its
 * backing commitment with holder (WOO "Who") / owed to (yours) / project in one call.
 * A failure after the task exists toasts once; the task stays. The create itself is silent
 * (the row appearing at #1 is the feedback, as in the prototype); errors still toast.
 */
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { useCreateTask, useSetAgendaPosition } from '@/hooks/useApi';
import { contextsApi, tasksApi, type PersonInput } from '@/lib/api';
import { backendTaskToUI } from '@/lib/mappers';
import { queryKeys } from '@/lib/queryClient';
import type { Task } from '@/types/task';
import type { ComposerValue } from './Composer';

export function useComposerCreate(kind: 'mine' | 'woo') {
  const qc = useQueryClient();
  const createTask = useCreateTask();
  const setPosition = useSetAgendaPosition();

  return async (v: ComposerValue): Promise<Task | null> => {
    let created;
    try {
      created = await createTask.mutateAsync({
        title: v.title,
        status: kind === 'woo' ? 'pending' : 'not-categorized',
        silent: true,
        ...(v.area ? { area: v.area } : {}),
        ...(v.dueDate ? { dueDate: v.dueDate.toISOString() } : {}),
      });
    } catch {
      return null; // useCreateTask already toasts
    }
    if (kind === 'mine') setPosition.mutate({ id: created.id, position: 1 });

    const person: PersonInput | undefined = v.person && !v.person.isMe ? { name: v.person.name, email: v.person.email ?? null } : undefined;
    if (person || v.initiative) {
      try {
        let contextId = v.initiative?.id ?? undefined;
        if (v.initiative && !contextId) {
          contextId = (await contextsApi.create(v.initiative.name)).id;
          qc.invalidateQueries({ queryKey: queryKeys.contexts });
        }
        await tasksApi.ensureCommitment(created.id, {
          ...(person ? (kind === 'woo' ? { holder: person } : { owedTo: person }) : {}),
          ...(contextId ? { primaryContextId: contextId } : {}),
        });
        qc.invalidateQueries({ queryKey: queryKeys.tasks });
        qc.invalidateQueries({ queryKey: queryKeys.commitments });
      } catch {
        toast.error(`Added — but couldn’t set ${kind === 'woo' ? 'who' : 'owed to'} / initiative. Set it in the panel.`);
      }
    }
    return backendTaskToUI(created);
  };
}
