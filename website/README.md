# Garnison website

The reference page for garnison.dev: product presentation, demo videos, getting started,
dashboard tour, every CLI command with an example, YAML and HTTP API reference, operations.

- `src/template.html`: shared shell (styles, theme and language switch, script).
- `src/body.en.html`, `src/body.fr.html`: the hand-written page in English and French, with
  markers for generated sections. Both must keep the same anchors (`id`); the build fails otherwise.
- Output: `index.html` (English) and `fr/index.html` (French, references from `docs/reference/*.fr.md`).
- Themes: System, Garnison (cream), White, Dark; the choice and the language are remembered in the
  browser. A first visit with a French browser goes to `fr/`.
- `scripts/build_website.py`: injects the CLI, YAML and API references (from
  `docs/reference/*.md`, themselves generated from the code) and the template catalogue,
  then writes `index.html` and `fr/index.html`, complete static pages. `--check` fails if it is out of date.
- `assets/`: dashboard screenshots (WebP), demo videos (MP4), favicon.

Deploy: serve this folder as static files (Caddy `file_server`, any CDN). Nothing to build
on the server. Regenerate after a change to the CLI, the resources or the templates:

```bash
python scripts/gen_reference.py && python scripts/build_website.py
```

Screenshots and the 2-minute demo are recorded against a real instance with Playwright
(`scripts/record_demo.js`).
