import * as React from 'react';
import '../../styles/ui-kit.css';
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
import { Plus } from 'lucide-react';

export function UIShowcase() {
  const [dialogOpen, setDialogOpen] = React.useState(false);
  const [popoverOpen, setPopoverOpen] = React.useState(false);
  const [tab, setTab] = React.useState('chat');
  const [voice, setVoice] = React.useState('warm');

  return (
    <section className="neko-ui-scope" aria-label="UI kit showcase">
      <h2>Neko UI kit</h2>
      <p>Headless Base UI primitives themed with the existing --nts-* tokens.</p>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, alignItems: 'center' }}>
        <Button variant="primary">Save changes</Button>
        <Button variant="secondary" loading>
          Saving
        </Button>
        <Button variant="ghost">Cancel</Button>
        <Button variant="danger">Delete</Button>
        <Button variant="glass">Glass action</Button>
        <Tooltip content="Add a new item">
          <IconButton label="Add item" variant="secondary" icon={<Plus aria-hidden="true" />} />
        </Tooltip>
      </div>

      <div style={{ display: 'grid', gap: 10, maxWidth: 420, marginBlock: 20 }}>
        <Input aria-label="Display name" placeholder="Display name" />
        <Input aria-label="Invalid example" invalid defaultValue="Needs attention" />
        <Textarea aria-label="Notes" placeholder="Notes" />
      </div>

      <div style={{ display: 'flex', flexWrap: 'wrap', gap: 8, marginBlockEnd: 16 }}>
        <Dialog.Root open={dialogOpen} onOpenChange={setDialogOpen}>
          <Dialog.Trigger render={<Button variant="secondary">Open dialog</Button>} />
          <Dialog.Content
            title="Clear conversation?"
            description="This action cannot be undone."
            initialFocus={false}
          >
            <Button variant="ghost" onClick={() => setDialogOpen(false)}>
              Keep conversation
            </Button>
          </Dialog.Content>
        </Dialog.Root>

        <Popover.Root open={popoverOpen} onOpenChange={setPopoverOpen}>
          <Popover.Trigger render={<Button variant="glass">Open popover</Button>} />
          <Popover.Content title="Quick settings" description="Changes apply immediately.">
            <Button size="sm" variant="primary" onClick={() => setPopoverOpen(false)}>
              Done
            </Button>
          </Popover.Content>
        </Popover.Root>
      </div>

      <Tabs
        items={[
          { value: 'chat', label: 'Chat' },
          { value: 'voice', label: 'Voice' },
          { value: 'disabled', label: 'Disabled', disabled: true },
        ]}
        value={tab}
        onValueChange={value => setTab(String(value))}
      />

      <Select
        aria-label="Voice"
        options={[
          { value: 'warm', label: 'Warm' },
          { value: 'bright', label: 'Bright' },
          { value: 'calm', label: 'Calm' },
          { value: 'disabled', label: 'Unavailable', disabled: true },
        ]}
        value={voice}
        onValueChange={value => value && setVoice(value)}
      />

      <Button
        variant="secondary"
        onClick={() =>
          toast({
            type: 'success',
            title: 'Preferences saved',
            description: 'Your new voice settings are ready.',
          })
        }
      >
        Show toast
      </Button>

      <Tooltip content="A controlled tooltip uses Base UI" open={false}>
        <Button variant="ghost">Controlled tooltip</Button>
      </Tooltip>

      <Toaster />
    </section>
  );
}
