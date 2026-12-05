import { defaultRangeExtractor, observeElementRect, useVirtualizer, type Range } from '@tanstack/react-virtual';
import { useChatScreenVisibility } from './ChatScreenVisibility';
import {
  Fragment,
  forwardRef,
  memo,
  useCallback,
  useEffect,
  useImperativeHandle,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type RefObject,
} from 'react';
import MessageBubble from './MessageBubble';
import ScreenObservationExposure, { getScreenObservationAnchorIds } from './ScreenObservationExposure';
import ThinkingDots from './ThinkingDots';
import { i18n } from './i18n';
import { hasVisibleMessageContent, type ChatMessage, type MessageAction } from './message-schema';

const MAX_DISPLAY_MESSAGES = 50;
const VIRTUAL_OVERSCAN = 5;
const VIRTUAL_PADDING_START = 50;
const VIRTUAL_PADDING_END = 16;
const VIRTUAL_GAP = 12;
const VIRTUAL_FALLBACK_HEIGHT = 600;

// directDomUpdates owns `top`; every other style belongs to the row. Keeping
// the horizontal padding here preserves the old .message-list content inset
// without letting the flex gap apply a second time between virtual rows.
const VIRTUAL_ROW_STYLE: CSSProperties = {
  position: 'absolute',
  top: 0,
  left: 0,
  width: '100%',
  display: 'flex',
  flexDirection: 'column',
  gap: VIRTUAL_GAP,
  padding: `0 24px 0 12px`,
};

type MessageListProps = {
  messages: ChatMessage[];
  ariaLabel?: string;
  failedStatusLabel?: string;
  thinking?: boolean;
  onAction?: (message: ChatMessage, action: MessageAction) => void;
  footer?: ReactNode;
  footerKey?: string;
  /** Extra rows rendered right after a message (e.g. an answered invitation trace). */
  renderAfterMessage?: (message: ChatMessage) => ReactNode;
};

interface MessageListScrollbarHandle {
  update(show: boolean): void;
  reveal(): void;
}

/**
 * The thumb owns its own state so scrolling never re-renders the message list.
 * That keeps DOM text, bubble transforms and the fixed WebGL canvas in the same
 * compositor frame instead of queueing a React render behind every scroll event.
 */
const MessageListScrollbar = forwardRef<MessageListScrollbarHandle, { containerRef: RefObject<HTMLDivElement> }>(
  function MessageListScrollbar({ containerRef }, ref) {
    const timerRef = useRef<number | null>(null);
    const [state, setState] = useState({ visible: false, top: 0, height: 0, scrollable: false });

    const clearTimer = useCallback(() => {
      if (timerRef.current === null) return;
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }, []);

    const update = useCallback((show: boolean) => {
      const container = containerRef.current;
      if (!container) return;
      const scrollableHeight = container.scrollHeight - container.clientHeight;
      if (scrollableHeight <= 1 || container.clientHeight <= 0 || container.scrollHeight <= 0) {
        clearTimer();
        setState(prev => (
          prev.scrollable || prev.visible
            ? { visible: false, top: 0, height: 0, scrollable: false }
            : prev
        ));
        return;
      }
      const height = Math.max(28, Math.round((container.clientHeight / container.scrollHeight) * container.clientHeight));
      const top = Math.round((container.scrollTop / scrollableHeight) * (container.clientHeight - height));
      setState(prev => {
        if (prev.visible === show && prev.scrollable && prev.top === top && prev.height === height) return prev;
        return { visible: show, top, height, scrollable: true };
      });
    }, [clearTimer, containerRef]);

    const reveal = useCallback(() => {
      update(true);
      clearTimer();
      timerRef.current = window.setTimeout(() => {
        timerRef.current = null;
        update(false);
      }, 760);
    }, [clearTimer, update]);

    useImperativeHandle(ref, () => ({ update, reveal }), [reveal, update]);
    useEffect(() => () => clearTimer(), [clearTimer]);

    if (!state.scrollable) return null;
    return (
      <div
        className="message-list-scroll-thumb"
        data-message-list-scrollbar-visible={state.visible ? 'true' : undefined}
        style={{ height: `${state.height}px`, transform: `translateY(${state.top}px)` }}
        aria-hidden="true"
      />
    );
  },
);

