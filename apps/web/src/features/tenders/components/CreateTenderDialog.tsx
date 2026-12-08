import { useRef, useState, type FormEvent } from 'react';
import { useNavigate } from '@tanstack/react-router';
import { CircleAlert, Plus } from 'lucide-react';
import { Button } from '@/components/ui/button';
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogTitle,
  DialogTrigger,
} from '@/components/ui/dialog';
import { Input } from '@/components/ui/input';
import { Label } from '@/components/ui/label';
import { useCreateTender } from '../api';
import { ApiError } from '@/lib/api/client';
import { DemoRestrictedButton, isDemoMode } from '@/components/demo/DemoRestricted';

export function CreateTenderDialog() {
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState('');
  const [buyer, setBuyer] = useState('');
  const [solicitationNumber, setSolicitationNumber] = useState('');
  const [submitted, setSubmitted] = useState(false);
  const create = useCreateTender();
  const navigate = useNavigate();
  const inFlight = useRef(false);
  const titleError =
    submitted &&
    (!title.trim()
      ? 'Enter a tender title.'
      : title.length > 500
        ? 'Title must be 500 characters or fewer.'
        : '');

  function closeDialog() {
    setTitle('');
    setBuyer('');
    setSolicitationNumber('');
    setSubmitted(false);
    create.reset();
    setOpen(false);
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (inFlight.current || create.isPending) return;
    setSubmitted(true);
    if (!title.trim() || title.length > 500) return;
    inFlight.current = true;
    try {
      const tender = await create.mutateAsync({
        title,
        ...(buyer.trim() ? { buyer } : {}),
        ...(solicitationNumber.trim() ? { solicitation_number: solicitationNumber } : {}),
      });
      closeDialog();
      await navigate({ to: '/tenders/$tenderId', params: { tenderId: tender.id } });
    } catch {
      // Mutation errors are rendered below.
    } finally {
      inFlight.current = false;
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (next) setOpen(true);
        else if (!inFlight.current && !create.isPending) closeDialog();
      }}
    >
      {isDemoMode() ? (
        <DemoRestrictedButton size="sm">
          <Plus aria-hidden="true" className="size-4" />
          New tender
        </DemoRestrictedButton>
      ) : (
        <DialogTrigger asChild>
          <Button size="sm" disabled={create.isPending}>
            <Plus aria-hidden="true" className="size-4" />
            New tender
          </Button>
        </DialogTrigger>
      )}
      <DialogContent className="max-w-md overflow-hidden p-0">
        <div className="border-b px-5 py-4">
          <DialogTitle className="text-base font-semibold">Create tender</DialogTitle>
          <DialogDescription className="mt-1 text-sm text-muted-foreground">
            Documents and amendments are added after creation.
          </DialogDescription>
        </div>
        <form onSubmit={submit}>
          <div className="space-y-5 px-5 py-5">
            <div className="space-y-1.5">
              <Label htmlFor="tender-title">Title</Label>
              <Input
                id="tender-title"
                disabled={create.isPending}
                required
                placeholder="e.g. Highway 7 bridge rehabilitation"
                value={title}
                maxLength={501}
                onChange={(event) => setTitle(event.target.value)}
                aria-invalid={!!titleError}
                aria-describedby={titleError ? 'tender-title-error' : undefined}
              />
              {titleError && (
                <p id="tender-title-error" className="text-sm text-destructive">
                  {titleError}
                </p>
              )}
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="tender-buyer">
                Buyer <span className="font-normal text-muted-foreground">(optional)</span>
              </Label>
              <Input
                id="tender-buyer"
                disabled={create.isPending}
                placeholder="e.g. Ministry of Transportation"
                value={buyer}
                maxLength={500}
                onChange={(event) => setBuyer(event.target.value)}
              />
            </div>
            <div className="space-y-1.5">
              <Label htmlFor="tender-solicitation-number">
                Solicitation number{' '}
                <span className="font-normal text-muted-foreground">(optional)</span>
              </Label>
              <Input
                id="tender-solicitation-number"
                disabled={create.isPending}
                placeholder="e.g. NT-2026-0187"
                value={solicitationNumber}
                maxLength={200}
                aria-describedby="tender-solicitation-number-hint"
                onChange={(event) => setSolicitationNumber(event.target.value)}
                className="font-mono"
              />
              {/* Provincial portals name this differently (bid number, opportunity ID). */}
              <p id="tender-solicitation-number-hint" className="text-xs text-muted-foreground">
                As shown on the notice, such as a bid or opportunity number.
              </p>
            </div>
            {create.error && (
              <p
                role="alert"
                className="flex gap-2 rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive"
              >
                <CircleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
                <span>
                  {create.error instanceof ApiError &&
                  (['network_error', 'invalid_response'].includes(create.error.code) ||
                    (create.error.status >= 500 && create.error.code === 'http_error'))
                    ? 'The outcome is unknown. The tender may have been created; the tender list was refreshed.'
                    : create.error.message}{' '}
                  <span className="font-mono text-xs">
                    ({create.error instanceof ApiError ? create.error.code : 'request_error'})
                  </span>
                </span>
              </p>
            )}
          </div>
          <div className="flex justify-end gap-2 border-t bg-muted/40 px-5 py-3">
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={create.isPending}
              onClick={closeDialog}
            >
              Cancel
            </Button>
            <Button type="submit" size="sm" disabled={create.isPending}>
              {create.isPending ? 'Creating…' : 'Create tender'}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
