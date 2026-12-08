# TenderDiff Design Guidelines

This is the implementation contract for TenderDiff's light-mode application. It defines a focused, evidence-first procurement workspace using TenderDiff's muted lavender identity and the existing shadcn/ui components.

The CSS custom properties in `apps/web/src/styles/tokens.css` and `@theme inline` mappings in `apps/web/src/styles/theme.css` are the canonical source for actual colors, fonts, radii, and semantic token values. This document defines how those tokens and components are used; it must not become a second source of token values.

## Product principles

- Put tender identity, current facts, amendment changes, source evidence, and uncertainty ahead of decoration.
- Use soft neutral surfaces for structure and a visible but restrained purple for identity, primary actions, selection, and focus. Pale lavender marks selected navigation, selected rows, and subtle emphasis; tinted icon tiles mark record and document types. The result should feel calm and lightly tinted, never monochrome or loud.
- Show source facts separately from extracted interpretations, verification, and derived review actions.
- Keep the interface compact and calm, with enough room to scan long procurement names and evidence details.
- Use text, icons, and structure with color for every consequential status. Color alone never communicates meaning.

## Direction: record ledger with lineage

A tender is a versioned record, not a page of forms. Every tender screen shares one record header and tab bar, and each tab is a calm ledger of the record's sources, revisions, and derived outputs. The product's distinct visual element is lineage: a document's position in the recorded sequence and a revision's place in history are drawn the same way wherever they appear.

- **Lineage markers** (`LineageMarker`): a tinted mono tag for a source document's position — a document glyph on the violet tint for the original, `A1`, `A2` on the blue tint for confirmed amendments, and a dashed neutral `A?` for an amendment without a confirmed order. The label carries the meaning; the tint only separates document types. Use the `lg` 32px tile in the Documents list and document detail, and the small tag in the Overview document list, the evidence inspector, and the Review context line. Rails between placed documents use the `lineage-rail` token. The Documents list draws the hierarchy as a tree: amendments are indented one level under the original and joined by an elbow rail, with the filename in its own mono column; an unplaced amendment is indented but not joined.
- **Rails** connect only documents with a recorded position. Never connect an unplaced amendment, never draw arrows that imply an amendment replaces the original, and never imply that a paginated list is complete.
- **Revision rail**: Current state shows revision history as a vertical rail beside the tables on wide screens and below them on narrow screens. The current revision has a filled lavender marker and a `Current` tag; the viewed revision is tinted and tagged `Viewing`. Several revisions can share one as-of order.
- **Authority is drawn with the border**: solid borders hold authoritative records (current state, documents, verification history). Dashed borders hold non-authoritative material: extraction candidates, derived analysis, recommended actions, selected proposals, and empty states. Derived analysis also carries a `Derived` tag. Exception: Review extraction candidates and the Analysis tab use solid regions like the authoritative sections around them; the non-authoritative status is carried by an `Unverified` or `Derived` tag beside the section title instead.
- **Integrity statements** (coverage unknown, unverified, not obligations) stay on screen as quiet `Note` lines with an info icon. Demote them visually; never delete them.

## Application shell

- On desktop, use a 240px sidebar and a flexible main area. Pages use the available width and stay left-aligned; do not center a fixed-width column. The sidebar may collapse to the existing 48px icon rail through the full-width collapse row at the very bottom of the sidebar footer; icon-only controls need tooltips and accessible names.
- Use a flat shell: a soft neutral sidebar beside a white, full-height workspace, separated by a 1px divider. Grouped content (tables, property lists, panels) sits in white bordered regions. Do not inset, round, or shadow the workspace itself.
- Keep the sidebar visually quieter than the workspace. Use a near-white surface, a subtle divider, and compact navigation rows. Do not wash the full sidebar with lavender.
- There is no shell header. Top-level pages (Tenders, Evaluations) start with their page title; in the public demo only, a dismissible introduction callout precedes the Tenders title. Detail pages start with a back button and a slash-separated breadcrumb (`Tenders / tender title / tab`); the back button returns to the Tenders list. Avoid a second toolbar unless the page has real controls that need it.
- When a page needs real filters or sorting, use a 40px toolbar directly above its content; keep toolbar controls 32–36px high and separate it from the table with spacing rather than another full-width border.
- Main content starts 40px from the top of the workspace on desktop (16px below the mobile bar) and uses 16px horizontal padding, increasing to 32px from the `sm` breakpoint. Page header titles share a 36px row with their primary action so both sit on one center line.
- The tender record header shows a 40px violet `TintedIcon` tile (hidden below `sm`), the title (24px semibold), then one property line: buyer, created date, and a short tender ID with a copy action. The tender tab bar sticks to the top of the workspace, spans the full workspace width, and aligns its labels with the content edge.
- Wide tender tabs may use a main column plus a narrow aside (Overview: next steps and review status; Current state: revision rail). Grids use explicit `grid-cols-1` on narrow screens so wide tables cannot widen the page.
- Keep the workspace full height. Let long content scroll within the page without hiding focus or sticky controls.

