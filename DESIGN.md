# TenderDiff Design Guidelines

This is the implementation contract for TenderDiff's light-mode application. It defines a focused, evidence-first procurement workspace using TenderDiff's muted lavender identity and the existing shadcn/ui components.

The CSS custom properties in `apps/web/src/styles/tokens.css` and `@theme inline` mappings in `apps/web/src/styles/theme.css` are the canonical source for actual colors, fonts, radii, and semantic token values. This document defines how those tokens and components are used; it must not become a second source of token values.

## Product principles

- Put tender identity, current facts, amendment changes, source evidence, and uncertainty ahead of decoration.
- Use neutral surfaces for structure. Reserve muted lavender for TenderDiff identity, selected navigation, and keyboard focus.
- Show source facts separately from extracted interpretations, verification, and derived review actions.
- Keep the interface compact and calm, with enough room to scan long procurement names and evidence details.
- Use text, icons, and structure with color for every consequential status. Color alone never communicates meaning.

## Application shell

- On desktop, use a 240px sidebar and a flexible main area. The sidebar may collapse to the existing 48px icon rail; icon-only controls need tooltips and accessible names.
- Use a flat shell with a near-white sidebar and white, full-height workspace. Separate them with a subtle 1px structural divider; do not inset, round, or shadow the workspace.
- Keep the sidebar visually quieter than the workspace. Use a near-white surface, a subtle divider, and compact navigation rows. Do not wash the full sidebar with lavender.
- Use a 48px shell header. Align its toggle, breadcrumb, and any page actions vertically; avoid a second toolbar unless the page has real controls that need it.
- When a page needs real filters or sorting, use a 40px toolbar directly above its content; keep toolbar controls 32–36px high and separate it from the table with spacing rather than another full-width border.
- Main content starts 24px below the shell header and uses 24px horizontal padding, increasing to 28px on larger screens. Set a 1152px content maximum for list pages; detail workspaces may use available width when comparison requires it.
- Keep the workspace full height. Let long content scroll within the page without hiding focus or sticky controls.

## Sidebar and navigation

- The brand row is 48px high. Keep the mark small and lavender; do not use a filled brand block as a large navigation accent.
- Primary navigation rows are 32px high with 12px horizontal padding, 8px icon-to-label gap, and 14px labels. Group labels use 11px medium text and muted foreground.
- Use Lucide icons at 16px with a consistent 1.75px stroke. Align icons to the center of a 16px box.
- Hover uses a visibly distinct neutral surface. Active navigation uses a soft lavender surface and accessible purple foreground with stronger text weight, plus `aria-current`; do not add a loud border or saturated fill.
- Tender tabs use a purple label and clean underline when active; inactive labels use the secondary text tier. Do not round the active tab or use lavender hover surfaces.
- Focus-visible uses the semantic ring and remains visible against both sidebar and workspace surfaces. Disabled items use muted text and reduced opacity, with a discoverable explanation when the reason is not obvious.
- At mobile widths, use the existing shadcn sheet behavior. Closing the sheet returns focus to its trigger; navigation must remain reachable by keyboard.

## Type and icon hierarchy

- Use self-hosted Geist Variable for interface text and Geist Mono Variable for tender IDs, document IDs, and aligned numeric values.
- Page titles: 20px / 28px, weight 600, slight negative tracking. Section titles: 15px / 22px, weight 600. Body: 14px / 20px. Use foreground, secondary, and muted text tiers. Secondary labels: 12px / 16px. Avoid essential content below 12px.
- Table headers and metadata use 12px / 16px, medium weight. Numeric columns use tabular figures and consistent alignment.
- Use sentence case and concise labels. Do not use all-caps headings for visual decoration.
- Prefer human-readable labels, with raw codes available as accessible secondary detail. Truncate long identifiers only when the full value remains accessible and provide an explicit copy action.
- Use Lucide React only for interface icons. Standard sizes are 16px in navigation and tables, 20px for a compact empty-state mark, and 14px for inline status. Use 1.75px stroke where configurable.
- Decorative icons are hidden from assistive technology. Icon-only actions have a visible tooltip and accessible label.

## Spacing and component sizing

- Use Tailwind's default spacing scale. Prefer 4px increments; use 8px for tight groups, 12px between related controls, 16px between content groups, and 24px between sections.
- Standard buttons and navigation controls are at least 32px high. Form controls are 36px high or larger. Preserve a 44px minimum touch target on mobile where layout allows.
- Keep single-line table rows about 40px high and two-line rows about 52px high; content may determine row height. Do not shrink text to fit: truncate only secondary metadata and retain an accessible full value.
- Avoid nested cards. Use a border to define a meaningful data region, not every grouping of text.

