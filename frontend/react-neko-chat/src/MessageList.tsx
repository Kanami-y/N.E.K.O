import { useChatScreenVisibility } from './ChatScreenVisibility';
import {
  Fragment,
  forwardRef,
  useCallback,
  useEffect,
  useImperativeHandle,
  useMemo,
  useRef,
  useState,
  type ReactNode,
  type RefObject,
} from 'react';
import MessageBubble from './MessageBubble';
import ScreenObservationExposure, { getScreenObservationAnchorIds } from './ScreenObservationExposure';
import ThinkingDots from './ThinkingDots';
import { i18n } from './i18n';
import { hasVisibleMessageContent, type ChatMessage, type MessageAction } from './message-schema';

const MAX_DISPLAY_MESSAGES = 50;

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
  const containerRef = useRef<HTMLDivElement>(null);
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

  useEffect(() => {
    if (displayMessages.length === 0) shouldScrollRef.current = true;
  }, [displayMessages.length]);

  // Always instant scroll: behavior:'smooth' is silently broken in our Electron
  // host (window.scrollTo / element.scrollTo with behavior:'smooth' is a no-op),
  // which left the chat stuck at scrollTop=0 on mount and after each new message.
  useEffect(() => {
    const container = containerRef.current;
    if (!container || !shouldScrollRef.current) return;
    container.scrollTop = container.scrollHeight;
  }, [displayMessages, thinking, footerKey]);

  useEffect(() => {
    const container = containerRef.current;
    if (!container) return;

    const observer = new ResizeObserver(() => {
      if (shouldScrollRef.current) {
        container.scrollTop = container.scrollHeight;
      }
      scrollbarRef.current?.update(false);
    });

    // 同时观察容器自身：galgame 模式开关 / 选项面板展开收起时
    // .message-list 的 clientHeight 会被外层压缩，没有这一条最后一条消息
    // 在面板长高的瞬间会被推出视口而不会自动跟着滚下来。
    observer.observe(container);
    for (const child of container.children) {
      observer.observe(child);
    }

    return () => observer.disconnect();
  }, [observedMessageKey, footerKey]);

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
      <div className="message-list" ref={containerRef} aria-label={ariaLabel} onScroll={handleScroll}>
        {displayMessages.map((message, index) => (
          <Fragment key={message.id}>
            <MessageBubble
              message={message}
              isGroupedWithPrevious={shouldGroupWithPrevious(message, displayMessages[index - 1])}
              failedStatusLabel={failedStatusLabel}
              onAction={onAction}
              animate={index >= displayMessages.length - 3}
              exposure={exposureAnchorIds.has(message.id)
                ? <ScreenObservationExposure messages={messages} turnId={message.turnId} onAction={onAction} />
                : undefined}
            />
            {renderAfterMessage?.(message)}
          </Fragment>
        ))}
        {footer}
        {thinking ? (
          <article className="message-row message-row-assistant focus-thinking-row" data-focus-thinking="true">
            <div className="avatar avatar-placeholder" aria-hidden="true" />
            <div className="message-stack">
              <div className="message-bubble message-bubble-assistant focus-thinking-bubble">
                <ThinkingDots />
              </div>
            </div>
          </article>
        ) : null}
      </div>
      <MessageListScrollbar ref={scrollbarRef} containerRef={containerRef} />
    </div>
  );
}
