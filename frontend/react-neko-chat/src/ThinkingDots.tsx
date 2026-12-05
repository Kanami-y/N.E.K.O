import { i18n } from './i18n';
import { motion, useReducedMotionConfig } from 'motion/react';

/**
 * Animated "…" thinking indicator shown at the tail of the chat history while a
 * Focus (凝神) turn is thinking-on but hasn't emitted visible content yet. Three
 * dots cycle one → two → three and back. Motion animates only the three dots
 * without re-rendering the list; degrades to a static row under reduced motion.
 */
export default function ThinkingDots({ label }: { label?: string }) {
  const reduceMotion = useReducedMotionConfig();
  return (
    <span
      className="focus-thinking-dots"
      role="status"
      aria-label={label ?? i18n('chat.focusThinking', '正在思考')}
    >
      {[0, 1, 2].map(index => (
        <motion.span
          key={index}
          className="focus-thinking-dot"
          aria-hidden="true"
          style={{ animation: 'none' }}
          initial={reduceMotion ? false : { y: 0, opacity: 0.35 }}
          animate={reduceMotion ? undefined : { y: [0, -3], opacity: [0.35, 1] }}
          transition={reduceMotion ? undefined : { type: 'spring', stiffness: 420, damping: 14, mass: 0.5, delay: index * 0.18, repeat: Infinity, repeatType: 'reverse' }}
        />
      ))}
    </span>
  );
}
