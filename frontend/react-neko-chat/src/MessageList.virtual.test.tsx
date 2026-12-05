import { act, cleanup, fireEvent, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import MessageList from './MessageList';
import { parseChatMessage, type ChatMessage } from './message-schema';

vi.mock('./MessageBubble', () => ({
  default: ({ message }: { message: ChatMessage }) => (
    <div className="message-row" data-message-id={message.id}>
      {message.id}
    </div>
  ),
}));

type ObserverRecord = {
  callback: ResizeObserverCallback;
  observed: Set<Element>;
};

const observers: ObserverRecord[] = [];
const originalWindowResizeObserver = window.ResizeObserver;

class ControlledResizeObserver {
  private readonly record: ObserverRecord;

  constructor(callback: ResizeObserverCallback) {
    this.record = { callback, observed: new Set<Element>() };
    observers.push(this.record);
  }

  observe(target: Element) {
    this.record.observed.add(target);
  }

  unobserve(target: Element) {
    this.record.observed.delete(target);
  }

  disconnect() {
    this.record.observed.clear();
  }
}

function makeMessages(count: number, start = 1) {
  return Array.from({ length: count }, (_, offset) => {
    const index = start + offset;
    return parseChatMessage({
      id: `m${index}`,
      role: 'assistant',
      author: 'Neko',
      time: '10:00',
      createdAt: index,
      blocks: [{ type: 'text', text: `Message ${index}` }],
      status: 'sent',
    });
  });
}

function notifyResize(target: Element, height: number) {
  const entry = {
    target,
    borderBoxSize: [{ blockSize: height, inlineSize: 800 }],
  } as unknown as ResizeObserverEntry;
  for (const observer of observers) {
    if (observer.observed.has(target)) observer.callback([entry], observer as unknown as ResizeObserver);
  }
}

function setViewport(list: HTMLElement, height = 200) {
  const inner = list.firstElementChild as HTMLElement;
  Object.defineProperties(list, {
    clientHeight: { configurable: true, value: height },
    scrollHeight: {
      configurable: true,
      get: () => Number.parseFloat(inner.style.height) || 0,
    },
    scrollTop: { configurable: true, writable: true, value: 0 },
  });
  fireEvent(window, new Event('resize'));
  list.scrollTop = Math.max(0, list.scrollHeight - list.clientHeight);
  fireEvent.scroll(list);
  return inner;
}

function messageIds(container: HTMLElement) {
  return Array.from(container.querySelectorAll('[data-message-id]'))
    .map(node => node.getAttribute('data-message-id'));
}

beforeEach(() => {
  observers.length = 0;
  vi.stubGlobal('ResizeObserver', ControlledResizeObserver);
  window.ResizeObserver = ControlledResizeObserver as unknown as typeof ResizeObserver;
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockReturnValue(120);
});

afterEach(() => {
  cleanup();
  observers.length = 0;
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
  window.ResizeObserver = originalWindowResizeObserver;
});

describe('MessageList virtualization', () => {
  it('renders a bounded window around the viewport and keeps the last-50 policy', () => {
    const { container } = render(<MessageList messages={makeMessages(80)} ariaLabel="Virtual history" />);
    const shell = container.querySelector('.message-list-shell');
    const list = container.querySelector<HTMLElement>('.message-list')!;

    expect(shell).toHaveAttribute('data-neko-capture-mask', 'history');
    expect(list).toHaveAttribute('aria-label', 'Virtual history');
    setViewport(list);

    const bottomIds = messageIds(container);
    expect(bottomIds.length).toBeGreaterThan(0);
    expect(bottomIds.length).toBeLessThan(50);
    expect(bottomIds).toContain('m80');
    expect(bottomIds).not.toContain('m1');
    expect(bottomIds).not.toContain('m30');

    list.scrollTop = 0;
    fireEvent.scroll(list);
    const topIds = messageIds(container);
    expect(topIds).toContain('m31');
    expect(topIds).not.toContain('m30');
  });

  it('uses measured row heights to reposition following rows', () => {
    const { container } = render(<MessageList messages={makeMessages(30)} />);
    const list = container.querySelector<HTMLElement>('.message-list')!;
    const inner = setViewport(list);
    const growing = container.querySelector<HTMLElement>('[data-index="24"]')!;
    const following = container.querySelector<HTMLElement>('[data-index="25"]')!;
    const totalBefore = Number.parseFloat(inner.style.height);
    const followingTopBefore = Number.parseFloat(following.style.top);

    expect(growing).not.toBeNull();
    expect(following).not.toBeNull();
    act(() => notifyResize(growing, 240));

    expect(Number.parseFloat(inner.style.height)).toBe(totalBefore + 120);
    expect(Number.parseFloat(following.style.top)).toBe(followingTopBefore + 120);
  });

  it('keeps the tail pinned after measurement growth but respects scrolling up', () => {
    const { container } = render(<MessageList messages={makeMessages(30)} />);
    const list = container.querySelector<HTMLElement>('.message-list')!;
    const inner = setViewport(list);
    const lastRow = container.querySelector<HTMLElement>('[data-index="29"]')!;

    expect(list.scrollTop).toBe(list.scrollHeight - list.clientHeight);
    act(() => notifyResize(lastRow, 300));
    act(() => notifyResize(inner, Number.parseFloat(inner.style.height)));
    expect(list.scrollTop).toBe(list.scrollHeight - list.clientHeight);

    list.scrollTop = 0;
    fireEvent.scroll(list);
    const topRow = container.querySelector<HTMLElement>('[data-index="0"]')!;
    act(() => notifyResize(topRow, 300));
    act(() => notifyResize(inner, Number.parseFloat(inner.style.height)));
    expect(list.scrollTop).toBe(0);
  });

  it('keeps the interactive footer and streaming thinking row mounted offscreen', () => {
    const messages = makeMessages(40);
    const { container, rerender } = render(
      <MessageList
        messages={messages}
        footer={<div data-testid="virtual-footer"><button type="button">Invite</button></div>}
        thinking
      />,
    );
    const list = container.querySelector<HTMLElement>('.message-list')!;
    setViewport(list);
    list.scrollTop = 0;
    fireEvent.scroll(list);

    expect(container.querySelector('[data-testid="virtual-footer"] button')).not.toBeNull();
    expect(container.querySelector('[data-focus-thinking="true"]')).not.toBeNull();

    rerender(
      <MessageList
        messages={messages}
        footer={<div data-testid="virtual-footer"><button type="button">Invite</button></div>}
      />,
    );
    expect(container.querySelector('[data-testid="virtual-footer"] button')).not.toBeNull();
    expect(container.querySelector('[data-focus-thinking="true"]')).toBeNull();
  });
});
