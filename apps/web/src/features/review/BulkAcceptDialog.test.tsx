import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { render, screen } from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import { afterEach, expect, it, vi } from 'vitest';
import type { VerificationExecution, VerificationResultItem } from '@/features/verification/types';
import { BulkAcceptDialog } from './BulkAcceptDialog';

const tender = '11111111-1111-4111-8111-111111111111';
afterEach(() => vi.unstubAllGlobals());

function row(
  id: string,
  candidate_index: number,
  evidence_index: number,
  policy = 'eligible_for_human_decision',
): VerificationResultItem {
  const candidate = { collection: 'requirements', candidate_index, evidence_index };
  const inputs = {
    extraction_run_id: 'run',
    extraction_artifact_sha256: 'a'.repeat(64),
    document_kind: 'original',
    candidate,
    source_document_id: 'doc',
    source_sha256: 'a'.repeat(64),
    parse_artifact: null,
  };
  const execution = {
    id,
    tender_id: tender,
    record_sequence: 1,
    recorded_at: null,
    verification: {
      policy_version: 'v',
      inputs,
      resolution: { status: 'resolved', diagnostic: null },
      source_match: { status: 'unique', diagnostic: null, locations: [] },
      semantic: { status: 'unsupported', rule_id: null, diagnostic: null },
    },
    policy: {
      status: policy,
      reason: 'source_matched_text_requires_human_judgment',
      verification_policy_version: 'v',
    },
  } as unknown as VerificationExecution;
  return {
    candidate,
    inputs,
    current_state: 'current',
    current_basis: 'recorded_order',
    current_execution: execution,
    reverification_eligible: false,
    reverification_reason: null,
    history: {
      total: 1,
      current_version: 1,
      earlier_version: 0,
      unsequenced: 0,
      decisions_on_other_executions: 0,
    },
  } as VerificationResultItem;
}

it('accepts one clue per undecided candidate and skips decided ones', async () => {
  const posts: string[] = [];
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL, init?: RequestInit) => {
      const path = String(input);
      const id = path.split('/verification-executions/')[1]?.split('/')[0];
      if (path.endsWith('/effective-decision'))
        return Response.json({
          verification_execution_id: id,
          status: id === 'decided' ? 'effective' : 'none',
          decision: null,
        });
      if (path.endsWith('/decisions') && init?.method === 'POST') {
        posts.push(id!);
        expect(JSON.parse(String(init.body))).toMatchObject({
          decision: 'accept',
          rationale: 'Checked against the RFP',
        });
        return Response.json({ id: `decision-${id}` }, { status: 201 });
      }
      throw new Error(`Unexpected ${path}`);
    }),
  );
  const rows = [
    row('second-clue', 0, 1),
    row('first-clue', 0, 0),
    row('decided', 1, 0),
    row('not-eligible', 2, 0, 'review_required'),
    row('clean-clue', 3, 0),
    {
      ...row('reviewed-earlier', 3, 1),
      history: { ...row('x', 3, 1).history, decisions_on_other_executions: 1 },
    },
  ];
  render(
    <QueryClientProvider client={new QueryClient()}>
      <BulkAcceptDialog
        tenderId={tender}
        rows={rows}
        label={(item) => ({
          title: `candidate ${item.candidate.candidate_index}`,
          value: `value ${item.candidate.candidate_index}`,
        })}
      />
    </QueryClientProvider>,
  );
  const user = userEvent.setup();
  await user.click(screen.getByRole('button', { name: 'Accept 2 eligible candidates…' }));
  expect(screen.getByText('value 0')).toBeInTheDocument();
  expect(screen.queryByText('candidate 2')).not.toBeInTheDocument();
  expect(screen.queryByText('candidate 3')).not.toBeInTheDocument();
  expect(screen.getByText('2 eligible clues; the first is used')).toBeInTheDocument();

  await user.click(screen.getByRole('button', { name: 'Accept 2 candidates' }));
  expect(screen.getByRole('alert')).toHaveTextContent('Enter a rationale.');
  expect(posts).toEqual([]);

  await user.type(screen.getByLabelText('Rationale'), 'Checked against the RFP');
  await user.click(screen.getByRole('button', { name: 'Accept 2 candidates' }));
  expect(await screen.findByRole('status')).toHaveTextContent(
    '1 accepted. 1 skipped because a decision already exists.',
  );
  expect(posts).toEqual(['first-clue']);
});
