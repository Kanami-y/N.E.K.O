import * as React from 'react';
import { cva, cn, type VariantProps } from './utils';

const inputVariants = cva('neko-ui-input', {
  variants: {
    size: {
      sm: 'neko-ui-input--sm',
      md: 'neko-ui-input--md',
      lg: 'neko-ui-input--lg',
    },
    invalid: {
      true: 'neko-ui-input--invalid',
      false: '',
    },
  },
  defaultVariants: { size: 'md', invalid: false },
});

export type InputVariantProps = VariantProps<typeof inputVariants>;

export interface InputProps
  extends Omit<React.InputHTMLAttributes<HTMLInputElement>, 'size'>,
    InputVariantProps {}

export const Input = React.forwardRef<HTMLInputElement, InputProps>(
  function Input({ className, size, invalid, ...props }, ref) {
    return (
      <input
        {...props}
        ref={ref}
        className={cn(inputVariants({ size, invalid }), className)}
        aria-invalid={invalid || undefined}
        data-invalid={invalid ? 'true' : undefined}
      />
    );
  },
);

export interface TextareaProps
  extends Omit<React.TextareaHTMLAttributes<HTMLTextAreaElement>, 'size'>,
    InputVariantProps {}

export const Textarea = React.forwardRef<HTMLTextAreaElement, TextareaProps>(
  function Textarea({ className, size, invalid, ...props }, ref) {
    return (
      <textarea
        {...props}
        ref={ref}
        className={cn(inputVariants({ size, invalid }), 'neko-ui-textarea', className)}
        aria-invalid={invalid || undefined}
        data-invalid={invalid ? 'true' : undefined}
      />
    );
  },
);
