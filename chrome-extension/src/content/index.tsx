/**
 * Content script — injected into mail.google.com.
 *
 * Docks the Togi panel into Gmail's own companion sidebar via InboxSDK so Gmail
 * reflows its content to make room (instead of overlaying and covering Gmail's
 * own controls). Two isolated Shadow DOM roots are used:
 *
 *   1. The InboxSDK content-panel element — hosts the <Sidebar> React app.
 *   2. A viewport-level overlay host appended to <html> — hosts modal dialogs
 *      via React portals. It lives on document.documentElement, NOT body: Gmail
 *      applies a CSS transform to <body> which would otherwise break the dialogs'
 *      position:fixed centering by making them relative to the body.
 */

import { Component, type ErrorInfo, type ReactNode } from 'react';
import { createRoot } from 'react-dom/client';
import { load as loadInboxSDK } from '@inboxsdk/core';
import type { ContentPanelView } from '@inboxsdk/core';
import { watchGmail } from './gmail';
import { Sidebar } from '../sidebar/Sidebar';
import { setDialogOverlayMount } from '../lib/dialogOverlay';

/**
 * Without a boundary, any render/effect exception unmounts the whole React root
 * and the docked panel goes silently blank until a page refresh. Log it with the
 * [Togi] prefix (so a console screenshot is conclusive) and offer a retry.
 */
class SidebarErrorBoundary extends Component<{ children: ReactNode }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error('[Togi] sidebar crashed:', error, info.componentStack);
  }

  render() {
    if (this.state.error) {
      return (
        <div style={{ padding: '32px 16px', textAlign: 'center', fontSize: 13, color: '#6B7280', fontFamily: 'inherit' }}>
          <p style={{ margin: '0 0 6px' }}>Togi hit an error and stopped rendering.</p>
          <p style={{ margin: '0 0 14px', fontSize: 11, color: '#9CA3AF', wordBreak: 'break-word' }}>{this.state.error.message}</p>
          <button
            onClick={() => this.setState({ error: null })}
            style={{ padding: '6px 14px', fontSize: 12, fontWeight: 500, color: '#fff', background: '#7C5CFC', border: 'none', borderRadius: 6, cursor: 'pointer' }}
          >
            Try again
          </button>
          <p style={{ margin: '10px 0 0', fontSize: 11, color: '#9CA3AF' }}>If it keeps happening, reload Gmail.</p>
        </div>
      );
    }
    return this.props.children;
  }
}

// Free AppId — register at https://register.inboxsdk.com and replace this.
// An unregistered id still works in development (InboxSDK only logs a warning).
const INBOXSDK_APP_ID = 'sdk_togi-app_7198e86716';

function makeStyleEl(): HTMLStyleElement {
  const el = document.createElement('style');
  el.textContent = getShadowStyles();
  return el;
}

/**
 * Viewport-level Shadow DOM host that modal dialogs portal into.
 * pointer-events:none so it never blocks Gmail; each dialog's own backdrop opts
 * back into pointer-events:auto while it is open.
 */
function createOverlayHost(): HTMLElement {
  const host = document.createElement('div');
  host.id = 'togi-overlay-host';
  host.setAttribute(
    'style',
    'position: fixed !important; inset: 0 !important; z-index: 2147483647 !important; pointer-events: none !important;'
  );
  const shadow = host.attachShadow({ mode: 'open' });
  shadow.appendChild(makeStyleEl());
  const mount = document.createElement('div');
  mount.style.cssText = 'width:100%;height:100%;';
  shadow.appendChild(mount);
  document.documentElement.appendChild(host);
  return mount;
}

