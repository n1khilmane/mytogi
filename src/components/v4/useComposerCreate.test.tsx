import { afterEach, describe, expect, it, vi } from 'vitest';
import { renderHook } from '@testing-library/react';

const createAsync = vi.fn();
const setPosition = vi.fn();
const ensure = vi.fn(() => Promise.resolve({}));
const ctxCreate = vi.fn(() => Promise.resolve({ id: 'newctx' }));
const toastError = vi.fn();
vi.mock('@/hooks/useApi', () => ({
  useCreateTask: () => ({ mutateAsync: createAsync }),
  useSetAgendaPosition: () => ({ mutate: setPosition }),
}));
vi.mock('@/lib/api', () => ({
  tasksApi: { ensureCommitment: (...a: unknown[]) => ensure(...(a as [])) },
  contextsApi: { create: (...a: unknown[]) => ctxCreate(...(a as [])) },
}));
vi.mock('@/lib/queryClient', () => ({ queryKeys: { tasks: ['tasks'], commitments: ['commitments'], contexts: ['contexts'] } }));
vi.mock('@/lib/mappers', () => ({ backendTaskToUI: (t: unknown) => t }));
vi.mock('@tanstack/react-query', () => ({ useQueryClient: () => ({ invalidateQueries: vi.fn() }) }));
vi.mock('sonner', () => ({ toast: { error: (...a: unknown[]) => toastError(...a) } }));

import { useComposerCreate } from './useComposerCreate';

afterEach(() => { vi.clearAllMocks(); });

describe('useComposerCreate', () => {
  it('mine: create → #1 → new initiative → ensure with owedTo + project', async () => {
    createAsync.mockResolvedValue({ id: 't1' });
    const { result } = renderHook(() => useComposerCreate('mine'));
    await result.current({ title: 'Send quote', area: 'People', initiative: { id: null, name: 'Rafael ref' }, person: { name: 'Dr. Meier', isMe: false } });
    expect(createAsync.mock.calls[0][0]).toMatchObject({ title: 'Send quote', status: 'not-categorized', area: 'People', silent: true });
    expect(setPosition).toHaveBeenCalledWith({ id: 't1', position: 1 });
    expect(ctxCreate).toHaveBeenCalledWith('Rafael ref');
    expect(ensure).toHaveBeenCalledWith('t1', { owedTo: { name: 'Dr. Meier', email: null }, primaryContextId: 'newctx' });
  });

  it('mine owed to Me, no initiative: no backing call', async () => {
    createAsync.mockResolvedValue({ id: 't2' });
    const { result } = renderHook(() => useComposerCreate('mine'));
    await result.current({ title: 'x', person: { name: 'Jordan', isMe: true } });
    expect(ensure).not.toHaveBeenCalled();
  });

  it('woo: Who → holder, no agenda placement', async () => {
    createAsync.mockResolvedValue({ id: 't3' });
    const { result } = renderHook(() => useComposerCreate('woo'));
    await result.current({ title: 'PO', person: { name: 'Jane', email: 'jane@acme.com', isMe: false }, initiative: { id: 'c1', name: 'Acme' } });
    expect(createAsync.mock.calls[0][0]).toMatchObject({ status: 'pending' });
    expect(setPosition).not.toHaveBeenCalled();
    expect(ensure).toHaveBeenCalledWith('t3', { holder: { name: 'Jane', email: 'jane@acme.com' }, primaryContextId: 'c1' });
  });

  it('backing failure toasts once; task still returned', async () => {
    createAsync.mockResolvedValue({ id: 't4' });
    ensure.mockRejectedValueOnce(new Error('500'));
    const { result } = renderHook(() => useComposerCreate('mine'));
    const t = await result.current({ title: 'x', person: { name: 'A', isMe: false } });
    expect(t).toEqual({ id: 't4' });
    expect(toastError).toHaveBeenCalledTimes(1);
  });
});
