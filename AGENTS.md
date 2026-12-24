# Repository Guidelines

## Project Structure & Ownership

- Keep the package in `src/joflux/` and its tests in `tests/`. `cli.py` holds
  the parser and one handler per stage; the GitHub and Forgejo API clients,
  config loading and the JSON state files each have their own module.
- joflux runs on the Python 3.11+ standard library alone. PyYAML is the
  optional `yaml` extra. Don't add a runtime dependency: the Homebrew formula
  installs the wheel with `pip --no-deps`, so anything else would be missing
  there.
- Keep first-party automation, packaging and release assets at the root, under
  `.github/`, `scripts/` and `website/`.
- Treat `website/` as a first-party release surface, not a throwaway demo. It
  is the joflux documentation, built with Astro and Starlight; the pages are
  Markdown and MDX in `website/src/content/docs`.
- User-facing documentation lives in the site, not in `docs/`. The files in
  `docs/` are pointers kept so old links still land somewhere; don't add
  guides there.
- When CLI behaviour, options, defaults, config keys, output files or exit codes
  change, update the matching site pages in the same change, and the README
  where it covers the same thing. `test_cli_reference_covers_every_flag` in
  `tests/test_docs.py` fails when an option is added or removed without
  updating `website/src/content/docs/reference/cli.mdx`.
- The mark, the README banner, the social cards and the site's icons all come
  from `scripts/readme/build_readme_hero.py` via `make readme-hero`, which needs
  `uv` and Chrome or Chromium. Change the generator, not the generated files. If
  you change the headline's words, measure them again with
  `uv run scripts/readme/measure_headline.py` and update `ADVANCE` in the
  generator. GitHub has no API for social previews, so
  `assets/joflux-social-card.png` is uploaded by hand in the repository
  settings.
- Each sidebar group has its own colour and icon, and each header tab owns
  some of the groups and shows only those in its sidebar. Both are in
  `website/src/lib/sections.ts`, matched to the sidebar in
  `website/astro.config.mjs` by label, so adding or renaming a group means
  updating `sections` and `tabs` there.
