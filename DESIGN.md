# MapCitation Studio design system

MapCitation Studio uses a compact light design system based on the existing Tailwind + Leaflet dashboard. There is no design tool or component library; the source of truth is this file plus the inline CSS in `templates/index.html`.

## Tokens

| Token | Value | Purpose |
| --- | --- | --- |
| `--mc-bg` | `#f8fafc` | Page background |
| `--mc-surface` | `#ffffff` | Card surface |
| `--mc-surface-strong` | `#ffffff` | Inputs and overlays |
| `--mc-border` | `#e2e8f0` | Card borders |
| `--mc-border-strong` | `#cbd5e1` | Interactive borders |
| `--mc-text` | `#0f172a` | Primary text |
| `--mc-muted` | `#475569` | Secondary text |
| `--mc-accent` | `#0284c7` | Accent / links |
| `--mc-accent-2` | `#7c3aed` | Secondary accent |
| `--mc-warning` | `#b45309` | Warnings |
| `--mc-danger` | `#be123c` | Errors |
| `--mc-success` | `#047857` | Success |
| `--mc-focus` | `#0284c7` | Focus ring |
| `--mc-radius` | `0.75rem` | Card, field, and control radius |
| `--mc-shadow` | `0 1px 2px rgba(15, 23, 42, 0.06)` | Shadow |

Dark theme (`html[data-theme="dark"]`) overrides these tokens with slate/navy surfaces, light text, and cyan/violet accents.

## Component patterns

- Cards use `.panel` or `.card`. Keep one subtle border, a white surface, and a soft shadow.
- Buttons use `.btn` with `.btn-primary`, `.btn-secondary`, `.btn-ghost`, or `.btn-danger`.
- Form fields use `.field`. Labels use `.label`.
- Primary actions use `.btn-primary`; secondary actions use `.btn-secondary`; quiet actions use `.btn-ghost`.
- Status messages use Tailwind utility classes (`status` region with `role="status"`).
- Map overlays use the existing Leaflet styling. Keep the center marker, tooltip, ring dots, and spinner.
- On screens ≤640px, form controls and buttons have at least a 44×44px touch target.
- Ring circles get the `map-ring` class and draw their outline with a short staggered dash animation.
- Preview pins reveal in small batches (`.pin-reveal`) for performance; reduced motion renders all at once.
- Generate/export shows an indeterminate progress bar and loading button state.
- Animations are disabled under `prefers-reduced-motion`.

## Interaction and accessibility

- All controls have visible focus rings.
- Status and live regions use `aria-live="polite"`.
- The map container is focusable and labelled.
- The app does not disable browser zoom.
- Theme toggle is keyboard-operable (`aria-pressed`, clear label) and defaults to light.
