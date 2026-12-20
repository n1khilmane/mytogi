import { C } from './ui/tokens';

export function EmptyState() {
  return (
    <div
      style={{
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        padding: '48px 16px',
        textAlign: 'center',
      }}
    >
      <p style={{ fontSize: 13, color: C.muted, margin: 0 }}>
        No commitments detected in this thread.
      </p>
    </div>
  );
}
