/**
 * Shared reference to the viewport-level Shadow DOM mount that modal dialogs
 * portal into (created in content/index.tsx → createOverlayHost).
 *
 * It lives on <html>, NOT <body>: Gmail applies a CSS transform to <body>,
 * which would make a dialog's position:fixed backdrop relative to the body
 * instead of the viewport (mis-centered / clipped). Rendering dialogs into this
 * host keeps their fixed-position centering correct now that the panel itself
 * lives inside Gmail's (transformed) DOM via InboxSDK.
 */

let overlayMount: HTMLElement | null = null;

export function setDialogOverlayMount(el: HTMLElement): void {
  overlayMount = el;
}

export function getDialogOverlayMount(): HTMLElement | null {
  return overlayMount;
}
