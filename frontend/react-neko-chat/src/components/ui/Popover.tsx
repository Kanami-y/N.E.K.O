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

export const PopoverTitle = React.forwardRef<
  HTMLHeadingElement,
  React.ComponentPropsWithoutRef<typeof BasePopover.Title>
>(function PopoverTitle({ className, ...props }, ref) {
  return <BasePopover.Title {...props} ref={ref} className={cn('neko-ui-popover__title', className)} />;
});

export const PopoverDescription = React.forwardRef<
  HTMLParagraphElement,
  React.ComponentPropsWithoutRef<typeof BasePopover.Description>
>(function PopoverDescription({ className, ...props }, ref) {
  return (
    <BasePopover.Description
      {...props}
      ref={ref}
      className={cn('neko-ui-popover__description', className)}
    />
  );
});

export const PopoverClose = React.forwardRef<
  HTMLButtonElement,
  WithAsChild<React.ComponentPropsWithoutRef<typeof BasePopover.Close>>
>(function PopoverClose({ asChild, children, className, ...props }, ref) {
  return (
    <BasePopover.Close
      {...props}
      ref={ref}
      className={className}
      render={asChild ? (children as React.ReactElement) : undefined}
    >
      {children}
    </BasePopover.Close>
  );
});

export interface PopoverContentProps
  extends Omit<React.ComponentPropsWithoutRef<typeof BasePopover.Popup>, 'title' | 'description'> {
  title?: React.ReactNode;
  description?: React.ReactNode;
  side?: React.ComponentPropsWithoutRef<typeof BasePopover.Positioner>['side'];
  align?: React.ComponentPropsWithoutRef<typeof BasePopover.Positioner>['align'];
  sideOffset?: number;
  showClose?: boolean;
}

export function PopoverContent({
  title,
  description,
  side = 'bottom',
  align = 'center',
  sideOffset = 8,
  showClose = true,
  className,
  children,
  ...props
}: PopoverContentProps) {
  return (
    <PopoverPortal>
      <PopoverPositioner side={side} align={align} sideOffset={sideOffset}>
        <PopoverPopup {...props} className={cn('neko-ui-popover__content', className)}>
          {title ? <PopoverTitle>{title}</PopoverTitle> : null}
          {description ? <PopoverDescription>{description}</PopoverDescription> : null}
          {showClose ? <PopoverClose className="neko-ui-popover__close">Close</PopoverClose> : null}
          {children}
        </PopoverPopup>
      </PopoverPositioner>
    </PopoverPortal>
  );
}

export const Popover = {
  Root: PopoverRoot,
  Trigger: PopoverTrigger,
  Portal: PopoverPortal,
  Positioner: PopoverPositioner,
  Popup: PopoverPopup,
  Title: PopoverTitle,
  Description: PopoverDescription,
  Close: PopoverClose,
  Content: PopoverContent,
};
