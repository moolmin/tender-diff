# TenderDiff Design Guidelines

This document defines the intended visual language and implementation conventions for the frontend. It is a design contract, not a description of implemented UI. The app stylesheet will become the canonical source of actual token values when the design system is introduced.

## Design principles

- Build a refined, Linear-inspired productivity workspace without copying another product's interface.
- Prioritize readable procurement facts, amendment history, evidence, and uncertainty over decoration.
- Use neutral surfaces, compact layouts, subtle borders, and restrained shadows. Reserve lavender for brand emphasis and focus.
- Keep hierarchy and interaction states predictable. Pair color with text, iconography, or structure.
- Treat the interface as a review aid: derived interpretations and action items must remain distinguishable from source facts.

## Brand and color

Use a soft lavender identity against cool, near-neutral surfaces. These are proposed starting values in OKLCH; refine them in the implementation stylesheet after contrast checks. Do not encode these values into components.

| Primitive | Proposed value | Use |
| --- | --- | --- |
| `brand-100` | `oklch(0.96 0.025 295)` | Soft lavender tint |
| `brand-300` | `oklch(0.84 0.075 295)` | Decorative or selected tint |
| `brand-500` | `oklch(0.62 0.16 295)` | Brand accent |
| `brand-700` | `oklch(0.46 0.14 295)` | Strong accent and accessible text on light surfaces |
| `neutral-0` | `oklch(1 0 0)` | Raised surface |
| `neutral-50` | `oklch(0.985 0.003 285)` | App canvas |
| `neutral-100` | `oklch(0.965 0.004 285)` | Secondary surface |
| `neutral-200` | `oklch(0.92 0.006 285)` | Border and divider |
| `neutral-600` | `oklch(0.52 0.015 285)` | Muted text |
| `neutral-900` | `oklch(0.22 0.015 285)` | Primary text |

### Token architecture

1. **Primitive tokens** describe the palette and are not used directly by feature components.
2. **Semantic UI tokens** describe purpose: `background`, `foreground`, `card`, `muted`, `muted-foreground`, `border`, `input`, `ring`, `primary`, `primary-foreground`, `secondary`, `accent`, `destructive`, and their shadcn/ui-compatible equivalents.
3. **Tailwind utilities** map semantic CSS custom properties to utility names via `@theme inline`; component markup uses utilities such as `bg-background`, `text-foreground`, `border-border`, and `ring-ring`.
4. **Component variants** express interaction and emphasis (for example, primary, secondary, outline, and destructive buttons) using semantic tokens, never raw palette values.

Define actual values as CSS custom properties in the main stylesheet, then map them with `@theme inline`. Keep light mode as the initial theme; dark mode is a future option and should reuse semantic token names. Use OKLCH for new color values where practical. Keep Tailwind's default spacing scale.

### Change and verification colors

Change type and evidence verification are separate dimensions. Give each a semantic label and icon or text treatment as well as color; do not make color the only signal.

| Meaning | Semantic token direction | Suggested hue |
| --- | --- | --- |
| Added | `change-added` | Green |
| Modified | `change-modified` | Amber |
| Removed | `change-removed` | Red |
| Unchanged | `change-unchanged` | Neutral |
| Source verified | `verification-verified` | Muted green |
| Unverified | `verification-unverified` | Neutral |
| Conflicting evidence | `verification-conflict` | Red/orange |
| Needs human review | `verification-review` | Amber |

API connectivity states use separate `status-*` semantic tokens: connected uses muted green, pending uses amber, unavailable uses red, and unknown uses neutral. Brand tokens remain reserved for product identity and primary interaction emphasis.

Verification means that a source reference or excerpt was checked according to the defined verification process. It does not establish that an interpretation is semantically correct. Keep semantic correctness, evidence verification, and human review status as distinct fields and visual signals. Missing or conflicting facts remain visibly unknown or unresolved.

## Typography and iconography

- Self-host Geist variable fonts for interface text and Geist Mono variable for identifiers, codes, and aligned numeric values. Provide sensible system fallbacks.
- Use a compact type scale with comfortable line height for dense content. Use weight, size, and spacing to establish hierarchy; avoid tiny body text.
- Use Lucide React icons consistently. Pair unfamiliar or consequential icons with visible labels or accessible names; decorative icons are hidden from assistive technology.

## Spacing, sizing, borders, and elevation

