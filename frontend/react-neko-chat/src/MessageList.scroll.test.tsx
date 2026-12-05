import { fireEvent, render } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';
import MessageList from './MessageList';
import MessageBubble from './MessageBubble';
import { parseChatMessage } from './message-schema';

vi.mock('./MessageBubble', () => ({
  default: vi.fn(() => <div className="message-bubble">bubble</div>),
}));

const message = parseChatMessage({
  id: 'scroll-1',
  role: 'assistant',
  author: 'Neko',
  time: '10:00',
  createdAt: 1,
  blocks: [{ type: 'text', text: 'hi' }],
  status: 'sent',
});

describe('MessageList scroll isolation', () => {
  it('updates the floating thumb without re-rendering message bubbles', () => {
    const { container, unmount } = render(<MessageList messages={[message]} />);
    const list = container.querySelector<HTMLElement>('.message-list')!;
    Object.defineProperties(list, {
      scrollHeight: { configurable: true, value: 1000 },
      clientHeight: { configurable: true, value: 200 },
      scrollTop: { configurable: true, value: 100, writable: true },
    });

    const rendersBeforeScroll = vi.mocked(MessageBubble).mock.calls.length;
    fireEvent.scroll(list);

    expect(vi.mocked(MessageBubble).mock.calls.length).toBe(rendersBeforeScroll);
    expect(container.querySelector('.message-list-scroll-thumb')).not.toBeNull();
    unmount();
  });
});
