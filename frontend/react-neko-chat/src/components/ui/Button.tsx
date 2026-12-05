import * as React from 'react';
import { useRender } from '@base-ui/react/use-render';
import { LoaderCircle } from 'lucide-react';
import { cva, cn, type VariantProps } from './utils';

export const buttonVariants = cva('neko-ui-button', {
  variants: {
    variant: {
      primary: 'neko-ui-button--primary',
      secondary: 'neko-ui-button--secondary',
      ghost: 'neko-ui-button--ghost',
      danger: 'neko-ui-button--danger',
      glass: 'neko-ui-button--glass',
    },
    size: {
      sm: 'neko-ui-button--sm',
      md: 'neko-ui-button--md',
      lg: 'neko-ui-button--lg',
      icon: 'neko-ui-button--icon',
    },
  },
  defaultVariants: { variant: 'secondary', size: 'md' },
});

export type ButtonVariantProps = VariantProps<typeof buttonVariants>;

export interface ButtonProps
  extends React.ButtonHTMLAttributes<HTMLButtonElement>,
    ButtonVariantProps {
  loading?: boolean;
  asChild?: boolean;
}

export const Button = React.forwardRef<HTMLButtonElement, ButtonProps>(
  function Button(
    {
      className,
      variant,
      size,
      loading = false,
      asChild = false,
      disabled,
      children,
      type,
      ...props
    },
    ref,
  ) {
    const render = useRender({
      defaultTagName: 'button',
      render: asChild ? (children as React.ReactElement) : undefined,
      props: {
        ...props,
        ref,
        className: cn(buttonVariants({ variant, size }), className),
        type: asChild ? undefined : type ?? 'button',
        disabled: disabled || loading,
        'aria-busy': loading || undefined,
        'data-loading': loading ? 'true' : undefined,
        children,
      },
    });

    return render;
  },
);

export interface IconButtonProps extends Omit<ButtonProps, 'children'> {
  icon: React.ReactNode;
  /** Accessible name; also used as the native title. */
  label: string;
}

export const IconButton = React.forwardRef<HTMLButtonElement, IconButtonProps>(
  function IconButton(
    {
      icon,
      label,
      className,
      size = 'md',
      variant = 'ghost',
      loading = false,
      asChild = false,
      disabled,
      type,
      ...props
    },
    ref,
  ) {
    const content = loading ? (
      <LoaderCircle aria-hidden="true" data-slot="spinner" />
    ) : icon;
    const render = useRender({
      defaultTagName: 'button',
      render: asChild ? (content as React.ReactElement) : undefined,
      props: {
        ...props,
        ref,
        className: cn(buttonVariants({ variant, size }), className),
        'aria-label': label,
        title: label,
        type: asChild ? undefined : type ?? 'button',
        disabled: disabled || loading,
        'aria-busy': loading || undefined,
        'data-loading': loading ? 'true' : undefined,
        children: asChild ? undefined : content,
      },
    });

    return render;
  },
);
