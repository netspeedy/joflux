"""The log format itself: prefix, levels, streams, multi-line records, JSON and the journal."""

import json
import logging
import os
import re
import sys

import pytest

from joflux.logging import event, setup_logging

LOG = logging.getLogger("joflux")
PREFIX = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ (DEBUG|INFO |WARN |ERROR) [a-z ]{10} ")


@pytest.fixture(autouse=True)
def restore_logger():
    """Give the package logger back as the other tests expect it, reaching caplog."""
    yield
    LOG.handlers.clear()
    LOG.propagate = True
    LOG.setLevel(logging.NOTSET)


def emit() -> None:
    """One line at each level, a field that needs quoting and a record over several lines."""
    LOG.debug(event("Detail"))
    LOG.info(event("Run started", version="1.2.3", config="joflux.toml"))
    LOG.getChild("forgejo").warning(event("Migration unanswered", repo="app", error="timed out"))
    try:
        raise ValueError("broken\nacross lines")
    except ValueError:
        LOG.error(event("Stage failed", error="broken"), exc_info=True)


def test_console_json_and_journal(monkeypatch, capsys, tmp_path) -> None:
    """Console lines carry the prefix on every line, warnings and errors go to standard error,
    WARNING prints as WARN, JOFLUX_LOG_FORMAT=json writes one object a line, and on the journal
    each line starts with its priority instead of the time."""
    monkeypatch.delenv("JOURNAL_STREAM", raising=False)
    monkeypatch.delenv("JOFLUX_LOG_FORMAT", raising=False)
    setup_logging("migrate", "DEBUG")
    emit()
    out, err = capsys.readouterr()

    assert out.splitlines()[1].endswith(
        "INFO  migrate    Run started | version=1.2.3 config=joflux.toml"
    )
    assert [line[21:26] for line in out.splitlines()] == ["DEBUG", "INFO "]
    assert err.splitlines()[0].endswith(
        'WARN  forgejo    Migration unanswered | repo=app error="timed out"'
    )
    assert len(err.splitlines()) > 3
    assert all(PREFIX.match(line) for line in (out + err).splitlines())

    monkeypatch.setenv("JOFLUX_LOG_FORMAT", "json")
    setup_logging("migrate", "INFO")
    emit()
    out, err = capsys.readouterr()
    records = [json.loads(line) for line in (out + err).splitlines()]
    assert [list(r)[:4] for r in records] == [["time", "level", "component", "msg"]] * 3
    assert records[1] == {
        "time": records[1]["time"],
        "level": "WARN",
        "component": "forgejo",
        "msg": "Migration unanswered",
        "repo": "app",
        "error": "timed out",
    }
    assert "Traceback" in records[2]["traceback"]

    monkeypatch.setenv("JOFLUX_LOG_FORMAT", "xml")
    journal = tmp_path / "journal"
    with open(journal, "w", encoding="utf-8") as stream:
        identity = os.fstat(stream.fileno())
        monkeypatch.setenv("JOURNAL_STREAM", f"{identity.st_dev}:{identity.st_ino}")
        monkeypatch.setattr(sys, "stdout", stream)
        monkeypatch.setattr(sys, "stderr", stream)
        setup_logging("verify", "INFO")
        emit()
    lines = journal.read_text(encoding="utf-8").splitlines()
    assert (
        lines[0]
        == "<4>WARN  verify     Unknown JOFLUX_LOG_FORMAT, logging as console | log_format=xml"
    )
    assert lines[1] == "<6>INFO  verify     Run started | version=1.2.3 config=joflux.toml"
    assert all(re.match(r"<[3467]>(DEBUG|INFO |WARN |ERROR) [a-z ]{10}", line) for line in lines)