function shouldGroupWithPrevious(current: ChatMessage, previous?: ChatMessage) {
  if (!previous) return false;
  if (current.role !== previous.role) return false;
  if (current.author !== previous.author) return false;
  if (current.role === 'system') return false;
  if (typeof current.createdAt === 'number' && typeof previous.createdAt === 'number') {
    if (Math.abs(current.createdAt - previous.createdAt) > 30 * 1000) {
      return false;
    }
  }
  return true;
}

function scrollToBottom(container: HTMLDivElement) {
  // Browsers clamp this to scrollHeight - clientHeight. Keeping the raw
  // scrollHeight assignment also preserves the host's existing jsdom/host
  // contract, where scrollTop is not clamped automatically.
  container.scrollTop = container.scrollHeight;
}

type MessageRowContentProps = {
  message: ChatMessage;
  previousMessage?: ChatMessage;
  failedStatusLabel: string;
  onAction?: (message: ChatMessage, action: MessageAction) => void;
  animate: boolean;
  hasExposure: boolean;
  exposureMessages: ChatMessage[];
  renderAfterMessage?: (message: ChatMessage) => ReactNode;
};

// The virtualizer can re-render its range while scrolling. Memoizing the
// content keeps bubble DOM, motion state and exposure observers stable when
// only the scroll-position bookkeeping changed.
const MessageRowContent = memo(function MessageRowContent({
  message,
  previousMessage,
  failedStatusLabel,
  onAction,
  animate,
  hasExposure,
  exposureMessages,
  renderAfterMessage,
}: MessageRowContentProps) {
  return (
    <Fragment>
      <MessageBubble
        message={message}
        isGroupedWithPrevious={shouldGroupWithPrevious(message, previousMessage)}
        failedStatusLabel={failedStatusLabel}
        onAction={onAction}
        animate={animate}
        exposure={hasExposure
          ? <ScreenObservationExposure messages={exposureMessages} turnId={message.turnId} onAction={onAction} />
          : undefined}
      />
      {renderAfterMessage?.(message)}
    </Fragment>
  );
});

const ThinkingRow = memo(function ThinkingRow() {
  return (
    <article className="message-row message-row-assistant focus-thinking-row" data-focus-thinking="true">
      <div className="avatar avatar-placeholder" aria-hidden="true" />
      <div className="message-stack">
        <div className="message-bubble message-bubble-assistant focus-thinking-bubble">
          <ThinkingDots />
        </div>
      </div>
    </article>
  );
});

type VirtualMessageRowsProps = {
  scrollElement: HTMLDivElement | null;
  displayMessages: ChatMessage[];
  exposureAnchorIds: Set<string>;
  messages: ChatMessage[];
  failedStatusLabel: string;
  onAction?: (message: ChatMessage, action: MessageAction) => void;
  footer?: ReactNode;
  thinking: boolean;
  renderAfterMessage?: (message: ChatMessage) => ReactNode;
};

