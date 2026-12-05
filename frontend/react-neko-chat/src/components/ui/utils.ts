import { clsx, type ClassValue } from 'clsx';

/** Merge conditional class names without pulling in Tailwind. */
export function cn(...inputs: ClassValue[]): string {
  return clsx(inputs);
}

export { cva } from 'class-variance-authority';
export type { VariantProps } from 'class-variance-authority';
