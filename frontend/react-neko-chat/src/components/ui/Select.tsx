import * as React from 'react';
import { Select as BaseSelect } from '@base-ui/react/select';
import { Check, ChevronDown } from 'lucide-react';
import { cn } from './utils';

export const SelectRoot = BaseSelect.Root;

export const SelectTrigger = React.forwardRef<
  HTMLButtonElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.Trigger>
>(function SelectTrigger({ className, children, ...props }, ref) {
  return (
    <BaseSelect.Trigger {...props} ref={ref} className={cn('neko-ui-select__trigger', className)}>
      {children}
      <ChevronDown aria-hidden="true" className="neko-ui-select__chevron" data-slot="select-icon" />
    </BaseSelect.Trigger>
  );
});

export const SelectValue = React.forwardRef<
  HTMLSpanElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.Value>
>(function SelectValue({ className, ...props }, ref) {
  return <BaseSelect.Value {...props} ref={ref} className={cn('neko-ui-select__value', className)} />;
});

export const SelectPortal = BaseSelect.Portal;

export const SelectPositioner = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.Positioner>
>(function SelectPositioner({ className, sideOffset = 6, ...props }, ref) {
  return (
    <BaseSelect.Positioner
      {...props}
      ref={ref}
      sideOffset={sideOffset}
      className={cn('neko-ui-select__positioner', className)}
    />
  );
});

export const SelectPopup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.Popup>
>(function SelectPopup({ className, ...props }, ref) {
  return <BaseSelect.Popup {...props} ref={ref} className={cn('neko-ui-select__popup', className)} />;
});

export const SelectList = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.List>
>(function SelectList({ className, ...props }, ref) {
  return <BaseSelect.List {...props} ref={ref} className={cn('neko-ui-select__list', className)} />;
});

export const SelectOption = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.Item>
>(function SelectOption({ className, children, ...props }, ref) {
  return (
    <BaseSelect.Item {...props} ref={ref} className={cn('neko-ui-select__option', className)}>
      <span data-slot="select-item-text">{children}</span>
      <BaseSelect.ItemIndicator className="neko-ui-select__indicator" data-slot="select-item-indicator">
        <Check aria-hidden="true" />
      </BaseSelect.ItemIndicator>
    </BaseSelect.Item>
  );
});

export const SelectGroup = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.Group>
>(function SelectGroup({ className, ...props }, ref) {
  return <BaseSelect.Group {...props} ref={ref} className={cn('neko-ui-select__group', className)} />;
});

export const SelectGroupLabel = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.GroupLabel>
>(function SelectGroupLabel({ className, ...props }, ref) {
  return (
    <BaseSelect.GroupLabel
      {...props}
      ref={ref}
      className={cn('neko-ui-select__group-label', className)}
    />
  );
});

export const SelectSeparator = React.forwardRef<
  HTMLDivElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.Separator>
>(function SelectSeparator({ className, ...props }, ref) {
  return (
    <BaseSelect.Separator
      {...props}
      ref={ref}
      className={cn('neko-ui-select__separator', className)}
    />
  );
});

export const SelectIcon = React.forwardRef<
  HTMLSpanElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.Icon>
>(function SelectIcon({ className, ...props }, ref) {
  return <BaseSelect.Icon {...props} ref={ref} className={cn('neko-ui-select__icon', className)} />;
});

export const SelectItemIndicator = React.forwardRef<
  HTMLSpanElement,
  React.ComponentPropsWithoutRef<typeof BaseSelect.ItemIndicator>
>(function SelectItemIndicator({ className, ...props }, ref) {
  return (
    <BaseSelect.ItemIndicator
      {...props}
      ref={ref}
      className={cn('neko-ui-select__indicator', className)}
    />
  );
});

export const SelectScrollUpArrow = BaseSelect.ScrollUpArrow;
export const SelectScrollDownArrow = BaseSelect.ScrollDownArrow;

export interface SelectOptionItem<Value extends string | number = string> {
  value: Value;
  label: React.ReactNode;
  disabled?: boolean;
}

export interface SelectProps<Value extends string | number = string>
  extends Omit<
    React.ComponentPropsWithoutRef<typeof BaseSelect.Root<Value, false>>,
    'children' | 'items' | 'value' | 'defaultValue' | 'onValueChange'
  > {
  options: readonly SelectOptionItem<Value>[];
  value?: Value | null;
  defaultValue?: Value | null;
  onValueChange?: (value: Value | null) => void;
  placeholder?: React.ReactNode;
  invalid?: boolean;
  className?: string;
  'aria-label'?: string;
  'aria-labelledby'?: string;
}

export function SelectConvenience<Value extends string | number = string>({
  options,
  value,
  defaultValue,
  onValueChange,
  placeholder = 'Select an option',
  invalid,
  className,
  'aria-label': ariaLabel,
  'aria-labelledby': ariaLabelledBy,
  ...props
}: SelectProps<Value>) {
  return (
    <SelectRoot
      {...props}
      items={options}
      value={value}
      defaultValue={defaultValue}
      onValueChange={onValueChange}
    >
      <SelectTrigger
        className={className}
        aria-label={ariaLabel}
        aria-labelledby={ariaLabelledBy}
        aria-invalid={invalid || undefined}
        data-invalid={invalid ? 'true' : undefined}
      >
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectPortal>
        <SelectPositioner>
          <SelectPopup>
            <SelectList>
              {options.map(option => (
                <SelectOption key={option.value} value={option.value} disabled={option.disabled}>
                  {option.label}
                </SelectOption>
              ))}
            </SelectList>
          </SelectPopup>
        </SelectPositioner>
      </SelectPortal>
    </SelectRoot>
  );
}

export const Select = Object.assign(SelectConvenience, {
  Root: SelectRoot,
  Trigger: SelectTrigger,
  Value: SelectValue,
  Portal: SelectPortal,
  Positioner: SelectPositioner,
  Popup: SelectPopup,
  List: SelectList,
  Option: SelectOption,
  Group: SelectGroup,
  GroupLabel: SelectGroupLabel,
  Separator: SelectSeparator,
  Icon: SelectIcon,
  ItemIndicator: SelectItemIndicator,
  ScrollUpArrow: SelectScrollUpArrow,
  ScrollDownArrow: SelectScrollDownArrow,
});
