import * as React from 'react';
import { Popover as BasePopover } from '@base-ui/react/popover';
import { cn } from './utils';

type WithAsChild<P> = P & { asChild?: boolean };

export const PopoverRoot = BasePopover.Root;

export const PopoverTrigger = React.forwardRef<
  HTMLButtonElement,
  WithAsChild<React.ComponentPropsWithoutRef<typeof BasePopover.Trigger>>
>(function PopoverTrigger({ asChild, children, ...props }, ref) {
  return (
    <BasePopover.Trigger
      {...props}
      ref={ref}
      render={asChild ? (children as React.ReactElement) : undefined}
    >
      {children}
    </BasePopover.Trigger>
  );
});

export const PopoverPortal = BasePopover.Portal;

export const PopoverPositioner = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BasePopover.Positioner>
>(function PopoverPositioner({ className, sideOffset = 8, ...props }, ref) {
  return (
    <BasePopover.Positioner
      {...props}
      ref={ref}
      sideOffset={sideOffset}
      className={cn('neko-ui-popover__positioner', className)}
    />
  );
});

export const PopoverPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BasePopover.Popup>
>(function PopoverPopup({ className, ...props }, ref) {
  return <BasePopover.Popup {...props} ref={ref} className={cn('neko-ui-popover__popup', className)} />;
});

export const Popover = {
  Root: PopoverRoot,
  Trigger: PopoverTrigger,
  Portal: PopoverPortal,
  Positioner: PopoverPositioner,
  Popup: PopoverPopup,
};
