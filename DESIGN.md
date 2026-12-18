# MapCitation Studio design system

MapCitation Studio adopts the **SEO-Studio** design language (see the
[SEO-Studio DESIGN.md](../SEO-Studio/DESIGN.md) / `nurunnobejisan/SEO-Studio`):
a dense, trustworthy operator-console canvas — light gray-blue surfaces,
near-black slate text, and a **single signature lime brand accent** reserved
for primary actions, focus rings, and the map center marker. There is no
design tool or component library; the source of truth is this file plus the
inline CSS in `templates/index.html` (which mirrors the SEO-Studio tokens
from `src/app/globals.css`).

**If this file and the code disagree, the code wins** — fix this file in the
same change.

## Tokens

### Surfaces & text (light)

| Token | Value | Purpose |
| --- | --- | --- |
| `--mc-bg` | `#f5f6f8` | Page canvas |
| `--mc-surface` | `#ffffff` | Card / panel surface |
| `--mc-surface-strong` | `#ffffff` | Inputs and overlays |
| `--mc-surface-2` | `#f9fafb` | Inset panels, secondary buttons |
| `--mc-border` | `#e4e7ec` | Hairline card borders |
| `--mc-border-strong` | `#d0d5dd` | Interactive borders |
| `--mc-text` | `#101828` | Primary text |
| `--mc-muted` / `--mc-text-muted` | `#5d6b82` | Secondary text |
| `--mc-subtle` | `#98a2b3` | Placeholders, tertiary text |

### Accent & semantic status (light)

| Token | Value | Purpose |
| --- | --- | --- |
| `--mc-accent` | `#a3d11b` | **Brand lime** — primary CTA, focus ring, center marker |
| `--mc-accent-fg` | `#121c00` | Text on lime |
| `--mc-accent-soft` | `rgb(163 209 27 / 0.22)` | Focus halo, soft brand fills |
| `--mc-accent-2` | `#2563eb` | Link / info blue (spinner, attribution) |
| `--mc-warning` | `#8a4c00` | Warning text (soft bg `#faf0e0`, line `#d98c10`) |
| `--mc-danger` | `#b91c22` | Error text (soft bg `#fbe9eb`, line `#e5484d`) |
| `--mc-success` | `#116e34` | Success text (soft bg `#e5f4eb`) |
| `--mc-focus` | `#a3d11b` | `:focus-visible` outline |

Rules (same as SEO-Studio):

- Brand lime is the **single** chromatic accent. Never as a large background
  wash, never in a gradient.
- No gradient headlines, no gradient buttons, no glow shadows, no
  glassmorphism/blur orbs. Cards are flat white panels with hairline
  borders and the specular `--mc-shadow`; elevation is for overlays only.
- Semantic status colors pair soft backgrounds with their `-fg` text color.

### Dark theme (`html[data-theme="dark"]`)

| Token | Value |
| --- | --- |
| `--mc-bg` | `#090c14` |
| `--mc-surface` | `#101522` |
| `--mc-surface-2` | `#161d2e` |
| `--mc-border` / `--mc-border-strong` | `#242d42` / `#384664` |
| `--mc-text` / `--mc-muted` / `--mc-subtle` | `#f3f6fc` / `#a0acc2` / `#707c94` |
| `--mc-accent` | `#a8db22` (same lime family, brighter for dark) |
| `--mc-accent-2` | `#7db4ff` |
| `--mc-warning` / `--mc-danger` / `--mc-success` | `#fdd68a` / `#fea3a6` / `#92f2b6` |

### Shape, type, motion

- Radius: `--mc-radius-sm` 8px (inputs, buttons) · `--mc-radius` 12px
  (cards, map) · `--mc-radius-lg` 20px · full for pills.
- Shadows: `--mc-shadow` (specular, flat) for cards; `--mc-shadow-md` for
  popovers/toasts. No colored glows.
- Font: **Geist Sans** (Geist Mono for coordinates/data) loaded from the
  Fontsource CDN; system-ui fallback. Headings use tight letter-spacing
  (`tracking-tight`) and `text-wrap: balance`.
- Density: 11–14px helper/body text, compact card padding, hairline
  dividers. Overlines are 11px/600 uppercase with `tracking-[0.16em]`.
- Motion: `cubic-bezier(0.22, 1, 0.36, 1)` / `cubic-bezier(0.2, 0.8, 0.2, 1)`,
  durations 150–280ms. All non-essential animation is disabled under
  `prefers-reduced-motion`.

## Component patterns

- Cards use `.panel` or `.card`. Keep one hairline border, white surface,
  and the specular shadow — no hover lift, no hover glow.
- Buttons use `.btn` with `.btn-primary` (lime bg, `--mc-accent-fg` text),
  `.btn-secondary` (surface bg + strong border), `.btn-ghost`, or
  `.btn-danger`.
- Form fields use `.field`. Labels use `.label` (12px, medium, muted —
  not uppercase).
- Status messages use Tailwind utility classes on the `status` region
  (`role="status"`): rose = error, amber = warning, emerald = success,
  cyan = info (all remapped to the SEO-Studio semantic palette via
  `tailwind.config`).
- Map overlays keep the existing Leaflet styling; the center marker and
  ring legend use the lime brand.
- On screens ≤640px, form controls and buttons have at least a 44×44px
  touch target.
- Ring circles get the `map-ring` class and draw their outline with a
  short staggered dash animation.
- Preview pins reveal in small batches (`.pin-reveal`); reduced motion
  renders all at once.
- Generate/export shows an indeterminate progress bar (solid lime) and a
  loading button state.

## Interaction and accessibility

- All controls have visible focus rings (`--mc-focus`, 2px outline).
- Status and live regions use `aria-live="polite"`.
- The map container is focusable and labelled.
- The app does not disable browser zoom.
- Theme toggle is keyboard-operable (`aria-pressed`, clear label) and
  defaults to light.
- Interactive targets are ≥24×24px (44×44px on touch/mobile).
