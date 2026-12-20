import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, createEvent, fireEvent, render, screen } from '@testing-library/react';
import type { Task } from '@/types/task';

vi.mock('@/lib/uiEvents', () => ({ trackUiEvent: vi.fn() }));

const create = vi.fn();
const setPosition = vi.fn();
const nest = vi.fn();
const moveAll = vi.fn();
vi.mock('@/hooks/useApi', () => ({
  useCreateTask: () => ({ mutate: create }),
  useUpdateTask: () => ({ mutate: vi.fn() }),
  useSetAgendaPosition: () => ({ mutate: setPosition, mutateAsync: setPosition }),
  useMoveAllToTop: () => ({ mutate: moveAll }),
  useNestTask: () => ({ mutate: nest }),
  useContexts: () => ({ data: [] }),
  useOrgchart: () => ({ data: [{ name: 'Jenna Ramos', email: 'jenna@co.example' }] }),
  useCommitmentIndex: () => ({ data: undefined }),
}));
const composerCreate = vi.fn(() => Promise.resolve(null));
vi.mock('./useComposerCreate', () => ({ useComposerCreate: () => composerCreate }));
vi.mock('@/contexts/AuthContext', () => ({ useAuth: () => ({ user: { name: 'Jordan' } }) }));
vi.mock('sonner', () => ({ toast: vi.fn() }));

import { MyCommitments } from './MyCommitments';
import { DEFAULT_COLUMNS } from './rules';

afterEach(() => { cleanup(); create.mockReset(); setPosition.mockReset(); nest.mockReset(); localStorage.clear(); });

const day = (n: number) => { const d = new Date(); d.setDate(d.getDate() + n); d.setHours(12, 0, 0, 0); return d; };
const t = (id: string, over: Partial<Task> = {}): Task =>
  ({ id, title: `Task ${id}`, priority: 0, status: 'needs-attention', createdAt: new Date(), subtasks: [], ...over });

const tasks = [
  t('a', { agendaOrder: 1, dueDate: day(10) }),
  t('b', { dueDate: day(-1) }),
  t('woo', { status: 'pending' }),
  t('child', { parentId: 'a' }),
];