## Sidebar and navigation

- The brand row is 48px high. The mark is a small 24px primary tile with a white glyph; do not enlarge it or repeat filled purple blocks in navigation.
- Primary navigation rows are 32px high with 12px horizontal padding, 8px icon-to-label gap, and 14px labels. Group labels use 12px medium text and muted foreground.
- Use Lucide icons at 16px with a consistent 1.75px stroke. Align icons to the center of a 16px box.
- Hover uses a visibly distinct neutral surface (`surface-hover`) for navigation, buttons, menu items, and rows; lavender is reserved for selection. Active navigation uses a soft lavender surface and accessible purple foreground with stronger text weight, plus `aria-current`; do not add a loud border or saturated fill.
- Inactive sidebar items use muted text and icons; the active item uses the lavender surface, accessible purple text and icon, and semibold weight.
- Tender tabs use muted labels; the active tab uses accessible purple text, semibold weight, and a 2px primary underline. Tab activity follows the path only, so in-tab search state never unmarks it. Do not round the active tab or use lavender hover surfaces.
- Focus-visible uses the semantic ring and remains visible against both sidebar and workspace surfaces. Disabled items use muted text and reduced opacity, with a discoverable explanation when the reason is not obvious.
- The public demo adds a `Resources` group below `Workspace` with a `GitHub` row styled like the navigation rows (GitHub's mark as an inline SVG, since Lucide has no brand icons, plus a trailing external-link icon). Above the collapse row, the footer holds a monochrome environment control: a flask on a neutral tile, `Public demo` in medium weight, muted `Experimental workspace`, and a subtle info icon. Its tooltip carries the replay explanation; selecting it reopens the Tenders introduction. Keep lavender off this control. On the collapsed rail, group spacing separates Workspace from Resources, and the flask and expand controls stay in separate bottom rows. The Tenders introduction is a solid, lightly lavender-tinted callout with a flask tile, a `Public demo` pill, and a muted disclosure line; its dismissal persists in demo-scoped local storage. None of this renders in the live application.
- At mobile widths, use the existing shadcn sheet behavior. Closing the sheet returns focus to its trigger; navigation must remain reachable by keyboard.

## Type and icon hierarchy

- Use self-hosted Pretendard Variable (dynamic subset from the `pretendard` package) for all interface text and Geist Mono Variable for tender IDs, document IDs, hashes, and aligned machine values.
- Page titles and the tender record title: 24px / 32px, weight 600, slight negative tracking. Section titles (`h2` element default): 15px / 22px, weight 600; subsection titles (`h3`, `h4`): 14px / 20px. Section headers may carry a muted count or context and right-aligned actions (`SectionHeader`). Body: 14px / 20px. Use foreground, secondary, and muted text tiers. Secondary labels: 12px / 16px. Avoid essential content below 12px.
- Table headers and metadata use 12px / 16px, medium weight. Numeric columns use tabular figures and consistent alignment.
- Use sentence case and concise labels. Do not use all-caps headings for visual decoration.
- Prefer human-readable labels, with raw codes available as accessible secondary detail. Show long identifiers in short form with `Identifier`: the first characters in muted Geist Mono, the full value in the tooltip and in visually hidden text. Provide an explicit copy action (`CopyButton`) where an identifier is likely to be reused, such as the record header and document detail.
- Format dates for display with `formatDate` and keep the raw timestamp in `dateTime` and `title`. Run, parse, and audit timestamps may stay verbatim in mono.
- Use Geist Mono only for identifiers, hashes, codes, enum values, and machine timestamps, not for ordinary procurement values.
- Use Lucide React only for interface icons. Standard sizes are 16px in navigation and tables, 20px for a compact empty-state mark, and 14px for inline status. Use 1.75px stroke where configurable.
- Decorative icons are hidden from assistive technology. Icon-only actions have a visible tooltip and accessible label.

## Spacing and component sizing

- Use Tailwind's default spacing scale. Prefer 4px increments; use 8px for tight groups, 12px between related controls, 16px between content groups, and 24px between sections.
- Buttons are 36px (default) or 32px (`sm`, used for section and row actions). Form controls are 36px high. Row-level actions such as `Inspect evidence` use ghost `sm` buttons with a leading icon. Preserve a 44px minimum touch target on mobile where layout allows.
- Keep single-line table rows about 40px high and two-line rows about 52px high; content may determine row height. Do not shrink text to fit: truncate only secondary metadata and retain an accessible full value.
- Avoid nested cards. Use a border to define a meaningful data region, not every grouping of text.

## Surfaces, borders, and elevation

- Use the soft neutral sidebar, white workspace, white bordered controls and data containers, and overlay as the four structural levels. Solid bordered regions use `bg-card`, so they stay white if the workspace background changes. Filter and comparison toolbars sit in one bordered white region. Do not introduce extra shades for decorative panels.
- Use the stylesheet's semantic background, card, muted, border, sidebar, and popover tokens. Components must not contain raw color values.
- Prefer a 1px low-contrast border for tables, inputs, and overlays. Use separators only when proximity and whitespace cannot communicate grouping.
- Controls use the small radius token; bordered data containers and panels inside the workspace use the medium radius token. The workspace shell itself is never rounded; dialogs may use the large radius token. Avoid pill styling except for compact status labels where it improves scanning.
- Use a restrained control shadow on outline buttons, inputs, and selects. Ghost buttons stay flat and use a neutral hover surface. Use the subtle panel shadow on primary record regions and data containers; leave ordinary text sections flat. Never increase shadow automatically on hover. Use one consistent overlay elevation for popovers, dropdowns, dialogs, and sheets.
- Shared overlapping surfaces use the semantic stacking tokens in `tokens.css`; portals still need deliberate layer ordering because z-index cannot escape a containing stacking context.

## Tables and procurement information

- Use semantic tables for genuinely tabular data. `base.css` sets element defaults: 36px header rows with 12px medium muted labels and no fill, 8px/12px cell padding, a border under the header, and subtle row separators. Keep table headers plain unless a list has a dedicated panel header. Tables are positioned so visually hidden cell content stays inside scrolled regions.
- Wrap tables in a single `rounded-lg border` region with horizontal scroll and a minimum width when needed. Use `table-fixed` with column widths when related tables must align.
- When a whole row navigates, stretch the row's primary link or button over the row and give the row a neutral hover; otherwise rows stay static. Selected rows use a light accent tint.
- Record lists (Tenders) are one white bordered panel with subtle elevation and horizontal row separators, not individual cards. Each row leads with the title in medium weight and the buyer beneath it, then the solicitation number in Geist Mono (labelled `Solicitation no.`, the term Canadian federal notices use; an em dash with accessible `Solicitation number not recorded` text when missing), a derived status label, the created date, and a muted trailing chevron that strengthens on hover. The list has no type icon. Columns join as the workspace widens (status from `sm`, date from `lg`, solicitation number from `xl`); on phones the status sits under the buyer. Status labels are pills with a 14px icon and a sentence-case label, one `stage-*` hue per stage so the column scans at a glance: `No documents` neutral gray, `Baseline pending` blue, `Open issues` attention orange with medium weight, and `Baseline established` cool teal. They describe workflow progress, never change or verification state: the attention orange is a redder hue than the amber of updated changes and review-needed verification, status labels use their own workflow palette, and the icon and label stay so color is never the only signal. Column labels sit in a quiet tinted header within the panel instead of repeating it per row. Internal IDs stay on the record header, not in the list. Long titles truncate on wide screens and show the full title in a tooltip only when cut off. The toolbar above the list holds a title, buyer, or solicitation number search on the left and, on the right, the live record count followed by `Filter` and `Sort` as matching ghost buttons. Each view control turns primary only while it changes the default view; `Sort` opens a `Sort by` radio menu and shows the chosen order (`Title A–Z`) in place of its label when it is not the default. Filters follow the Notion database pattern: `Filter` adds a condition chip below the toolbar and opens its popover, where checkboxes beside the stage pills pick any number of statuses (`Status is any of`); the chip summarizes the pick (`Status: Baseline pending +1`), tints lavender while active, stays until its trash action removes it. Search, filter, and sort cover loaded records only, live in the URL, and say `loaded` when more pages may exist. The record header shows the solicitation number only when one is recorded.
- Tinted tiles (`TintedIcon`) are decorative type markers on the record header and documents: violet for tenders and originals, blue for amendments. Keep them off green, amber, and red so they never read as change or verification states.
- Keep tender title and authority together. Put stable identifiers in Geist Mono; align dates and status consistently; right-align currency and use tabular numerals.
- On narrow screens, allow the table region to scroll horizontally with a clear minimum width. Keep the tender identity column available first and do not clip keyboard focus.
- Show change type, verification, and human review as separate concepts. Use distinct text and icon labels as well as semantic colors. Change operations are small tags (`Added`, `Updated`, `Removed`) with an icon on the change-type surface tokens; earlier values of an update are muted and struck through, later values are emphasized. In Changes, each recorded change is a card with Earlier and Later panes (or one unified pane): value words removed use `del` on the removed surface, words added use `ins` on the added surface, and beneath each value its stored evidence quotes appear inside parsed page text as source excerpts with the quote marked on the accent tint, the document's lineage marker, filename, and page. Excerpts are never word-diffed against each other, and an unlocated quote is shown as the stored quote with its reason. A sticky change summary groups the same rows by category (with an explicit `Uncategorized` group); its items are buttons that move focus to the card. Verification outcomes color only the icon with the verification tokens; the label carries the meaning, and `Eligible for human decision — not accepted` uses the review tone, never the verified tone.
- The evidence inspector leads with the stored source quote on a muted surface, followed by a compact property list (source document with lineage marker, location, evidence ID, document ID) and the source PDF link. Missing facts remain unknown; conflicting evidence remains visibly unresolved.
- Do not make rows look interactive unless they have a real navigation or action. Use buttons and links only for implemented actions.

## Empty, loading, and error states

- Empty states explain what belongs here and why the space is empty. Use a dashed-border region, a small muted icon without a tinted tile, a short heading, one concise sentence, and an action only when that action exists.
- Loading states reserve the final content dimensions and use the existing Skeleton primitive. Avoid flashing full-page spinners for local content.
- Errors state what failed in plain language and provide a retry action only when retry is implemented. Keep error and empty states distinct.
- Development fixtures must be explicitly labeled, fictional, and guarded from production builds. Never imply that preview content is operational procurement data.

## Evaluations

- Mode tabs follow the tender tab bar and are selected by path; the selected run is URL-owned. The Radix run selector keeps its short ID and status on the first line, with execution date and time plus provider on a muted second line; the live run count sits beside it. Present the selected run's full ID, status, provider, dataset, protocol, scoring version, created date, and distinct cohort · split pairs as labelled properties in one compact context region. Keep Interpretation caveats visible in labelled properties (scripted fake provider, redaction, and non-completed status) followed by a numbered limitations list; use muted styling, preserve API order, and show every limitation verbatim.
- The method comparison uses a compact toolbar for the `Cases` view toggle and `Show all metrics`. Group semantic, horizontally scrollable tables by cohort and split with explicit h3 labels. Use `table-fixed` with a shared fixed label column across every comparison and diagnostics table and equal method columns within each table; horizontal scrolling stays inside each table region. Present stored metric values prominently with numerator/denominator and contributing-case count as muted secondary text. Preserve null as `n/a`, missing method metrics as `Not applicable`, absent values as `No metric recorded`, and groups with no cases in the selected view as `No scored cases`. Keep metric help names specific, label oracle-assisted results as an upper bound with its ground-truth tooltip, and keep diagnostics separate with `Not comparable to baseline` and its explanatory note. Do not rank, color, or mark values as winners.
- Case results use a flat list with one whole-row link per case, subtle separators, neutral hover, visible focus, and a trailing chevron. Keep the case ID and quiet cohort · split tag distinct from a compact per-method grid with aligned Method, Status, and Headline result columns; show column labels once when the list has room. Method labels stay beside icon-and-text execution status, while result values use tabular figures and their fraction or metric and document-count context stays muted. Extraction rows summarize each strategy across their document records. Stack case identity above the method grid until the list container is wide enough for a side-by-side layout; prevent page overflow down to 320px. Case details show expected versus predicted values, evidence, decisions, operations, and execution measures, while raw artifacts stay inside a closed technical disclosure. Case outcomes always pair an icon with a text label and come from the scorer-derived outcomes the API returns; the browser never compares values itself, and an unavailable outcome is stated with its reason rather than inferred. Redacted quotes use a `Quote redacted` marker. Empty mode states explain how CLI runs reach the workspace and show the generic CLI example without an action.

## Interaction and accessibility

- Use native links for navigation and buttons for actions. In-page navigation links (`Open current state`, `View analysis`) are medium-weight primary text with a trailing arrow where they lead to another tab; suggested next steps are bordered full-width link rows.
- Headings that receive programmatic focus after navigation (`tabIndex=-1`) keep focus without drawing a ring. Preserve logical tab order, visible focus, accessible names, and keyboard-operable menus and sheets.
- Hover, selected, focus, pressed, and disabled states must be distinguishable without relying on color alone. Ensure text and focus-ring contrast against the surface behind them.
- Respect `prefers-reduced-motion`. Motion should communicate a state change, remain brief, and never carry status information by itself.
- Associate form labels, descriptions, and validation messages programmatically. Announce asynchronous results when users need to know they completed.

## Responsive behavior

- At 768px and wider, show the collapsible sidebar beside the flat white workspace.
- Below 768px, use the shadcn mobile sheet for navigation, opened from a 48px mobile-only bar at the top of the workspace. The sheet has its own close button, so the sidebar collapse control is desktop-only.
- At 640px and below, use 16px main-content side padding. Stack page title and actions when needed; preserve readable labels and horizontal scroll for genuinely wide tables.
- Support widths down to 320px without page-level horizontal overflow. Keep controls usable at 200% zoom and allow long tender names and authority labels to wrap or truncate with an accessible full value.

## Implementation conventions

- Use Tailwind CSS v4 semantic utilities such as `bg-background`, `text-foreground`, `border-border`, and `ring-ring`.
- Reuse the existing shadcn primitives in `apps/web/src/components/ui/`. Keep tender-specific compositions in feature or layout components; add a shared primitive only when there is a concrete repeated need.
- Keep actual token values in `apps/web/src/styles/tokens.css`, mapped with CSS-first `@theme inline` in `apps/web/src/styles/theme.css`. Do not create a Tailwind v3 config or copy token values into TypeScript.
- Shared workspace compositions (`Identifier`, `CopyButton`, `LineageMarker`, `SectionHeader`, `Note`, `formatDate`) live in `apps/web/src/components/workspace.tsx`. Reuse them instead of re-creating ID, lineage, or note styling in feature code.
- Organize `tokens.css` into labeled sections for primitive colors, semantic colors, component/domain colors, typography, sizing, radius, elevation, stacking, and motion; omit categories without tokens. Keep `theme.css` focused on Tailwind utility mappings.
- Use `cn` from `apps/web/src/lib/utils.ts` for conditional class composition. Keep styling in utilities unless a reusable or browser-level rule is clearer in CSS.
- Do not add another component library, Storybook, or speculative design-system package.

## References

For component behavior, follow the [official shadcn/ui Sidebar documentation](https://ui.shadcn.com/docs/components/sidebar).
