import * as React from 'react';
import { Dialog as BaseDialog } from '@base-ui/react/dialog';
import { X } from 'lucide-react';
import { cn } from './utils';
import { IconButton } from './Button';

type WithAsChild<P> = P & { asChild?: boolean };

export const DialogRoot = BaseDialog.Root;

export const DialogTrigger = React.forwardRef<
  HTMLButtonElement,
  WithAsChild<React.ComponentPropsWithoutRef<typeof BaseDialog.Trigger>>
>(function DialogTrigger({ asChild, children, ...props }, ref) {
  return (
    <BaseDialog.Trigger
      {...props}
      ref={ref}
      render={asChild ? (children as React.ReactElement) : undefined}
    >
      {children}
    </BaseDialog.Trigger>
  );
});

export const DialogPortal = BaseDialog.Portal;
export const DialogBackdrop = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseDialog.Backdrop>
>(function DialogBackdrop({ className, ...props }, ref) {
  return <BaseDialog.Backdrop {...props} ref={ref} className={cn('neko-ui-dialog__backdrop', className)} />;
});

export const DialogPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseDialog.Popup>
>(function DialogPopup({ className, ...props }, ref) {
  return <BaseDialog.Popup {...props} ref={ref} className={cn('neko-ui-dialog__popup', className)} />;
});

export const DialogTitle = React.forwardRef<
  HTMLHeadingElement,
  React.ComponentPropsWithoutRef<typeof BaseDialog.Title>
>(function DialogTitle({ className, ...props }, ref) {
  return <BaseDialog.Title {...props} ref={ref} className={cn('neko-ui-dialog__title', className)} />;
});

export const DialogDescription = React.forwardRef<
  HTMLParagraphElement,
  React.ComponentPropsWithoutRef<typeof BaseDialog.Description>
>(function DialogDescription({ className, ...props }, ref) {
  return (
    <BaseDialog.Description
      {...props}
      ref={ref}
      className={cn('neko-ui-dialog__description', className)}
    />
  );
});

export const DialogClose = React.forwardRef<
  HTMLButtonElement,
  WithAsChild<React.ComponentPropsWithoutRef<typeof BaseDialog.Close>>
>(function DialogClose({ asChild, children, className, ...props }, ref) {
  return (
    <BaseDialog.Close
      {...props}
      ref={ref}
      className={className}
      render={asChild ? (children as React.ReactElement) : undefined}
    >
      {children}
    </BaseDialog.Close>
  );
});

export interface DialogContentProps
  extends Omit<React.ComponentPropsWithoutRef<typeof BaseDialog.Popup>, 'title' | 'description'> {
  title?: React.ReactNode;
  description?: React.ReactNode;
  showClose?: boolean;
}

export function DialogContent({
  title,
  description,
  showClose = true,
  className,
  children,
  ...props
}: DialogContentProps) {
  return (
    <DialogPortal>
      <DialogBackdrop />
      <DialogPopup {...props} className={cn('neko-ui-dialog__content', className)}>
        {title ? <DialogTitle>{title}</DialogTitle> : null}
        {description ? <DialogDescription>{description}</DialogDescription> : null}
        {showClose ? (
          <DialogClose
            render={
              <IconButton
                label="Close dialog"
                size="icon"
                className="neko-ui-dialog__close"
                icon={<X aria-hidden="true" />}
              />
            }
          />
        ) : null}
        {children}
      </DialogPopup>
    </DialogPortal>
  );
}

export const Dialog = {
  Root: DialogRoot,
  Trigger: DialogTrigger,
  Portal: DialogPortal,
  Backdrop: DialogBackdrop,
  Popup: DialogPopup,
  Title: DialogTitle,
  Description: DialogDescription,
  Close: DialogClose,
  Content: DialogContent,
};
