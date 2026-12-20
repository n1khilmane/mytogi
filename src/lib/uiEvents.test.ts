import { afterEach, describe, expect, it, vi } from 'vitest';

const post = vi.fn(() => Promise.resolve({}));
vi.mock('axios', () => ({ default: { post: (...a: unknown[]) => post(...(a as [])) } }));
vi.mock('@/lib/api', () => ({ apiClient: { defaults: { baseURL: 'http://api' } } }));
localStorage.setItem('auth_token', 't');

import { _pendingUiEvents, flushUiEvents, trackUiEvent } from './uiEvents';

afterEach(async () => { await flushUiEvents(); post.mockClear(); vi.useRealTimers(); });

describe('uiEvents', () => {
  it('buffers then flushes in one batch after 5 s', async () => {
    vi.useFakeTimers();
    trackUiEvent('v4.sort.tab', { to: 'due' });
    trackUiEvent('v4.composer.create');
    expect(post).not.toHaveBeenCalled();
    expect(_pendingUiEvents()).toHaveLength(2);
    await vi.advanceTimersByTimeAsync(5000);
    expect(post).toHaveBeenCalledTimes(1);
    const [url, body] = post.mock.calls[0] as unknown as [string, { events: { name: string }[] }];
    expect(url).toBe('/api/telemetry/ui-events');
    expect((post.mock.calls[0] as unknown as unknown[])[2]).toMatchObject({ baseURL: 'http://api', headers: { Authorization: 'Bearer t' } });
    expect(body.events.map((e) => e.name)).toEqual(['v4.sort.tab', 'v4.composer.create']);
  });

  it('a failed send is swallowed', async () => {
    post.mockImplementationOnce(() => Promise.reject(new Error('offline')));
    trackUiEvent('x');
    await expect(flushUiEvents()).resolves.toBeUndefined();
  });
});
