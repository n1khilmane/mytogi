import { useEffect, useState, type CSSProperties, type ReactNode } from 'react';
import { isAxiosError } from 'axios';
import { useAnalytics } from '@/hooks/useApi';
import type { AnalyticsResponse } from '@/lib/api';
import { trackUiEvent } from '@/lib/uiEvents';
import { DOMAINS, SHADOW_XS, T } from './tokens';

/**
 * UI v4 Analytics page (design "Togi Dashboard v4", Analytics). Every definition lives in
 * docs/specs/analytics/spec.md; this component only renders `GET /api/analytics`.
 * A rate is null below `minSample` items → "—" + "Not enough data yet (n of 5)".
 */

const AMBER = '#f0b429';
const TEXT = '#3b4456';
const card: CSSProperties = {
  background: '#fff', border: `1px solid ${T.border}`, borderRadius: 8, padding: '14px 16px',
  display: 'flex', flexDirection: 'column', gap: 10, minWidth: 0,
};

const dash = '—';
const fmtDate = (iso: string | null) =>
  iso ? new Date(`${iso}T12:00:00`).toLocaleDateString(undefined, { month: 'short', day: 'numeric' }) : 'no date';
const notEnough = (n: number, min: number) => `Not enough data yet (${n} of ${min})`;
const signed = (n: number, unit: string) => `${n > 0 ? '+' : n < 0 ? '−' : '±'}${Math.abs(n)}${unit}`;

function CardTitle({ title, sub, right }: { title: string; sub: string; right?: ReactNode }) {
  return (
    <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
      <span style={{ fontSize: 13, fontWeight: 600, color: T.navy }}>{title}</span>
      <span style={{ fontSize: 12, color: T.muted }}>{sub}</span>
      {right && <span style={{ flex: 1 }} />}
      {right}
    </div>
  );
}

function Bar({ pct, color, h = 8 }: { pct: number; color: string; h?: number }) {
  return (
    <span style={{ flex: 1, height: h, background: T.hairline, borderRadius: h / 2, overflow: 'hidden', display: 'block' }}>
      <span style={{ display: 'block', height: '100%', width: `${Math.max(0, Math.min(100, pct))}%`, background: color, borderRadius: h / 2 }} />
    </span>
  );
}

function Empty({ children }: { children: ReactNode }) {
  return <span style={{ fontSize: 12, color: T.muted }}>{children}</span>;
}

type Kpi = { label: string; value: string; sub: string; subColor: string; tip: string };

function kpis(a: AnalyticsResponse): Kpi[] {
  const min = a.minSample;
  const ot = a.doneOnTime;
  const w = a.waitingOnOthers;
  const prev = `vs previous ${a.weeks} weeks`;
  return [
    {
      label: 'Done on time',
      value: ot.value == null ? dash : `${ot.value}%`,
      sub: ot.value == null ? notEnough(ot.n, min) : ot.delta == null ? `${ot.onTime} of ${ot.n}` : `${signed(ot.delta, ' pts')} ${prev}`,
      subColor: ot.delta != null && ot.delta > 0 ? '#15803d' : T.text2,
      tip: 'Commitments you closed by their first due date. Undated ones are left out.',
    },
    {
      label: 'Slipped now',
      value: String(a.slippedNow.value),
      sub: a.slippedNow.value ? `oldest ${a.slippedNow.oldestDaysLate} days late` : 'nothing overdue',
      subColor: T.text2,
      tip: 'Open commitments past their due date',
    },
    {
      label: 'Waiting on others',
      value: w.value == null ? dash : `${w.value} d`,
      sub: w.value == null ? notEnough(w.n, min) : w.delta == null ? `${w.n} delivered` : `${signed(w.delta, ' d')} ${prev}`,
      subColor: w.delta != null && w.delta < 0 ? '#15803d' : T.text2,
      tip: 'Average days from when you started waiting to when they delivered',
    },
    {
      label: 'Next week’s load',
      value: `${Math.round(a.load.totalHours)} h`,
      sub: `of ${a.load.capacityWeek} h you can commit`,
      subColor: a.load.totalHours > a.load.capacityWeek ? T.amberText : T.text2,
      tip: a.load.calendarAvailable ? 'Meetings plus estimated task time against your weekly capacity' : 'Estimated task time against your weekly capacity (calendar unavailable)',
    },
  ];
}

