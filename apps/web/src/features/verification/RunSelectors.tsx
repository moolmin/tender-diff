import { useNavigate } from '@tanstack/react-router';
import { FileText } from 'lucide-react';
import { Button } from '@/components/ui/button';
import { Label } from '@/components/ui/label';
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select';
import { LineageMarker } from '@/components/workspace';
import { useDocuments, useExtractionRuns, useParseRuns } from '@/features/documents/api';
import type {
  DocumentResponse,
  ExtractionRunResponse,
  ParseRunResponse,
} from '@/features/documents/types';

export function RunSelectors({
  documents,
  document,
  extractionRuns,
  selectedRun,
  parseRuns,
  selectedParse,
  documentsQuery,
  parseQuery,
  extractionQuery,
  updateSearch,
}: {
  documents: DocumentResponse[];
  document: DocumentResponse | undefined;
  extractionRuns: ExtractionRunResponse[];
  selectedRun: ExtractionRunResponse | undefined;
  parseRuns: ParseRunResponse[];
  selectedParse: ParseRunResponse | undefined;
  documentsQuery: ReturnType<typeof useDocuments>;
  parseQuery: ReturnType<typeof useParseRuns>;
  extractionQuery: ReturnType<typeof useExtractionRuns>;
  updateSearch: (change: { parse: string }) => Promise<void>;
}) {
  const navigate = useNavigate({ from: '/tenders/$tenderId/review' });
  // A fragment keeps these nodes direct children of the workspace's spaced section.
  return (
    <>
      <div className="grid gap-3 rounded-lg border bg-card p-3 sm:grid-cols-3">
        <div className="space-y-1.5">
          <Label htmlFor="review-document" className="text-xs text-muted-foreground">
            Source document
          </Label>
          <Select
            value={document?.id ?? ''}
            onValueChange={(value) =>
              void navigate({
                search: (old) => ({
                  ...old,
                  document: value,
                  run: undefined,
                  parse: undefined,
                  execution: undefined,
                  location: undefined,
                  inspect: undefined,
                }),
              })
            }
          >
            <SelectTrigger id="review-document">
              <SelectValue placeholder="Choose a document" />
            </SelectTrigger>
            <SelectContent>
              {documents.map((item) => (
                <SelectItem key={item.id} value={item.id}>
                  {item.filename} · {item.kind}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="review-extraction-run" className="text-xs text-muted-foreground">
            Extraction run
          </Label>
          <Select
            value={selectedRun?.id ?? ''}
            disabled={!document}
            onValueChange={(value) =>
              void navigate({
                search: (old) => ({
                  ...old,
                  run: value,
                  parse: undefined,
                  execution: undefined,
                  inspect: undefined,
                  location: undefined,
                }),
              })
            }
          >
            <SelectTrigger id="review-extraction-run">
              <SelectValue placeholder="Choose a successful run" />
            </SelectTrigger>
            <SelectContent>
              {extractionRuns.map((item) => (
                <SelectItem key={item.id} value={item.id}>
                  {item.id} · {item.started_at}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
        <div className="space-y-1.5">
          <Label htmlFor="review-parse-run" className="text-xs text-muted-foreground">
            Parse run
          </Label>
          <Select
            value={selectedParse?.id ?? ''}
            disabled={!document}
            onValueChange={(value) => void updateSearch({ parse: value })}
          >
            <SelectTrigger id="review-parse-run">
              <SelectValue placeholder="Choose a parse artifact" />
            </SelectTrigger>
            <SelectContent>
              {parseRuns.map((item) => (
                <SelectItem key={item.id} value={item.id}>
                  {item.id} · {item.started_at}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </div>
      </div>
      {documentsQuery.hasNextPage && (
        <p className="text-xs text-muted-foreground">
          More documents may exist in the loaded list.
        </p>
      )}
      {documentsQuery.hasNextPage && (
        <Button
          variant="outline"
          onClick={() => void documentsQuery.fetchNextPage()}
          disabled={documentsQuery.isFetchingNextPage}
        >
          Load more documents
        </Button>
      )}
      {document && parseQuery.hasNextPage && (
        <p className="text-xs text-muted-foreground">
          More parse runs may exist in the loaded list.
        </p>
      )}
      {document && parseQuery.hasNextPage && (
        <Button
          variant="outline"
          onClick={() => void parseQuery.fetchNextPage()}
          disabled={parseQuery.isFetchingNextPage}
        >
          Load more parse runs
        </Button>
      )}
      {document && extractionQuery.hasNextPage && (
        <p className="text-xs text-muted-foreground">
          More extraction runs may exist in the loaded list.
        </p>
      )}
      {document && extractionQuery.hasNextPage && (
        <Button
          variant="outline"
          onClick={() => void extractionQuery.fetchNextPage()}
          disabled={extractionQuery.isFetchingNextPage}
        >
          Load more extraction runs
        </Button>
      )}
      {document && (
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-1">
          <LineageMarker kind={document.kind} order={document.amendment_order} />
          <span className="font-medium">{document.filename}</span>
          <span className="font-mono text-xs break-all text-muted-foreground">{document.id}</span>
          {!selectedParse && (
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <FileText aria-hidden="true" className="size-3.5" />
              Choose a parse run with an available artifact before verifying.
            </span>
          )}
        </div>
      )}
    </>
  );
}