function VirtualMessageRows({
  scrollElement,
  displayMessages,
  exposureAnchorIds,
  messages,
  failedStatusLabel,
  onAction,
  footer,
  thinking,
  renderAfterMessage,
}: VirtualMessageRowsProps) {
  const hasFooter = Boolean(footer);
  const footerIndex = displayMessages.length;
  const thinkingIndex = footerIndex + (hasFooter ? 1 : 0);
  const count = thinkingIndex + (thinking ? 1 : 0);

  const getScrollElement = useCallback(() => scrollElement, [scrollElement]);
  const estimateSize = useCallback(
    (index: number) => index < displayMessages.length ? 120 : 80,
    [displayMessages.length],
  );
  const getItemKey = useCallback((index: number) => {
    if (index < displayMessages.length) return `message:${displayMessages[index].id}`;
    if (hasFooter && index === footerIndex) return 'footer';
    return 'thinking';
  }, [displayMessages, footerIndex, hasFooter]);
  const rangeExtractor = useCallback((range: Range) => {
    const indexes = defaultRangeExtractor(range);
    // The footer can host interactive controls and the thinking row is the
    // streaming tail. Keep both mounted even when the visible window is far
    // above them; their measured heights still contribute to total size.
    if (hasFooter) indexes.push(footerIndex);
    if (thinking) indexes.push(thinkingIndex);
    return [...new Set(indexes)].sort((a, b) => a - b);
  }, [footerIndex, hasFooter, thinking, thinkingIndex]);

  const virtualizer = useVirtualizer({
    count,
    getScrollElement,
    estimateSize,
    getItemKey,
    rangeExtractor,
    overscan: VIRTUAL_OVERSCAN,
    paddingStart: VIRTUAL_PADDING_START,
    paddingEnd: VIRTUAL_PADDING_END,
    gap: VIRTUAL_GAP,
    initialRect: { width: 0, height: VIRTUAL_FALLBACK_HEIGHT },
    // jsdom and briefly-hidden panes report a zero-height scroll element. A
    // bounded fallback keeps a usable window mounted until real layout data
    // arrives; ordinary browsers always use their measured rectangle.
    observeElementRect: (instance, callback) => observeElementRect(instance, rect => {
      callback(rect.height > 0 ? rect : { ...rect, height: VIRTUAL_FALLBACK_HEIGHT });
    }),
    directDomUpdates: true,
    directDomUpdatesMode: 'position',
  });

  return (
    <div
      ref={virtualizer.containerRef}
      data-neko-message-list-virtualizer=""
      style={{ position: 'relative', width: '100%' }}
    >
      {virtualizer.getVirtualItems().map(item => {
        const message = displayMessages[item.index];
        if (message) {
          return (
            <div key={item.key} data-index={item.index} ref={virtualizer.measureElement} style={VIRTUAL_ROW_STYLE}>
              <MessageRowContent
                message={message}
                previousMessage={displayMessages[item.index - 1]}
                failedStatusLabel={failedStatusLabel}
                onAction={onAction}
                animate={item.index >= displayMessages.length - 3}
                hasExposure={exposureAnchorIds.has(message.id)}
                exposureMessages={messages}
                renderAfterMessage={renderAfterMessage}
              />
            </div>
          );
        }
        if (hasFooter && item.index === footerIndex) {
          return (
            <div key={item.key} data-index={item.index} ref={virtualizer.measureElement} style={VIRTUAL_ROW_STYLE}>
              {footer}
            </div>
          );
        }
        return (
          <div key={item.key} data-index={item.index} ref={virtualizer.measureElement} style={VIRTUAL_ROW_STYLE}>
            <ThinkingRow />
          </div>
        );
      })}
    </div>
  );
}

