import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import VerifyEmail from './VerifyEmail';

// Plain function (not vi.fn) so vitest does not track the rejected promise as unhandled.
let outcome: 'ok' | 'fail' = 'ok';
const calls: string[] = [];
const verifyEmail = {
  reset: () => { calls.length = 0; outcome = 'ok'; },
};
vi.mock('@/lib/api', () => ({
  authApi: {
    verifyEmail: (t: string) => {
      calls.push(t);
      return outcome === 'ok' ? Promise.resolve() : Promise.reject(new Error('400'));
    },
  },
}));

const renderAt = (url: string) =>
  render(
    <MemoryRouter initialEntries={[url]}>
      <VerifyEmail />
    </MemoryRouter>,
  );

describe('VerifyEmail', () => {
  beforeEach(() => verifyEmail.reset());
  afterEach(cleanup);

  it('redeems the token from the link and confirms', async () => {
    renderAt('/verify-email?token=abc');
    await waitFor(() => expect(screen.getByText(/email is verified/i)).toBeTruthy());
    expect(calls).toEqual(['abc']);
  });

  it('shows the failure for a bad or expired token', async () => {
    outcome = 'fail';
    renderAt('/verify-email?token=bad');
    await waitFor(() => expect(screen.getByText(/invalid or has expired/i)).toBeTruthy());
  });

  it('fails without calling the API when the link has no token', () => {
    renderAt('/verify-email');
    expect(screen.getByText(/invalid or has expired/i)).toBeTruthy();
    expect(calls).toEqual([]);
  });
});
