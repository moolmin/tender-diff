import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { TooltipProvider } from '@/components/ui/tooltip';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { DemoRestrictedButton } from './DemoRestricted';

afterEach(() => vi.unstubAllEnvs());

describe('demo restricted controls', () => {
  it('disables write controls and exposes the backend requirement in demo mode', async () => {
    vi.stubEnv('VITE_APP_MODE', 'demo');
    const user = userEvent.setup();
    render(
      <TooltipProvider>
        <>
          <DemoRestrictedButton>Create tender</DemoRestrictedButton>
          <DemoRestrictedButton>Register document</DemoRestrictedButton>
          <DemoRestrictedButton>Record decision</DemoRestrictedButton>
          <DemoRestrictedButton>Establish baseline</DemoRestrictedButton>
          <DemoRestrictedButton>Apply amendment</DemoRestrictedButton>
          <DemoRestrictedButton>Export run</DemoRestrictedButton>
        </>
      </TooltipProvider>,
    );
    for (const name of [
      'Create tender',
      'Register document',
      'Record decision',
      'Establish baseline',
      'Apply amendment',
      'Export run',
    ]) {
      expect(screen.getByRole('button', { name })).toBeDisabled();
    }
    await user.hover(screen.getAllByRole('group')[0]!);
    expect(await screen.findByRole('tooltip')).toHaveTextContent(
      'Available when running TenderDiff with its backend.',
    );
  });

  it('leaves controls enabled in live mode', () => {
    vi.stubEnv('VITE_APP_MODE', 'live');
    render(<DemoRestrictedButton>Create tender</DemoRestrictedButton>);
    expect(screen.getByRole('button', { name: 'Create tender' })).toBeEnabled();
    expect(screen.queryByText('Available when running TenderDiff with its backend.')).toBeNull();
  });
});