export default function MessageList({
  messages,
  ariaLabel = i18n('chat.messageListAriaLabel', 'Chat messages'),
  failedStatusLabel = i18n('chat.messageFailed', 'Failed'),
  thinking = false,
  onAction,
  footer,
  footerKey,
  renderAfterMessage,
}: MessageListProps) {
  const { isMessageHidden } = useChatScreenVisibility();
  const containerRef = useRef<HTMLDivElement | null>(null);
  // Child layout effects run before the parent scroll-element ref attaches.
  // Publish the node through state so the virtualizer can attach its scroll
  // listener and measurement observers immediately after that commit.
  const [scrollElement, setScrollElement] = useState<HTMLDivElement | null>(null);
  const attachContainer = useCallback((node: HTMLDivElement | null) => {
    containerRef.current = node;
    setScrollElement(node);
  }, []);
  const scrollbarRef = useRef<MessageListScrollbarHandle>(null);
  const shouldScrollRef = useRef(true);

  const displayMessages = useMemo(
    () => messages.filter(message => !isMessageHidden(message) && hasVisibleMessageContent(message)).slice(-MAX_DISPLAY_MESSAGES),
    [messages, isMessageHidden],
  );

  const exposureAnchorIds = useMemo(
    () => getScreenObservationAnchorIds(displayMessages, messages),
    [displayMessages, messages],
  );

  const observedMessageKey = useMemo(
    () => displayMessages.map(message => message.id).join('|'),
    [displayMessages],
  );
  const hasRows = displayMessages.length > 0 || thinking || Boolean(footer);

  useEffect(() => {
    if (displayMessages.length === 0) shouldScrollRef.current = true;
  }, [displayMessages.length]);

  // Always instant scroll: behavior:'smooth' is silently broken in our Electron
  // host (window.scrollTo / element.scrollTo with behavior:'smooth' is a no-op),
  // which left the chat stuck at scrollTop=0 on mount and after each new message.
  useLayoutEffect(() => {
    const container = containerRef.current;
    if (!container || !shouldScrollRef.current) return;
    scrollToBottom(container);
  }, [displayMessages, thinking, footerKey, scrollElement]);

  // TanStack can clamp the offset after its mount-time measurement. Re-apply
  // the host's raw scrollHeight contract once that adjustment has settled.
  useEffect(() => {
    const container = containerRef.current;
    if (!container || !shouldScrollRef.current) return;
    scrollToBottom(container);
  }, [displayMessages, thinking, footerKey, scrollElement]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const observer = new ResizeObserver(() => {
      if (shouldScrollRef.current) {
        container.scrollTop = Math.max(0, container.scrollHeight - container.clientHeight);
      }
      scrollbarRef.current?.update(false);
    });

    // 同时观察容器自身：galgame 模式开关 / 选项面板展开收起时
    // .message-list 的 clientHeight 会被外层压缩，没有这一条最后一条消息
    // 在面板长高的瞬间会被推出视口而不会自动跟着滚下来。
    observer.observe(container);
    const virtualRows = container.firstElementChild;
    if (virtualRows) {
      // Row measurement changes this inner height, which is the signal that
      // the tail moved even when no message prop changed.
      observer.observe(virtualRows);
    }

    return () => observer.disconnect();
  }, [observedMessageKey, footerKey, hasRows]);

  useEffect(() => {
    scrollbarRef.current?.update(false);
  }, [displayMessages]);

  const handleScroll = () => {
    const container = containerRef.current;
    if (!container) return;

    const isNearBottom =
      container.scrollHeight - container.scrollTop - container.clientHeight < 60;
    shouldScrollRef.current = isNearBottom;
    scrollbarRef.current?.reveal();
  };

  if (displayMessages.length === 0 && !thinking && !footer) {
    return (
      <div className="message-list-shell" data-neko-capture-mask="history">
        <div className="message-list" ref={containerRef} aria-label={ariaLabel}>
        </div>
        <MessageListScrollbar ref={scrollbarRef} containerRef={containerRef} />
      </div>
    );
  }

  return (
    <div className="message-list-shell" data-neko-capture-mask="history">
      <div className="message-list" ref={attachContainer} aria-label={ariaLabel} onScroll={handleScroll} style={{ padding: 0 }}>
        <VirtualMessageRows
          scrollElement={scrollElement}
          displayMessages={displayMessages}
          exposureAnchorIds={exposureAnchorIds}
          messages={messages}
          failedStatusLabel={failedStatusLabel}
          onAction={onAction}
          footer={footer}
          thinking={thinking}
          renderAfterMessage={renderAfterMessage}
        />
      </div>
      <MessageListScrollbar ref={scrollbarRef} containerRef={containerRef} />
    </div>
  );
}
