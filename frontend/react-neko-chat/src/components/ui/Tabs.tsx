import * as React from 'react';
import { Tabs as BaseTabs } from '@base-ui/react/tabs';
import { cn } from './utils';

export const TabsRoot = BaseTabs.Root;

export const TabsList = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseTabs.List>
>(function TabsList({ className, ...props }, ref) {
  return <BaseTabs.List {...props} ref={ref} className={cn('neko-ui-tabs__list', className)} />;
});

export const TabsTab = React.forwardRef<
  HTMLButtonElement,
  React.ComponentPropsWithoutRef<typeof BaseTabs.Tab>
>(function TabsTab({ className, ...props }, ref) {
  return <BaseTabs.Tab {...props} ref={ref} className={cn('neko-ui-tabs__tab', className)} />;
});

export const TabsPanel = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseTabs.Panel>
>(function TabsPanel({ className, ...props }, ref) {
  return <BaseTabs.Panel {...props} ref={ref} className={cn('neko-ui-tabs__panel', className)} />;
});

export interface TabItem {
  value: string | number;
  label: React.ReactNode;
  disabled?: boolean;
}

export interface TabsProps
  extends Omit<
    React.ComponentPropsWithoutRef<typeof BaseTabs.Root>,
    'children' | 'value' | 'defaultValue' | 'onValueChange'
  > {
  items: readonly TabItem[];
  value?: string | number;
  defaultValue?: string | number;
  onValueChange?: (value: string | number) => void;
  children?: React.ReactNode;
}

export function TabsConvenience({
  items,
  value,
  defaultValue,
  onValueChange,
  className,
  children,
  ...props
}: TabsProps) {
  return (
    <TabsRoot
      {...props}
      value={value}
      defaultValue={defaultValue}
      onValueChange={onValueChange}
      className={cn('neko-ui-tabs', className)}
    >
      <TabsList>
        {items.map(item => (
          <TabsTab key={item.value} value={item.value} disabled={item.disabled}>
            {item.label}
          </TabsTab>
        ))}
      </TabsList>
      {children ??
        items.map(item => (
          <TabsPanel key={item.value} value={item.value}>
            {item.label}
          </TabsPanel>
        ))}
    </TabsRoot>
  );
}

export const Tabs = Object.assign(TabsConvenience, {
  Root: TabsRoot,
  List: TabsList,
  Tab: TabsTab,
  Panel: TabsPanel,
});
