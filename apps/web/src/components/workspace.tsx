import { Check, Copy, FileText, Info } from 'lucide-react';
import { useState, type ReactNode } from 'react';
import { cn } from '@/lib/utils';

/**
 * A stable identifier shown in a short form. The full value stays in the DOM for
 * assistive technology, text search, and the tooltip, so shortening never hides it.
 */
export function Identifier({
  value,
  visible = 8,
  className,
}: {
  value: string;
  visible?: number;
  className?: string;
}) {
  const shortened = value.length > visible + 1;
  return (
    <span
      title={value}
      className={cn(
        'relative font-mono text-xs whitespace-nowrap text-muted-foreground',
        className,
      )}
    >
      {shortened ? (
        <>
          <span aria-hidden="true">{value.slice(0, visible)}…</span>
          <span className="sr-only">{value}</span>
        </>
      ) : (
        value
      )}
    </span>
  );
}

export function CopyButton({ value, label }: { value: string; label: string }) {
  const [status, setStatus] = useState<'idle' | 'copied' | 'failed'>('idle');
  const Icon = status === 'copied' ? Check : Copy;
  const report = (next: 'copied' | 'failed') => {
    setStatus(next);
    window.setTimeout(() => setStatus('idle'), 2000);
  };
  return (
    <>
      <button
        type="button"
        aria-label={`Copy ${label}`}
        title={
          status === 'copied' ? 'Copied' : status === 'failed' ? 'Copy failed' : `Copy ${label}`
        }
        className={cn(
          'inline-flex size-6 shrink-0 items-center justify-center rounded-sm',
          'text-muted-foreground hover:bg-surface-hover hover:text-foreground',
          'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
        )}
        onClick={() => {
          if (!navigator.clipboard) return report('failed');
          navigator.clipboard.writeText(value).then(
            () => report('copied'),
            () => report('failed'),
          );
        }}
      >
        <Icon aria-hidden="true" className="size-3.5" />
      </button>
      {/* Announces the outcome; the button keeps a stable name for repeated use. */}
      <span aria-live="polite" className="sr-only">
        {status === 'copied'
          ? `${label} copied`
          : status === 'failed'
            ? `Could not copy ${label}`
            : ''}
      </span>
    </>
  );
}

/**
 * Position of a source document in the tender's recorded sequence. An amendment
 * without a confirmed order is shown as unplaced rather than given a position.
 */
export function LineageMarker({
  kind,
  order,
  className,
}: {
  kind: 'original' | 'amendment';
  order: number | null;
  className?: string;
}) {
  const label =
    kind === 'original' ? (
      <FileText className="size-3" strokeWidth={2} />
    ) : order === null ? (
      'A?'
    ) : (
      `A${order}`
    );
  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-flex h-5 min-w-7 shrink-0 items-center justify-center rounded-sm px-1',
        'border bg-card font-mono text-xs leading-none font-medium tabular-nums',
        kind === 'original' ? 'border-foreground/25 text-foreground' : 'text-foreground-secondary',
        order === null && kind === 'amendment' && 'border-dashed text-muted-foreground',
        className,
      )}
    >
      {label}
    </span>
  );
}

/** Heading row for a workspace region: title, optional count or context, and actions. */
export function SectionHeader({
  title,
  id,
  meta,
  actions,
  level = 2,
  className,
}: {
  title: ReactNode;
  id?: string;
  meta?: ReactNode;
  actions?: ReactNode;
  level?: 2 | 3;
  className?: string;
}) {
  const Heading = level === 2 ? 'h2' : 'h3';
  return (
    <div className={cn('flex min-h-8 flex-wrap items-center gap-x-3 gap-y-2', className)}>
      <div className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-2">
        <Heading id={id} className={cn('font-semibold', level === 3 && 'text-sm')}>
          {title}
        </Heading>
        {meta && (
          <span className="text-xs whitespace-nowrap text-muted-foreground tabular-nums">
            {meta}
          </span>
        )}
      </div>
      {actions && <div className="flex shrink-0 items-center gap-2">{actions}</div>}
    </div>
  );
}

/** A quiet integrity statement: coverage limits, unverified status, derived output. */
export function Note({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <p className={cn('flex gap-2 text-xs leading-5 text-muted-foreground', className)}>
      <Info aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
      <span className="min-w-0">{children}</span>
    </p>
  );
}

/** Dates are shown in one consistent, unambiguous format; the raw value stays in dateTime. */
export function formatDate(value: string) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return date.toLocaleDateString('en-US', { year: 'numeric', month: 'short', day: 'numeric' });
}
