const uuidPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const optionalString = (value: unknown) => (typeof value === 'string' ? value : undefined);
export const optionalUuid = (value: unknown) =>
  typeof value === 'string' && uuidPattern.test(value) ? value : undefined;
