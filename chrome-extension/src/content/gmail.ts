/**
 * Gmail SPA navigation detection and message ID extraction.
 *
 * Modern Gmail URLs use a base64-style thread ID (e.g. FMfcgzQfCDQjNFsrQhXxLkfrGPrPcbjt)
 * that does NOT match the Gmail API hex message ID stored in the backend.
 *
 * Solution: extract the legacy decimal/hex message ID from the Gmail DOM via
 * the `data-legacy-message-id` attribute, which Gmail sets on each rendered message.
 * The backend already handles decimal-string IDs and converts them to hex.
 */

const PULSE_STYLE_ID = 'togi-source-pulse-style';
const PULSE_CLASS = 'togi-source-pulse';
// Below this height the message is considered collapsed (Gmail collapsed stubs
// are ~40-60px; an expanded message is multiple hundreds of pixels).
const COLLAPSED_HEIGHT_THRESHOLD_PX = 100;

function ensurePulseStyleInjected(): void {
  if (document.getElementById(PULSE_STYLE_ID)) return;
  const style = document.createElement('style');
  style.id = PULSE_STYLE_ID;
  style.textContent = `
    @keyframes togi-source-pulse-anim {
      0%   { box-shadow: 0 0 0 0 rgba(109, 40, 217, 0.7); }
      50%  { box-shadow: 0 0 0 8px rgba(109, 40, 217, 0.35); }
      100% { box-shadow: 0 0 0 0 rgba(109, 40, 217, 0); }
    }
    .${PULSE_CLASS} {
      animation: togi-source-pulse-anim 1.4s ease-out 2;
      border-radius: 8px;
      outline: 2px solid rgba(109, 40, 217, 0.85);
      outline-offset: 2px;
      transition: outline-color 0.2s, box-shadow 0.2s;
    }
  `;
  document.head.appendChild(style);
}

function isCollapsed(el: HTMLElement): boolean {
  return el.getBoundingClientRect().height < COLLAPSED_HEIGHT_THRESHOLD_PX;
}

function findMessageEl(messageId: string): HTMLElement | null {
  return document.querySelector<HTMLElement>(
    `[data-legacy-message-id="${CSS.escape(messageId)}"]`
  );
}

function pulse(el: HTMLElement): void {
  el.classList.remove(PULSE_CLASS);
  void el.offsetWidth; // force reflow so the animation restarts on repeat clicks
  el.classList.add(PULSE_CLASS);
  window.setTimeout(() => el.classList.remove(PULSE_CLASS), 3000);
}

function waitFrames(n: number): Promise<void> {
  return new Promise((resolve) => {
    const step = (remaining: number) => {
      if (remaining <= 0) return resolve();
      requestAnimationFrame(() => step(remaining - 1));
    };
    step(n);
  });
}

/**
 * Expand every collapsed message stub in the current thread so Gmail attaches
 * `data-legacy-message-id` to each. Without this, older messages in a
 * collapsed thread aren't present in the DOM by ID and can't be located.
 *
 * Strategy:
 *   1. Try Gmail's native "Expand all" toolbar button (aria-label match).
 *   2. Fallback: click every collapsed message header in the thread.
 */
function expandAllMessagesInThread(): boolean {
  // Step 1 — native "Expand all" button (Gmail provides this in the toolbar
  // for threads with ≥ 1 collapsed message).
  const expandAllBtn = document.querySelector<HTMLElement>(
    [
      '[aria-label="Expand all"]',
      '[data-tooltip="Expand all"]',
      '[aria-label*="Expand all"]',
    ].join(',')
  );
  if (expandAllBtn) {
    expandAllBtn.click();
    return true;
  }

  // Step 2 — click each collapsed stub. Gmail wraps each message in
  // `[role="listitem"]`; the collapsed bar is the first interactive child.
  // We also pick up wrappers exposing aria-expanded="false".
  const stubs = document.querySelectorAll<HTMLElement>(
    [
      'div[role="listitem"] [aria-expanded="false"]',
      'div[role="listitem"] [role="button"][tabindex="0"]',
    ].join(',')
  );
  let clicked = 0;
  stubs.forEach((stub) => {
    // Skip if it's inside an already-expanded message (visible body is tall).
    const listItem = stub.closest<HTMLElement>('[role="listitem"]');
    if (listItem && listItem.getBoundingClientRect().height > 200) return;
    stub.click();
    clicked++;
  });
  return clicked > 0;
}

/**
 * Scroll the Gmail thread to the email with the given message ID and pulse-highlight it.
 * Expands the thread when the target isn't in the DOM (collapsed messages don't
 * carry data-legacy-message-id until expanded). Async because expansion takes a
 * frame or two; callers don't need to await.
 */
