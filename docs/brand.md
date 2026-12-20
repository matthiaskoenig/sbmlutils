# Brand

The sbmlutils mark shows a reaction. Three reactants on the left connect through a single vermilion square to three products on the right. The two branches form brackets around the reaction node. The same square grid, colours and type link sbmlutils to [sbmlsim](https://matthiaskoenig.github.io/sbmlsim/brand/), whose abacus represents simulation over time.

<div class="brand-board brand-board--wide">
<figure class="brand-ground--light"><img src="../images/brand/logo.svg" width="358" alt="sbmlutils logo on a light background"><figcaption>Light background</figcaption></figure>
<figure class="brand-ground--dark"><img src="../images/brand/logo-dark.svg" width="358" alt="sbmlutils logo on a dark background"><figcaption>Dark background</figcaption></figure>
</div>

## The mark

<div class="brand-board">
<figure class="brand-ground--light"><img src="../images/brand/mark.svg" width="96" height="96" alt="Graphite reactants and slate products"><figcaption>Light</figcaption></figure>
<figure class="brand-ground--dark"><img src="../images/brand/mark-dark.svg" width="96" height="96" alt="Frost reactants and mist products"><figcaption>Dark</figcaption></figure>
<figure class="brand-ground--light"><span class="brand-row"><img src="../images/brand/favicon-16x16.png" width="16" height="16" alt="16 px favicon"><img src="../images/brand/favicon-32x32.png" width="32" height="32" alt="32 px favicon"></span><figcaption>16 and 32 px</figcaption></figure>
<figure class="brand-ground--light"><img src="../images/brand/apple-touch-icon.png" width="96" height="96" alt="App icon on a graphite tile"><figcaption>App icon</figcaption></figure>
</div>

Each species occupies a 3 × 3 square on a 15 × 15 grid. The branches are one unit wide. The reaction node occupies 4% of the field and carries the only accent. In one colour, the two branches still identify the reaction.

Use the mark alone at 16 px or larger. At small sizes, use the pixel-aligned favicons. For the full logo, keep the mark at least 20 px high and leave a quarter of its height clear on every side. The SVG includes this space.

## Colour and type

Use graphite for text on light backgrounds and frost on dark backgrounds. Reserve vermilion for focus, active controls and link underlines. Keep buttons and other surfaces neutral.

| Role | Light | Dark |
| --- | --- | --- |
| Canvas | <span class="brand-color"><span class="brand-swatch" style="--swatch: #f7f7f5"></span><code>#f7f7f5</code></span> | <span class="brand-color"><span class="brand-swatch" style="--swatch: #121416"></span><code>#121416</code></span> |
| Surface | <span class="brand-color"><span class="brand-swatch" style="--swatch: #ffffff"></span><code>#ffffff</code></span> | <span class="brand-color"><span class="brand-swatch" style="--swatch: #1b1e21"></span><code>#1b1e21</code></span> |
| Rule | <span class="brand-color"><span class="brand-swatch" style="--swatch: #d6d9dc"></span><code>#d6d9dc</code></span> | <span class="brand-color"><span class="brand-swatch" style="--swatch: #2e3338"></span><code>#2e3338</code></span> |
| Ink | <span class="brand-color"><span class="brand-swatch" style="--swatch: #1d2024"></span><code>#1d2024</code></span> | <span class="brand-color"><span class="brand-swatch" style="--swatch: #eceef0"></span><code>#eceef0</code></span> |
| Muted ink | <span class="brand-color"><span class="brand-swatch" style="--swatch: #4a5157"></span><code>#4a5157</code></span> | <span class="brand-color"><span class="brand-swatch" style="--swatch: #aab2b9"></span><code>#aab2b9</code></span> |
| Accent | <span class="brand-color"><span class="brand-swatch" style="--swatch: #d2462a"></span><code>#d2462a</code></span> | <span class="brand-color"><span class="brand-swatch" style="--swatch: #e5553a"></span><code>#e5553a</code></span> |

<p class="brand-sample brand-sample--display">sbmlutils</p>
<p class="brand-sample brand-sample--text">Create and validate SBML models</p>
<p class="brand-sample brand-sample--code">model.reaction.HK</p>

The lowercase wordmark uses JetBrains Mono Medium with optical spacing. Its outlines are part of the SVG. Use [JetBrains Mono](stylesheets/fonts/OFL-JetBrainsMono.txt) for code and values and [Public Sans](stylesheets/fonts/OFL-PublicSans.txt) for headings, body text and controls. Both fonts are served locally under the SIL Open Font License 1.1.

## Downloads

| File | Light | Dark | One colour |
| --- | --- | --- | --- |
| Logo | [logo.svg](images/brand/logo.svg) | [logo-dark.svg](images/brand/logo-dark.svg) | [logo-mono.svg](images/brand/logo-mono.svg) |
| Mark | [mark.svg](images/brand/mark.svg) | [mark-dark.svg](images/brand/mark-dark.svg) | [mark-mono.svg](images/brand/mark-mono.svg) |

- **Browser icons** include an [adaptive SVG](images/brand/favicon.svg), a [multi-size ICO](images/brand/favicon.ico) and PNGs at [16 px](images/brand/favicon-16x16.png) and [32 px](images/brand/favicon-32x32.png).
- **App icons** use a graphite tile at [180 px](images/brand/apple-touch-icon.png), [192 px](images/brand/android-chrome-192x192.png) and [512 px](images/brand/android-chrome-512x512.png). See the [web manifest](site.webmanifest) and [licence note](images/brand/LICENSE-NOTE.txt).

## Rebuild the artwork

The [mark source](https://github.com/matthiaskoenig/sbmlutils/blob/develop/scripts/brand.py) uses the shared family exporter. Maintainers need a trusted copy of the family workspace containing `src/family.py` and `src/export.py`, the Cairo library, ImageMagick with `convert` and uv. From the sbmlutils checkout, run the following command with the path to the workspace.

```bash
uv run scripts/brand.py /path/to/brand
```

The script uses the local JetBrains Mono font and an isolated copy of the exporter. It writes the resulting artwork to `docs/images/brand/`. The family workspace stays unchanged.
