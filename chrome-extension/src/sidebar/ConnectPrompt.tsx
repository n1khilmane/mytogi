import { KeyRound } from 'lucide-react';
import { C, hexAlpha } from './ui/tokens';

export function ConnectPrompt() {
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
      <div
        style={{
          width: 44,
          height: 44,
          borderRadius: '50%',
          background: hexAlpha(C.violet, 0.1),
          display: 'flex',
          alignItems: 'center',
          justifyContent: 'center',
          marginBottom: 12,
        }}
      >
        <KeyRound size={20} color={C.violet} strokeWidth={1.75} />
      </div>
      <p style={{ fontSize: 13, fontWeight: 600, color: C.text, margin: '0 0 8px 0' }}>
        Connect Togi
      </p>
      <p style={{ fontSize: 12, color: C.muted2, margin: 0, lineHeight: 1.6 }}>
        Click the Togi icon in your browser toolbar to paste your token and connect.
      </p>
    </div>
  );
}
