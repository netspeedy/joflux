"""Command line interface for joflux."""

from __future__ import annotations

import argparse
import logging
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from . import package_version
from .config import AppConfig, ConfigError, load_config
from .forgejo import ForgejoClient
from .github import GitHubClient, web_location
from .http import APIError
from .logging import event, log_finished, setup_logging
from .state import MigrationState

LOGGER = logging.getLogger("joflux")


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI parser."""
    parser = argparse.ArgumentParser(
        prog="joflux",
        description="Move GitHub organization repositories to a Forgejo-compatible instance.",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {package_version()}")
    parser.add_argument(
        "--config",
        default="joflux.toml",
        help="configuration file path (default: joflux.toml)",
    )
    parser.add_argument(
        "--log-level",
        choices=["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"],
        help="override the configured log level",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    export_parser = subparsers.add_parser("export", help="export repositories from GitHub")
    export_parser.add_argument(
        "--exclude-forks", action="store_true", help="skip forked repositories in the inventory"
    )
    export_parser.add_argument(
        "--exclude-archived", action="store_true", help="skip already archived GitHub repositories"
    )
    export_parser.set_defaults(handler=cmd_export)

    migrate_parser = subparsers.add_parser("migrate", help="start repository migrations")
    migrate_parser.set_defaults(handler=cmd_migrate)

    monitor_parser = subparsers.add_parser("monitor", help="monitor started migrations")
    monitor_parser.add_argument("--interval", type=int, help="poll interval in seconds")
    monitor_parser.set_defaults(handler=cmd_monitor)

    verify_parser = subparsers.add_parser("verify", help="verify migrated repositories")
    verify_parser.set_defaults(handler=cmd_verify)

    archive_parser = subparsers.add_parser("archive", help="archive original GitHub repositories")
    archive_parser.add_argument(
        "--yes", action="store_true", help="archive without an interactive prompt"
    )
    archive_parser.set_defaults(handler=cmd_archive)

    return parser


def main(argv: list[str] | None = None) -> int:
    """CLI entry point."""
    parser = build_parser()
    args = parser.parse_args(argv)

    setup_logging(args.command, args.log_level or "INFO")
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        LOGGER.error(event("Config unusable", file=args.config, error=exc))
        return 2
    LOGGER.setLevel(args.log_level or config.log_level.upper())

    version = package_version()
    release = re.match(r"\d+(?:\.\d+)*", version)
    LOGGER.info(
        event(
            "Run started",
            version=release.group() if release else version,
            build=version,
            config=args.config,
        )
    )
    started = time.monotonic()
    handler: Callable[[argparse.Namespace, AppConfig], int] = args.handler
    try:
        return handler(args, config)
    except FileNotFoundError as exc:
        LOGGER.error(event("State file missing", error=exc))
        code = 2
    except APIError as exc:
        LOGGER.error(event("Request failed", status_code=exc.status, error=exc))
        code = 1
    except (OSError, ValueError) as exc:
        LOGGER.error(event("Stage failed", error=exc))
        code = 1
    except KeyboardInterrupt:
        LOGGER.warning(event("Stopped", signal="SIGINT"))
        code = 130
    log_finished("Run finished", started, {"result": "stopped" if code == 130 else "failed"})
    return code


def cmd_export(args: argparse.Namespace, config: AppConfig) -> int:
    """Export repositories from GitHub."""
    started = time.monotonic()
    state = MigrationState(config.output_dir)
    github = GitHubClient(
        config.github_org, config.github_token, config.github_api_url, LOGGER.getChild("github")
    )
    repositories = github.list_repositories()

    if args.exclude_forks:
        repositories = [repo for repo in repositories if not repo.get("fork")]
    if args.exclude_archived:
        repositories = [repo for repo in repositories if not repo.get("archived")]

    state.save_inventory(repositories)
    LOGGER.info(event("Inventory saved", file=state.inventory_file))
    log_finished(
        "Run finished",
        started,
        {
            "result": "success",
            "repositories": len(repositories),
            "private": sum(1 for repo in repositories if repo.get("private")),
            "forks": sum(1 for repo in repositories if repo.get("fork")),
            "archived": sum(1 for repo in repositories if repo.get("archived")),
        },
    )
    return 0


def cmd_migrate(_args: argparse.Namespace, config: AppConfig) -> int:
    """Start migrations into the target Forgejo instance."""
    started = time.monotonic()
    state = MigrationState(config.output_dir)
    repositories = state.load_inventory()
    forgejo = ForgejoClient(config.forgejo_url, config.forgejo_token, LOGGER.getChild("forgejo"))

    org_id = forgejo.organization_id(config.forgejo_org)
    if org_id is None:
        log_finished("Run finished", started, {"result": "failed"})
        return 1

    LOGGER.info(event("Target organization found", org=config.forgejo_org, id=org_id))
    latest = _latest_migration_statuses(state)
    completed = 0
    unconfirmed = 0
    failed = 0
    skipped = 0

    for index, repo in enumerate(repositories, 1):
        repo_name = str(repo["name"])
        if latest.get(repo_name) == "completed":
            LOGGER.info(
                event(
                    "Repository skipped",
                    repo=repo_name,
                    index=index,
                    total=len(repositories),
                    reason="already migrated",
                )
            )
            skipped += 1
            continue

        clone_url = str(
            repo.get("clone_url")
            or f"https://{web_location(config.github_api_url, config.github_org)}/{repo_name}.git"
        )
        description = str(repo.get("description") or "Migrated from GitHub by joflux")

        LOGGER.info(event("Migrating", repo=repo_name, index=index, total=len(repositories)))
        result = forgejo.migrate_repository(
            clone_url=clone_url,
            repo_name=repo_name,
            owner=config.forgejo_org,
            private=bool(repo.get("private")),
            auth_token=config.github_token,
            description=description,
            metadata=config.migrate_metadata,
            timeout=config.max_wait_time,
        )

        if (
            result.status == "failed"
            and result.http_status == 409
            and latest.get(repo_name) == "initiated"
        ):
            # The name is taken by the earlier, unconfirmed import. Logging that as failed would
            # supersede it and stop monitor checking it, so leave its entry as it is.
            LOGGER.warning(
                event(
                    "Repository left for monitor",
                    repo=repo_name,
                    reason="its unconfirmed import holds the name",
                    hint="if that import failed, delete it on the target and run migrate again",
                )
            )
            unconfirmed += 1
            time.sleep(1)
            continue

        state.log_migration(repo_name, result.status, result.message, result.repo_id)
        if result.status == "completed":
            completed += 1
        elif result.status == "initiated":
            LOGGER.warning(
                event("Migration unconfirmed", repo=repo_name, hint="run monitor to check it")
            )
            unconfirmed += 1
        else:
            failed += 1
        time.sleep(1)

    log_finished(
        "Run finished",
        started,
        {
            "result": "success" if failed == 0 else "failed",
            "completed": completed,
            "unconfirmed": unconfirmed,
            "failed": failed,
            "skipped": skipped,
        },
    )
    return 0 if failed == 0 else 1


def cmd_monitor(args: argparse.Namespace, config: AppConfig) -> int:
    """Monitor repositories whose migration has been started."""
    started = time.monotonic()
    state = MigrationState(config.output_dir)
    migration_events = state.load_json(state.migration_log)
    status_events = state.load_json(state.status_file) if state.status_file.exists() else []
    pending = _pending_migration_repos(migration_events, status_events)
    if not pending:
        LOGGER.info(event("No migrations to check"))
        log_finished("Run finished", started, {"result": "success", "pending": 0})
        return 0

    interval = args.interval or config.poll_interval
    forgejo = ForgejoClient(config.forgejo_url, config.forgejo_token, LOGGER.getChild("forgejo"))
    started_at = time.time()
    unconfirmed = 0
    failed = 0

    while pending:
        elapsed = int(time.time() - started_at)
        LOGGER.info(event("Checking migrations", pending=len(pending)))

        for repo_name in list(pending):
            status = forgejo.repository_status(config.forgejo_org, repo_name)
            if status == "unconfirmed":
                LOGGER.warning(
                    event(
                        "Import unconfirmed",
                        repo=repo_name,
                        reason="git data present, but Forgejo's API doesn't say if the rest is",
                        hint="check it in the Forgejo web UI",
                    )
                )
                state.log_status(
                    repo_name,
                    "unconfirmed",
                    "git data present; Forgejo's API doesn't report whether the import finished",
                )
                pending.remove(repo_name)
                unconfirmed += 1
            elif status == "error":
                LOGGER.error(event("Import failed", repo=repo_name))
                state.log_status(repo_name, "error")
                pending.remove(repo_name)
                failed += 1
            else:
                LOGGER.info(event("Import in progress", repo=repo_name))

        if pending and elapsed >= config.max_wait_time:
            LOGGER.warning(
                event(
                    "Wait limit reached",
                    pending=len(pending),
                    max_wait_time=f"{config.max_wait_time}s",
                )
            )
            break
        if pending:
            time.sleep(interval)

    clean = failed == 0 and unconfirmed == 0 and not pending
    log_finished(
        "Run finished",
        started,
        {
            "result": "success" if clean else "failed",
            "unconfirmed": unconfirmed,
            "failed": failed,
            "pending": len(pending),
        },
    )
    return 0 if clean else 1


def cmd_verify(_args: argparse.Namespace, config: AppConfig) -> int:
    """Verify migrated repository metadata counts."""
    started = time.monotonic()
    state = MigrationState(config.output_dir)
    repositories = state.load_inventory()
    forgejo = ForgejoClient(config.forgejo_url, config.forgejo_token, LOGGER.getChild("forgejo"))

    verified = 0
    missing: list[str] = []
    for index, repo in enumerate(repositories, 1):
        repo_name = str(repo["name"])
        LOGGER.info(event("Verifying", repo=repo_name, index=index, total=len(repositories)))
        metadata = forgejo.repository_metadata(config.forgejo_org, repo_name)
        if metadata.get("status") == "verified":
            details = _verification_details(metadata)
            state.log_verification(repo_name, "verified", details)
            verified += 1
        else:
            state.log_verification(repo_name, "missing", str(metadata.get("error", "not found")))
            missing.append(repo_name)

    if missing:
        LOGGER.error(event("Repositories missing", count=len(missing), repos=",".join(missing)))
    log_finished(
        "Run finished",
        started,
        {
            "result": "failed" if missing else "success",
            "verified": verified,
            "missing": len(missing),
        },
    )
    return 1 if missing else 0


def cmd_archive(args: argparse.Namespace, config: AppConfig) -> int:
    """Archive the GitHub originals that verify recorded as verified."""
    started = time.monotonic()
    state = MigrationState(config.output_dir)
    repositories = state.load_inventory()
    if not state.verify_file.exists():
        raise FileNotFoundError("verification report not found; run verify first")
    verification = _latest_statuses(state.verify_file)
    archived_before = _latest_statuses(state.archive_log) if state.archive_log.exists() else {}

    to_archive: list[str] = []
    not_verified: list[str] = []
    already_archived = 0
    for repo in repositories:
        repo_name = str(repo["name"])
        if repo.get("archived") is True:
            LOGGER.info(
                event("Repository skipped", repo=repo_name, reason="archived before export")
            )
            already_archived += 1
        elif archived_before.get(repo_name) == "success":
            LOGGER.info(
                event("Repository skipped", repo=repo_name, reason="archived by an earlier run")
            )
            already_archived += 1
        elif verification.get(repo_name) == "verified":
            to_archive.append(repo_name)
        else:
            not_verified.append(repo_name)

    if not_verified:
        LOGGER.warning(
            event(
                "Not verified, not archiving", count=len(not_verified), repos=",".join(not_verified)
            )
        )

    if to_archive and not args.yes:
        location = web_location(config.github_api_url, config.github_org)
        prompt = f"Archive {len(to_archive)} repositories in {location}? Type yes: "
        if input(prompt).strip().lower() != "yes":
            LOGGER.warning(event("Archive cancelled"))
            log_finished("Run finished", started, {"result": "skipped"})
            return 0

    github = GitHubClient(
        config.github_org, config.github_token, config.github_api_url, LOGGER.getChild("github")
    )
    successful = 0
    failed = 0
    for index, repo_name in enumerate(to_archive, 1):
        LOGGER.info(event("Archiving", repo=repo_name, index=index, total=len(to_archive)))
        try:
            github.archive_repository(repo_name)
        except APIError as exc:
            LOGGER.error(event("Archive failed", repo=repo_name, status_code=exc.status, error=exc))
            state.log_archive(repo_name, "failed", str(exc))
            failed += 1
        else:
            state.log_archive(repo_name, "success", "Repository archived")
            successful += 1
        time.sleep(1)

    clean = failed == 0 and not not_verified
    log_finished(
        "Run finished",
        started,
        {
            "result": "success" if clean else "failed",
            "archived": successful,
            "failed": failed,
            "already_archived": already_archived,
            "not_verified": len(not_verified),
        },
    )
    return 0 if clean else 1


def _verification_details(metadata: dict[str, Any]) -> str:
    return (
        f"size:{metadata.get('size', 0)} "
        f"issues:{metadata.get('issues', 0)} "
        f"pulls:{metadata.get('pulls', 0)} "
        f"labels:{metadata.get('labels', 0)} "
        f"releases:{metadata.get('releases', 0)} "
        f"wiki:{'yes' if metadata.get('wiki') else 'no'}"
    )


def _latest_entries(events: list[Any]) -> dict[str, dict[str, Any]]:
    """Return each repository's last entry from an append-only log's events.

    joflux only ever appends to its logs, so the last entry for a repository is its latest; the
    order in the file is the rule, not the timestamps. Entries without a string repo and status
    are ignored.
    """
    latest: dict[str, dict[str, Any]] = {}
    for entry in events:
        if (
            isinstance(entry, dict)
            and isinstance(entry.get("repo"), str)
            and isinstance(entry.get("status"), str)
        ):
            latest[entry["repo"]] = entry
    return latest


def _latest_statuses(path: Path) -> dict[str, str]:
    """Return each repository's status from its last entry in an append-only JSON log."""
    events = MigrationState.load_json(path)
    if not isinstance(events, list):
        raise ValueError(f"{path} must contain a JSON array")
    return {repo_name: event["status"] for repo_name, event in _latest_entries(events).items()}


