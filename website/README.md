# joflux website

This folder is the source of the joflux documentation site,
<https://netspeedy.github.io/joflux/>, built with Astro and Starlight. The pages are
Markdown and MDX in `src/content/docs`, and some of them use components that only
render on the site, so read the docs there rather than here. The files in the
repository's [`docs/`](../docs/) folder are pointers to the site.

The components and styles are the same in every netspeedy docs site and use the
`ns-` prefix; s3ctl's site is the standard they follow. What's particular to joflux,
such as its name, description, links and footer columns, is in `src/lib/site.ts`.
The sidebar groups, their colours and icons, and which header tab shows which group
are defined in `src/lib/sections.ts` and matched to the sidebar in
`astro.config.mjs` by label.

## Working on it

You need Node, at least the version in `engines` in `package.json`. Run these from
the repository root:

```bash
make website-install   # npm ci, from package-lock.json
make website-dev       # local server with live reload
make website-build     # production build into website/dist/
make website-check     # every page, the search index, icons, share card and internal links
make website-test      # theme, header, tabs, version menu and an archived line in headless Chrome
make website-capture   # desktop and phone screenshots in both themes into website/.captures/
```

`make website-check` reads `website/dist`, so it always runs after the build. `make
website-test` builds its own copies into `website/.test/`. The first `website-test`
or `website-capture` downloads the Chrome build Puppeteer pins. Search only works in
a build, not under `website-dev`, because Pagefind indexes the finished pages.

Only the latest release line's pages live here, so don't copy pages into
per-version folders; older lines are rebuilt from git when they're archived. Keep
links between pages root-relative (`/joflux/...`) so those builds can rewrite them.
