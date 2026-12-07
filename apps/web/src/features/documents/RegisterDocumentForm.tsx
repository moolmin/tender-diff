import { useRef, useState, type FormEvent } from 'react';
import { CalendarDays, FileText, Upload } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Calendar } from '@/components/ui/calendar';
import { Popover, PopoverContent, PopoverTrigger } from '@/components/ui/popover';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { DialogClose, DialogDescription, DialogTitle } from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { cn } from '@/lib/utils';
import { errorMessage, formatBytes, formatIsoDate, parseIsoDate, toIsoDate } from './utils';

const MAX_FILE_BYTES = 25 * 1024 * 1024;

export function RegisterDocumentForm({
  busy,
  pending,
  error,
  onSubmit,
}: {
  busy: boolean;
  pending: boolean;
  error: unknown;
  onSubmit: (values: {
    file: File;
    kind: 'original' | 'amendment';
    order: string;
    publishedAt: string;
  }) => void;
}) {
  const submitLock = useRef(false);
  const [kind, setKind] = useState<'original' | 'amendment'>('original');
  const [file, setFile] = useState<File | null>(null);
  const [validation, setValidation] = useState('');
  const [publishedAt, setPublishedAt] = useState('');
  const [dateOpen, setDateOpen] = useState(false);
  const orderRef = useRef<HTMLInputElement>(null);
  const message = validation || (error ? errorMessage(error, 'register') : '');
  const submit = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (submitLock.current || pending || busy) return;
    if (!file) return setValidation('Choose a PDF file.');
    if (!file.name.toLowerCase().endsWith('.pdf') && file.type !== 'application/pdf')
      return setValidation('Choose a PDF file.');
    if (file.size > MAX_FILE_BYTES) return setValidation('The PDF must be 25 MiB or smaller.');
    const order = orderRef.current?.value ?? '';
    if (kind === 'amendment' && order && (!/^\d+$/.test(order) || Number(order) < 1))
      return setValidation('Amendment order must be a positive integer.');
    submitLock.current = true;
    setValidation('');
    onSubmit({ file, kind, order, publishedAt });
    queueMicrotask(() => {
      submitLock.current = false;
    });
  };
  return (
    <form onSubmit={submit} aria-describedby={message ? 'register-message' : undefined}>
      <div className="px-5 pt-4">
        <DialogTitle className="text-base font-semibold">Register document</DialogTitle>
        <DialogDescription className="mt-1 text-sm text-muted-foreground">
          Add the original solicitation or an amendment to this tender’s history.
        </DialogDescription>
      </div>
      <div className="space-y-5 px-5 py-5">
        {/* The transparent native input covers the zone, so click and drop both work without JS. */}
        <div
          className={cn(
            'relative flex flex-col items-center gap-2 px-4 py-8',
            'rounded-lg border border-dashed border-input bg-muted/30',
            'text-center',
            'transition-colors hover:bg-muted/60 has-focus-visible:ring-2 has-focus-visible:ring-ring',
          )}
        >
          <Label htmlFor="source-file" className="sr-only">
            PDF file
          </Label>
          <input
            id="source-file"
            type="file"
            accept="application/pdf,.pdf"
            className="absolute inset-0 size-full cursor-pointer opacity-0"
            onChange={(event) => {
              setFile(event.target.files?.[0] ?? null);
              setValidation('');
            }}
          />
          <span className="flex size-10 items-center justify-center rounded-full border bg-card text-primary shadow-control">
            <Upload aria-hidden="true" className="size-4" />
          </span>
          <p className="text-sm font-medium">Click to upload or drag and drop</p>
          <p className="text-xs text-muted-foreground">PDF only (max. 25 MiB)</p>
        </div>
        {file && (
          <div className="flex items-center gap-3 rounded-lg border border-primary/30 bg-primary/5 p-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-md border bg-card">
              <FileText aria-hidden="true" className="size-4 text-muted-foreground" />
            </span>
            <div className="min-w-0">
              <p className="truncate text-sm font-medium">{file.name}</p>
              <p className="text-xs text-muted-foreground">{formatBytes(file.size)}</p>
            </div>
          </div>
        )}
        <div className="grid gap-4 sm:grid-cols-2">
          <div className="space-y-1.5">
            <Label htmlFor="document-kind">Document kind</Label>
            <Select
              value={kind}
              onValueChange={(value) => setKind(value as 'original' | 'amendment')}
            >
              <SelectTrigger id="document-kind">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectItem value="original">Original</SelectItem>
                <SelectItem value="amendment">Amendment</SelectItem>
              </SelectContent>
            </Select>
          </div>
          {kind === 'amendment' && (
            <div className="space-y-1.5">
              <Label htmlFor="amendment-order">Amendment order (optional)</Label>
              <Input ref={orderRef} id="amendment-order" type="text" inputMode="numeric" />
            </div>
          )}
          <div className="space-y-1.5">
            <Label htmlFor="published-at">Published date (optional)</Label>
            <Popover open={dateOpen} onOpenChange={setDateOpen}>
              <PopoverTrigger asChild>
                <Button
                  id="published-at"
                  type="button"
                  variant="outline"
                  className={cn(
                    'w-full justify-start px-2.5 font-normal',
                    !publishedAt && 'text-muted-foreground',
                  )}
                >
                  <CalendarDays aria-hidden="true" className="size-4 text-muted-foreground" />
                  {publishedAt ? formatIsoDate(publishedAt) : 'Select date'}
                </Button>
              </PopoverTrigger>
              <PopoverContent className="w-auto p-2">
                <Calendar
                  mode="single"
                  captionLayout="dropdown"
                  selected={publishedAt ? parseIsoDate(publishedAt) : undefined}
                  defaultMonth={publishedAt ? parseIsoDate(publishedAt) : undefined}
                  onSelect={(date) => {
                    setPublishedAt(date ? toIsoDate(date) : '');
                    setDateOpen(false);
                  }}
                />
                {publishedAt && (
                  <Button
                    type="button"
                    variant="ghost"
                    size="sm"
                    className="mt-1 w-full"
                    onClick={() => {
                      setPublishedAt('');
                      setDateOpen(false);
                    }}
                  >
                    Clear date
                  </Button>
                )}
              </PopoverContent>
            </Popover>
          </div>
        </div>
        {busy && (
          <p className="text-xs text-muted-foreground">Another document operation is running.</p>
        )}
        {message && (
          <p id="register-message" className="text-sm text-destructive" role="alert">
            {message}
          </p>
        )}
      </div>
      <div className="flex justify-end gap-2 border-t bg-muted/40 px-5 py-3">
        <DialogClose asChild>
          <Button type="button" variant="ghost" size="sm" disabled={pending}>
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" size="sm" disabled={pending || busy}>
          {pending ? 'Registering…' : 'Register document'}
        </Button>
      </div>
    </form>
  );
}
