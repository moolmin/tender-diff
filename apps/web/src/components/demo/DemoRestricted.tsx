import type { ComponentProps, ReactNode } from 'react';
import { Button } from '@/components/ui/button';
import { Tooltip, TooltipContent, TooltipTrigger } from '@/components/ui/tooltip';

export const DEMO_RESTRICTION_MESSAGE = 'Available when running TenderDiff with its backend.';

export const isDemoMode = () => import.meta.env.VITE_APP_MODE === 'demo';

export function DemoRestrictedTooltip({ children }: { children: ReactNode }) {
  if (!isDemoMode()) return children;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <span
          role="group"
          tabIndex={0}
          aria-label={DEMO_RESTRICTION_MESSAGE}
          className="inline-flex"
        >
          {children}
        </span>
      </TooltipTrigger>
      <TooltipContent>{DEMO_RESTRICTION_MESSAGE}</TooltipContent>
    </Tooltip>
  );
}

export function DemoRestrictedButton(props: ComponentProps<typeof Button>) {
  const { children, disabled, ...buttonProps } = props;
  const button = (
    <Button {...buttonProps} disabled={isDemoMode() || disabled}>
      {children}
    </Button>
  );
  return isDemoMode() ? <DemoRestrictedTooltip>{button}</DemoRestrictedTooltip> : button;
}
