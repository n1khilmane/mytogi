import { describe, expect, it } from 'vitest';
import type { Task } from '@/types/task';
import {
  BAR, barColor, cardAnchor, daysUntil, sortWooGroups, dueCounts, dueLabel, groupBar, groupWoo, initiativeName, isFocus, moreLabel,
  isDiscardableBlank, orderQueue, placementFor, rankMap, sortCommitments, toSort, whoText, wooBar, wooDueCounts, zoneOf,
} from './rules';

const NOW = new Date(2026, 9, 14, 15, 30); // Wed Oct 14 2026
const day = (n: number) => new Date(2026, 9, 14 + n, 9);
const t = (id: string, over: Partial<Task> = {}): Task =>
  ({ id, title: id, priority: 0, status: 'needs-attention', createdAt: NOW, subtasks: [], ...over });

describe('daysUntil', () => {
  it('counts calendar days, not 24h blocks', () => {
    expect(daysUntil(new Date(2026, 9, 15, 0, 5), NOW)).toBe(1);
    expect(daysUntil(new Date(2026, 9, 14, 23, 59), NOW)).toBe(0);
    expect(daysUntil(null, NOW)).toBeNull();
  });
});

describe('barColor', () => {
  it('red when overdue', () => expect(barColor(day(-1), false, NOW)).toBe(BAR.overdue));
  it('yellow when due today', () => expect(barColor(day(0), false, NOW)).toBe(BAR.soon));
  it('yellow when due tomorrow', () => expect(barColor(day(1), false, NOW)).toBe(BAR.soon));
  it('none from two days out', () => expect(barColor(day(2), false, NOW)).toBeNull());
  it('none without a date', () => expect(barColor(undefined, false, NOW)).toBeNull());
  it('none when done', () => expect(barColor(day(-3), true, NOW)).toBeNull());
});

describe('dueLabel', () => {
  it('formats', () => {
    expect(dueLabel(day(0), NOW)).toBe('Today');
    expect(dueLabel(day(1), NOW)).toBe('Tmr');
    expect(dueLabel(day(3), NOW)).toBe('10/17');
    expect(dueLabel(undefined, NOW)).toBe('—');
  });
});

describe('isFocus', () => {
  it('due within a day or top 3', () => {
    expect(isFocus(t('a', { dueDate: day(1) }), null, NOW)).toBe(true);
    expect(isFocus(t('b', { dueDate: day(5) }), 3, NOW)).toBe(true);
    expect(isFocus(t('c', { dueDate: day(5) }), 4, NOW)).toBe(false);
  });
});

describe('sort + rank', () => {
  const list = [
    t('late', { agendaOrder: 30, dueDate: day(-1) }),
    t('first', { agendaOrder: 10, dueDate: day(9) }),
    t('unplaced', { dueDate: day(0) }),
    t('done', { agendaOrder: 1, status: 'completed' }),
  ];
  it('priority = placement, unplaced then done last', () =>
    expect(sortCommitments(list, 'priority').map(x => x.id)).toEqual(['first', 'late', 'unplaced', 'done']));
  it('due date = soonest first', () =>
    expect(sortCommitments(list, 'due').map(x => x.id)).toEqual(['late', 'unplaced', 'first', 'done']));
  it('rank skips done and unplaced', () => {
    const r = rankMap(list);
    expect(r.get('first')).toBe(1);
    expect(r.get('late')).toBe(2);
    expect(r.has('done')).toBe(false);
  });
  it('toSort = unplaced open roots', () =>
    expect(toSort([...list, t('child', { parentId: 'first' })]).map(x => x.id)).toEqual(['unplaced']));
  it('toSort includes detected commitments accepted without a position', () =>
    expect(toSort([t('mail', { source: 'email' }), t('mtg', { source: 'meeting' }), t('man', { source: 'manual' }), t('csv', { source: 'csv_import' })]).map(x => x.id)).toEqual(['mail', 'mtg', 'man', 'csv']));
  it('dueCounts', () => expect(dueCounts(list, NOW)).toEqual({ due: 1, late: 1 }));
});

describe('waiting on others', () => {
  const asks = [
    t('a', { dueDate: day(4) }),
    t('b', { dueDate: day(-2) }),
    t('c'),
  ];
  const init = (x: Task) => (x.id === 'c' ? null : 'Fram Lab');
  it('groups by initiative, asks by expected date', () => {
    const g = groupWoo(asks, init);
    expect(g).toHaveLength(2);
    expect(g[0].label).toBe('Fram Lab');
    expect(g[0].asks.map(x => x.id)).toEqual(['b', 'a']);
    expect(g[1].label).toBe('c');
  });
  it('card bar = worst ask', () => expect(groupBar(asks, NOW)).toBe(BAR.overdue));
  it('more label', () => {
    expect(moreLabel(1, false)).toBe('+ 1 other');
    expect(moreLabel(2, false)).toBe('+ 2 others');
    expect(moreLabel(2, true)).toBe('− less');
  });
  it('who text', () => {
    expect(whoText(['Jenna'])).toBe('Jenna');
    expect(whoText(['Jenna', 'Colin', 'Jenna'])).toBe('Jenna & Colin');
    expect(whoText(['Jenna', 'Colin', 'Rafael'])).toBe('Jenna + 2 others');
    expect(whoText(['Steffen Bauer', 'Paul Brenner', 'Lena Graf'])).toBe('Steffen + 2 others');
  });
});