function Delivered({ a }: { a: AnalyticsResponse }) {
  const max = Math.max(1, ...a.weekly.map((b) => b.onTime + b.late));
  const legend = (
    <span style={{ display: 'flex', alignItems: 'center', gap: 5, fontSize: 11, color: T.text2 }}>
      <span style={{ width: 8, height: 8, borderRadius: 2, background: T.brand }} />on time
      <span style={{ width: 8, height: 8, borderRadius: 2, background: T.red, marginLeft: 6 }} />slipped
    </span>
  );
  return (
    <div style={{ ...card, gap: 12 }}>
      <CardTitle title="Delivered vs slipped" sub="commitments per week" right={legend} />
      <div style={{ display: 'flex', alignItems: 'flex-end', gap: 12, height: 160 }}>
        {a.weekly.map((b) => (
          <div key={b.weekStart} title={`${b.label} · ${b.onTime} on time · ${b.late} slipped`} data-testid="week-bar"
            style={{ flex: 1, height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'flex-end', gap: 2 }}>
            <span style={{ textAlign: 'center', fontSize: 11, color: T.text2 }}>{b.onTime + b.late}</span>
            {b.late > 0 && <div style={{ height: `${(b.late / max) * 100}%`, background: T.red, borderRadius: 3, minHeight: 2 }} />}
            <div style={{ height: `${(b.onTime / max) * 100}%`, background: T.brand, borderRadius: 3 }} />
          </div>
        ))}
      </div>
      <div style={{ display: 'flex', gap: 12 }}>
        {a.weekly.map((b) => <span key={b.weekStart} style={{ flex: 1, textAlign: 'center', fontSize: 11, color: T.muted }}>{b.label}</span>)}
      </div>
    </div>
  );
}

function Domains({ a }: { a: AnalyticsResponse }) {
  const top = Math.max(1, ...a.domains.areas.map((d) => d.share));
  return (
    <div style={card}>
      <CardTitle title="Where your commitments go" sub="share of work, by area" />
      {a.domains.areas.length === 0 ? <Empty>{notEnough(a.domains.n, a.minSample)}</Empty> : a.domains.areas.map((d) => (
        <div key={d.name} style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12 }}>
          <span style={{ width: 150, color: TEXT, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }} title={d.name}>{d.name}</span>
          <Bar pct={(d.share / top) * 100} color={DOMAINS[d.name]?.color ?? T.muted} />
          <span style={{ width: 34, textAlign: 'right', color: T.text2, fontVariantNumeric: 'tabular-nums' }}>{d.share}%</span>
        </div>
      ))}
    </div>
  );
}