export async function scrollToMessage(messageId: string): Promise<boolean> {
  if (!messageId) return false;
  ensurePulseStyleInjected();

  let el = findMessageEl(messageId);

  if (!el) {
    // Target isn't in DOM — likely a collapsed older message. Expand the
    // thread and retry. We try up to two expansion passes (one for the
    // native button, one for direct stub clicks) before giving up.
    if (expandAllMessagesInThread()) {
      await waitFrames(4);
      el = findMessageEl(messageId);
    }
    if (!el) {
      // Second attempt: stub-click pass, in case the native button wasn't
      // present and the first pass only handled some stubs.
      expandAllMessagesInThread();
      await waitFrames(4);
      el = findMessageEl(messageId);
    }
    if (!el) return false;
  }

  // The element exists but the message may still be in collapsed state (the
  // attribute is sometimes attached before the body is rendered). Click once
  // to be sure it's expanded.
  if (isCollapsed(el)) {
    const clickTarget =
      el.querySelector<HTMLElement>('[role="button"]') ||
      (el.firstElementChild as HTMLElement | null) ||
      el;
    clickTarget.click();
    await waitFrames(2);
  }

  el.scrollIntoView({ behavior: 'smooth', block: 'center' });
  pulse(el);
  return true;
}

/**
 * Extract the legacy message ID from the Gmail DOM.
 * Returns decimal string (e.g. "1856473713112578187") or hex string if available.
 */
function getMessageIdFromDOM(): string | null {
  // Modern Gmail: each rendered email has data-legacy-message-id (decimal string)
  const els = document.querySelectorAll('[data-legacy-message-id]');
  if (els.length > 0) {
    // Last element = most recently expanded / currently visible message
    const id = els[els.length - 1].getAttribute('data-legacy-message-id');
    if (id && id.length > 0) return id;
  }

  // Alternative attribute name in some Gmail versions
  const el2 = document.querySelector('[data-message-id]');
  if (el2) {
    const id = el2.getAttribute('data-message-id');
    if (id && id.length > 0) return id;
  }

  return null;
}

/**
 * Extract the Gmail thread permanent ID from the DOM.
 * Format: "thread-f:1856473713112578187" or "thread-a:..." — backend strips
 * the prefix and converts the decimal portion to hex (same path as messageId).
 */
function getThreadIdFromDOM(): string | null {
  // data-thread-perm-id is set on the thread container in Gmail's reading pane
  const el = document.querySelector('[data-thread-perm-id]');
  if (el) {
    const id = el.getAttribute('data-thread-perm-id');
    if (id && id.length > 0) return id;
  }
  // Fallback to legacy attribute on individual message wrappers
  const el2 = document.querySelector('[data-legacy-thread-id]');
  if (el2) {
    const id = el2.getAttribute('data-legacy-thread-id');
    if (id && id.length > 0) return id;
  }
  return null;
}

/**
 * True when the hash ends in a Gmail thread id: #inbox/<id>, #search/<query>/<id>,
 * #label/<name>/<id>, #all/<id>. Only the LAST segment is the id; earlier segments
 * are the view name or search query. Strips a trailing ?query (e.g. ?compose=new).
 * Ids are 16-hex legacy (19c385018cecf88b) or 32-char modern (FMfcgz...).
 */
function isEmailHash(hash: string): boolean {
  const last = (hash.split('/').pop() ?? '').split('?')[0];
  return hash.includes('/') && /^[A-Za-z0-9]{16,}$/.test(last);
}

/**
 * Wait for the DOM to have a message ID after navigation.
 * Gmail renders the email asynchronously after the URL changes.
 */
async function waitForMessageId(maxMs = 3000): Promise<string | null> {
  const step = 150;
  const attempts = Math.ceil(maxMs / step);

  for (let i = 0; i < attempts; i++) {
    const id = getMessageIdFromDOM();
    if (id) return id;
    await new Promise((r) => setTimeout(r, step));
  }
  return null;
}

interface GmailContext {
  messageId: string | null;
  threadId: string | null;
}

/**
 * Watch Gmail for email open/close events.
 * Combines hashchange events (primary) + MutationObserver (fallback).
 */
export function watchGmail(
  onEmailOpen: (ctx: GmailContext) => void
): () => void {
  let lastMessageId: string | null | undefined = undefined; // undefined = not yet emitted
  let lastThreadId: string | null = null;
  let lastHash = '';
  let pending = false;

  async function handleNavigation() {
    if (pending) return; // Debounce concurrent calls
    pending = true;

    try {
      const hash = location.hash;
      if (hash === lastHash) return;
      lastHash = hash;

      let messageId: string | null = null;
      let threadId: string | null = null;

      if (isEmailHash(hash)) {
        // Might be an email view — try to get ID from DOM
        messageId = await waitForMessageId(3000);
        // threadId is available once the thread container renders; read after
        // we have a messageId since they appear together.
        threadId = getThreadIdFromDOM();
      }

      if (messageId !== lastMessageId || threadId !== lastThreadId) {
        lastMessageId = messageId;
        lastThreadId = threadId;
        onEmailOpen({ messageId, threadId });
      }
    } finally {
      pending = false;
    }
  }

  // Run immediately for the current page state
  handleNavigation();

  // hashchange: fires when Gmail navigates between views
  window.addEventListener('hashchange', handleNavigation);

  // MutationObserver: fallback for URL changes that may not fire hashchange
  let mutTimer: ReturnType<typeof setTimeout> | null = null;
  const observer = new MutationObserver(() => {
    if (location.hash !== lastHash) {
      if (mutTimer) clearTimeout(mutTimer);
      mutTimer = setTimeout(handleNavigation, 100);
    }
  });
  observer.observe(document.documentElement, { subtree: false, childList: true });

  return () => {
    window.removeEventListener('hashchange', handleNavigation);
    observer.disconnect();
    if (mutTimer) clearTimeout(mutTimer);
  };
}
