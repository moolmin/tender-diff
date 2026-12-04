---
name: frontend-development
description: Implement, refactor, or review TenderDiff frontend components, styling, responsive behavior, and UI. Use for frontend implementation, component development, styling, responsive changes, or visual review.
---

# TenderDiff Frontend Development

Use this workflow for focused frontend changes. `AGENTS.md` defines engineering conventions, `DESIGN.md` defines visual principles, and the CSS files define actual token values; follow those sources instead of copying their contents here.

## Understand

- Read `AGENTS.md` and `DESIGN.md`; check relevant requirements in `docs/product.md` and current priorities in `ROADMAP.md`.
- Inspect the affected routes and components. Establish what is implemented, the intended scope, and any existing behavior that must remain.

## Discover and reuse

- Inspect `apps/web/src/components/ui/` and nearby application components before adding anything. Prefer existing shadcn/ui primitives; consult [official shadcn/ui component documentation](https://ui.shadcn.com/docs/components) when behavior or setup is unclear.
- Reuse existing components, hooks, utilities, and semantic tokens. Keep shared primitives in `components/ui/` and application compositions in their relevant layout or feature area.
- Check `apps/web/components.json` and the Vite configuration for shadcn aliases and project setup. Do not add another UI library or duplicate existing helpers.

## Implement

- Keep styles in `apps/web/src/styles/`: `index.css` imports Tailwind and the ordered token, theme, and base files. `tokens.css` owns canonical values; `theme.css` maps them with `@theme inline`.
- Use Tailwind CSS v4's CSS-first setup and semantic utilities. Do not add a Tailwind v3 config, duplicate token values, or runtime-generated utility names.
- Compose conditional classes with `cn()` from `apps/web/src/lib/utils.ts`. Keep short class lists inline; group longer `cn()` arguments by layout, sizing, surfaces, typography, interaction, motion, responsive, conditional, and consumer overrides. Preserve CVA variants and class conflict precedence.
- Use shared semantic z-index tokens from `tokens.css` for overlapping layers; use local stacking only for component-specific needs. Check portal and containing stacking contexts.
- Prefer CSS responsive utilities for presentation. Use `useIsMobile` or another hook only when behavior changes by viewport. Preserve the established compact, neutral, lavender-accented identity and accessible states.
- Follow file-based TanStack Router conventions under `apps/web/src/routes/`; generated route files are tooling output. Follow the Prettier and Tailwind class ordering configured by `apps/web/package.json` and the existing formatting setup.

## Validate

- Inspect affected UI behavior in a browser when relevant. When the change affects layout or viewport behavior, inspect it at desktop and mobile widths. Verify interactions, overlays, and stacking where affected.
- Check behavior affected by the change proportionately: keyboard navigation and visible focus, accessible names, reduced-motion behavior, applicable loading, empty, error, success, and disabled states, API integration and error handling, and design-system consistency.
- Run relevant automated checks: from the repository root use `make check` for lint, formatting, backend tests, and web build; for focused web checks use `npm run lint`, `npm run format:check`, `npm run typecheck`, and `npm run build` in `apps/web`.
- Report automated checks separately from observed browser behavior. If a required browser is unavailable, report the limitation and do not claim visual verification; the milestone workflow treats a required unavailable browser check as blocking.

## Review

- Review the final diff for scope, accidental behavior changes, duplicated components or styles, and values that should remain centralized.
- Update a relevant roadmap checklist item only after its acceptance criteria and validation are complete; leave unrelated items unchanged.
- Report implementation decisions, checks actually run and their results, and remaining limitations.
