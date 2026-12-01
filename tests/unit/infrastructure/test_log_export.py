"""Exports include rotated logs and sanitize structured and legacy records."""

import json
import stat
from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.logs import forget_known_secrets, remember_secret
from cloudsync_gui.infrastructure.logs.export import export_logs


def test_exports_rotated_logs_and_redacts_nested_json(tmp_path: Path) -> None:
    source = tmp_path / "app.log"
    source.with_name("app.log.1").write_text("old token=ya29.OLDVALUE\n")
    secret = 'known-"-secret'
    remember_secret(secret)
    try:
        source.write_text(
            json.dumps(
                {
                    "message": f"failed: {secret}",
                    "nested": {"access_token": "unrecognized-token-value"},
                }
            )
            + "\n"
        )
        destination = tmp_path / "export.txt"
        export_logs(destination, log_file=source)
        lines = destination.read_text().splitlines()
        assert "ya29.OLDVALUE" not in lines[0]
        parsed = json.loads(lines[1])
        assert parsed["message"] == "failed: ***"
        assert parsed["nested"]["access_token"] == "***"
        assert stat.S_IMODE(destination.stat().st_mode) == 0o600
        assert secret in json.loads(source.read_text())["message"]
    finally:
        forget_known_secrets()


def test_cannot_overwrite_source_or_export_missing_logs(tmp_path: Path) -> None:
    source = tmp_path / "app.log"
    with pytest.raises(FileNotFoundError):
        export_logs(tmp_path / "out.txt", log_file=source)
    source.write_text("original\n")
    with pytest.raises(ValueError):
        export_logs(source, log_file=source)
    assert source.read_text() == "original\n"
