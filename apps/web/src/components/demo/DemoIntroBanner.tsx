import { useRef } from 'react';
import { FlaskConical, Info, X } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { isDemoMode } from '@/components/demo/DemoRestricted';
import { setDemoIntroDismissed, useDemoIntroDismissed } from '@/components/demo/demo-intro';
import { cn } from '@/lib/utils';

export function DemoIntroBanner() {
  const dismissed = useDemoIntroDismissed();
  const section = useRef<HTMLElement>(null);
  if (!isDemoMode() || dismissed) return null;
  const dismiss = () => {
    // The banner unmounts, so hand focus to the page title that now starts the page.
    const title = section.current?.parentElement?.querySelector<HTMLElement>('h1');
    setDemoIntroDismissed(true);
    if (title) {
      title.tabIndex = -1;
      title.focus();
    }
  };
  return (
    <section
      ref={section}
      aria-labelledby="demo-intro-heading"
      className={cn(
        'relative mb-6 flex gap-3 rounded-lg border p-4 pr-12',
        'border-primary/20 bg-accent/50',
      )}
    >
      <span
        aria-hidden="true"
        className="hidden size-8 shrink-0 items-center justify-center rounded-md bg-accent text-accent-foreground sm:flex"
      >
        <FlaskConical className="size-4" strokeWidth={1.75} />
      </span>
      <div className="min-w-0 space-y-1.5">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
          <h2 id="demo-intro-heading" className="font-semibold">
            Explore TenderDiff
          </h2>
          <span className="rounded-full bg-accent px-2 py-0.5 text-xs font-medium text-accent-foreground">
            Public demo
          </span>
        </div>
        <p className="max-w-3xl text-sm text-foreground-secondary">
          Explore how TenderDiff transforms procurement documents and their amendments into
          traceable requirements, versioned tender states, and actionable change intelligence.
        </p>
        <p className="flex max-w-3xl gap-1.5 pt-0.5 text-xs text-muted-foreground">
          <Info aria-hidden="true" className="mt-px size-3.5 shrink-0" />
          <span>
            Results were generated using the TenderDiff engine on real Canadian procurement
            documents, with live model extraction and scripted review decisions rather than human
            review. Live processing is disabled in this demo.
          </span>
        </p>
      </div>
      <Button
        variant="ghost"
        size="icon"
        aria-label="Dismiss introduction"
        onClick={dismiss}
        className="absolute top-2 right-2 size-8 text-muted-foreground hover:text-foreground"
      >
        <X aria-hidden="true" className="size-4" />
      </Button>
    </section>
  );
}
