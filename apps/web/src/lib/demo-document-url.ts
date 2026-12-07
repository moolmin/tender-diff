let documentUrls: Record<string, string> = {};

export function setDemoDocumentUrls(urls: Record<string, string>) {
  documentUrls = urls;
}

export function demoDocumentUrl(id: string, page?: number) {
  const url = documentUrls[id];
  return url && `${url}${page === undefined ? '' : `#page=${page}`}`;
}