- Keep Tailwind's default spacing scale. Prefer consistent scale values over one-off spacing.
- Make controls comfortably targetable even in dense tables. Use compact rows, but preserve adequate hit areas and clear focus indicators.
- Use subtle neutral borders to separate workspace regions. Reserve shadows for layered surfaces such as menus, dialogs, and the evidence inspector.
- Use modest, consistent radii: smaller on controls and table containers, larger on cards and overlays. Avoid pill shapes except for compact status badges.

## Application layout and navigation

- Use a persistent, compact primary navigation for Tenders and Evaluations; keep tender-specific navigation within its workspace.
- Organize a tender workspace around Overview, Requirements, Changes, Documents, and Action items, following the product information architecture. Evidence opens contextually, not as a separate primary destination.
- Keep the page title, tender identity, and current review context visible. Use responsive layouts that preserve the primary content before secondary panels.
- Use familiar links for navigation and buttons for actions. Make active navigation state apparent beyond color alone.

## Data tables and amendment timeline

- Tables should support quick scanning: concise column labels, aligned values, stable row rhythm, restrained separators, and clear empty/loading/error states.
- Keep change type, review state, and key requirement text visible without forcing users to open a row. Avoid truncating source meaning without an accessible way to inspect it.
- Present amendments in explicit chronological order, with date/order, source document, and processing or review state. Make the responsible amendment clear for each change; do not imply causality where it is unknown.
- Show prior and current values together for a modified requirement. Preserve unaffected requirements as unchanged rather than hiding them in a way that implies deletion.

## Evidence inspector

- Open evidence in a contextual side panel or drawer so the user retains the current requirement or change context.
- Show the source document, page or location when available, excerpt, and relevant amendment. Distinguish quoted source text from extracted or generated interpretation.
- Represent unavailable source details as unknown. A matching excerpt indicates source support, not semantic correctness.
- Provide a predictable close action and preserve the user's place in the main workflow.

## Interaction, states, and motion

- Provide visible hover, focus-visible, pressed, selected, disabled, loading, empty, success, and error states where relevant. Disabled controls must remain understandable; loading states should avoid unexpected layout shifts.
- Support keyboard operation, logical focus order, visible focus, and Escape to dismiss transient overlays. Return focus to the invoking control when a dialog or drawer closes.
- Keep motion brief and functional: use it to communicate state changes or panel transitions, not as decoration. Respect `prefers-reduced-motion` and avoid motion as the only status cue.
- Use native semantic elements and accessible names. Associate form labels and errors with controls; announce asynchronous status changes where appropriate.

## Frontend styling conventions

- Configure Tailwind CSS v4 through `@tailwindcss/vite` in Vite and import Tailwind from the application stylesheet. Prefer CSS-first configuration with `@theme` and `@theme inline`; do not introduce a v3 `tailwind.config.js` or `@tailwind base/components/utilities` unless a documented compatibility need requires it.
- Keep custom properties and semantic theme values in the stylesheet. It is the source of truth; avoid parallel token copies in TypeScript or component-local hardcoded colors.
- Use shadcn/ui-compatible semantic variables and components where useful. Use Class Variance Authority (CVA) for meaningful component variants, and `clsx` with `tailwind-merge` for conditional and conflict-aware class composition.
- Use semantic utility classes in React markup. Keep custom CSS for cases utilities cannot express clearly; avoid `@apply` as a default abstraction.
- Keep component state and accessible behavior explicit in React. Do not add a component library layer or styling abstraction without a concrete repeated need.

## Anti-patterns

- Hardcoded color values in feature components or using the brand lavender for every status.
- Communicating change, verification, or review state through color alone.
- Treating source verification as proof of semantic correctness, or presenting model interpretation as an authoritative tender fact.
- Silently resolving missing, ambiguous, or conflicting evidence.
- Dense layouts with tiny text, click targets, or unlabeled icon-only actions.
- Heavy shadows, decorative gradients, excessive rounding, gratuitous animation, or copied layouts from another product.
- Tailwind v3 setup patterns, duplicate token sources, unnecessary custom spacing scales, or speculative shared components.

## Implementation references

- [Tailwind CSS with Vite](https://tailwindcss.com/docs/installation/using-vite) and [theme variables / `@theme inline`](https://tailwindcss.com/docs/theme)
- [shadcn/ui theming](https://ui.shadcn.com/docs/theming) and [Tailwind v4 guidance](https://ui.shadcn.com/docs/tailwind-v4)
- [React Quick Start](https://react.dev/learn) and [Vite CSS and JSX features](https://vite.dev/guide/features.html)
