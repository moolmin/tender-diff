import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import snapshot from './snapshot.json';
import { apiFetch } from '@/lib/api/client';
import './replay';
import {
  documentContentUrl,
  listDocuments,
  listExtractionRuns,
  listParseRuns,
  registerDocument,
  runExtraction,
  runParsing,
} from '@/features/documents/api';
import { createTender, getTender, listTenders } from '@/features/tenders/api';
import {
  getConflicts,
  getCoverage,
  getIssues,
  getState,
  establishBaseline,
  recordDecision,
} from '@/features/review/api';
import {
  getHistory,
  getEvidence,
  getEvidenceExcerpts,
  getSourceDocument,
} from '@/features/state/api';
import { analyze } from '@/features/analysis/api';
import { listVerificationResults, verifyCandidate } from '@/features/verification/api';
import { applyAmendment, resolveAmendment } from '@/features/reconciliation/api';

const tender = snapshot.responses['/api/tenders?limit=100&offset=0'][0];
const tenders = snapshot.provenance.tenders.map(({ tender_id, documents }) => ({
  id: tender_id,
  documentIds: documents.map(({ document_id }) => document_id),
  analysis: snapshot.analysis.filter(({ response }) => response.tender_id === tender_id),
  evidenceIds: Object.entries(snapshot.evidence_by_id)
    .filter(([, value]) => value.evidence[0].tender_id === tender_id)
    .map(([id]) => id),
}));
const tenderId = tender.id;
const documentIds = tenders.flatMap(({ documentIds }) => documentIds);
const fetchMock = vi.fn(() => {
  throw new Error('demo called fetch');
});

beforeEach(() => {
  vi.stubEnv('VITE_APP_MODE', 'demo');
  vi.stubGlobal('fetch', fetchMock);
  fetchMock.mockClear();
});
afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
});