def _latest_migration_statuses(state: MigrationState) -> dict[str, str]:
    """Return each repository's latest migration-log status."""
    if not state.migration_log.exists():
        return {}
    return _latest_statuses(state.migration_log)


def _pending_migration_repos(
    migration_events: list[dict[str, Any]], status_events: list[dict[str, Any]]
) -> list[str]:
    """Return the repositories whose latest migration entry is initiated and still unsettled.

    Each file's latest entry per repository comes from _latest_entries. The timestamps only order
    the two files against each other, which share no order of their own: a completed or error
    status settles a migration unless the migration entry is newer, as it is when migrate has run
    again since.
    """
    latest_statuses = _latest_entries(status_events)
    pending: list[str] = []
    for repo_name, migration in _latest_entries(migration_events).items():
        if migration["status"] != "initiated":
            continue

        status = latest_statuses.get(repo_name)
        if status is not None and status["status"] in {"completed", "error"}:
            migration_time = _event_timestamp(migration)
            status_time = _event_timestamp(status)
            if not migration_time or not status_time or status_time >= migration_time:
                continue

        pending.append(repo_name)
    return pending


def _event_timestamp(entry: dict[str, Any]) -> str:
    timestamp = entry.get("timestamp") or entry.get("checked_at")
    return timestamp if isinstance(timestamp, str) else ""
