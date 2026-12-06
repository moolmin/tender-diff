import { Check, Copy, FileText, Files, Info, type LucideIcon } from 'lucide-react';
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

const tintTones = {
  violet: 'bg-tint-violet text-tint-violet-foreground',
  blue: 'bg-tint-blue text-tint-blue-foreground',
  neutral: 'border border-dashed bg-card text-muted-foreground',
} as const;

/** A decorative tinted tile that marks a record's type; it never carries status. */
export function TintedIcon({
  icon: Icon = Files,
  tone = 'violet',
  className,
}: {
  icon?: LucideIcon;
  tone?: keyof typeof tintTones;
  className?: string;
}) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-flex size-8 shrink-0 items-center justify-center rounded-lg',
        tintTones[tone],
        className,
      )}
    >
      <Icon className="size-4" strokeWidth={1.75} />
    </span>
  );
}

/**
 * Position of a source document in the tender's recorded sequence. An amendment
 * without a confirmed order is shown as unplaced rather than given a position.
 * The tint separates the original from amendments; the label carries the meaning.
 */
export function LineageMarker({
  kind,
  order,
  size = 'sm',
  className,
}: {
  kind: 'original' | 'amendment';
  order: number | null;
  size?: 'sm' | 'lg';
  className?: string;
}) {
  const unplaced = kind === 'amendment' && order === null;
  const label =
    kind === 'original' ? (
      <FileText
        className={size === 'lg' ? 'size-4' : 'size-3'}
        strokeWidth={size === 'lg' ? 1.75 : 2}
      />
    ) : unplaced ? (
      'A?'
    ) : (
      `A${order}`
    );
  return (
    <span
      aria-hidden="true"
      className={cn(
        'inline-flex shrink-0 items-center justify-center font-mono leading-none font-medium tabular-nums',
        size === 'lg' ? 'size-8 rounded-lg text-xs' : 'h-5 min-w-7 rounded-sm px-1 text-xs',
        tintTones[kind === 'original' ? 'violet' : unplaced ? 'neutral' : 'blue'],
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

/**
 * An empty region: what belongs here, why it is empty, and the next action when one exists.
 * Empty is not an error; failures keep their own alert treatment.
 */
export function EmptyState({
  icon: Icon,
  title,
  children,
  action,
  level = 2,
  className,
}: {
  icon?: LucideIcon;
  title: ReactNode;
  children?: ReactNode;
  action?: ReactNode;
  level?: 2 | 3;
  className?: string;
}) {
  const Heading = level === 2 ? 'h2' : 'h3';
  return (
    <section
      className={cn(
        'flex min-h-56 flex-col items-center justify-center',
        'rounded-lg border border-dashed px-6 py-10 text-center',
        className,
      )}
    >
      {Icon && (
        <Icon aria-hidden="true" strokeWidth={1.75} className="mb-3 size-5 text-muted-foreground" />
      )}
      <Heading className="font-medium">{title}</Heading>
      {children && (
        <p className="mt-1 max-w-sm text-sm wrap-break-word text-muted-foreground">{children}</p>
      )}
      {action && <div className="mt-4">{action}</div>}
    </section>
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
