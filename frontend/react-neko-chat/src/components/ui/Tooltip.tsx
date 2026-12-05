import * as React from 'react';
import { Tooltip as BaseTooltip } from '@base-ui/react/tooltip';
import { cn } from './utils';

export const TooltipProvider = BaseTooltip.Provider;

export const TooltipRoot = BaseTooltip.Root;

type TriggerProps = React.ComponentPropsWithoutRef<typeof BaseTooltip.Trigger> & {
  asChild?: boolean;
};

export const TooltipTrigger = React.forwardRef<HTMLButtonElement, TriggerProps>(
  function TooltipTrigger({ asChild, children, ...props }, ref) {
    return (
      <BaseTooltip.Trigger
        {...props}
        ref={ref}
        render={asChild ? (children as React.ReactElement) : undefined}
      >
        {children}
      </BaseTooltip.Trigger>
    );
  },
);

export const TooltipPortal = BaseTooltip.Portal;

export const TooltipPositioner = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseTooltip.Positioner>
>(function TooltipPositioner({ className, sideOffset = 8, ...props }, ref) {
  return (
    <BaseTooltip.Positioner
      {...props}
      ref={ref}
      sideOffset={sideOffset}
      className={cn('neko-ui-tooltip__positioner', className)}
    />
  );
});

export const TooltipPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseTooltip.Popup>
>(function TooltipPopup({ className, ...props }, ref) {
  return (
    <BaseTooltip.Popup {...props} ref={ref} className={cn('neko-ui-tooltip__popup', className)} />
  );
});

export const TooltipArrow = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseTooltip.Arrow>
>(function TooltipArrow({ className, ...props }, ref) {
  return (
    <BaseTooltip.Arrow {...props} ref={ref} className={cn('neko-ui-tooltip__arrow', className)} />
  );
});

export interface TooltipProps {
  children: React.ReactElement;
  content: string;
  side?: 'top' | 'bottom' | 'left' | 'right';
  align?: 'start' | 'center' | 'end';
  sideOffset?: number;
  delay?: number;
  closeDelay?: number;
  disabled?: boolean;
  open?: boolean;
  defaultOpen?: boolean;
  onOpenChange?: (open: boolean, eventDetails: BaseTooltip.Root.ChangeEventDetails) => void;
}

/**
 * Uncontrolled tooltips delegate to the app's existing NekoTooltipLayer so the
 * two systems never render duplicate bubbles. Controlled tooltips use Base UI.
 */
export function TooltipConvenience({
  children,
  content,
  side = 'top',
  align = 'center',
  sideOffset = 8,
  delay,
  closeDelay,
  disabled,
  open,
  defaultOpen,
  onOpenChange,
}: TooltipProps) {
  const controlled = open !== undefined || defaultOpen !== undefined || onOpenChange !== undefined;

  if (!controlled) {
    return React.cloneElement(children as React.ReactElement<Record<string, unknown>>, {
      'data-neko-tooltip': disabled ? undefined : content,
      'data-neko-tooltip-placement': side === 'left' || side === 'right' ? undefined : side,
    } as Record<string, unknown>);
  }

  return (
    <TooltipProvider delay={delay} closeDelay={closeDelay}>
      <TooltipRoot open={open} defaultOpen={defaultOpen} onOpenChange={onOpenChange} disabled={disabled}>
        <TooltipTrigger render={children} />
        <TooltipPortal>
          <TooltipPositioner side={side} align={align} sideOffset={sideOffset}>
            <TooltipPopup>
              {content}
              <TooltipArrow />
            </TooltipPopup>
          </TooltipPositioner>
        </TooltipPortal>
      </TooltipRoot>
    </TooltipProvider>
  );
}

export const Tooltip = Object.assign(TooltipConvenience, {
  Provider: TooltipProvider,
  Root: TooltipRoot,
  Trigger: TooltipTrigger,
  Portal: TooltipPortal,
  Positioner: TooltipPositioner,
  Popup: TooltipPopup,
  Arrow: TooltipArrow,
});
