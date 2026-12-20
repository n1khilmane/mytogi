import { afterEach, describe, expect, it, vi } from 'vitest';
import { refreshAccessToken } from './session';

afterEach(() => {
  vi.unstubAllGlobals();
  localStorage.clear();
});

describe('refreshAccessToken', () => {
  it('shares one in-flight refresh and stores the new access token', async () => {
    const fetchMock = vi.fn().mockResolvedValue(new Response(JSON.stringify({ token: 'fresh' }), { status: 200 }));
    vi.stubGlobal('fetch', fetchMock);
    const [a, b] = await Promise.all([refreshAccessToken(), refreshAccessToken()]);
    expect(a).toBe('fresh');
    expect(b).toBe('fresh');
    expect(fetchMock).toHaveBeenCalledTimes(1); // the refresh cookie rotates: never send it twice
    expect(fetchMock.mock.calls[0][1]).toMatchObject({ method: 'POST', credentials: 'include' });
    expect(localStorage.getItem('auth_token')).toBe('fresh');
  });

  it('returns null when the session is gone', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 401 })));
    expect(await refreshAccessToken()).toBeNull();
  });

  it('rejects (does not sign out) on a rate limit or server error', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('{}', { status: 429 })));
    await expect(refreshAccessToken()).rejects.toThrow();
  });

  it('reuses a token another tab stored meanwhile instead of refreshing again', async () => {
    localStorage.setItem('auth_token', 'old');
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    // Web Locks: our turn runs after the tab holding the lock finished.
    vi.stubGlobal('navigator', { locks: { request: (_n: string, cb: () => unknown) => Promise.resolve().then(cb) } });
    const p = refreshAccessToken();
    localStorage.setItem('auth_token', 'from-other-tab'); // lands before our turn runs
    expect(await p).toBe('from-other-tab');
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