## Surfaces, borders, and elevation

- Use the near-white sidebar, white workspace, bordered controls and data containers, and overlay as the four structural levels. Do not introduce extra shades for decorative panels.
- Use the stylesheet's semantic background, card, muted, border, sidebar, and popover tokens. Components must not contain raw color values.
- Prefer a 1px low-contrast border for tables, inputs, and overlays. Use separators only when proximity and whitespace cannot communicate grouping.
- Controls use the small radius token; bordered data containers and panels inside the workspace use the medium radius token. The workspace shell itself is never rounded; dialogs may use the large radius token. Avoid pill styling except for compact status labels where it improves scanning.
- Use a restrained control shadow on outline buttons, inputs, and selects. Ghost buttons stay flat and use a neutral hover surface. Keep static workspace regions and ordinary content sections flat; use raised elevation only when it communicates a meaningful interaction or hierarchy. Never increase shadow automatically on hover. Use one consistent overlay elevation for popovers, dropdowns, dialogs, and sheets.
- Shared overlapping surfaces use the semantic stacking tokens in `tokens.css`; portals still need deliberate layer ordering because z-index cannot escape a containing stacking context.

## Tables and procurement information

- Use semantic tables for genuinely tabular data, with a clear header row and stable column alignment. Use 40px header rows, content-driven rows around 40px for one line and 52px for two, and subtle horizontal separators.
- Keep tender title and authority together. Put stable identifiers in Geist Mono; align dates and status consistently; right-align currency and use tabular numerals.
- On narrow screens, allow the table region to scroll horizontally with a clear minimum width. Keep the tender identity column available first and do not clip keyboard focus.
- Show change type, verification, and human review as separate concepts. Use distinct text and icon labels as well as semantic colors. Missing facts remain unknown; conflicting evidence remains visibly unresolved.
- Do not make rows look interactive unless they have a real navigation or action. Use buttons and links only for implemented actions.

## Empty, loading, and error states

- Empty states explain what belongs here and why the space is empty. Use a small icon, a short heading, one concise sentence, and an action only when that action exists.
- Loading states reserve the final content dimensions and use the existing Skeleton primitive. Avoid flashing full-page spinners for local content.
- Errors state what failed in plain language and provide a retry action only when retry is implemented. Keep error and empty states distinct.
- Development fixtures must be explicitly labeled, fictional, and guarded from production builds. Never imply that preview content is operational procurement data.

## Interaction and accessibility

- Use native links for navigation and buttons for actions. Preserve logical tab order, visible focus, accessible names, and keyboard-operable menus and sheets.
- Hover, selected, focus, pressed, and disabled states must be distinguishable without relying on color alone. Ensure text and focus-ring contrast against the surface behind them.
- Respect `prefers-reduced-motion`. Motion should communicate a state change, remain brief, and never carry status information by itself.
- Associate form labels, descriptions, and validation messages programmatically. Announce asynchronous results when users need to know they completed.

## Responsive behavior

- At 768px and wider, show the collapsible sidebar beside the flat white workspace.
- Below 768px, use the shadcn mobile sheet for navigation and keep the header at 48px.
- At 640px and below, use 16px main-content side padding. Stack page title and actions when needed; preserve readable labels and horizontal scroll for genuinely wide tables.
- Support widths down to 320px without page-level horizontal overflow. Keep controls usable at 200% zoom and allow long tender names and authority labels to wrap or truncate with an accessible full value.

## Implementation conventions

- Use Tailwind CSS v4 semantic utilities such as `bg-background`, `text-foreground`, `border-border`, and `ring-ring`.
- Reuse the existing shadcn primitives in `apps/web/src/components/ui/`. Keep tender-specific compositions in feature or layout components; add a shared primitive only when there is a concrete repeated need.
- Keep actual token values in `apps/web/src/styles/tokens.css`, mapped with CSS-first `@theme inline` in `apps/web/src/styles/theme.css`. Do not create a Tailwind v3 config or copy token values into TypeScript.
- Organize `tokens.css` into labeled sections for primitive colors, semantic colors, component/domain colors, typography, sizing, radius, elevation, stacking, and motion; omit categories without tokens. Keep `theme.css` focused on Tailwind utility mappings.
- Use `cn` from `apps/web/src/lib/utils.ts` for conditional class composition. Keep styling in utilities unless a reusable or browser-level rule is clearer in CSS.
- Do not add another component library, Storybook, or speculative design-system package.

## References

For component behavior, follow the [official shadcn/ui Sidebar documentation](https://ui.shadcn.com/docs/components/sidebar).
