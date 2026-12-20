import { C, R, SHADOW } from './ui/tokens';

export function LoadingSkeleton() {
  const bar = (w: string, h = 12, extra?: React.CSSProperties) => (
    <div style={{ height: h, width: w, borderRadius: 4, background: C.hoverStrong, ...extra }} />
  );
  return (
    <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
      {[1, 2].map((i) => (
        <div
          key={i}
          style={{
            background: C.white,
            border: `1px solid ${C.border}`,
            borderRadius: R.card,
            boxShadow: SHADOW,
            padding: 12,
            animation: 'pulse 2s cubic-bezier(0.4,0,0.6,1) infinite',
          }}
        >
          <div style={{ display: 'flex', alignItems: 'center', gap: 8, marginBottom: 10 }}>
            {bar('72px', 22, { borderRadius: 6 })}
            {bar('18px', 18, { borderRadius: '50%', marginLeft: 'auto' })}
            {bar('18px', 18, { borderRadius: '50%' })}
          </div>
          {bar('80%', 14, { marginBottom: 6 })}
          {bar('95%', 12, { marginBottom: 4 })}
          {bar('60%', 12)}
        </div>
      ))}
    </div>
  );
}
