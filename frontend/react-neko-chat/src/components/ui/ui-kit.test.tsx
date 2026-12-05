import * as React from 'react';
import { describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import {
  Button,
  Dialog,
  IconButton,
  Input,
  Popover,
  Select,
  Tabs,
  Textarea,
  Toaster,
  Tooltip,
  toast,
} from './index';

afterEach(() => {
  cleanup();
});

describe('Button', () => {
  it('forwards native and data attributes and exposes variant classes', () => {
    render(
      <Button variant="primary" size="lg" data-testid="save" className="custom">
        Save
      </Button>,
    );
    const button = screen.getByTestId('save');
    expect(button).toHaveClass('neko-ui-button--primary', 'neko-ui-button--lg', 'custom');
    expect(button).toHaveAttribute('type', 'button');
  });

  it('composes asChild without adding a wrapper', () => {
    render(
      <Button asChild variant="ghost" className="link">
        <a href="/chat">Open chat</a>
      </Button>,
    );
    const link = screen.getByRole('link', { name: 'Open chat' });
    expect(link).toHaveAttribute('href', '/chat');
    expect(link).toHaveClass('neko-ui-button', 'link');
  });

  it('marks loading buttons busy and disabled', () => {
    render(<Button loading>Save</Button>);
    const button = screen.getByRole('button', { name: 'Save' });
    expect(button).toBeDisabled();
    expect(button).toHaveAttribute('aria-busy', 'true');
    expect(button).toHaveAttribute('data-loading', 'true');
  });

  it('gives icon buttons an accessible label', () => {
    render(<IconButton label="Add item" icon={<span>+</span>} />);
    expect(screen.getByRole('button', { name: 'Add item' })).toHaveAttribute('title', 'Add item');
  });
});

describe('inputs', () => {
  it('supports refs, native props and invalid state', () => {
    const ref = React.createRef<HTMLInputElement>();
    render(<Input ref={ref} aria-label="Name" invalid defaultValue="Ada" data-testid="name" />);
    const input = screen.getByTestId('name');
    expect(ref.current).toBe(input);
    expect(input).toHaveValue('Ada');
    expect(input).toHaveAttribute('aria-invalid', 'true');
    expect(input).toHaveClass('neko-ui-input--invalid');
  });

  it('renders a styled textarea', () => {
    render(<Textarea aria-label="Notes" rows={4} />);
    expect(screen.getByRole('textbox', { name: 'Notes' })).toHaveClass('neko-ui-textarea');
  });
});

describe('overlays', () => {
  it('opens a dialog, closes on Escape and returns focus to its trigger', async () => {
    const onOpenChange = vi.fn();
    render(
      <Dialog.Root onOpenChange={onOpenChange}>
        <Dialog.Trigger>Edit profile</Dialog.Trigger>
        <Dialog.Content title="Profile" description="Update your details." showClose={false}>
          <Input aria-label="Profile name" />
        </Dialog.Content>
      </Dialog.Root>,
    );
    const trigger = screen.getByRole('button', { name: 'Edit profile' });
    trigger.focus();
    fireEvent.click(trigger);
    expect(await screen.findByRole('dialog')).toHaveAccessibleName('Profile');
    expect(onOpenChange).toHaveBeenCalledWith(true, expect.anything());
    fireEvent.keyDown(document, { key: 'Escape' });
    await waitFor(() => expect(screen.queryByRole('dialog')).not.toBeInTheDocument());
    await waitFor(() => expect(trigger).toHaveFocus());
  });

  it('opens a popover and exposes title/description', async () => {
    render(
      <Popover.Root>
        <Popover.Trigger>Settings</Popover.Trigger>
        <Popover.Content title="Voice settings" description="Choose a voice.">
          <Button size="sm">Apply</Button>
        </Popover.Content>
      </Popover.Root>,
    );
    fireEvent.click(screen.getByRole('button', { name: 'Settings' }));
    expect(await screen.findByText('Voice settings')).toBeInTheDocument();
    expect(screen.getByText('Choose a voice.')).toBeInTheDocument();
  });
});

describe('navigation and selection', () => {
  it('changes tabs with the arrow key', async () => {
    const onValueChange = vi.fn();
    render(
      <Tabs
        items={[
          { value: 'chat', label: 'Chat' },
          { value: 'voice', label: 'Voice' },
        ]}
        onValueChange={onValueChange}
      />,
    );
    const chat = screen.getByRole('tab', { name: 'Chat' });
    act(() => chat.focus());
    fireEvent.keyDown(chat, { key: 'ArrowRight' });
    const voice = screen.getByRole('tab', { name: 'Voice' });
    await waitFor(() => expect(voice).toHaveFocus());
    expect(voice).toHaveAttribute('tabindex', '0');
    fireEvent.keyDown(voice, { key: 'ArrowRight' });
    await waitFor(() => expect(chat).toHaveFocus());
    fireEvent.keyDown(chat, { key: 'ArrowRight' });
    await waitFor(() => expect(voice).toHaveFocus());
    fireEvent.keyDown(voice, { key: ' ' });
    await waitFor(() =>
      expect(onValueChange).toHaveBeenLastCalledWith('voice', expect.anything()),
    );
  });

  it('opens a select and chooses an option', async () => {
    render(
      <Select
        aria-label="Voice"
        defaultValue="warm"
        options={[
          { value: 'warm', label: 'Warm' },
          { value: 'bright', label: 'Bright' },
        ]}
      />,
    );
    fireEvent.click(screen.getByRole('combobox', { name: 'Voice' }));
    const option = await screen.findByRole('option', { name: 'Bright' });
    fireEvent.pointerDown(option, { pointerType: 'mouse' });
    fireEvent.click(option);
    await waitFor(() => expect(screen.getByRole('combobox', { name: 'Voice' })).toHaveTextContent('Bright'));
  });
});

describe('tooltip and toast', () => {
  it('keeps uncontrolled tooltips compatible with NekoTooltipLayer', () => {
    render(
      <Tooltip content="Helpful hint" side="bottom">
        <Button>Help</Button>
      </Tooltip>,
    );
    expect(screen.getByRole('button', { name: 'Help' })).toHaveAttribute(
      'data-neko-tooltip',
      'Helpful hint',
    );
    expect(screen.getByRole('button', { name: 'Help' })).toHaveAttribute(
      'data-neko-tooltip-placement',
      'bottom',
    );
  });

  it('renders global toasts in a portal', async () => {
    render(<Toaster timeout={0} />);
    let id = '';
    act(() => {
      id = toast({ type: 'success', title: 'Saved', description: 'All changes persisted.' });
    });
    expect(id).not.toBe('');
    expect(await screen.findByText('Saved')).toBeInTheDocument();
    expect(screen.getByText('All changes persisted.')).toBeInTheDocument();
    expect(screen.getByLabelText('Dismiss notification')).toBeInTheDocument();
  });
});
