export type ExecutorState = 'agent' | 'manual' | 'delegate';
export type SubtaskStatus = 'pending' | 'approved' | 'running' | 'review' | 'done' | 'revised';

export interface KitSubtask {
  id: string;
  title: string;
  executor: ExecutorState;
  status: SubtaskStatus;
  agentDescription?: string;
  agentOutput?: string;
  delegateTo?: string;
  completed: boolean;
}
