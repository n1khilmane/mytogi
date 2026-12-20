import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { AnalyticsResponse } from '@/lib/api';

const track = vi.fn();
vi.mock('@/lib/uiEvents', () => ({ trackUiEvent: (...a: unknown[]) => track(...a) }));

let query: { isLoading?: boolean; isError?: boolean; error?: unknown; data?: AnalyticsResponse } = {};
const useAnalytics = vi.fn((_weeks: number) => query);
vi.mock('@/hooks/useApi', () => ({ useAnalytics: (w: number) => useAnalytics(w) }));

import { Analytics } from './Analytics';

const base = (): AnalyticsResponse => ({
  weeks: 4,
  timeZone: 'UTC',
  minSample: 5,
  rangeStart: '2026-10-19',
  doneOnTime: { value: 80, n: 10, onTime: 8, previous: 70, delta: 10 },
  slippedNow: { value: 2, oldestDaysLate: 4 },
  waitingOnOthers: { value: 4.2, n: 6, previous: 4.8, delta: -0.6 },
  weekly: [
    { weekStart: '2026-10-19', label: '10/19', onTime: 3, late: 1 },
    { weekStart: '2026-10-26', label: '10/26', onTime: 2, late: 0 },
    { weekStart: '2026-11-02', label: '11/2', onTime: 2, late: 1 },
    { weekStart: '2026-11-09', label: 'This wk', onTime: 1, late: 0 },
  ],
  domains: { n: 5, areas: [{ name: 'Opportunity Conversion', count: 3, share: 60 }, { name: 'No area', count: 2, share: 40 }] },
  slowest: { windowDays: 5, people: [{ name: 'Steffen', days: 6.1, n: 3, overWindow: true }] },
  nudges: { afterNudge: { value: 71, n: 14 }, noNudge: { value: null, n: 3 } },
  load: {
    capacityPerDay: 6, capacityWeek: 30, totalHours: 26, unestimated: 1, calendarAvailable: false,
    days: ['Mon', 'Tue', 'Wed', 'Thu', 'Fri'].map((label, i) => ({
      date: `2026-11-${16 + i}`, label, taskHours: 1, meetingHours: 4, hours: 5 + i % 2 * 2, over: i % 2 === 1,
    })),
  },
  decisions: { n: 1, oldestDue: '2026-11-10', items: [{ id: 'd1', title: 'Approve the APAC discount', dueDate: '2026-11-10' }] },
});

afterEach(() => { cleanup(); track.mockReset(); useAnalytics.mockClear(); query = {}; });

describe('Analytics', () => {
  it('renders KPIs, charts and lists from the response', () => {
    query = { data: base() };
    render(<Analytics />);
    expect(screen.getByText('80%')).toBeTruthy();
    expect(screen.getByText('+10 pts vs previous 4 weeks')).toBeTruthy();
    expect(screen.getByText('oldest 4 days late')).toBeTruthy();
    expect(screen.getByText('4.2 d')).toBeTruthy();
    expect(screen.getByText('−0.6 d vs previous 4 weeks')).toBeTruthy();
    expect(screen.getByText('of 30 h you can commit')).toBeTruthy();
    expect(screen.getAllByTestId('week-bar')).toHaveLength(4);
    expect(screen.getByText('Opportunity Conversion')).toBeTruthy();
    expect(screen.getByText('Steffen')).toBeTruthy();
    expect(screen.getByText('Amber = slower than your 5-day response window')).toBeTruthy();
    expect(screen.getByText('Approve the APAC discount')).toBeTruthy();
    expect(screen.getByText(/Calendar unavailable/)).toBeTruthy();
    expect(track).toHaveBeenCalledWith('v4.analytics.view');
  });

  it('shows a dash and the sample count when a rate has too little data', () => {
    const a = base();
    a.doneOnTime = { value: null, n: 2, onTime: 2, previous: null, delta: null };
    a.domains = { n: 3, areas: [] };
    query = { data: a };
    render(<Analytics />);
    expect(screen.getAllByText('Not enough data yet (2 of 5)')).toHaveLength(1);
    expect(screen.getAllByText('Not enough data yet (3 of 5)')).toHaveLength(2); // domains + no-nudge
    expect(screen.getAllByText('—').length).toBeGreaterThanOrEqual(2);
  });

  it('switches range and tracks it', () => {
    query = { data: base() };
    render(<Analytics />);
    fireEvent.click(screen.getByText('8 weeks'));
    expect(useAnalytics).toHaveBeenLastCalledWith(8);
    expect(track).toHaveBeenCalledWith('v4.analytics.range', { weeks: 8 });
  });

  it('explains a disabled API', () => {
    query = { isError: true, error: { isAxiosError: true, response: { status: 404 } } };
    render(<Analytics />);
    expect(screen.getByText(/isn’t turned on/)).toBeTruthy();
  });
});
