import type { Task } from '@/types/task';

export interface TaskNode extends Task {
  children: TaskNode[];
  depth: number;
  /** Ancestor IDs from root to this node (not including self) */
  path: string[];
}

interface FlatNode {
  node: TaskNode;
  depth: number;
}

/**
 * Build a tree from a flat task list. O(n).
 * Root tasks have parentId === null/undefined.
 * Children are sorted by childPosition asc.
 */
export function buildTaskTree(tasks: Task[]): TaskNode[] {
  const map = new Map<string, TaskNode>();
  const roots: TaskNode[] = [];

  // First pass: create nodes
  for (const t of tasks) {
    map.set(t.id, { ...t, children: [], depth: 0, path: [] });
  }

  // Second pass: link children to parents
  for (const node of map.values()) {
    if (node.parentId && map.has(node.parentId)) {
      const parent = map.get(node.parentId)!;
      parent.children.push(node);
    } else {
      roots.push(node);
    }
  }

  // Sort children by childPosition
  for (const node of map.values()) {
    node.children.sort((a, b) => (a.childPosition ?? 0) - (b.childPosition ?? 0));
  }

  // Third pass: compute depth and path
  function setDepthAndPath(nodes: TaskNode[], depth: number, path: string[]) {
    for (const node of nodes) {
      node.depth = depth;
      node.path = path;
      setDepthAndPath(node.children, depth + 1, [...path, node.id]);
    }
  }
  setDepthAndPath(roots, 0, []);

  return roots;
}

/**
 * Flatten a tree into a depth-first ordered list.
 * Parent always appears before its children.
 */
export function flattenTree(roots: TaskNode[]): FlatNode[] {
  const result: FlatNode[] = [];

  function walk(nodes: TaskNode[]) {
    for (const node of nodes) {
      result.push({ node, depth: node.depth });
      walk(node.children);
    }
  }
  walk(roots);

  return result;
}

/**
 * Get all descendant IDs of a task (recursive).
 */
export function getDescendantIds(taskId: string, allTasks: Task[]): string[] {
  const childMap = new Map<string, string[]>();
  for (const t of allTasks) {
    if (t.parentId) {
      const siblings = childMap.get(t.parentId) || [];
      siblings.push(t.id);
      childMap.set(t.parentId, siblings);
    }
  }

  const result: string[] = [];
  function collect(id: string) {
    const children = childMap.get(id) || [];
    for (const cid of children) {
      result.push(cid);
      collect(cid);
    }
  }
  collect(taskId);
  return result;
}

/**
 * Check if moving taskId under newParentId would create a cycle.
 */
export function wouldCreateCycle(taskId: string, newParentId: string, allTasks: Task[]): boolean {
  if (taskId === newParentId) return true;
  // Check if newParentId is a descendant of taskId
  const descendants = getDescendantIds(taskId, allTasks);
  return descendants.includes(newParentId);
}

/**
 * Get depth of a task in the current tree (0 = root).
 */
function getTaskDepth(taskId: string, allTasks: Task[]): number {
  const taskMap = new Map<string, Task>();
  for (const t of allTasks) taskMap.set(t.id, t);

  let depth = 0;
  let current = taskMap.get(taskId);
  while (current?.parentId) {
    depth++;
    current = taskMap.get(current.parentId);
    if (!current) break;
  }
  return depth;
}

/**
 * Get the depth a task would have if moved under newParentId.
 * Also checks the deepest descendant to ensure max depth isn't exceeded.
 * Returns the max depth in the resulting subtree.
 */
export function getMaxDepthAfterNest(taskId: string, newParentId: string, allTasks: Task[]): number {
  const parentDepth = getTaskDepth(newParentId, allTasks);
  // How deep is the subtree rooted at taskId?
  function maxChildDepth(id: string): number {
    const children = allTasks.filter(t => t.parentId === id);
    if (children.length === 0) return 0;
    return 1 + Math.max(...children.map(c => maxChildDepth(c.id)));
  }
  const subtreeDepth = maxChildDepth(taskId);
  return parentDepth + 1 + subtreeDepth;
}
