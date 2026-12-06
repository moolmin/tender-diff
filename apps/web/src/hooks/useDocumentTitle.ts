import { useEffect } from 'react';
import { useTender } from '@/features/tenders/api';

export function useDocumentTitle(page: string, tenderId?: string, enabled = true) {
  const tender = useTender(tenderId ?? '', false);
  const title = `${page}${tenderId && tender.data?.title ? ` · ${tender.data.title}` : ''} | TenderDiff`;
  useEffect(() => {
    if (enabled) document.title = title;
  }, [enabled, title]);
}