describe('MyCommitments', () => {
  it('Move all to #1: one batched call with the queue in order', () => {
    const rows = [t('p', { agendaOrder: 1 }), t('x', { createdAt: day(-3) }), t('y', { createdAt: day(-2) })];
    render(<MyCommitments tasks={rows} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    fireEvent.click(screen.getByLabelText('2 to sort'));
    fireEvent.click(screen.getByText(/Move all to/));
    expect(moveAll).toHaveBeenCalledTimes(1);
    expect(moveAll).toHaveBeenCalledWith(['x', 'y']);
  });

  it('drag: edge of a row inserts (line + new position), middle nests as subtask; grip shown', () => {
    const rows = [t('a', { agendaOrder: 1 }), t('b', { agendaOrder: 2 }), t('c', { agendaOrder: 3 })];
    render(<MyCommitments tasks={rows} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    expect(screen.getAllByTestId('drag-grip')).toHaveLength(3);
    const card = (id: string) => document.querySelector(`[data-task-id="${id}"]`)!;
    const dt = { setData: vi.fn(), effectAllowed: '' };
    // jsdom has no DragEvent, so clientY is not carried by fireEvent: set it by hand.
    const dnd = (type: 'dragOver' | 'drop', el: Element, clientY: number) => {
      const ev = createEvent[type](el);
      Object.defineProperty(ev, 'clientY', { value: clientY });
      fireEvent(el, ev);
    };
    // jsdom rects are 0x0 so clientY is the fraction of the (1px) row height.
    fireEvent.dragStart(card('a').firstElementChild!, { dataTransfer: dt });
    dnd('dragOver', card('c').parentElement!, 0.9);
    expect(screen.getByTestId('insert-line')).toBeTruthy();
    dnd('drop', card('c').parentElement!, 0.9);
    expect(setPosition).toHaveBeenCalledWith({ id: 'a', position: 3 });  // after c, a moves down: final rank 3
    fireEvent.dragStart(card('a').firstElementChild!, { dataTransfer: dt });
    dnd('dragOver', card('b').parentElement!, 0.5);
    expect(screen.getByText(/Add as subtask of/)).toBeTruthy();
    dnd('drop', card('b').parentElement!, 0.5);
    expect(nest).toHaveBeenCalledWith({ taskId: 'a', parentId: 'b', childPosition: 0 });
  });

  it('Areas sort: pills per area present; clicking one hides its rows', () => {
    const withAreas = [t('oc', { area: 'Opportunity Conversion' }), t('pe', { area: 'People' }), t('none')];
    render(<MyCommitments tasks={withAreas} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    expect(screen.queryByTestId('area-filter')).toBeNull();
    fireEvent.click(screen.getByText('Areas'));
    expect(screen.getByText('Conversion')).toBeTruthy();
    expect(screen.getByText('People', { selector: 'button' })).toBeTruthy();
    expect(screen.getByText('Opportunity Conversion')).toBeTruthy();  // group header
    fireEvent.click(screen.getByText('Conversion'));
    const ids = [...document.querySelectorAll('[data-task-card]')].map((e) => e.getAttribute('data-task-id'));
    expect(ids).toEqual(['pe', 'none']);
    expect(screen.getByTitle('Show Opportunity Conversion')).toBeTruthy();
  });

  it('Areas sort: a hidden area whose pill disappeared is unhidden again on the next toggle', () => {
    localStorage.setItem('togi.v4.commitments', JSON.stringify({ sort: 'areas', focus: 'all', columns: { ...DEFAULT_COLUMNS }, areasOff: { People: true, 'Opportunity Conversion': true } }));
    // Only a done "People" row is left and the Completed column is off → no People pill, so the key is dropped.
    const withAreas = [t('oc', { area: 'Opportunity Conversion' }), t('pe', { area: 'People', status: 'completed' })];
    render(<MyCommitments tasks={withAreas} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    expect(screen.queryByText('People', { selector: 'button' })).toBeNull();
    fireEvent.click(screen.getByTitle('Show Opportunity Conversion'));
    expect(JSON.parse(localStorage.getItem('togi.v4.commitments')!).areasOff).toEqual({});
  });

  it('lists yours only (no pending, no children), placed first', () => {
    render(<MyCommitments tasks={tasks} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    const titles = [...document.querySelectorAll('[data-task-card]')].map((e) => e.getAttribute('data-task-id'));
    expect(titles).toEqual(['a', 'b']);
    expect(screen.getByLabelText('1 to sort')).toBeTruthy();
    expect(screen.getByLabelText('0 due · 1 late')).toBeTruthy();
  });

  it('"N to sort" opens the tray; click on a row places the purple item', () => {
    const onSelect = vi.fn();
    const onClosePanel = vi.fn();
    render(<MyCommitments tasks={tasks} onSelect={onSelect} onToggleDone={vi.fn()} onClosePanel={onClosePanel} />);
    fireEvent.click(screen.getByLabelText('1 to sort'));
    expect(onClosePanel).toHaveBeenCalled();
    const placing = screen.getByTestId('placing').textContent;
    expect(placing).toContain('Task b');
    expect(placing).toContain('Added manually');  // card details: source · owed to · date
    expect(placing).toContain('Me');
    expect(placing).toContain('No initiative');
    // list now shows placed rows only
    const ids = [...document.querySelectorAll('[data-task-card]')].map((e) => e.getAttribute('data-task-id'));
    expect(ids).toEqual(['a']);
    // jsdom rects are 0-height → fraction 0 → "before" row #1
    fireEvent.click(screen.getByText('Task a'));
    expect(setPosition).toHaveBeenCalledWith({ id: 'b', position: 1 });
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('composer Enter hands the value to the create flow; chip reads "Owed to"', () => {
    render(<MyCommitments tasks={tasks} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    expect(screen.getByTestId('chip-person').textContent).toBe('Owed to');
    const input = screen.getByLabelText('Add a commitment…');
    fireEvent.change(input, { target: { value: 'Send quote' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(composerCreate).toHaveBeenCalledWith(expect.objectContaining({ title: 'Send quote' }));
  });

  it('"+" with an empty bar opens the created row flagged as blank', async () => {
    const onSelect = vi.fn();
    composerCreate.mockResolvedValueOnce(t('new', { title: '' }));
    render(<MyCommitments tasks={tasks} onSelect={onSelect} onToggleDone={vi.fn()} />);
    fireEvent.click(screen.getByLabelText('New commitment'));
    await vi.waitFor(() => expect(onSelect).toHaveBeenCalled());
    expect(onSelect.mock.calls[0][0].id).toBe('new');
    expect(onSelect.mock.calls[0][1]).toEqual({ blank: true });
  });

  it('"+" with a person picked is not a blank (its commitment is already being created)', async () => {
    const onSelect = vi.fn();
    composerCreate.mockResolvedValueOnce(t('new', { title: '' }));
    render(<MyCommitments tasks={tasks} onSelect={onSelect} onToggleDone={vi.fn()} />);
    fireEvent.click(screen.getByTestId('chip-person'));
    fireEvent.click(screen.getByText('Jenna Ramos'));
    fireEvent.click(screen.getByLabelText('New commitment'));
    await vi.waitFor(() => expect(onSelect).toHaveBeenCalled());
    expect(onSelect.mock.calls[0][1]).toEqual({ blank: false });
  });

  it('search is separate from quick-add', () => {
    render(<MyCommitments tasks={tasks} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    fireEvent.click(screen.getByLabelText('Open search'));
    fireEvent.change(screen.getByLabelText('Search'), { target: { value: 'Task b' } });
    const ids = [...document.querySelectorAll('[data-task-card]')].map((e) => e.getAttribute('data-task-id'));
    expect(ids).toEqual(['b']);
  });

  it('"/" opens the search (the header shortcut has no home on v4 pages)', () => {
    render(<MyCommitments tasks={tasks} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    fireEvent.keyDown(window, { key: '/' });
    expect(screen.getByLabelText('Search')).toBeTruthy();
  });

  it('"/" is ignored while a dialog owns the focus', () => {
    render(<MyCommitments tasks={tasks} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    const dialog = document.createElement('div');
    dialog.setAttribute('role', 'dialog');
    const btn = document.createElement('button');
    dialog.appendChild(btn);
    document.body.appendChild(dialog);
    btn.focus();
    fireEvent.keyDown(window, { key: '/' });
    expect(screen.queryByLabelText('Search')).toBeNull();
    dialog.remove();
  });
});
