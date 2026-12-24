"""Log lines in the netspeedy format: the time, level and component, then an event and its fields.

LogFormat, Event and the helpers below them are a copy of infra-backup's formatter
(backup/infra_backup.py in netspeedy/containers), reflowed for black and Python 3.11.
"""

from __future__ import annotations

import dataclasses
import json
import logging
import os
import re
import sys
import time
from contextlib import suppress
from datetime import UTC, datetime

log = logging.getLogger("joflux")

LOG_LEVELS = {"WARNING": "WARN", "CRITICAL": "ERROR"}
LOG_FORMATS = ("console", "json")
# sd-daemon(3)'s prefixes, which tell the journal each line's priority.
PRIORITIES = {"DEBUG": 7, "INFO": 6, "WARN": 4, "ERROR": 3}


class LogFormat(logging.Formatter):
    """A record as console lines, with the time, level and component on every line, its
    traceback and an event's body included, or as one JSON object. On systemd's journal, which
    keeps its own time, each line starts with the record's priority in place of the time."""

    component = "joflux"

    def __init__(self, json_lines: bool = False, journal: bool = False):
        super().__init__()
        self.json_lines, self.journal = json_lines, journal

    def format(self, record: logging.LogRecord) -> str:
        level = LOG_LEVELS.get(record.levelname, record.levelname)
        if record.name.startswith(f"{log.name}."):
            component = record.name.rpartition(".")[2]
        else:
            component = self.component
        when = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(record.created))
        if self.json_lines:
            lines, prefix = [self.json_line(record, when, level, component)], ""
        else:
            text = render(record.msg) if isinstance(record.msg, Event) else record.getMessage()
            if record.exc_info:
                text += "\n" + self.formatException(record.exc_info)
            if record.stack_info:
                text += "\n" + self.formatStack(record.stack_info)
            lines = text.splitlines() or [""]
            prefix = (
                f"{level:<5} {component:<10} "
                if self.journal
                else f"{when} {level:<5} {component:<10} "
            )
        if self.journal:
            prefix = f"<{PRIORITIES.get(level, 6)}>{prefix}"
        return "\n".join(f"{prefix}{line}".rstrip() for line in lines)

    def json_line(self, record: logging.LogRecord, when: str, level: str, component: str) -> str:
        """The record as one JSON object, its event's fields after the message."""
        message = record.msg if isinstance(record.msg, Event) else None
        line = {
            "time": when,
            "level": level,
            "component": component,
            "msg": message.what if message else record.getMessage(),
        }
        if message:
            line |= {
                key: json_value(value) for key, value in message.fields.items() if value is not None
            }
            line |= {"body": message.body} if message.body else {}
        if record.exc_info:
            line["traceback"] = self.formatException(record.exc_info)
        if record.stack_info:
            line["stack"] = self.formatStack(record.stack_info)
        return json.dumps(line, ensure_ascii=False, separators=(",", ":"))


def json_value(value):
    """A field as JSON keeps it: numbers and booleans as they are, anything else as text."""
    return value if isinstance(value, (str, int, float, bool)) else str(value)


def on_journal(stream) -> bool:
    """Whether the stream is systemd's journal: JOURNAL_STREAM names its device and inode."""
    if not (expected := os.environ.get("JOURNAL_STREAM")):
        return False
    try:
        info = os.fstat(stream.fileno())
    except (OSError, ValueError):
        return False
    return expected == f"{info.st_dev}:{info.st_ino}"


@dataclasses.dataclass(frozen=True)
class Event:
    """What a log line says, as data: what happened, its fields and any lines that follow.
    render() decides how it reads, for the console and for any other handler."""

    what: str
    fields: dict = dataclasses.field(default_factory=dict)
    body: str = ""
    block: bool = False

    def __str__(self) -> str:
        return render(self)


def event(what: str, body: str = "", **fields) -> Event:
    """A log line's event and its fields. A field that's None is left out."""
    return Event(what, fields, body)


def startup(headline: str, **settings) -> Event:
    """A long-running command's first lines: what started, then its settings."""
    return Event(headline, settings, block=True)


