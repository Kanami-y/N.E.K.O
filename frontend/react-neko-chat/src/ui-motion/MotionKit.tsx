import {
  animate as animateElement,
  motion,
  useMotionValue,
  useReducedMotionConfig,
  useSpring,
  type HTMLMotionProps,
} from 'motion/react';
import {
  createElement,
  forwardRef,
  useLayoutEffect,
  useRef,
  type ComponentProps,
  type CSSProperties,
  type ElementType,
  type HTMLAttributes,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from 'react';

const REVEAL_EASE = [0.22, 1, 0.36, 1] as const;

/** Imperative entrance for long-lived nodes whose animation window can change. */
export function useMotionEntrance(enabled: boolean) {
  const ref = useRef<HTMLElement | null>(null);
  const reduceMotion = useReducedMotionConfig();
  useLayoutEffect(() => {
    const node = ref.current;
    if (!node) return;
    if (!enabled || reduceMotion) {
      node.style.removeProperty('opacity');
      node.style.removeProperty('transform');
      return;
    }
    const controls = animateElement(node, { opacity: [0, 1], y: [10, 0] }, { duration: 0.28, ease: REVEAL_EASE });
    return () => {
      controls.stop();
      node.style.removeProperty('opacity');
      node.style.removeProperty('transform');
    };
  }, [enabled, reduceMotion]);
  return { ref, active: enabled && !reduceMotion };
}

type MotionRevealProps = Omit<HTMLAttributes<HTMLElement>, 'children'> & {
  children: ReactNode;
  as?: 'div' | 'section' | 'article';
  animate?: boolean;
  delay?: number;
  y?: number;
  duration?: number;
};

/** Lightweight fade/translate entrance that keeps the caller's root element. */
export function MotionReveal({
  children,
  as = 'div',
  animate = true,
  delay = 0,
  y = 10,
  duration = 0.28,
  className,
  style,
  ...rest
}: MotionRevealProps) {
  const reduceMotion = useReducedMotionConfig();
  const enabled = animate && !reduceMotion;
  if (!enabled) {
    return createElement(as, {
      ...rest,
      className,
      style,
      'data-motion-reveal': 'static',
    }, children);
  }
  const Tag: ElementType = as === 'section' ? motion.section : as === 'article' ? motion.article : motion.div;
  const props: Record<string, unknown> = {
    ...rest,
    className,
    style,
    'data-motion-reveal': 'active',
    initial: { opacity: 0, y },
    animate: { opacity: 1, y: 0 },
    transition: { duration, delay, ease: REVEAL_EASE },
  };
  return createElement(Tag, props, children);
}

type ShimmerTextProps = Omit<HTMLMotionProps<'span'>, 'children'> & {
  children: ReactNode;
  duration?: number;
};

/** Slow glass highlight sweep for short waiting/status labels. */
export function ShimmerText({
  children,
  className,
  style,
  duration = 2.8,
  ...rest
}: ShimmerTextProps) {
  const reduceMotion = useReducedMotionConfig();
  return (
    <motion.span
      {...rest}
      className={className}
      data-motion-shimmer={reduceMotion ? 'static' : 'active'}
      style={{
        backgroundImage: 'linear-gradient(100deg, var(--text-secondary, #69768b) 0%, var(--nts-glass-highlight, #e8f4ff) 48%, var(--text-secondary, #69768b) 56%, var(--text-secondary, #69768b) 100%)',
        backgroundSize: '220% 100%',
        backgroundPosition: '200% 50%',
        backgroundClip: 'text',
        WebkitBackgroundClip: 'text',
        color: 'transparent',
        ...style,
      }}
      animate={reduceMotion ? undefined : { backgroundPosition: ['200% 50%', '-200% 50%'] }}
      transition={reduceMotion ? undefined : { duration, repeat: Infinity, ease: 'linear' }}
    >
      {children}
    </motion.span>
  );
}

type GlowCardStyle = CSSProperties & {
  '--glow-x'?: string;
  '--glow-y'?: string;
};

type GlowCardProps = HTMLAttributes<HTMLDivElement> & {
  children: ReactNode;
};

/** Pointer-following glass highlight; the overlay never captures input. */
export const GlowCard = forwardRef<HTMLDivElement, GlowCardProps>(function GlowCard(
  { children, className, style, onPointerMove, onPointerLeave, ...rest },
  ref,
) {
  const reduceMotion = useReducedMotionConfig();
  const setRef = (node: HTMLDivElement | null) => {
    if (typeof ref === 'function') ref(node);
    else if (ref) ref.current = node;
  };
  const handlePointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    onPointerMove?.(event);
    if (reduceMotion || event.pointerType === 'touch') return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    const x = Math.min(100, Math.max(0, ((event.clientX - rect.left) / rect.width) * 100));
    const y = Math.min(100, Math.max(0, ((event.clientY - rect.top) / rect.height) * 100));
    event.currentTarget.style.setProperty('--glow-x', `${x.toFixed(2)}%`);
    event.currentTarget.style.setProperty('--glow-y', `${y.toFixed(2)}%`);
  };
  const handlePointerLeave = (event: ReactPointerEvent<HTMLDivElement>) => {
    event.currentTarget.style.setProperty('--glow-x', '50%');
    event.currentTarget.style.setProperty('--glow-y', '50%');
    onPointerLeave?.(event);
  };
  return (
    <div
      {...rest}
      ref={setRef}
      className={className}
      data-motion-glow={reduceMotion ? 'static' : 'pointer'}
      style={{
        position: 'relative',
        isolation: 'isolate',
        backdropFilter: 'saturate(1.14)',
        WebkitBackdropFilter: 'saturate(1.14)',
        '--glow-x': '50%',
        '--glow-y': '50%',
        ...style,
      } as GlowCardStyle}
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
    >
      <span
        aria-hidden="true"
        data-glow-card-overlay="true"
        style={{
          position: 'absolute',
          inset: 0,
          zIndex: -1,
          borderRadius: 'inherit',
          pointerEvents: 'none',
          background: 'radial-gradient(circle at var(--glow-x, 50%) var(--glow-y, 50%), var(--nts-glass-highlight, rgba(255, 255, 255, 0.78)), transparent 58%)',
          boxShadow: 'inset 0 0 0 1px var(--nts-glass-rim, rgba(255, 255, 255, 0.34))',
          opacity: 0.3,
        }}
      />
      {children}
    </div>
  );
});