- The site's components and styles are shared with the other netspeedy docs
  sites, so their classes, custom properties and elements use the neutral
  `ns-` prefix and they don't name joflux. s3ctl's site is the standard, so
  carry design changes over from there rather than diverging. What's
  particular to joflux (its name, description, links, footer columns and the
  home page's directory line) lives in `website/src/lib/site.ts`, and the
  pages written for joflux are `HomeTop.astro`, `InstallTabs.astro` and
  `src/pages/404.astro`, alongside the content, `astro.config.mjs`,
  `src/lib/sections.ts` and the mark's colour in `theme.css`. Keep it that
  way, so a change to a shared file can be copied between the sites as it is.
- The docs are versioned by release line. Only the latest line lives in
  `website/src/content/docs`; never copy pages into per-version folders. When a
  new minor ships, the release workflow rebuilds the outgoing line from git with
  `SITE_ARCHIVE=vX.Y`, which serves it under `/joflux/vX.Y/`, and the Pages
  workflow publishes it beside the latest. Keep page links root-relative
  (`/joflux/...`): archived builds rewrite them into their own line.
- Keep the website out of `.github/`. Dependabot stopped being able to open npm
  pull requests for manifests under `.github/` in June 2026 (its create-PR call
  is rejected as "invalid or unauthorized changes"), which is why it lives at
  the root.

## Build, Lint, and Test Commands

- Install the package with its development tools:
  ```bash
  make install-dev
  ```
- Format with black and isort, or check the formatting:
  ```bash
  make fmt
  make fmt-check
  ```
- Run pylint and the tests:
  ```bash
  make lint
  make test
  ```
- Build the wheel and source distribution, and smoke test the CLI:
  ```bash
  make build
  make smoke
  ```
- Lint the workflow YAML the way CI does:
  ```bash
  yamllint .github/workflows .github/dependabot.yml .github/release-drafter.yml .yamllint
  ```
- Build the docs site, then validate the built output (pages, search index,
  icons, share card, every internal link and whether the svgo override in
  `website/package.json` is still needed). The check reads `website/dist`, so
  it always runs after the build. The build always runs
  `astro build --force`: Astro doesn't notice edits to the Markdown plugins in
  `website/src/lib`, so a cached build could keep pages rendered by the old
  code:
  ```bash
  make website-install
  make website-build
  make website-check
  ```
- When `make website-check` says the svgo override can go or holds svgo back,
  remove or update it in the same pull request as the svgo bump, usually
  Dependabot's, with a freshly written `website/package-lock.json`. Never
  remove it on its own while svgo still wants the old css-what major, which
  would bring the unpatched css-what back.
- Drive the site in headless Chrome: the theme controls, the header and its
  tabs, the version menu and an archived line. It builds its own latest and
  archived copies under `website/.test/`, so it needs no release metadata:
  ```bash
  make website-test
  ```
- Screenshot the built site in both themes at desktop and phone widths, into
  `website/.captures/`:
  ```bash
  make website-capture
  ```
- Serve the site with live reload while editing pages with `make website-dev`.
  When Astro detects an agent it starts the server in the background and returns,
  so stop it afterwards with `cd website && npx astro dev stop`.
  `website/README.md` covers the folder and its targets for contributors; keep
  it in step when they change, and keep publishing steps out of it.

## Python Style & Quality Rules

- black and isort at a line length of 100, and pylint clean with the project's
  settings in `pyproject.toml`.
- Keep the stages independent. Each one reads the previous stage's JSON from
  the output directory and writes its own, so a stage can be re-run on its own.
- Favour clear, operator-facing errors that name the repository, the stage and
  the API call that failed.
- Keep exit codes stable: 0 for success, 1 when a stage partly failed or an API
  call errored, 2 for a config problem or a missing state file.
- Tokens come from the environment (`JOFLUX_GITHUB_TOKEN`,
  `JOFLUX_FORGEJO_TOKEN`, `JOFLUX_CODEBERG_TOKEN`) or the config file. Never
  log them or write them into the output files.
- Log through `src/joflux/logging.py`: a fixed event phrase and its fields,
  `LOGGER.info(event("Migrating", repo=..., index=..., total=...))`, never a
  sentence with values in it. The stage is the component, and the API clients
  log on `LOGGER.getChild("github")` or `"forgejo"`. Each stage logs exactly one
  `Run finished` line with `result`, its counts and `duration`, after
  `main()`'s `Run started`; a failure logs an ERROR with `error=` before it.
  Advice for the reader goes in a `hint` field.
- `LogFormat`, `Event` and the helpers beside them are a copy of infra-backup's
  formatter (`backup/infra_backup.py` in netspeedy/containers), reflowed for
  black at 100 columns and Python 3.11, with docstrings for pylint. It leaves
  out infra-backup's S3 library component and its command table; helpers joflux
  doesn't call, such as `startup()` and `log_size()`, stay so the copy is
  whole. `setup_logging()` is joflux's own: it reads `JOFLUX_LOG_FORMAT`
  (`console` or `json`). Change it with the other copies, and keep
  `tests/test_logging.py` as the one test of the format.

## Workflow & Security Rules

- Treat workflow changes as security-sensitive. Keep GitHub Actions permissions
  least-privilege and scoped to the jobs that need them.
- Pull requests should validate code and packaging without gaining access to
  release or publish credentials.
- `archive` changes the GitHub originals. Keep its confirmation prompt, and
  never make it run as part of another stage.
- Releases are tagged `vMAJOR.MINOR.PATCH`, and
  `scripts/release/next-release.sh` picks the next one from the commit
  subjects since the last tag: `feat:` is a minor, `!` or `BREAKING CHANGE:` a
  major, and `fix:`, `perf:`, `revert:`, `deps:`, `build:`, `packaging:` and
  `release:` a patch. `docs:`, `ci:`, `chore:` and `test:` don't cut a release.
- Every release-bearing push to `main` cuts a release candidate: once Build
  and Validate passes, `Automated Release Candidate` tags an `-rc` and waits
  for its Release Assets run. Updates from Dependabot, Renovate and this
  repository's workflows are then promoted to stable on their own, from the
  same commit; `scripts/release/automated-only.sh` makes that call. A
  release-bearing change a person merged waits at the candidate until someone
  runs `Promote Release Candidate`.
- A commit is a bot's only when GitHub signed it as well as named it: its
  author email is one `automated-only.sh` lists, GitHub's commits API reports
  it verified, and GitHub's `web-flow` committed it, as on a squash merge. A
  bot's email typed into a pushed commit proves nothing. The script asks
  GitHub through `gh`, so its step needs `GH_TOKEN`, and a commit it gets no
  answer about counts as a person's. It's byte-identical to the copies in the
  other netspeedy release repositories; change them together.
- Pull requests are squash-merged only: merge commits and rebase merges are
  off in the repository settings, because they keep each commit's own author
  and would let a commit naming Dependabot reach `main`. While that's waiting, every validated push
  to `main` tags the next candidate, docs-only pushes included. That's
  expected.
- Tags are pushed with a token each job mints from the netspeedy GitHub App's
  key, `NETSPEEDY_APP_PRIVATE_KEY`, in the step before it's used, because a tag
  pushed with `GITHUB_TOKEN` starts no publish workflows. The `release`
  Environment holds the key, and only `main` and `v*` tags can use it. Without
  it, `Automated Release Candidate` skips tagging, and `Promote Release
  Candidate`, `Publish Homebrew Formula` and the merge sweep fail.
- `Release Assets` builds the wheel and source distribution on every tag and
  attaches them to the GitHub release with `SHA256SUMS`. On stable tags only,
  `Publish Homebrew Formula` updates `Formula/joflux.rb` in
  `netspeedy/homebrew-tap`. It never `git push`es: it commits in its clone of
  the tap and recreates that commit through GitHub's `createCommitOnBranch`
  with `scripts/release/github-commit.sh`, taken from the workflow's own
  commit, so GitHub signs it as netspeedy[bot]'s. The script is byte-identical
  to the copies in the other netspeedy release repositories; change them
  together.
- Dependabot titles pip updates `deps:`, because they change what ships, and
  the website's daily npm updates `chore:`, so a site dependency bump doesn't
  cut a release. Actions updates are `ci:`.
- Automation Auto Merge merges green Dependabot and workflow pull requests
  after Build and Validate, and sweeps for leftovers every Sunday at 02:00 UTC.
  That weekly run, or a dispatch, then merges `main` into any Dependabot pull
  request that has fallen behind (`scripts/release/refresh-stale.sh` and
  `refresh-from-main.sh`, byte-identical to cctx's and access's copies), so
  one that failed against an older `main` runs its checks again; Dependabot
  itself only rebases on a conflict. The merge is made through GitHub's API
  with the App's token, so GitHub signs it as netspeedy[bot]'s and
  its push starts Build and Validate, and it's marked `[dependabot skip]` so
  Dependabot keeps managing the branch. It runs after the merge job, never
  alongside it.
- `Deploy Pages Site` runs on every push to `main`, when a release is
  published, after each successful Release Assets run, and by hand. It passes
  the latest release to the build in `SITE_METADATA_FILE`, so the pages name
  it and link to its notes, and publishes the same JSON as
  `website-metadata.json`; local and pull request builds fall back to the
  newest local tag. It unpacks the archived lines into the build, runs
  `make website-check` over the result and deploys it.
- CI builds the site with the newest Node 22 release (`check-latest` in
  setup-node), since a runner's cached Node can be older than the `engines`
  minimum in `website/package.json`.
- When the first release of a new line ships, such as `v0.2.0`, Release
  Assets builds the outgoing line's docs from the commit
  `scripts/release/docs-archive-commit.sh` prints, with `SITE_ARCHIVE` set to
  that line, and attaches them to the line's last release as
  `joflux-docs-<line>.tar.gz`. The Pages workflow publishes every such archive
  under `/joflux/<line>/` and lists them in the root's `versions.json`, which
  archived lines read when they load, so their version menus include later
  lines. v0.1 is the first line that gets one; a line whose docs predate
  versioned docs is skipped. A failed archive doesn't fail the release: the
  job warns and the line stays unpublished.
- To rebuild a lost or failed docs archive by hand, build the commit the
  script prints with the line set, upload it to the line's last release, then
  run `Deploy Pages Site`. The docs-archive job in
  `.github/workflows/release-assets.yml` shows how to write the
  `SITE_METADATA_FILE` the pages read their release from:
  ```bash
  git checkout "$(bash scripts/release/docs-archive-commit.sh v0.1.4 v0.2.0)"
  SITE_ARCHIVE=v0.1 make website-build
  SITE_ARCHIVE=v0.1 make website-check
  tar -C website/dist -czf joflux-docs-v0.1.tar.gz .
  gh release upload v0.1.4 joflux-docs-v0.1.tar.gz --clobber
  ```

## Testing Expectations

- Minimum validation for Python changes:
  ```bash
  make fmt-check
  make lint
  make test
  make build
  make smoke
  ```
- If you change shell scripts, also run:
  ```bash
  bash -n scripts/release/*.sh
  shellcheck scripts/release/*.sh
  ```
- If you change the website, run `make website-build`, `make website-check` and
  `make website-test`, and look at `make website-capture` output for layout
  changes.
- If you change release tagging, release notes or publish workflows, also run:
  ```bash
  bash scripts/release/next-release.sh
  bash scripts/release/generate-release-notes.sh "$(git describe --tags --abbrev=0 2>/dev/null || true)" HEAD /tmp/joflux-release-notes.md
  ```

## Commit & PR Rules

- Do not create commits unless the user explicitly asks for a commit in the
  current turn.
- Use conventional commit subjects such as `feat:`, `fix:`, `docs:`, `ci:`,
  `deps:`, `chore:` or `test:`, and pick the type for its release effect: site
  changes are `docs:` and workflow changes are `ci:`.
- Keep changes focused by concern: runtime logic, automation, docs, packaging
  and website work shouldn't be bundled casually. A bug found while working on
  something else gets its own pull request.
- PR descriptions should explain the operational reason for the change, the
  validation performed, and any release or upgrade impact.
