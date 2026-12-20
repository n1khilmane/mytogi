export type TogiField = 'title' | 'description' | 'dueDate' | 'priority' | 'status' | 'notes';

export interface CsvPreset {
  id: 'asana' | 'trello' | 'todoist' | 'notion' | 'linear' | 'monday' | 'ticktick';
  name: string;
  signature: string[];
  mapping: Partial<Record<TogiField, string>>;
}

const CSV_PRESETS: CsvPreset[] = [
  {
    id: 'asana',
    name: 'Asana',
    signature: ['Task ID', 'Assignee', 'Projects'],
    mapping: {
      title: 'Name',
      description: 'Notes',
      dueDate: 'Due Date',
      priority: 'Priority',
      status: 'Section/Column',
    },
  },
  {
    id: 'trello',
    name: 'Trello',
    signature: ['Card Name', 'Card Description', 'List Name'],
    mapping: {
      title: 'Card Name',
      description: 'Card Description',
      dueDate: 'Due Date',
      status: 'List Name',
      notes: 'Labels',
    },
  },
  {
    id: 'todoist',
    name: 'Todoist',
    signature: ['CONTENT', 'PRIORITY', 'INDENT'],
    mapping: {
      title: 'CONTENT',
      description: 'DESCRIPTION',
      dueDate: 'DATE',
      priority: 'PRIORITY',
    },
  },
  {
    id: 'notion',
    name: 'Notion',
    signature: ['Name', 'Status', 'Due'],
    mapping: {
      title: 'Name',
      description: 'Description',
      dueDate: 'Due',
      priority: 'Priority',
      status: 'Status',
      notes: 'Tags',
    },
  },
  {
    id: 'linear',
    name: 'Linear',
    signature: ['ID', 'Cycle', 'Labels'],
    mapping: {
      title: 'Title',
      description: 'Description',
      dueDate: 'Due Date',
      priority: 'Priority',
      status: 'Status',
      notes: 'Labels',
    },
  },
  {
    id: 'monday',
    name: 'Monday',
    signature: ['Item', 'Timeline Start', 'Timeline End'],
    mapping: {
      title: 'Item',
      description: 'Description',
      dueDate: 'Timeline End',
      priority: 'Priority',
      status: 'Status',
    },
  },
  {
    id: 'ticktick',
    name: 'TickTick',
    signature: ['Folder Name', 'List Name', 'Is Check list'],
    mapping: {
      title: 'Title',
      description: 'Content',
      dueDate: 'Due Date',
      priority: 'Priority',
      status: 'Status',
      notes: 'Tags',
    },
  },
];

export function detectPreset(headers: string[]): CsvPreset | null {
  const lower = headers.map((h) => h.toLowerCase().trim());
  let best: { preset: CsvPreset; score: number } | null = null;
  for (const preset of CSV_PRESETS) {
    const required = preset.signature.length;
    const score = preset.signature.reduce(
      (acc, col) => (lower.includes(col.toLowerCase()) ? acc + 1 : acc),
      0
    );
    // Need at least 2 signature columns to match (or all of them if signature has only 1-2)
    const threshold = Math.min(2, required);
    if (score >= threshold && (!best || score > best.score)) {
      best = { preset, score };
    }
  }
  return best?.preset ?? null;
}
