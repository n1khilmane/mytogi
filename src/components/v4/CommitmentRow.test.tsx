import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { Task } from '@/types/task';

vi.mock('@/lib/uiEvents', () => ({ trackUiEvent: vi.fn() }));
import { CommitmentRow } from './CommitmentRow';
import { BAR, DEFAULT_COLUMNS } from './rules';

afterEach(cleanup);

const today = () => { const d = new Date(); d.setHours(12, 0, 0, 0); return d; };
const t = (id: string, over: Partial<Task> = {}): Task =>
  ({ id, title: `Task ${id}`, priority: 0, status: 'needs-attention', createdAt: new Date(), subtasks: [], ...over });

const setup = (task: Task, subtasks: Task[] = []) => {
  const onAddSubtask = vi.fn();
  const onToggleDone = vi.fn();
  const onSelect = vi.fn();
  const onUpdate = vi.fn();
  const r = render(
    <CommitmentRow task={task} subtasks={subtasks} selected={false} columns={DEFAULT_COLUMNS}
      onSelect={onSelect} onToggleDone={onToggleDone} onAddSubtask={onAddSubtask} onUpdate={onUpdate} />,
  );
  return { ...r, onAddSubtask, onToggleDone, onSelect, onUpdate };
};

describe('CommitmentRow', () => {
  it('yellow bar when due today, none when no date', () => {
    const { container, unmount } = setup(t('1', { dueDate: today() }));
    expect(container.querySelector('[data-testid="row-bar"]')?.getAttribute('data-color')).toBe(BAR.soon);
    unmount();
    const r2 = setup(t('2'));
    expect(r2.container.querySelector('[data-testid="row-bar"]')).toBeNull();
  });

  it('untitled (blank add) row shows the placeholder', () => {
    setup(t('1', { title: '' }));
    expect(screen.getByText('What needs to be done?')).toBeTruthy();
  });

  it('keeps empty link / source slots so the icons line up', () => {
    const { container } = setup(t('1'));
    expect(container.querySelector('[data-testid="link-slot"]')).toBeTruthy();
    expect(container.querySelector('[data-testid="source-slot"]')?.childElementCount).toBe(0);
    expect(screen.queryByTitle(/Open thread/)).toBeNull();
  });

  it('+ opens the quick-add without expanding the subtask list', () => {
    const { container } = setup(t('1'), [t('c1', { title: 'Child one' })]);
    fireEvent.mouseEnter(container.querySelector('[data-task-card] > div')!);
    fireEvent.click(screen.getByLabelText('Add subtask'));
    expect(screen.getByPlaceholderText(/Add subtask/)).toBeTruthy();
    expect(screen.queryByText('Child one')).toBeNull();
  });

  it('subtask count circle toggles the list', () => {
    setup(t('1'), [t('c1', { title: 'Child one' }), t('c2', { title: 'Child two' })]);
    expect(screen.queryByText('Child one')).toBeNull();
    fireEvent.click(screen.getByTitle('Show 2 subtasks'));
    expect(screen.getByText('Child one')).toBeTruthy();
    fireEvent.click(screen.getByTitle('Hide subtasks'));
    expect(screen.queryByText('Child one')).toBeNull();
  });

  it('+ opens quick-add; Enter saves and keeps the input open for the next', () => {
    const { container, onAddSubtask, onSelect } = setup(t('1'));
    fireEvent.mouseEnter(container.querySelector('[data-task-card] > div')!);
    fireEvent.click(screen.getByLabelText('Add subtask'));
    const input = screen.getByPlaceholderText(/Add subtask/) as HTMLInputElement;
    fireEvent.change(input, { target: { value: 'first' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    fireEvent.change(input, { target: { value: 'second' } });
    fireEvent.keyDown(input, { key: 'Enter' });
    expect(onAddSubtask.mock.calls).toEqual([['first'], ['second']]);
    expect(input.value).toBe('');
    fireEvent.keyDown(input, { key: 'Escape' });
    expect(screen.queryByPlaceholderText(/Add subtask/)).toBeNull();
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('empty Enter closes the quick-add', () => {
    const { container, onAddSubtask } = setup(t('1'));
    fireEvent.mouseEnter(container.querySelector('[data-task-card] > div')!);
    fireEvent.click(screen.getByLabelText('Add subtask'));
    fireEvent.keyDown(screen.getByPlaceholderText(/Add subtask/), { key: 'Enter' });
    expect(screen.queryByPlaceholderText(/Add subtask/)).toBeNull();
    expect(onAddSubtask).not.toHaveBeenCalled();
  });

  it('AI reasoning line shows the rationale, not a title echo', () => {
    const { unmount } = setup(t('1', { contextReasoning: 'Jenna needs a yes before Thursday' }));
    expect(screen.getByTitle('AI reasoning').textContent).toBe('Jenna needs a yes before Thursday');
    unmount();
    setup(t('2', { description: 'Task 2' }));
    expect(screen.queryByTitle('AI reasoning')).toBeNull();
  });

  it('row pickers: area, due preset and link write through onUpdate without selecting the row', () => {
    const { container, onUpdate, onSelect } = setup(t('1', { area: 'People' }));
    fireEvent.click(screen.getByLabelText('Area'));
    fireEvent.click(screen.getByText('Commercial Operations'));
    expect(onUpdate).toHaveBeenLastCalledWith({ area: 'Commercial Operations' });
    fireEvent.click(screen.getByLabelText('Due date'));
    fireEvent.click(screen.getByText('No date'));
    expect(onUpdate).toHaveBeenLastCalledWith({ dueDate: undefined });
    fireEvent.mouseEnter(container.querySelector('[data-task-card] > div')!);
    fireEvent.click(screen.getByLabelText('Link'));
    const url = screen.getByLabelText('Link URL');
    fireEvent.change(url, { target: { value: 'https://x.example/doc' } });
    fireEvent.keyDown(url, { key: 'Enter' });
    expect(onUpdate).toHaveBeenLastCalledWith({ link: 'https://x.example/doc' });
    expect(onSelect).not.toHaveBeenCalled();
  });

  it('checkbox completes without selecting the row', () => {
    const { onToggleDone, onSelect } = setup(t('1'));
    fireEvent.click(screen.getByLabelText('Mark complete'));
    expect(onToggleDone).toHaveBeenCalledTimes(1);
    expect(onSelect).not.toHaveBeenCalled();
  });
});
