---
title: Archive
description: archive asks you to confirm, then archives the GitHub originals that verify recorded as verified. It never deletes them.
---

`archive` archives the GitHub originals once the move is done, but only the ones `verify` recorded
as verified. It's deliberately separate from the other stages, asks before it changes anything, and
archives the repositories rather than deleting them.

```bash
joflux --config joflux.toml archive
```

## It asks first

Before touching anything it prompts with the number it's about to archive:

```text
Archive <count> repositories in github.com/<org>? Type yes:
```

With `api_url` under `[github]` set for GitHub Enterprise Server, the prompt names your server
instead, taken from that address: `https://ghe.example.com/api/v3` gives `ghe.example.com/<org>`.

Anything other than `yes` (in any case) cancels it with `Archive cancelled`, and it exits 0 having
changed nothing. `--yes` skips the prompt, for scripted runs:

```bash
joflux --config joflux.toml archive --yes
```

## Only what verify confirmed

`archive` reads `verification-report.json` and archives a repository from the inventory only when
its latest entry there is `verified`. One that `verify` recorded as `missing`, or never checked, is
left as it is on GitHub. `archive` logs `Not verified, not archiving` with their count and names,
counts them in `Run finished`, and exits 1, so a script notices. Once they've arrived, run `verify` and then
`archive` again. If none are verified there's nothing to confirm, so it doesn't prompt.

Without a verification report it doesn't start: it stops with
`verification report not found; run verify first` and exit code 2. There's no flag to archive
anyway.

:::caution[Verified means it arrived, not that it's complete]
A `verified` entry says the repository was on the target with the counts in its details. Read
`verification-report.json` and compare those counts with GitHub before you confirm.
:::

## Already archived

`archive` skips a repository that's already archived, whatever `verify` says about it: one the
inventory says was archived on GitHub when you exported, and one whose latest entry in
`archive-log.json` is `success`. It leaves it out of the prompt's count, counts it in
`Run finished`, and logs `Repository skipped` with the reason:

```text
2026-12-24T14:18:47Z INFO  archive    Repository skipped | repo=old-site reason="archived before export"
2026-12-24T14:18:47Z INFO  archive    Repository skipped | repo=tools reason="archived by an earlier run"
```

So running `archive` again only tries the ones that failed or weren't verified last time.

## What it does

For each repository it asks GitHub to mark it archived, waiting a second between requests. Each one
is logged as `Archiving | repo=<repo> index=<n> total=<total>`, a refusal from GitHub as an
`Archive failed` error, and the run ends with
`Run finished | result=... archived=<n> failed=<n> already_archived=<n> not_verified=<n>`.

The GitHub token needs to be able to change repository settings for this; the earlier stages only
need it to read and clone.

## What it writes

Each repository appends an entry to `archive-log.json`, recorded as `success` with
`Repository archived`, or as `failed` with the error GitHub returned. A repository it doesn't try
to archive, because it wasn't verified or is already archived, gets no entry. `archive` exits 1 if
any failed, or if any were left because they weren't verified.
[Output files](/joflux/reference/output-files/) has the fields.

A request that times out, loses its connection or gets an answer that's cut off partway is recorded
as `failed` too, with that error, and `archive` carries on with the next repository. GitHub may have
archived the repository anyway, so check it on GitHub before you run `archive` again for it.

Keep `migration_output/` once you're done. Together the five files are the record of what moved,
what arrived and what was archived.