describe('to sort', () => {
  it('zones', () => {
    expect(zoneOf(0.1)).toBe('before');
    expect(zoneOf(0.5)).toBe('nest');
    expect(zoneOf(0.9)).toBe('after');
    expect(zoneOf(0.5, false)).toBe('after');
    expect(zoneOf(0.4, false)).toBe('before');
  });
  it('placement', () => {
    expect(placementFor('before', 3, 'r')).toEqual({ kind: 'position', position: 3 });
    expect(placementFor('after', 3, 'r')).toEqual({ kind: 'position', position: 4 });
    expect(placementFor('nest', 3, 'r')).toEqual({ kind: 'nest', parentId: 'r' });
  });
  it('queue: pulled first, then oldest', () => {
    const q = orderQueue([
      t('new', { createdAt: day(0) }), t('old', { createdAt: day(-5) }), t('mid', { createdAt: day(-2) }),
    ], ['new']);
    expect(q.map(x => x.id)).toEqual(['new', 'old', 'mid']);
  });
});

describe('woo manual order', () => {
  const g = (key: string, asks: Task[]) => ({ key, label: key, asks });
  const cards = [
    g('late-unplaced', [t('u', { status: 'pending', dueDate: day(-3) })]),
    g('second', [t('s1', { status: 'pending', agendaOrder: 2, dueDate: day(1) })]),
    g('first', [t('f1', { status: 'pending', dueDate: day(0) }), t('f2', { status: 'pending', agendaOrder: 1, dueDate: day(5) })]),
  ];
  it('priority = best-ranked ask, unplaced last', () =>
    expect(sortWooGroups(cards, 'priority').map(x => x.key)).toEqual(['first', 'second', 'late-unplaced']));
  it('due = soonest expected', () =>
    expect(sortWooGroups(cards, 'due').map(x => x.key)).toEqual(['late-unplaced', 'first', 'second']));
  it('anchor = best-ranked placed ask, else lead', () => {
    expect(cardAnchor(cards[2]).id).toBe('f2');
    expect(cardAnchor(cards[0]).id).toBe('u');
  });
  it('rankMap ranks the WOO lane on its own', () => {
    const r = rankMap(cards.flatMap(c => c.asks));
    expect(r.get('f2')).toBe(1);
    expect(r.get('s1')).toBe(2);
  });
});

describe('waiting-on expected dates (estimates are never late)', () => {
  it('wooBar: passed estimate is amber, passed explicit date is red', () => {
    expect(wooBar(t('e', { inferredDueDate: day(-2) }), NOW)).toBe(BAR.soon);
    expect(wooBar(t('r', { dueDate: day(-2) }), NOW)).toBe(BAR.overdue);
    expect(wooBar(t('n', {}), NOW)).toBeNull();
  });
  it('wooDueCounts: late only for explicit dates; a passed estimate counts as due', () => {
    expect(wooDueCounts([t('e', { inferredDueDate: day(-2) }), t('r', { dueDate: day(-1) }), t('today', { inferredDueDate: day(0) })], NOW)).toEqual({ due: 2, late: 1 });
  });
});

describe('isDiscardableBlank (blank add)', () => {
  it('drops only an untitled row without children or a commitment; unknown ids count as blank', () => {
    const blank = t('b', { title: '' });
    expect(isDiscardableBlank([blank], 'b')).toBe(true);
    expect(isDiscardableBlank([], 'b')).toBe(true);
    expect(isDiscardableBlank([t('b', { title: 'Foo' })], 'b')).toBe(false);
    expect(isDiscardableBlank([blank, t('c', { parentId: 'b' })], 'b')).toBe(false);
    expect(isDiscardableBlank([t('b', { title: '', commitmentId: 'c1' })], 'b')).toBe(false);
  });
});

describe('initiativeName', () => {
  it('is the backend label only (never the raw context or project label)', () => {
    expect(initiativeName({ initiativeName: 'TTX FF contest', contextName: 'Tobias Engel', projectLabel: 'x' } as never)).toBe('TTX FF contest');
    expect(initiativeName({ contextName: 'Tobias Engel' } as never)).toBeNull();
    expect(initiativeName(undefined)).toBeNull();
  });
});