function Slowest({ a }: { a: AnalyticsResponse }) {
  const { people, windowDays } = a.slowest;
  const scale = Math.max(7, windowDays ?? 0, ...people.map((p) => p.days));
  return (
    <div style={card}>
      <CardTitle title="Slowest to deliver" sub={`average days, last ${a.weeks} weeks`} />
      {people.length === 0 ? <Empty>No one with 2 or more delivered asks yet</Empty> : people.map((p) => (
        <div key={p.name} title={p.overWindow ? 'past your response window' : `${p.n} asks`} style={{ display: 'flex', alignItems: 'center', gap: 10, fontSize: 12 }}>
          <span style={{ width: 118, color: TEXT, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{p.name}</span>
          <Bar pct={(p.days / scale) * 100} color={p.overWindow ? AMBER : '#c4c9d4'} />
          <span style={{ width: 34, textAlign: 'right', color: TEXT, fontVariantNumeric: 'tabular-nums' }}>{p.days} d</span>
        </div>
      ))}
      {windowDays != null && <span style={{ fontSize: 11, color: T.muted }}>Amber = slower than your {windowDays}-day response window</span>}
    </div>
  );
}

function Nudges({ a }: { a: AnalyticsResponse }) {
  const rows = [
    { label: 'Replied within 2 days after a nudge', r: a.nudges.afterNudge, color: T.brand, unit: 'nudges' },
    { label: 'Replied within 2 days with no nudge', r: a.nudges.noNudge, color: '#c4c9d4', unit: 'items' },
  ];
  return (
    <div style={{ ...card, gap: 12 }} title="Shows correlation, not cause.">
      <CardTitle title="Do nudges work?" sub="share that reply within 2 days" />
      {rows.map(({ label, r, color, unit }) => (
        <div key={label} style={{ display: 'flex', flexDirection: 'column', gap: 4 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', fontSize: 12, color: TEXT }}>
            <span>{label}</span><b style={{ fontWeight: 600, color: T.navy }}>{r.value == null ? dash : `${r.value}%`}</b>
          </div>
          <Bar pct={r.value ?? 0} color={color} h={10} />
          <span style={{ fontSize: 11, color: T.muted }}>{r.value == null ? notEnough(r.n, a.minSample) : `based on ${r.n} ${unit}`}</span>
        </div>
      ))}
    </div>
  );
}

function Load({ a }: { a: AnalyticsResponse }) {
  const { days, capacityPerDay: cap } = a.load;
  const top = Math.max(cap + 2, ...days.map((d) => d.hours));
  return (
    <div style={{ ...card, gap: 12 }}>
      <CardTitle title="Next week’s load" sub={`hours per day vs ${cap} h`} />
      <div style={{ position: 'relative', display: 'flex', alignItems: 'flex-end', gap: 14, height: 110 }}>
        <span style={{ position: 'absolute', left: 0, right: 0, bottom: `${(cap / top) * 100}%`, borderTop: '1px dashed #c4c9d4' }} />
        {days.map((d) => (
          <div key={d.date} title={`${d.meetingHours} h meetings · ${d.taskHours} h tasks`} style={{ flex: 1, height: '100%', display: 'flex', flexDirection: 'column', justifyContent: 'flex-end' }}>
            <div style={{ height: `${(d.hours / top) * 100}%`, background: d.over ? AMBER : T.brand, borderRadius: 3 }} />
          </div>
        ))}
      </div>
      <div style={{ display: 'flex', gap: 14 }}>
        {days.map((d) => (
          <span key={d.date} style={{ flex: 1, textAlign: 'center', fontSize: 11, color: T.muted }}>
            {d.label}<br /><span style={{ color: TEXT }}>{d.hours} h</span>
          </span>
        ))}
      </div>
      {(!a.load.calendarAvailable || a.load.unestimated > 0) && (
        <span style={{ fontSize: 11, color: T.muted }}>
          {!a.load.calendarAvailable && 'Calendar unavailable: task estimates only. '}
          {a.load.unestimated > 0 && `${a.load.unestimated} due without an estimate.`}
        </span>
      )}
    </div>
  );
}

function Decisions({ a }: { a: AnalyticsResponse }) {
  const d = a.decisions;
  const today = new Date().toLocaleDateString('en-CA'); // local YYYY-MM-DD
  return (
    <div style={card}>
      <div style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
        <span style={{ fontSize: 13, fontWeight: 600, color: T.navy }}>Decisions waiting on you</span>
        <span style={{ fontSize: 12, color: T.muted }}>
          {d.n} open{d.oldestDue ? ` · oldest due ${fmtDate(d.oldestDue)}` : ''}{d.n ? ' — others are blocked until you answer' : ''}
        </span>
      </div>
      {d.items.map((i) => (
        <div key={i.id} style={{ display: 'flex', alignItems: 'center', gap: 10, height: 30, borderTop: `1px solid ${T.hairline}`, fontSize: 13 }}>
          <span style={{ flex: 1, minWidth: 0, whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis', color: T.navy }}>{i.title}</span>
          <span style={{ fontSize: 12, color: i.dueDate && i.dueDate < today ? T.red : T.text2 }}>{fmtDate(i.dueDate)}</span>
        </div>
      ))}
    </div>
  );
}

export function Analytics() {
  const [weeks, setWeeks] = useState<4 | 8>(4);
  const q = useAnalytics(weeks);
  useEffect(() => { trackUiEvent('v4.analytics.view'); }, []);

  const pickRange = (n: 4 | 8) => {
    if (n === weeks) return;
    setWeeks(n);
    trackUiEvent('v4.analytics.range', { weeks: n });
  };

  let body: ReactNode;
  if (q.isLoading) body = <Empty>Loading…</Empty>;
  else if (q.isError || !q.data) {
    const off = isAxiosError(q.error) && q.error.response?.status === 404;
    body = <Empty>{off ? 'Analytics isn’t turned on for this workspace yet.' : 'Couldn’t load analytics. Try again in a minute.'}</Empty>;
  } else {
    const a = q.data;
    body = (
      <>
        <div style={{ display: 'grid', gridTemplateColumns: 'repeat(4, 1fr)', background: '#fff', border: `1px solid ${T.border}`, borderRadius: 8, boxShadow: SHADOW_XS }}>
          {kpis(a).map((k, i) => (
            <div key={k.label} title={k.tip} style={{ padding: '12px 16px', display: 'flex', flexDirection: 'column', gap: 2, borderLeft: `1px solid ${i ? T.border : 'transparent'}` }}>
              <span style={{ fontSize: 12, color: T.text2 }}>{k.label}</span>
              <span style={{ fontSize: 22, fontWeight: 600, letterSpacing: '-.01em', lineHeight: 1.25, color: T.navy }}>{k.value}</span>
              <span style={{ fontSize: 12, color: k.subColor }}>{k.sub}</span>
            </div>
          ))}
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '3fr 2fr', gap: 12 }}>
          <Delivered a={a} />
          <Domains a={a} />
        </div>
        <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr 1fr', gap: 12 }}>
          <Slowest a={a} />
          <Nudges a={a} />
          <Load a={a} />
        </div>
        <Decisions a={a} />
      </>
    );
  }

  return (
    <div style={{ flex: 1, minHeight: 0, overflow: 'auto', padding: '14px 24px 32px', display: 'flex', flexDirection: 'column', gap: 16, background: T.page }}>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 2 }}>
        <h1 style={{ margin: 0, fontSize: 20, fontWeight: 600, letterSpacing: '-.01em', color: T.navy }}>Analytics</h1>
        <span style={{ fontSize: 12, color: T.text2 }}>How reliably you deliver, where your time goes, and who you are waiting on</span>
      </div>
      <div style={{ display: 'flex', alignItems: 'center', gap: 2, height: 34, flex: 'none', borderBottom: `1px solid ${T.border}` }}>
        <span style={{ fontSize: 11, fontWeight: 500, color: T.muted, marginRight: 8, letterSpacing: '.04em' }}>RANGE</span>
        <span role="group" aria-label="Range" style={{ display: 'flex', gap: 2, background: T.track, borderRadius: 7, padding: 2 }}>
          {([4, 8] as const).map((n) => {
            const on = n === weeks;
            return (
              <button key={n} type="button" aria-pressed={on} onClick={() => pickRange(n)}
                style={{ height: 24, padding: '0 10px', borderRadius: 5, fontSize: 12, fontWeight: 500, border: 'none', cursor: 'pointer',
                  color: on ? T.navy : T.text2, background: on ? '#fff' : 'transparent', boxShadow: on ? '0 1px 2px rgba(15,23,41,.08)' : 'none' }}>
                {n} weeks
              </button>
            );
          })}
        </span>
      </div>
      {body}
    </div>
  );
}
