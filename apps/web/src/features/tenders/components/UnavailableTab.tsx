export function UnavailableTab({ name, description }: { name: string; description: string }) {
  return (
    <section className="mt-8 rounded-lg border border-dashed px-6 py-12 text-center">
      <h2 className="font-medium">{name} is not available yet</h2>
      <p className="mt-1 text-sm text-muted-foreground">{description}</p>
    </section>
  );
}
