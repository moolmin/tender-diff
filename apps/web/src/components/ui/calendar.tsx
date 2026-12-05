import { DayPicker } from 'react-day-picker';
import { ChevronLeft, ChevronRight } from 'lucide-react';
import { cn } from '@/lib/utils';

const navButton = cn(
  'inline-flex size-7 items-center justify-center rounded-md',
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
        caption_label: 'text-sm font-medium',
        nav: 'absolute inset-x-0 top-0 flex justify-between',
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
          ) : (
            <ChevronRight aria-hidden="true" className="size-4" />
          ),
      }}
      {...props}
    />
  );
}

export { Calendar };
