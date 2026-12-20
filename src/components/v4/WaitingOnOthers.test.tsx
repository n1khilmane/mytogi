import { afterEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { Task } from '@/types/task';

vi.mock('@/lib/uiEvents', () => ({ trackUiEvent: vi.fn() }));

const toastFn = vi.fn();
const toastError = vi.fn();
const toastSuccess = vi.fn();
const composeMutate = vi.fn();
let pendingDrafts: { drafts: { status: string; dependency_ids: string[]; body: string }[] } = { drafts: [] };
vi.mock('sonner', () => ({
  toast: Object.assign((...a: unknown[]) => toastFn(...a), {
    error: (...a: unknown[]) => toastError(...a),
    success: (...a: unknown[]) => toastSuccess(...a),
  }),
}));
const composerCreate = vi.fn(() => Promise.resolve<Task | null>(null));
vi.mock('./useComposerCreate', () => ({ useComposerCreate: () => composerCreate }));
const setPosition = vi.fn();
vi.mock('@/hooks/useApi', () => ({
  useContexts: () => ({ data: [] }),
  useOrgchart: () => ({ data: [] }),
  useSetAgendaPosition: () => ({ mutate: setPosition }),
  useMoveAllToTop: () => ({ mutate: vi.fn() }),
  useComposeFollowup: () => ({ mutate: composeMutate }),
  usePendingFollowupDrafts: () => ({ data: pendingDrafts }),
  useUpdateTask: () => ({ mutate: vi.fn() }),
  useCommitmentIndex: () => ({
    data: new Map([
      ['a', { taskId: 'a', initiativeName: 'Fram Lab', counterpartyName: 'Dr. Meier' }],
      ['b', { taskId: 'b', initiativeName: 'Fram Lab', counterpartyName: 'Jenna Ramos' }],
      ['multi', { taskId: 'multi', counterpartyName: 'Steffen Bauer', holders: [{ name: 'Steffen Bauer', isMe: false }, { name: 'Paul Brenner', isMe: false }, { name: 'Lena Graf', isMe: false }] }],
    ]),
  }),
}));

import { WaitingOnOthers } from './WaitingOnOthers';

afterEach(() => { cleanup(); vi.useRealTimers(); toastFn.mockReset(); toastError.mockReset(); toastSuccess.mockReset(); composeMutate.mockReset(); pendingDrafts = { drafts: [] }; });

const day = (n: number) => { const d = new Date(); d.setDate(d.getDate() + n); d.setHours(12, 0, 0, 0); return d; };
const t = (id: string, over: Partial<Task> = {}): Task =>
  ({ id, title: `Ask ${id}`, priority: 0, status: 'pending', createdAt: new Date(), subtasks: [], ...over });

const tasks = [t('a', { dueDate: day(5) }), t('b', { dueDate: day(-1) }), t('c'), t('mine', { status: 'needs-attention' })];

describe('WaitingOnOthers blank add', () => {
  afterEach(cleanup);
  it('"+" with an empty bar opens the created row flagged as blank (same as My commitments)', async () => {
    const onSelect = vi.fn();
    composerCreate.mockResolvedValueOnce(t('new', { title: '' }));
    render(<WaitingOnOthers tasks={tasks} onSelect={onSelect} onToggleDone={vi.fn()} />);
    fireEvent.click(screen.getByLabelText('New commitment'));
    await vi.waitFor(() => expect(onSelect).toHaveBeenCalled());
    expect(onSelect.mock.calls[0][0].id).toBe('new');
    expect(onSelect.mock.calls[0][1]).toEqual({ blank: true });
  });
});

describe('WaitingOnOthers', () => {
  it('Priority sort: dropping a card on another places its ask at that rank', () => {
    const list = [t('a', { dueDate: day(5), agendaOrder: 1 }), t('b', { dueDate: day(-1) }), t('c', { agendaOrder: 2 })];
    render(<WaitingOnOthers tasks={list} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    const cards = [...document.querySelectorAll('[data-woo-card]')];
    expect(cards.map((c) => c.getAttribute('data-woo-card'))).toEqual(['init:Fram Lab', 'task:c']);
    fireEvent.dragStart(cards[1]);
    fireEvent.drop(cards[0]);
    expect(setPosition).toHaveBeenCalledWith({ id: 'c', position: 1 });
  });

  it('"N to sort" opens the tray; a click on a placed card places the queued ask at its rank', () => {
    setPosition.mockReset();
    const onClosePanel = vi.fn();
    const list = [t('a', { agendaOrder: 1 }), t('b', { agendaOrder: 2 }), t('c')];
    render(<WaitingOnOthers tasks={list} onSelect={vi.fn()} onToggleDone={vi.fn()} onClosePanel={onClosePanel} />);
    fireEvent.click(screen.getByLabelText('1 to sort'));
    expect(onClosePanel).toHaveBeenCalled();
    expect(screen.getByTestId('placing').textContent).toContain('Ask c');
    // placed cards only while sorting
    expect([...document.querySelectorAll('[data-woo-card]')].map((e) => e.getAttribute('data-woo-card'))).toEqual(['init:Fram Lab']);
    // jsdom rects are 0-height → fraction 0 → "before" the card's anchor (rank 1)
    fireEvent.click(document.querySelector('[data-woo-card="init:Fram Lab"]')!);
    expect(setPosition).toHaveBeenCalledWith({ id: 'c', position: 1 });
  });

  it('one card per initiative; unassigned ask is its own card', () => {
    render(<WaitingOnOthers tasks={tasks} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    expect(document.querySelectorAll('[data-woo-card]')).toHaveLength(2);
    expect(screen.getByText('Fram Lab')).toBeTruthy();
    // card bar = worst ask (b overdue)
    expect(document.querySelector('[data-woo-card="init:Fram Lab"] [data-testid="card-bar"]')?.getAttribute('data-color')).toBe('#e11d48');
  });

  it('several holders on one ask: "Steffen + 2 others" with stacked initials', () => {
    render(<WaitingOnOthers tasks={[t('multi')]} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    expect(screen.getByText(/Steffen \+ 2 others · Ask multi/)).toBeTruthy();
    expect(screen.getByTitle('Steffen Bauer, Paul Brenner, Lena Graf')).toBeTruthy();
  });

  it('"+ 1 other" sits right after the initiative name and expands', () => {
    render(<WaitingOnOthers tasks={tasks} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    const more = screen.getByText('+ 1 other');
    expect(more.previousElementSibling?.textContent).toBe('Fram Lab');
    // collapsed lead summarizes both holders
    expect(screen.getByText(/Jenna Ramos & Dr\. Meier · Ask b/)).toBeTruthy();
    fireEvent.click(more);
    expect(screen.getByText('− less')).toBeTruthy();
    expect(screen.getByText(/Dr\. Meier · Ask a/)).toBeTruthy();
  });

  it('"N to nudge" = overdue asks with a ready Togi draft; the chip filters to them', () => {
    const list = [...tasks, t('n', { dueDate: day(-2), followUpDraftReady: true }), t('r', { dueDate: day(2), followUpDraftReady: true })];
    render(<WaitingOnOthers tasks={list} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    fireEvent.click(screen.getByLabelText('1 to nudge'));
    const ids = [...document.querySelectorAll('[data-task-card]')].map((e) => e.getAttribute('data-task-id'));
    expect(ids).toEqual(['n']);
  });

  it('estimates count as due and nudge, never late: amber bars, no date in the nudge prefill', () => {
    const list = [t('est', { inferredDueDate: day(-3), followUpDraftReady: true }), t('soon', { inferredDueDate: day(0) }), t('real', { dueDate: day(-1) })];
    const { container } = render(<WaitingOnOthers tasks={list} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    expect(screen.getByLabelText('2 due · 1 late')).toBeTruthy();
    expect(screen.getByLabelText('1 to nudge')).toBeTruthy();
    expect(document.querySelector('[data-task-id="est"] [data-testid="line-bar"]')?.getAttribute('data-color')).toBe('#f0b429');
    expect(document.querySelector('[data-task-id="soon"] [data-testid="line-bar"]')?.getAttribute('data-color')).toBe('#f0b429');
    expect(document.querySelector('[data-task-id="real"] [data-testid="line-bar"]')?.getAttribute('data-color')).toBe('#e11d48');
    expect(screen.getAllByTitle(/Estimated — click to set/)).toHaveLength(2);
    fireEvent.mouseEnter(container.querySelector('[data-task-id="est"]')!);
    fireEvent.click(screen.getByRole('button', { name: 'Follow-up draft' }));
    expect((screen.getByRole('textbox', { name: 'Follow-up draft' }) as HTMLTextAreaElement).value).toBe('Hi Them — quick check on this one. Still on track?');
  });

  it('follow-up draft: Cmd+Enter counts down, Esc cancels', () => {
    vi.useFakeTimers();
    const { container } = render(<WaitingOnOthers tasks={tasks} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    fireEvent.mouseEnter(container.querySelector('[data-task-id="c"]')!);
    fireEvent.click(screen.getByRole('button', { name: 'Follow-up draft' }));
    const box = screen.getByRole('textbox', { name: 'Follow-up draft' }) as HTMLTextAreaElement;
    expect(box.value).toMatch(/^Hi Them — quick check/);
    fireEvent.keyDown(box, { key: 'Enter', metaKey: true });
    expect(screen.getByText('Sending in 3…')).toBeTruthy();
    fireEvent.keyDown(box, { key: 'Escape' });
    expect(screen.getByText('Send')).toBeTruthy();
    fireEvent.keyDown(box, { key: 'Enter', ctrlKey: true });
    for (let i = 0; i < 4; i++) act(() => { vi.advanceTimersByTime(1000); });
    // c has no linked commitment → nothing is composed, user is told why
    expect(composeMutate).not.toHaveBeenCalled();
    expect(toastError).toHaveBeenCalled();
  });

  it('Send after the countdown creates the Gmail draft with the edited text', () => {
    vi.useFakeTimers();
    const withC = [t('d', { commitmentId: 'cm-d', blocker: { text: 'x', personName: 'Jenna Ramos', setAt: new Date() } })];
    const { container } = render(<WaitingOnOthers tasks={withC} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    fireEvent.mouseEnter(container.querySelector('[data-task-id="d"]')!);
    fireEvent.click(screen.getByRole('button', { name: 'Follow-up draft' }));
    const box = screen.getByRole('textbox', { name: 'Follow-up draft' }) as HTMLTextAreaElement;
    fireEvent.change(box, { target: { value: 'Hi Jenna, any news?' } });
    fireEvent.keyDown(box, { key: 'Enter', metaKey: true });
    act(() => { vi.advanceTimersByTime(1000); });
    expect(composeMutate).not.toHaveBeenCalled(); // nothing reaches Gmail mid-countdown
    for (let i = 0; i < 3; i++) act(() => { vi.advanceTimersByTime(1000); });
    expect(composeMutate).toHaveBeenCalledTimes(1);
    expect(composeMutate.mock.calls[0][0]).toEqual({ commitmentId: 'cm-d', taskId: 'd', body: 'Hi Jenna, any news?' });
    composeMutate.mock.calls[0][1].onSuccess({ gmail_url: 'https://mail.google.com/mail/u/0/#all/thr' });
    expect(toastSuccess.mock.calls[0][0]).toBe('Draft created in Gmail');
  });

  it('prefills with a ready Togi draft', () => {
    pendingDrafts = { drafts: [{ status: 'ready', dependency_ids: ['cm-e'], body: 'Togi wrote this' }] };
    const withC = [t('e', { commitmentId: 'cm-e', followUpDraftReady: true })];
    const { container } = render(<WaitingOnOthers tasks={withC} onSelect={vi.fn()} onToggleDone={vi.fn()} />);
    fireEvent.mouseEnter(container.querySelector('[data-task-id="e"]')!);
    fireEvent.click(screen.getByRole('button', { name: 'Follow-up draft' }));
    expect((screen.getByRole('textbox', { name: 'Follow-up draft' }) as HTMLTextAreaElement).value).toBe('Togi wrote this');
  });
});
