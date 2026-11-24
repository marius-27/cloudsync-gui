"""ProcessSpec and ProcessResult rules."""

from pathlib import Path

import pytest

from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    ProcessResult,
    ProcessSpec,
)

PROGRAM = Path("/usr/bin/onedrive")


class TestProcessSpec:
    def test_rejects_relative_program(self) -> None:
        with pytest.raises(ValueError, match="absolute"):
            ProcessSpec(program=Path("onedrive"))

    def test_rejects_arguments_given_as_list(self) -> None:
        with pytest.raises(TypeError, match="tuple"):
            ProcessSpec(program=PROGRAM, arguments=["--sync"])  # type: ignore[arg-type]

    def test_rejects_nul_in_arguments(self) -> None:
        with pytest.raises(ValueError, match="NUL"):
            ProcessSpec(program=PROGRAM, arguments=("a\0b",))

    def test_rejects_relative_working_directory(self) -> None:
        with pytest.raises(ValueError, match="Working directory"):
            ProcessSpec(program=PROGRAM, working_directory=Path("relative"))

    def test_environment_is_read_only_copy(self) -> None:
        variables = {"LANG": "C"}
        spec = ProcessSpec(program=PROGRAM, environment=variables)
        variables["LANG"] = "changed"

        assert spec.environment["LANG"] == "C"
        with pytest.raises(TypeError):
            spec.environment["X"] = "1"  # type: ignore[index]

    def test_display_command_quotes_arguments(self) -> None:
        spec = ProcessSpec(
            program=PROGRAM, arguments=("--confdir", "/home/u/my dir", "a;b")
        )
        assert spec.display_command() == (
            "/usr/bin/onedrive --confdir '/home/u/my dir' 'a;b'"
        )


@pytest.mark.parametrize(
    ("result", "succeeded"),
    [
        (ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0), True),
        (ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=1), False),
        (ProcessResult(exit_status=ExitStatus.CRASHED), False),
        (ProcessResult(exit_status=ExitStatus.STOPPED, exit_code=0), False),
        (ProcessResult(exit_status=ExitStatus.FAILED_TO_START), False),
    ],
)
def test_only_normal_exit_with_zero_succeeds(
    result: ProcessResult, succeeded: bool
) -> None:
    assert result.succeeded is succeeded
