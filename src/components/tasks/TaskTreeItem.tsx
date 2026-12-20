import { SortableTaskCard } from './SortableTaskCard';
import type { Task, AISuggestion } from '@/types/task';
import type { TaskNode } from '@/lib/taskTree';
import type { ReprioritizationSuggestion } from './ContextTooltip';
import { motion } from 'framer-motion';

const INDENT_PX = 28;

interface TaskTreeItemProps {
  node: TaskNode;
  onComplete: (id: string) => void;
  onEdit: (task: Task) => void;
  onUpdate?: (task: Task) => void;
  isCollapsed: boolean;
  onToggleCollapse: (taskId: string) => void;
  // Pass-through props for SortableTaskCard
  isFocused?: boolean;
  isMisprioritized?: boolean;
  reprioritizationSuggestion?: ReprioritizationSuggestion;
  onAcceptReprioritization?: () => void;
  onRejectReprioritization?: () => void;
  forceShowScore?: boolean;
  onDismissNudge?: (taskId: string) => void;
  displayNumber?: number;
  ghostMode?: boolean;
  ghostSuggestion?: AISuggestion;
  onGhostAccept?: (suggestion: AISuggestion) => void;
  onGhostDismiss?: (id: string) => void;
  onGhostMoveUp?: () => void;
  onGhostMoveDown?: () => void;
  isGhostFirst?: boolean;
  isGhostLast?: boolean;
  hideGhostControls?: boolean;
  onClearAiPlaced?: () => void;
  isInReviewMode?: boolean;
  focusRank?: number;
  isNestTarget?: boolean;
}

export function TaskTreeItem({
  node,
  onComplete,
  onEdit,
  onUpdate,
  isCollapsed,
  onToggleCollapse,
  ...passthrough
}: TaskTreeItemProps) {
  return (
    <motion.div
      layout
      layoutId={`tree-item-${node.id}`}
      style={{ paddingLeft: node.depth * INDENT_PX }}
      transition={{ duration: 0.2, ease: [0.25, 1, 0.5, 1] }}
    >
      <SortableTaskCard
        task={node}
        onComplete={onComplete}
        onEdit={onEdit}
        onUpdate={onUpdate}
        nestDepth={node.depth}
        hasChildren={node.children.length > 0}
        isCollapsed={isCollapsed}
        onToggleCollapse={() => onToggleCollapse(node.id)}
        {...passthrough}
      />
    </motion.div>
  );
}
