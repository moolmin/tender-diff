import { useRef, useState, type FormEvent } from 'react';
import { useNavigate } from '@tanstack/react-router';
import { Plus } from 'lucide-react';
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
      <DialogTrigger asChild>
        <Button size="sm" disabled={create.isPending}>
          <Plus aria-hidden="true" className="size-4" />
          New tender
        </Button>
      </DialogTrigger>
      <DialogContent>
        <DialogTitle className="text-lg font-semibold">Create tender</DialogTitle>
        <DialogDescription className="mt-1 text-sm text-muted-foreground">
          Add the tender identity to your workspace.
        </DialogDescription>
        <form className="mt-5 space-y-4" onSubmit={submit}>
          <div className="space-y-2">
            <Label htmlFor="tender-title">Title</Label>
            <Input
              id="tender-title"
              disabled={create.isPending}
              required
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
          <div className="space-y-2">
            <Label htmlFor="tender-buyer">
              Buyer <span className="font-normal text-muted-foreground">(optional)</span>
            </Label>
            <Input
              id="tender-buyer"
              disabled={create.isPending}
              value={buyer}
              maxLength={500}
              onChange={(event) => setBuyer(event.target.value)}
            />
          </div>
          <div className="space-y-2">
            <Label htmlFor="tender-solicitation-number">
              Solicitation number{' '}
              <span className="font-normal text-muted-foreground">(optional)</span>
            </Label>
            <Input
              id="tender-solicitation-number"
              disabled={create.isPending}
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
            <p role="alert" className="text-sm text-destructive">
              {create.error instanceof ApiError &&
              (['network_error', 'invalid_response'].includes(create.error.code) ||
                (create.error.status >= 500 && create.error.code === 'http_error'))
                ? 'The outcome is unknown. The tender may have been created; the tender list was refreshed.'
                : create.error.message}{' '}
              <span className="font-mono text-xs">
                ({create.error instanceof ApiError ? create.error.code : 'request_error'})
              </span>
            </p>
          )}
          <div className="flex justify-end gap-2">
            <Button
              type="button"
              variant="outline"
              disabled={create.isPending}
              onClick={closeDialog}
            >
              Cancel
            </Button>
            <Button type="submit" disabled={create.isPending}>
              {create.isPending ? 'Creating…' : 'Create tender'}
            </Button>
          </div>
        </form>
      </DialogContent>
    </Dialog>
  );
}
