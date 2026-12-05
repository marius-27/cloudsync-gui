"""Engines run without the user's settings for them in the environment."""

import json
import sys
from pathlib import Path

import pytest
from PySide6.QtCore import QCoreApplication

from cloudsync_gui.domain.models import Secret
from cloudsync_gui.infrastructure.processes import (
    OutputLine,
    ProcessResult,
    ProcessSpec,
    QtProcessRunner,
)
from tests.integration.test_qt_process_runner import wait_until

PRINT_ENVIRONMENT = "import json, os; print(json.dumps(dict(os.environ)))"


def test_variables_with_removed_prefixes_are_not_inherited(
    qapp: QCoreApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RCLONE_CONFIG_GDRIVE_TYPE", "local")
    monkeypatch.setenv("RCLONE_DRY_RUN", "true")
    monkeypatch.setenv("CLOUDSYNC_KEEP_ME", "yes")
    lines: list[OutputLine] = []
    results: list[ProcessResult] = []

    QtProcessRunner().start(
        ProcessSpec(
            program=Path(sys.executable),
            arguments=("-c", PRINT_ENVIRONMENT),
            environment={"RCLONE_ADDED_BY_APP": "1"},
            removed_environment_prefixes=("RCLONE_",),
        ),
        on_output=lines.append,
        on_finished=results.append,
    )
    wait_until(lambda: bool(results))

    environment = json.loads(lines[0].text)
    assert "RCLONE_CONFIG_GDRIVE_TYPE" not in environment
    assert "RCLONE_DRY_RUN" not in environment
    assert environment["CLOUDSYNC_KEEP_ME"] == "yes"
    # What the application sets on purpose is still passed.
    assert environment["RCLONE_ADDED_BY_APP"] == "1"


def test_nothing_is_removed_by_default(
    qapp: QCoreApplication, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RCLONE_DRY_RUN", "true")
    lines: list[OutputLine] = []
    results: list[ProcessResult] = []
    QtProcessRunner().start(
        ProcessSpec(program=Path(sys.executable), arguments=("-c", PRINT_ENVIRONMENT)),
        on_output=lines.append,
        on_finished=results.append,
    )
    wait_until(lambda: bool(results))
    assert json.loads(lines[0].text)["RCLONE_DRY_RUN"] == "true"


@pytest.mark.parametrize("prefixes", [("",), ["RCLONE_"]])
def test_invalid_prefixes_are_rejected(prefixes: object) -> None:
    with pytest.raises(ValueError):
        ProcessSpec(
            program=Path(sys.executable),
            removed_environment_prefixes=prefixes,  # type: ignore[arg-type]
        )


def test_secret_variables_reach_the_process_but_not_its_description(
    qapp: QCoreApplication,
) -> None:
    lines: list[OutputLine] = []
    results: list[ProcessResult] = []
    spec = ProcessSpec(
        program=Path(sys.executable),
        arguments=("-c", PRINT_ENVIRONMENT),
        secret_environment={"RCLONE_CONFIG_PASS": Secret("pw-very-secret")},
        removed_environment_prefixes=("RCLONE_",),
    )
    assert "pw-very-secret" not in repr(spec)
    QtProcessRunner().start(spec, on_output=lines.append, on_finished=results.append)
    wait_until(lambda: bool(results))
    assert json.loads(lines[0].text)["RCLONE_CONFIG_PASS"] == "pw-very-secret"


def test_secret_environment_requires_secret_values() -> None:
    with pytest.raises(TypeError):
        ProcessSpec(
            program=Path(sys.executable),
            secret_environment={"X": "plain"},  # type: ignore[dict-item]
        )