FIELD_QUOTED = re.compile(r'[\s"=]')
BREAKS = re.compile(r"[\x00-\x1f\x7f\x85  ]+")


def render(line: Event) -> str:
    """An event as one line, its fields as logfmt after a pipe, or a start-up block with its
    settings below it as labels and values in one column; then the lines that follow it,
    indented."""
    fields = {key: value for key, value in line.fields.items() if value is not None}
    if line.block:
        labels = {key: f"{key.replace('_', ' ').capitalize()}:" for key in fields}
        width = max(map(len, labels.values()), default=0) + 1
        lines = [line.what, *(f"  {labels[key]:<{width}}{value}" for key, value in fields.items())]
    else:
        pairs = " ".join(f"{key}={field_value(value)}" for key, value in fields.items())
        lines = [f"{line.what} | {pairs}" if pairs else line.what]
    return "\n".join([*lines, *(f"  {text}" for text in line.body.splitlines())])


def field_value(value) -> str:
    """A field's value as logfmt gives it, quoted when it holds a space, quote or =."""
    text = str(value).lower() if isinstance(value, bool) else BREAKS.sub(" ", str(value)).strip()
    if text and not FIELD_QUOTED.search(text):
        return text
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def log_time(when: datetime) -> str:
    """A time as a log line gives it, in UTC to the second."""
    return when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def log_span(seconds: float) -> str:
    """A duration as a log line gives it: 42s, 5m29s, 4h or 3h12m."""
    hours, rest = divmod(max(int(seconds), 0), 3600)
    minutes, whole = divmod(rest, 60)
    if hours:
        return f"{hours}h{minutes}m" if minutes else f"{hours}h"
    if minutes:
        return f"{minutes}m{whole}s" if whole else f"{minutes}m"
    return f"{whole}s"


def log_until(seconds: float) -> str:
    """How long until something, to the minute, so an hourly line says 10h rather than 9h59m."""
    return log_span(round(seconds / 60) * 60)


def log_size(count: int) -> str:
    """A size in bytes as a log line gives it: 512B, 8.0MiB or 25.9GiB."""
    value = float(count)
    for unit in ("B", "KiB", "MiB", "GiB"):
        if value < 1024 or unit == "GiB":
            return f"{value:.0f}{unit}" if unit == "B" else f"{value:.1f}{unit}"
        value /= 1024
    return f"{value:.1f}TiB"


def log_finished(what: str, started: float, fields: dict) -> None:
    """How a run ended. It's INFO whatever the result: a failure has said why at ERROR."""
    log.info(event(what, **fields, duration=log_span(time.monotonic() - started)))


def unexpected(logger: logging.Logger, exc: BaseException, what: str = "", **fields) -> None:
    """Logs an error nothing expected, with its traceback, once however many pieces of work it
    ends, so it comes before each one's finished line."""
    if getattr(exc, "logged", False):
        return
    said = f"{what} failed unexpectedly" if what else "Unexpected error"
    logger.error(
        event(said, **fields, error=repr(exc)),
        exc_info=(type(exc), exc, exc.__traceback__),
    )
    with suppress(AttributeError):
        exc.logged = True


def setup_logging(component: str, level: str = "INFO") -> None:
    """Send joflux's lines to the console as component's, in the format JOFLUX_LOG_FORMAT
    names: info and debug to standard output, warnings and errors to standard error."""
    chosen = os.environ.get("JOFLUX_LOG_FORMAT", "").strip().lower() or "console"
    LogFormat.component = component
    out = logging.StreamHandler(sys.stdout)
    out.addFilter(lambda record: record.levelno < logging.WARNING)
    err = logging.StreamHandler(sys.stderr)
    err.setLevel(logging.WARNING)
    for handler in (out, err):
        handler.setFormatter(
            LogFormat(json_lines=chosen == "json", journal=on_journal(handler.stream))
        )
    log.handlers.clear()
    log.setLevel(level.upper())
    log.propagate = False
    log.addHandler(out)
    log.addHandler(err)
    if chosen not in LOG_FORMATS:
        log.warning(event("Unknown JOFLUX_LOG_FORMAT, logging as console", log_format=chosen))