describe('demo replay', () => {
  it('returns cloned GET data, ignoring query order and fragments', async () => {
    const url = '/api/tenders?offset=0&limit=100#ignored';
    const first = await apiFetch<(typeof tender)[]>(url);
    expect(first[0].id).toBe(tenderId);
    first[0].title = 'changed in cache';
    expect((await apiFetch<(typeof tender)[]>(url))[0].title).toBe(tender.title);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('fails closed for missing reads and unmatched analysis', async () => {
    await expect(apiFetch('/api/missing')).rejects.toMatchObject({
      status: 404,
      code: 'demo_snapshot_missing',
    });
    await expect(
      apiFetch(`/api/tenders/${tenderId}/analysis`, { method: 'POST', body: '{}' }),
    ).rejects.toMatchObject({ status: 404, code: 'demo_snapshot_missing' });
    await expect(
      apiFetch(`/api/tenders/other/analysis`, {
        method: 'POST',
        body: JSON.stringify(snapshot.analysis[0].request),
      }),
    ).rejects.toMatchObject({ code: 'demo_snapshot_missing' });
  });

  it('matches every recorded analysis body regardless of key order', async () => {
    for (const { request, response } of snapshot.analysis) {
      const reversed = Object.fromEntries(Object.entries(request).reverse());
      expect(
        await apiFetch(`/api/tenders/${response.tender_id}/analysis`, {
          method: 'POST',
          body: JSON.stringify(reversed),
        }),
      ).toEqual(response);
      await analyze(
        response.tender_id,
        request.baseline_state_id,
        request.target_state_id,
        'proposal_artifact_run_ids' in request ? (request.proposal_artifact_run_ids ?? []) : [],
      );
    }
  });

  it('composes repeated evidence IDs and rejects an unknown ID', async () => {
    for (const { id, evidenceIds } of tenders) {
      const ids = evidenceIds.slice(0, 2);
      expect(ids).toHaveLength(2);
      const evidence = await getEvidence(id, ids);
      const excerpts = await getEvidenceExcerpts(id, ids);
      expect(evidence.evidence.map((item) => item.id)).toEqual(ids);
      expect(excerpts.items.map((item) => item.evidence.id)).toEqual(ids);
      await expect(getEvidence(id, [...ids, 'missing'])).rejects.toMatchObject({
        code: 'demo_snapshot_missing',
      });
      await expect(getEvidenceExcerpts(id, ['missing'])).rejects.toMatchObject({
        code: 'demo_snapshot_missing',
      });
      const otherTender = tenders.find((candidate) => candidate.id !== id)!;
      await expect(getEvidence(otherTender.id, ids)).rejects.toMatchObject({
        code: 'demo_snapshot_missing',
      });
    }
  });

  it('rejects mutations from each feature before any network request', async () => {
    const file = new File(['%PDF'], 'fixture.pdf', { type: 'application/pdf' });
    const mutations = [
      () => createTender({ title: 'test', solicitation_number: 'test' }),
      () => registerDocument(tenderId, file, 'original', '', ''),
      () => runParsing(documentIds[0]),
      () => runExtraction(documentIds[0]),
      () =>
        recordDecision(tenderId, 'execution', {
          decision: 'accept',
          rationale: '',
          decided_at: '',
        }),
      () => establishBaseline(tenderId, {} as Parameters<typeof establishBaseline>[1]),
      () => resolveAmendment(tenderId, {} as Parameters<typeof resolveAmendment>[1]),
      () => applyAmendment(tenderId, '{}'),
      () => verifyCandidate(tenderId, {} as Parameters<typeof verifyCandidate>[1]),
    ];
    for (const mutate of mutations)
      await expect(mutate()).rejects.toMatchObject({ status: 403, code: 'demo_read_only' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('covers recorded tender, document, review, verification, state, and evaluation reads', async () => {
    expect((await listTenders()).map(({ id }) => id).sort()).toEqual(
      tenders.map(({ id }) => id).sort(),
    );
    for (const { id, documentIds } of tenders) {
      expect((await getTender(id)).id).toBe(id);
      const documents = await listDocuments(id);
      expect(documents.map((item) => item.id).sort()).toEqual([...documentIds].sort());
      for (const documentId of documentIds) {
        await getSourceDocument(documentId);
        await listParseRuns(documentId);
        await listExtractionRuns(documentId);
      }
      await Promise.all([
        getState(id),
        getHistory(id),
        getConflicts(id),
        getIssues(id),
        getCoverage(id),
      ]);
    }
    for (const url of Object.keys(snapshot.responses).filter((key) =>
      key.includes('/verification-results?'),
    )) {
      const id = new URL(url, 'http://demo.invalid').pathname.split('/')[3];
      const query = new URL(url, 'http://demo.invalid').searchParams;
      await listVerificationResults(id, {
        extractionRunId: query.get('extraction_run_id')!,
        parseRunId: query.get('parse_run_id')!,
        limit: Number(query.get('limit')),
        offset: Number(query.get('offset')),
        ...(query.has('current_state')
          ? {
              currentState: query.get('current_state') as Parameters<
                typeof listVerificationResults
              >[1]['currentState'],
            }
          : {}),
        ...(query.has('source_match')
          ? {
              sourceMatch: query.get('source_match') as Parameters<
                typeof listVerificationResults
              >[1]['sourceMatch'],
            }
          : {}),
        ...(query.has('reverification_eligible')
          ? { reverificationEligible: query.get('reverification_eligible') === 'true' }
          : {}),
      });
    }
    for (const url of Object.keys(snapshot.responses).filter((key) =>
      key.startsWith('/api/evaluations/'),
    ))
      await apiFetch(url);
    for (const url of Object.keys(snapshot.responses)) await apiFetch(url);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('uses bundled PDF URLs and leaves unknown documents without a link', () => {
    expect(documentContentUrl(documentIds[0], 3)).toMatch(/\.pdf(?:\?[^#]+)?#page=3$/);
    expect(documentContentUrl('missing')).toBeUndefined();
    expect(fetchMock).not.toHaveBeenCalled();
  });
});

it('uses the live fetch path when mode is live', async () => {
  vi.stubEnv('VITE_APP_MODE', 'live');
  const liveFetch = vi.fn().mockResolvedValue(Response.json({ ok: true }));
  vi.stubGlobal('fetch', liveFetch);
  await apiFetch('/api/live-check');
  expect(liveFetch).toHaveBeenCalledWith('/api/live-check', expect.anything());
});
