import * as React from 'react';

export interface TooltipProps {
  children: React.ReactElement;
  content: string;
  side?: 'top' | 'bottom' | 'left' | 'right';
  disabled?: boolean;
}

/**
 * Production tooltips reuse the host's existing tooltip layer. Keeping this
 * wrapper free of Base UI imports prevents the controlled tooltip primitive
 * from being pulled into the chat bundle when only uncontrolled hints are used.
 */
export function Tooltip({ children, content, side = 'top', disabled }: TooltipProps) {
  return React.cloneElement(children as React.ReactElement<Record<string, unknown>>, {
    'data-neko-tooltip': disabled ? undefined : content,
    'data-neko-tooltip-placement': side === 'left' || side === 'right' ? undefined : side,
  } as Record<string, unknown>);
}
