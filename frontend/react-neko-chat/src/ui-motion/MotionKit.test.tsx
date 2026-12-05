import { fireEvent, render, screen } from '@testing-library/react';
import { createRef } from 'react';
import { MotionConfig } from 'motion/react';
import { AnimatedCounter, GlowCard, MagneticButton, MotionReveal, ShimmerText } from './MotionKit';

describe('MotionKit', () => {
  it('preserves the caller root and disables the reveal under reduced motion', () => {
    const { container } = render(
      <MotionConfig reducedMotion="always">
        <MotionReveal as="section"><p>Reduced reveal</p></MotionReveal>
      </MotionConfig>,
    );
    const section = container.querySelector('section');
    expect(section).toHaveTextContent('Reduced reveal');
    expect(section).toHaveAttribute('data-motion-reveal', 'static');
  });

  it('returns a plain element with no motion wrapper when animation is disabled', () => {
    const { container } = render(
      <MotionReveal as="section" animate={false} className="plain-reveal">
        <span>Static reveal</span>
      </MotionReveal>,
    );
    const section = container.querySelector('section');
    expect(section).toHaveAttribute('data-motion-reveal', 'static');
    expect(section).not.toHaveAttribute('style');
    expect(section?.innerHTML).toBe('<span>Static reveal</span>');
  });

  it('gates shimmer, magnetic movement, and counter animation under reduced motion', () => {
    render(
      <MotionConfig reducedMotion="always">
        <ShimmerText>Loading</ShimmerText>
        <MagneticButton type="button">Magnetic</MagneticButton>
        <AnimatedCounter value={3} />
      </MotionConfig>,
    );
    expect(screen.getByText('Loading')).toHaveAttribute('data-motion-shimmer', 'static');
    expect(screen.getByRole('button', { name: 'Magnetic' })).toHaveAttribute('data-motion-magnetic', 'static');
    expect(screen.getByText('3')).toHaveAttribute('data-motion-counter', 'static');
  });

  it('moves the glass highlight with the pointer and resets it on leave', () => {
    const ref = createRef<HTMLDivElement>();
    render(
      <MotionConfig reducedMotion="never">
        <GlowCard ref={ref} data-testid="glow-card">Glass content</GlowCard>
      </MotionConfig>,
    );
    const card = screen.getByTestId('glow-card');
    expect(ref.current).toBe(card);
    expect(card).toHaveAttribute('data-motion-glow', 'pointer');
    expect(card.querySelector('[data-glow-card-overlay="true"]')).toHaveStyle({ pointerEvents: 'none' });
    vi.spyOn(card, 'getBoundingClientRect').mockReturnValue({
      left: 10, top: 20, width: 200, height: 100, right: 210, bottom: 120, x: 10, y: 20, toJSON: () => ({}),
    });

    fireEvent.pointerMove(card, { pointerType: 'mouse', clientX: 110, clientY: 70 });
    expect(card.style.getPropertyValue('--glow-x')).toBe('50.00%');
    expect(card.style.getPropertyValue('--glow-y')).toBe('50.00%');

    fireEvent.pointerMove(card, { pointerType: 'mouse', clientX: 210, clientY: 120 });
    expect(card.style.getPropertyValue('--glow-x')).toBe('100.00%');
    expect(card.style.getPropertyValue('--glow-y')).toBe('100.00%');

    fireEvent.pointerLeave(card);
    expect(card.style.getPropertyValue('--glow-x')).toBe('50%');
    expect(card.style.getPropertyValue('--glow-y')).toBe('50%');
  });

  it('does not move the glass highlight under reduced motion', () => {
    render(
      <MotionConfig reducedMotion="always">
        <GlowCard data-testid="reduced-glow">Static glass</GlowCard>
      </MotionConfig>,
    );
    const card = screen.getByTestId('reduced-glow');
    expect(card).toHaveAttribute('data-motion-glow', 'static');
    fireEvent.pointerMove(card, { pointerType: 'mouse', clientX: 210, clientY: 120 });
    expect(card.style.getPropertyValue('--glow-x')).toBe('50%');
    expect(card.style.getPropertyValue('--glow-y')).toBe('50%');
  });
});
