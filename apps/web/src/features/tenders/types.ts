export type Tender = {
  id: string;
  title: string;
  buyer: string | null;
  created_at: string;
};

export type CreateTenderInput = { title: string; buyer?: string | null };
