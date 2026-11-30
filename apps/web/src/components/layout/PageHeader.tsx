type PageHeaderProps = {
  title: string;
  description?: string;
};

export function PageHeader({ title, description }: PageHeaderProps) {
  return (
    <div className="mb-5">
      <h1 className="text-xl leading-7 font-semibold tracking-tight">{title}</h1>
      {description && <p className="mt-1 text-sm leading-5 text-muted-foreground">{description}</p>}
    </div>
  );
}
