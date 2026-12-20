# Brand

The sbmlutils mark shows a reaction. Three reactants on the left connect through a single vermilion square to three products on the right. The two branches form brackets around the reaction node. The same square grid, colours and type link sbmlutils to [sbmlsim](https://matthiaskoenig.github.io/sbmlsim/brand/), whose abacus represents simulation over time.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/brand/logo-dark.svg">
  <img src="docs/images/brand/logo.svg" width="358" height="96" alt="sbmlutils">
</picture>

## The mark

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/brand/mark-dark.svg">
  <img src="docs/images/brand/mark.svg" width="96" height="96" alt="sbmlutils reaction mark">
</picture>

Each species occupies a 3 × 3 square on a 15 × 15 grid. The branches are one unit wide. The reaction node occupies 4% of the field and carries the only accent. In one colour, the two branches still identify the reaction.

Use the mark alone at 16 px or larger. At small sizes, use the pixel-aligned favicons. For the full logo, keep the mark at least 20 px high and leave a quarter of its height clear on every side. The SVG includes this space.

## Colour and type

Use graphite for text on light backgrounds and frost on dark backgrounds. Reserve vermilion for focus, active controls and link underlines. Keep buttons and other surfaces neutral.

| Role | Light | Dark |
| --- | --- | --- |
| Canvas | `#f7f7f5` | `#121416` |
| Surface | `#ffffff` | `#1b1e21` |
| Rule | `#d6d9dc` | `#2e3338` |
| Ink | `#1d2024` | `#eceef0` |
| Muted ink | `#4a5157` | `#aab2b9` |
| Accent | `#d2462a` | `#e5553a` |

The lowercase wordmark uses JetBrains Mono Medium with optical spacing. Its outlines are part of the SVG. Use [JetBrains Mono](docs/stylesheets/fonts/OFL-JetBrainsMono.txt) for code and values and [Public Sans](docs/stylesheets/fonts/OFL-PublicSans.txt) for headings, body text and controls. Both fonts are served locally under the SIL Open Font License 1.1.

## Downloads

| File | Light | Dark | One colour |
| --- | --- | --- | --- |
| Logo | [logo.svg](docs/images/brand/logo.svg) | [logo-dark.svg](docs/images/brand/logo-dark.svg) | [logo-mono.svg](docs/images/brand/logo-mono.svg) |
| Mark | [mark.svg](docs/images/brand/mark.svg) | [mark-dark.svg](docs/images/brand/mark-dark.svg) | [mark-mono.svg](docs/images/brand/mark-mono.svg) |

- **Browser icons** include an [adaptive SVG](docs/images/brand/favicon.svg), a [multi-size ICO](docs/images/brand/favicon.ico) and PNGs at [16 px](docs/images/brand/favicon-16x16.png) and [32 px](docs/images/brand/favicon-32x32.png).
- **App icons** use a graphite tile at [180 px](docs/images/brand/apple-touch-icon.png), [192 px](docs/images/brand/android-chrome-192x192.png) and [512 px](docs/images/brand/android-chrome-512x512.png). See the [web manifest](docs/site.webmanifest) and [licence note](docs/images/brand/LICENSE-NOTE.txt).

## Rebuild the artwork

The [mark source](scripts/brand.py) uses the shared family exporter. Maintainers need a trusted copy of the family workspace containing `src/family.py` and `src/export.py`, the Cairo library, ImageMagick with `convert` and uv. From the sbmlutils checkout, run the following command with the path to the workspace.

```bash
uv run scripts/brand.py /path/to/brand
```

The script uses the local JetBrains Mono font and an isolated copy of the exporter. It writes the resulting artwork to `docs/images/brand/`. The family workspace stays unchanged.