async function init() {
  const w = window as unknown as { __togiInit?: boolean };
  if (w.__togiInit) return;
  w.__togiInit = true;

  // Overlay host first so dialogs can portal into it as soon as React mounts.
  setDialogOverlayMount(createOverlayHost());

  let sdk: Awaited<ReturnType<typeof loadInboxSDK>>;
  try {
    sdk = await loadInboxSDK(2, INBOXSDK_APP_ID);
  } catch (err) {
    console.error('[Togi] InboxSDK failed to load:', err);
    return;
  }

  // The docked panel content element — its own Shadow DOM keeps Gmail's CSS out
  // and our styles in (visually identical to the previous overlay panel body).
  const el = document.createElement('div');
  el.style.cssText = 'height:100%;';
  const shadow = el.attachShadow({ mode: 'open' });
  shadow.appendChild(makeStyleEl());
  const mount = document.createElement('div');
  mount.style.cssText = 'height:100%;';
  shadow.appendChild(mount);
  const root = createRoot(mount);

  let messageId: string | null = null;
  let threadId: string | null = null;
  let panelView: ContentPanelView | null = null;

  const render = () =>
    root.render(
      <SidebarErrorBoundary>
        <Sidebar messageId={messageId} threadId={threadId} panelView={panelView} />
      </SidebarErrorBoundary>
    );

  render(); // paint immediately; panelView wires up below

  // Gmail rebuilds its companion sidebar on some navigations (Chat/Meet rail,
  // account/layout changes). InboxSDK then destroys our panel view and the docked
  // element leaves the DOM with it — the sidebar stayed blank until a page refresh.
  // Re-dock the same element on 'destroy'. Two things used to make that give up for
  // good: (1) while Gmail is mid-rebuild or showing Chat/Meet there is no [role=main],
  // so addSidebarContentPanel throws a SelectorError — now retried with backoff;
  // (2) a hard cap of five re-docks per page — a Chat/Meet user burns through that in
  // one session, so the counter now resets once a panel has survived a minute and a
  // burst of destroys only slows the retries down.
  let redocks = 0;
  let dockTimer: ReturnType<typeof setTimeout> | undefined;
  const scheduleDock = (delayMs: number, attempt: number) => {
    clearTimeout(dockTimer);
    dockTimer = setTimeout(() => { void dock(attempt); }, delayMs);
  };
  const dock = async (attempt = 0) => {
    let view: ContentPanelView | null;
    try {
      view = await sdk.Global.addSidebarContentPanel({
        el,
        title: 'Togi',
        iconUrl: chrome.runtime.getURL('icon-128.png'),
        hideTitleBar: true,
      });
    } catch (err) {
      const delay = Math.min(30_000, 2_000 * 2 ** attempt);
      console.warn(`[Togi] addSidebarContentPanel failed (attempt ${attempt + 1}), retrying in ${delay} ms:`, err);
      scheduleDock(delay, attempt + 1);
      return;
    }
    if (!view) {
      // InboxSDK has no companion sidebar to dock into yet (popout windows never do).
      const delay = Math.min(30_000, 2_000 * 2 ** attempt);
      console.warn(`[Togi] addSidebarContentPanel returned no panel (attempt ${attempt + 1}), retrying in ${delay} ms`);
      scheduleDock(delay, attempt + 1);
      return;
    }
    panelView = view;
    const dockedAt = Date.now();
    console.info(`[Togi] sidebar docked${redocks ? ` (re-dock ${redocks})` : ''}`);
    view.on('destroy', () => {
      if (panelView === view) panelView = null;
      render();
      if (Date.now() - dockedAt > 60_000) redocks = 0; // a panel that lived a while is not a loop
      redocks += 1;
      const delay = redocks <= 5 ? 1_000 : 15_000;
      console.warn(`[Togi] sidebar panel destroyed by Gmail — re-docking in ${delay} ms`);
      scheduleDock(delay, 0);
    });
    render(); // re-render so <Sidebar> can auto-open the panel on suggestions
  };
  await dock();

  // Keep the existing DOM-based id extraction — the backend matches on these
  // legacy ids, so do NOT swap in InboxSDK's thread ids.
  watchGmail(({ messageId: m, threadId: t }) => {
    messageId = m;
    threadId = t;
    render();
  });

  // Register compose-sent hook: when user sends a reply in a committed thread,
  // notify the background SW so it can poll for post-reply results.
  try {
    sdk.Compose.registerComposeViewHandler((view) => {
      view.on('sent', () => {
        const tid = threadId;
        const mid = messageId;
        if (!tid) return;
        chrome.storage.local.get('togi_committed_threads').then((r) => {
          const set = (r['togi_committed_threads'] || {}) as Record<string, number>;
          if (set[tid]) {
            chrome.runtime.sendMessage({ type: 'REPLY_SENT', threadId: tid, messageId: mid, ts: Date.now() });
          }
        });
      });
    });
  } catch (err) {
    console.warn('[Togi] Compose hook failed:', err);
  }
}

function getShadowStyles(): string {
  return `
    *, *::before, *::after { box-sizing: border-box; margin: 0; padding: 0; }

    :host {
      all: initial;
      display: block;
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
      font-size: 14px;
      line-height: 1.5;
      -webkit-font-smoothing: antialiased;
      color-scheme: light;
    }

    /* Base resets */
    button { cursor: pointer; border: none; background: none; font: inherit; color: inherit; }
    a { color: inherit; text-decoration: none; }
    textarea, input { font: inherit; color: inherit; outline: none; }

    /* Animations */
    @keyframes spin { to { transform: rotate(360deg); } }
    @keyframes pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.5; } }
    @keyframes togi-pulse { 0%, 100% { opacity: 1; } 50% { opacity: 0.4; } }
    @keyframes fade-in { from { opacity: 0; transform: translateY(4px); } to { opacity: 1; transform: translateY(0); } }

    /* Scrollbar */
    ::-webkit-scrollbar { width: 4px; }
    ::-webkit-scrollbar-track { background: transparent; }
    ::-webkit-scrollbar-thumb { background: rgba(0,0,0,0.15); border-radius: 2px; }

    /* Textarea / input resets */
    textarea { font-family: inherit; }
    /* Hide number spinners */
    input[type="number"] { -moz-appearance: textfield; }
    input[type="number"]::-webkit-inner-spin-button,
    input[type="number"]::-webkit-outer-spin-button { -webkit-appearance: none; display: none; }
  `;
}

// Run after Gmail's DOM is ready
if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', init);
} else {
  // Gmail is already loaded (document_idle fires after load)
  init();
}
