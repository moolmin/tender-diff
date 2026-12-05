export type Tender = {
  id: string;
  title: string;
  buyer: string | null;
  solicitation_number: string | null;
  created_at: string;
};

/** Workflow stage derived by the API from persisted records; not a tender fact. */
export type TenderStage =
  'no_documents' | 'baseline_pending' | 'open_issues' | 'baseline_established';

export type TenderListItem = Tender & { stage: TenderStage };

export type CreateTenderInput = {
  title: string;
  buyer?: string | null;
  solicitation_number?: string | null;
};
