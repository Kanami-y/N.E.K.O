import * as React from 'react';
import { Toast as BaseToast } from '@base-ui/react/toast';
import type { ToastManagerAddOptions } from '@base-ui/react/toast';
import { X } from 'lucide-react';
import { cn } from './utils';

export type ToastVariant = 'default' | 'success' | 'error' | 'info' | 'warning';

export interface ToastOptions extends ToastManagerAddOptions<Record<string, unknown>> {
  type?: ToastVariant;
}

const toastManager = BaseToast.createToastManager<Record<string, unknown>>();

/** Add a toast from anywhere after the Toaster is mounted. */
export function toast(options: ToastOptions): string {
  return toastManager.add(options);
}

export function useToast() {
  const manager = React.useContext(ToastManagerContext);
  if (!manager) {
    throw new Error('useToast must be used within <Toaster>.');
  }
  return manager;
}

type ToastManager = React.ComponentProps<typeof BaseToast.Provider>['toastManager'];
const ToastManagerContext = React.createContext<ToastManager | null>(null);

export interface ToasterProps {
  timeout?: number;
  limit?: number;
  className?: string;
}

export function Toaster({ timeout = 5000, limit = 3, className }: ToasterProps) {
  return (
    <ToastManagerContext.Provider value={toastManager}>
      <BaseToast.Provider toastManager={toastManager} timeout={timeout} limit={limit}>
        <ToastItems className={className} />
      </BaseToast.Provider>
    </ToastManagerContext.Provider>
  );
}

function ToastItems({ className }: { className?: string }) {
  const manager = BaseToast.useToastManager<Record<string, unknown>>();
  return (
    <BaseToast.Portal>
      <BaseToast.Viewport className={cn('neko-ui-toast__viewport', className)}>
        {manager.toasts.map(item => (
          <BaseToast.Root
            key={item.id}
            toast={item}
            className={cn('neko-ui-toast', `neko-ui-toast--${item.type ?? 'default'}`)}
          >
            <BaseToast.Content className="neko-ui-toast__content">
              {item.title ? (
                <BaseToast.Title className="neko-ui-toast__title">{item.title}</BaseToast.Title>
              ) : null}
              {item.description ? (
                <BaseToast.Description className="neko-ui-toast__description">
                  {item.description}
                </BaseToast.Description>
              ) : null}
              <BaseToast.Close aria-label="Dismiss notification" className="neko-ui-toast__close">
                <X aria-hidden="true" />
              </BaseToast.Close>
            </BaseToast.Content>
          </BaseToast.Root>
        ))}
      </BaseToast.Viewport>
    </BaseToast.Portal>
  );
}
