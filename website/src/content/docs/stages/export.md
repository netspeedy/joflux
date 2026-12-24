---
title: Export
description: export lists every repository in the GitHub organization and saves the inventory the later stages work from.
---

`export` lists the repositories in the configured GitHub organization and saves them as
`repos-inventory.json`. It only reads from GitHub, so it changes nothing on either side and is
safe to run as often as you like.

```bash
joflux --config joflux.toml export
```

```text title="Output"
2026-12-24T14:18:47Z INFO  export     Run started | version=0.1.10 build=0.1.10 config=joflux.toml
2026-12-24T14:18:47Z INFO  github     Repositories listed | org=my-github-org repositories=14
2026-12-24T14:18:47Z INFO  export     Inventory saved | file=migration_output/repos-inventory.json
2026-12-24T14:18:47Z INFO  export     Run finished | result=success repositories=14 private=3 forks=1 archived=1 duration=0s
```

It asks GitHub for every repository type in the organization, a hundred to a page, so private
repositories are included as long as the token can see them. `Repositories listed` counts what
GitHub returned, and the counts on `Run finished` are for what was saved, after any filter.

## Filters

Two flags drop repositories from the inventory before it's saved:

| Flag | Drops |
| --- | --- |
| `--exclude-forks` | Forked repositories |
| `--exclude-archived` | Repositories already archived on GitHub |

```bash
joflux --config joflux.toml export --exclude-forks --exclude-archived
```

## What it writes

`repos-inventory.json` is a JSON array of the repositories exactly as GitHub's API returned them.
The later stages use a handful of the fields: the name, the clone URL, the description, and
whether the repository is private, a fork or archived. Each export replaces the file rather than
adding to it.

## Before you migrate

Read the inventory. It's the list `migrate`, `verify` and `archive` all work from, so anything in
it will be moved, and archived on GitHub once `verify` has recorded it as verified. If it holds
forks or archived repositories that shouldn't move, export again with the filters above.
