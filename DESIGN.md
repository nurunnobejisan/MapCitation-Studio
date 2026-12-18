# MapCitation Studio design system

MapCitation Studio uses a compact dark design system based on the existing Tailwind + Leaflet dashboard. There is no design tool or component library; the source of truth is this file plus the inline CSS in `templates/index.html`.

## Tokens

| Token | Value | Purpose |
| --- | --- | --- |
| `--mc-bg` | `#020617` | Page background |
| `--mc-surface` | `rgba(15,23,42,0.82)` | Card surface |
| `--mc-surface-strong` | `rgba(2,6,23,0.92)` | Inputs and overlays |
| `--mc-border` | `rgba(148,163,184,0.14)` | Card borders |
| `--mc-border-strong` | `rgba(148,163,184,0.28)` | Interactive borders |
| `--mc-text` | `#e2e8f0` | Primary text |
| `--mc-muted` | `#94a3b8` | Secondary text |
| `--mc-accent` | `#22d3ee` | Accent / links |
| `--mc-accent-2` | `#a78bfa` | Secondary accent |
| `--mc-warning` | `#fbbf24` | Warnings |
| `--mc-danger` | `#fb7185` | Errors |
| `--mc-success` | `#34d399` | Success |
| `--mc-focus` | `#22d3ee` | Focus ring |
| `--mc-radius` | `0.75rem` | Card, field, and control radius |

## Component patterns

- Cards use `.panel` or `.card`. Keep one subtle border, a dark surface, and a soft shadow.
- Buttons use `.btn` with `.btn-primary`, `.btn-secondary`, `.btn-ghost`, or `.btn-danger`.
- Form fields use `.field`. Labels use `.label`.
- Primary actions use `.btn-primary`; secondary actions use `.btn-secondary`; quiet actions use `.btn-ghost`.
- Status messages use `.status` with `status-info`, `status-success`, or `status-error`.
- Map overlays use the existing Leaflet styling. Keep the center marker, tooltip, ring dots, and spinner.
- On screens ≤640px, form controls and buttons have at least a 44×44px touch target.

## Interaction and accessibility

- All controls have visible focus rings.
- Status and live regions use `aria-live="polite"`.
- The map container is focusable and labelled.
- The app does not disable browser zoom.
