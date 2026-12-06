import { DayPicker } from 'react-day-picker';
import { ChevronDown, ChevronLeft, ChevronRight } from 'lucide-react';
import { cn } from '@/lib/utils';

const navButton = cn(
  'pointer-events-auto inline-flex size-7 items-center justify-center rounded-md',
  'text-muted-foreground hover:bg-surface-hover hover:text-foreground',
  'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none disabled:opacity-40',
);

function Calendar({ className, classNames, ...props }: React.ComponentProps<typeof DayPicker>) {
  return (
    <DayPicker
      showOutsideDays
      className={cn('p-1', className)}
      classNames={{
        months: 'relative',
        month: 'space-y-2',
        month_caption: 'flex h-7 items-center justify-center',
        caption_label: 'inline-flex items-center gap-1 text-sm font-medium',
        // captionLayout="dropdown": a native <select> sits invisibly over the visible label,
        // so keyboard and screen-reader users get the platform month/year picker.
        dropdowns: 'flex items-center gap-1',
        dropdown_root: cn(
          'relative rounded-md px-1.5 py-0.5 hover:bg-surface-hover',
          'has-focus-visible:ring-2 has-focus-visible:ring-ring',
        ),
        dropdown: 'absolute inset-0 cursor-pointer opacity-0',
        // The nav row overlays the caption; only its buttons take pointer events.
        nav: 'pointer-events-none absolute inset-x-0 top-0 flex justify-between',
        button_previous: navButton,
        button_next: navButton,
        // The calendar is a <table>; reset the workspace table defaults from base.css
        // (header height, cell padding, row borders) so every row is the same height.
        month_grid: 'border-collapse',
        weekdays: 'border-0',
        weekday: 'size-8 p-0 text-center text-xs font-normal text-muted-foreground',
        week: 'border-0',
        day: 'size-8 p-0 text-center text-sm',
        day_button: cn(
          'inline-flex size-8 items-center justify-center rounded-md',
          'hover:bg-surface-hover',
          'focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
        ),
        today: 'font-semibold text-primary',
        selected:
          '[&>button]:bg-primary [&>button]:text-primary-foreground [&>button]:hover:bg-primary',
        outside: 'text-muted-foreground opacity-50',
        disabled: 'opacity-40',
        hidden: 'invisible',
        ...classNames,
      }}
      components={{
        Chevron: ({ orientation }) =>
          orientation === 'left' ? (
            <ChevronLeft aria-hidden="true" className="size-4" />
          ) : orientation === 'down' ? (
            <ChevronDown aria-hidden="true" className="size-3.5 text-muted-foreground" />
          ) : (
            <ChevronRight aria-hidden="true" className="size-4" />
          ),
      }}
      {...props}
    />
  );
}

export { Calendar };
