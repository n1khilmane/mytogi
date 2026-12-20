/** Sidebar top bar: "togi · N detected", re-detect wand, refresh, add, Open →, minimize. */
import { RefreshCw, X, Wand2, Check, Plus } from 'lucide-react';
import type { RedetectStatus } from './hooks/useRedetect';

import { C } from './ui/tokens';

const TOGI_PURPLE = C.violet;

interface Props {
  suggestionCount: number;
  hasToken: boolean;
  messageId: string | null;
  redetectStatus: RedetectStatus;
  /** Thread payload is loading — disables wand + refresh. */
  loading: boolean;
  onRedetect: () => void;
  onRefresh: () => void;
  onAdd: () => void;
  onMinimize: () => void;
  /** Suggestions | Chat tab strip — rendered only while chat is enabled. */
  tabs?: { active: SidebarTab; onChange: (tab: SidebarTab) => void };
}

export type SidebarTab = 'suggestions' | 'chat';

export function SidebarHeader({
  suggestionCount, hasToken, messageId, redetectStatus, loading,
  onRedetect, onRefresh, onAdd, onMinimize, tabs,
}: Props) {
  return (
    <>
      <div
        style={{
          padding: '12px 16px',
          display: 'flex',
          alignItems: 'center',
          flexShrink: 0,
          borderBottom: `1px solid ${C.border}`,
        }}
      >
        <span style={{ display: 'flex', alignItems: 'baseline', flex: 1, minWidth: 0 }}>
          <span
            style={{ fontSize: 14, fontWeight: 600, color: TOGI_PURPLE, letterSpacing: '-0.3px' }}
          >
            togi
          </span>
          {suggestionCount > 0 && (
            <span
              style={{
                fontSize: 12,
                fontWeight: 400,
                color: C.muted2,
                marginLeft: 6,
              }}
            >
              · {suggestionCount} detected
            </span>
          )}
        </span>

        {hasToken && messageId && (
          <button
            onClick={onRedetect}
            disabled={redetectStatus === 'loading' || loading}
            title={
              redetectStatus === 'success'
                ? 'Re-detection complete'
                : 'Re-run AI detection on this email'
            }
            style={{
              background: 'none',
              border: 'none',
              padding: 4,
              cursor: redetectStatus === 'loading' ? 'wait' : 'pointer',
              color: redetectStatus === 'success' ? '#10B981' : TOGI_PURPLE,
              display: 'flex',
              alignItems: 'center',
              marginRight: 2,
              opacity: redetectStatus === 'loading' ? 0.5 : 1,
            }}
          >
            {redetectStatus === 'success' ? (
              <Check style={{ width: 14, height: 14 }} />
            ) : (
              <Wand2
                style={{
                  width: 14,
                  height: 14,
                  animation: redetectStatus === 'loading' ? 'togi-pulse 1s ease-in-out infinite' : undefined,
                }}
              />
            )}
          </button>
        )}

        {hasToken && (
          <button
            onClick={onRefresh}
            disabled={loading}
            title="Refresh"
            style={{
              background: 'none',
              border: 'none',
              padding: 4,
              cursor: 'pointer',
              color: C.icon,
              display: 'flex',
              alignItems: 'center',
              marginRight: 4,
              opacity: loading ? 0.5 : 1,
            }}
          >
            <RefreshCw style={{ width: 14, height: 14 }} />
          </button>
        )}

        {hasToken && (
          <button
            onClick={onAdd}
            title={messageId ? 'Add task for this email' : 'Add a task'}
            style={{
              background: 'none',
              border: `1px solid ${TOGI_PURPLE}`,
              borderRadius: 4,
              padding: '2px 4px',
              cursor: 'pointer',
              color: TOGI_PURPLE,
              display: 'flex',
              alignItems: 'center',
              marginRight: 4,
            }}
          >
            <Plus style={{ width: 14, height: 14 }} />
          </button>
        )}

        <a
          href="#"
          onClick={(e) => {
            e.preventDefault();
            chrome.runtime.sendMessage({ type: 'OPEN_TOGI' });
          }}
          style={{
            fontSize: 11,
            color: C.violet,
            textDecoration: 'none',
            marginRight: 12,
            cursor: 'pointer',
            flexShrink: 0,
          }}
          onMouseEnter={(e) => {
            (e.currentTarget as HTMLElement).style.textDecoration = 'underline';
          }}
          onMouseLeave={(e) => {
            (e.currentTarget as HTMLElement).style.textDecoration = 'none';
          }}
        >
          Open →
        </a>

        <button
          onClick={onMinimize}
          title="Minimize"
          style={{
            background: 'none',
            border: 'none',
            padding: 0,
            cursor: 'pointer',
            color: C.icon,
            display: 'flex',
            alignItems: 'center',
          }}
        >
          <X style={{ width: 20, height: 20, strokeWidth: 1.5 }} />
        </button>
      </div>
      {/* Tab bar — only when Chat is enabled (otherwise it's a pointless single tab) */}
      {hasToken && tabs && (
        <div
          style={{
            display: 'flex',
            borderBottom: `1px solid ${C.border}`,
            flexShrink: 0,
          }}
        >
          {(['suggestions', 'chat'] as const).map((tab) => (
            <button
              key={tab}
              onClick={() => tabs.onChange(tab)}
              style={{
                flex: 1,
                padding: '8px 0',
                fontSize: 12,
                fontWeight: tabs.active === tab ? 600 : 400,
                color: tabs.active === tab ? TOGI_PURPLE : '#9CA3AF',
                background: 'none',
                border: 'none',
                borderBottom: tabs.active === tab ? `2px solid ${TOGI_PURPLE}` : '2px solid transparent',
                cursor: 'pointer',
                transition: 'color 0.15s, border-color 0.15s',
                display: 'flex',
                alignItems: 'center',
                justifyContent: 'center',
                gap: 4,
              }}
            >
              {tab === 'suggestions' ? 'Suggestions' : 'Chat'}
              {tab === 'suggestions' && suggestionCount > 0 && (
                <span
                  style={{
                    fontSize: 10,
                    fontWeight: 700,
                    color: 'white',
                    background: TOGI_PURPLE,
                    borderRadius: 9999,
                    minWidth: 16,
                    height: 16,
                    display: 'inline-flex',
                    alignItems: 'center',
                    justifyContent: 'center',
                    padding: '0 4px',
                    lineHeight: 1,
                  }}
                >
                  {suggestionCount}
                </span>
              )}
            </button>
          ))}
        </div>
      )}
    </>
  );
}
