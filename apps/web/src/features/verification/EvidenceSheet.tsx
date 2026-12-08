import { FileSearch } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Skeleton } from '@/components/ui/skeleton';
import {
  Sheet,
  SheetContent,
  SheetDescription,
  SheetHeader,
  SheetTitle,
} from '@/components/ui/sheet';
import { documentContentUrl } from '@/features/documents/api';
import { DecisionHistory } from '@/features/review/DecisionHistory';
import type { Clue, ExecutionDecision, VerificationExecution, VerifiedLocation } from './types';
import { inputsPath, locationDescription, matchMethodLabel } from './status';

export function EvidenceSheet({
  open,
  location,
  clue,
  execution,
  parsedArtifact,
  executionLoading,
  executionError,
  onRetryExecution,
  decisions,
  decisionsLoading,
  decisionsError,
  onRetryDecisions,
  onOpenChange,
}: {
  open: boolean;
  location?: VerifiedLocation;
  clue?: Clue;
  execution?: VerificationExecution;
  parsedArtifact?: import('@/features/documents/types').ParsedDocumentArtifact;
  executionLoading: boolean;
  executionError: string;
  onRetryExecution: () => void;
  decisions: ExecutionDecision[];
  decisionsLoading: boolean;
  decisionsError: string;
  onRetryDecisions: () => void;
  onOpenChange: (open: boolean) => void;
}) {
  const matchedLocation = location ?? execution?.verification.source_match.locations[0];
  const unique =
    execution?.verification.source_match.status === 'unique' &&
    !!matchedLocation &&
    matchedLocation.location.page !== null;
  const ambiguous = execution?.verification.source_match.status === 'ambiguous';
  const locations = execution?.verification.source_match.locations ?? [];
  const sourceId =
    location?.source_document_id ?? execution?.verification.inputs.source_document_id;
  return (
    <Sheet open={open} onOpenChange={onOpenChange}>
      <SheetContent
        className="w-full overflow-y-auto sm:max-w-xl"
        aria-describedby="evidence-description"
      >
        <SheetHeader>
          <SheetTitle>Evidence inspector</SheetTitle>
          <SheetDescription id="evidence-description">
            Verification evidence and outcomes for this execution.
          </SheetDescription>
        </SheetHeader>
        {executionLoading ? (
          <div role="status" className="space-y-3 p-4">
            <Skeleton className="h-5 w-40" />
            <Skeleton className="h-16 w-full" />
          </div>
        ) : executionError ? (
          <div role="alert" className="p-4">
            {executionError === 'This execution was not found in this tender.'
              ? executionError
              : `Execution could not be loaded. ${executionError}`}{' '}
            <Button onClick={onRetryExecution}>Retry execution</Button>
          </div>
        ) : execution ? (
          <div className="space-y-4 px-4 pb-6 text-sm">
            <p className="font-mono break-all">{execution.id}</p>
            <p className="font-mono break-all">
              Document: {execution.verification.inputs.source_document_id}
            </p>
            <p className="font-mono break-all">
              Extraction run: {execution.verification.inputs.extraction_run_id} · artifact{' '}
              {execution.verification.inputs.extraction_artifact_sha256}
            </p>
            <p className="break-all">Candidate path: {inputsPath(execution.verification.inputs)}</p>
            <p className="font-mono break-all">
              {execution.verification.inputs.parse_artifact
                ? `Parse run: ${execution.verification.inputs.parse_artifact.run_id} · artifact ${execution.verification.inputs.parse_artifact.artifact_sha256}`
                : 'No parse run'}
            </p>
            {clue ? (
              <div>
                <h3 className="font-medium">Model-suggested clue (not observed source text)</h3>
                <p className="whitespace-pre-wrap">{clue.quote ?? 'No quote provided'}</p>
                {clue.page !== null && <p>Model-suggested page {clue.page} (unverified)</p>}
              </div>
            ) : (
              <p>Model clue is not shown for this execution.</p>
            )}
            {unique && (
              <p>
                {matchedLocation!.representation === 'table_cell'
                  ? `${matchMethodLabel(execution.verification.source_match.method, [matchedLocation!])}: `
                  : execution.verification.source_match.method === 'exact'
                    ? 'The clue text was found exactly once on page '
                    : execution.verification.source_match.method === 'whitespace_normalized'
                      ? 'The clue text was found once on page '
                      : 'The clue text was found exactly (exact-v1) once on page '}
                {matchedLocation!.representation === 'table_cell' ? (
                  locationDescription(matchedLocation!, parsedArtifact)
                ) : (
                  <>
                    {matchedLocation!.location.page}
                    {execution.verification.source_match.method === 'whitespace_normalized' &&
                      ' after whitespace normalization (line breaks and repeated spaces only)'}{' '}
                    at code-point offsets {matchedLocation!.location.start_offset}–
                    {matchedLocation!.location.end_offset}.
                  </>
                )}
              </p>
            )}
            {ambiguous && (
              <div>
                <p>The clue text occurs at multiple locations:</p>
                <ul>
                  {locations.map((loc, index) => (
                    <li key={index}>{locationDescription(loc, parsedArtifact)}</li>
                  ))}
                </ul>
              </div>
            )}
            {locations.length === 0 ? (
              <p>Location unknown — no verified page or offsets</p>
            ) : location ? (
              <p>Selected matched location: {locationDescription(location, parsedArtifact)}</p>
            ) : null}
            {locations.length > 0 && !location && (
              <ul>
                {locations.map((item, index) => (
                  <li key={`${item.parse_run_id}-${index}`}>
                    Matched location {index + 1}: {locationDescription(item, parsedArtifact)}
                  </li>
                ))}
              </ul>
            )}
            {locations.length > 0 ? (
              locations.map((item, index) => {
                const contentUrl = documentContentUrl(
                  item.source_document_id,
                  item.location.page ?? undefined,
                );
                return contentUrl ? (
                  <a
                    key={`${item.source_document_id}-${index}`}
                    className="inline-flex min-h-11 items-center gap-2 underline"
                    href={contentUrl}
                    target="_blank"
                    rel="noreferrer"
                    aria-label={`Open source PDF${item.location.page === null ? '' : ` at page ${item.location.page}`} (opens in a new tab)`}
                  >
                    <FileSearch aria-hidden="true" className="size-4" />
                    Open source PDF
                    {item.location.page === null ? '' : ` at page ${item.location.page}`}
                  </a>
                ) : (
                  <span key={`${item.source_document_id}-${index}`}>Source PDF unavailable</span>
                );
              })
            ) : sourceId && documentContentUrl(sourceId) ? (
              <a
                className="inline-flex min-h-11 items-center gap-2 underline"
                href={documentContentUrl(sourceId)}
                target="_blank"
                rel="noreferrer"
                aria-label="Open source PDF (opens in a new tab)"
              >
                <FileSearch aria-hidden="true" className="size-4" />
                Open source PDF
              </a>
            ) : sourceId ? (
              <span>Source PDF unavailable</span>
            ) : null}
            <h3 className="font-medium">Recorded review decisions</h3>
            {decisionsError ? (
              <div role="alert">
                {decisionsError} <Button onClick={onRetryDecisions}>Retry decisions</Button>
              </div>
            ) : decisionsLoading ? (
              <Skeleton className="h-6 w-48" />
            ) : decisions.length ? (
              <DecisionHistory decisions={decisions} loading={false} error="" />
            ) : (
              <p>No review decisions recorded</p>
            )}
          </div>
        ) : null}
      </SheetContent>
    </Sheet>
  );
}