type MagneticButtonProps = ComponentProps<typeof motion.button> & {
  strength?: number;
};

/** Small pointer-following button lift; motion values avoid React re-renders. */
export function MagneticButton({
  strength = 4,
  style,
  onPointerMove,
  onPointerLeave,
  disabled,
  ...rest
}: MagneticButtonProps) {
  const reduceMotion = useReducedMotionConfig();
  const x = useMotionValue(0);
  const y = useMotionValue(0);
  const springX = useSpring(x, { stiffness: 240, damping: 22, mass: 0.35 });
  const springY = useSpring(y, { stiffness: 240, damping: 22, mass: 0.35 });
  const handlePointerMove = (event: ReactPointerEvent<HTMLButtonElement>) => {
    onPointerMove?.(event);
    if (reduceMotion || disabled || event.pointerType === 'touch') return;
    const rect = event.currentTarget.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return;
    x.set(((event.clientX - rect.left) / rect.width - 0.5) * strength * 2);
    y.set(((event.clientY - rect.top) / rect.height - 0.5) * strength * 2);
  };
  const handlePointerLeave = (event: ReactPointerEvent<HTMLButtonElement>) => {
    x.set(0);
    y.set(0);
    onPointerLeave?.(event);
  };
  return (
    <motion.button
      {...rest}
      disabled={disabled}
      data-motion-magnetic={reduceMotion ? 'static' : 'active'}
      style={{ x: springX, y: springY, ...style }}
      onPointerMove={handlePointerMove}
      onPointerLeave={handlePointerLeave}
    />
  );
}

type AnimatedCounterProps = Omit<HTMLMotionProps<'span'>, 'children'> & {
  value: number;
  duration?: number;
  prefix?: string;
  suffix?: string;
};

/** Compact value transition used by short countdown labels. */
export function AnimatedCounter({
  value,
  duration = 0.22,
  prefix,
  suffix,
  className,
  style,
  ...rest
}: AnimatedCounterProps) {
  const reduceMotion = useReducedMotionConfig();
  return (
    <motion.span
      {...rest}
      key={value}
      className={className}
      data-motion-counter={reduceMotion ? 'static' : 'active'}
      style={style}
      initial={reduceMotion ? false : { opacity: 0.35, y: 3 }}
      animate={reduceMotion ? undefined : { opacity: 1, y: 0 }}
      transition={reduceMotion ? undefined : { duration, ease: 'easeOut' }}
    >
      {prefix}{value}{suffix}
    </motion.span>
  );
}
