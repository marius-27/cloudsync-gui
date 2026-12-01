"""Compatibility checks (D31) end to end: real processes, a real thread and the
Qt event loop, through the application service.

Google Drive cannot be reached in tests, so a stand-in ``rclone`` answers
with what v1.76.0 prints for a Drive holding a form, a document exported
beside a file of the same name, and a duplicated file. It records its
arguments, so the test also shows the check only reads.
"""

import json
import sys
from dataclasses import replace
from pathlib import Path, PurePosixPath

from PySide6.QtCore import QCoreApplication

from cloudsync_gui.application.synchronization import SyncService
from cloudsync_gui.domain.models import (
    CompatibilityFailure,
    CompatibilityIssue,
    CompatibilityProblem,
    CompatibilityReport,
    EngineInfo,
    SelectiveSync,
)
from cloudsync_gui.infrastructure.processes import QtProcessRunner
from cloudsync_gui.infrastructure.providers.google_drive.commands import (
    FORBIDDEN_SUBCOMMANDS,
)
from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RcloneDetection,
)
from cloudsync_gui.infrastructure.providers.onedrive.provider import OneDriveProvider
from tests.integration.test_qt_process_runner import wait_until
from tests.unit.infrastructure.google_drive.test_provider import (
    Harness as GoogleHarness,
)
from tests.unit.infrastructure.onedrive.test_provider import Harness as OneDriveHarness

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
EXPORT_FORMATS = {
    "application/vnd.google-apps.document": [DOCX, "application/pdf"],
}
LISTING = [
    {"Path": "Work", "IsDir": True, "MimeType": "inode/directory"},
    {"Path": "Work/Survey", "IsDir": False,
     "MimeType": "application/vnd.google-apps.form"},
    {"Path": "Work/Plan", "IsDir": False,
     "MimeType": "application/vnd.google-apps.document"},
    {"Path": "Work/Plan.docx", "IsDir": False, "MimeType": DOCX},
    {"Path": "Work/a.txt", "IsDir": False, "MimeType": "text/plain"},
    {"Path": "Work/a.txt", "IsDir": False, "MimeType": "text/plain"},
]  # fmt: skip

FAKE_RCLONE = """#!{python}
import json, sys
arguments = sys.argv[1:]
with open({log!r}, "a") as log:
    log.write(json.dumps(arguments) + "\\n")
if "exportformats" in arguments:
    print(json.dumps({formats}, indent=1))
elif "lsjson" in arguments:
    print(json.dumps({listing}, indent=1))
else:
    sys.exit(9)
"""

Result = CompatibilityReport | CompatibilityFailure


def issue(problem: CompatibilityProblem, path: str, detail: str) -> CompatibilityIssue:
    return CompatibilityIssue(problem, PurePosixPath(path), detail)


def fake_rclone(tmp_path: Path) -> tuple[Path, Path]:
    log = tmp_path / "rclone-calls.jsonl"
    script = tmp_path / "bin" / "rclone"
    script.parent.mkdir()
    script.write_text(
        FAKE_RCLONE.format(
            python=sys.executable,
            log=str(log),
            formats=repr(EXPORT_FORMATS),
            listing=repr(LISTING),
        )
    )
    script.chmod(0o755)
    return script, log


def test_google_drive_items_through_real_processes(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    script, log = fake_rclone(tmp_path)
    detection = RcloneDetection(
        info=EngineInfo(name="rclone", installed=True, version="v1.76.0"),
        executable=script,
    )
    app = GoogleHarness(tmp_path, detection)
    app.provider._runner = QtProcessRunner()
    account = app.account()
    account = replace(
        account,
        sync_target=replace(
            account.sync_target, selection=SelectiveSync.only(["Work"])
        ),
    )
    app.sign_in(account)

    results: list[Result] = []
    SyncService(lambda _: app.provider).check_compatibility(account, results.append)
    wait_until(lambda: bool(results))

    assert results == [
        CompatibilityReport(
            (
                issue(CompatibilityProblem.DUPLICATE_NAME, "Work/a.txt", "2 items"),
                issue(CompatibilityProblem.DUPLICATE_NAME, "Work/Plan.docx", "2 items"),
                issue(
                    CompatibilityProblem.UNEXPORTABLE_DOCUMENT, "Work/Survey", "form"
                ),
            ),
            len(LISTING),
        )
    ]
    calls = [json.loads(line) for line in log.read_text().splitlines()]
    assert [call[call.index("--color=NEVER") + 1] for call in calls] == [
        "backend",
        "lsjson",
    ]
    for call in calls:
        assert not FORBIDDEN_SUBCOMMANDS.intersection(call)
    assert "+ /Work/**" in calls[1]
    # Only read: no status change, nothing written next to the account.
    assert app.changes == []


def test_onedrive_local_names_on_a_background_thread(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    app = OneDriveHarness(tmp_path)
    provider = app.provider
    assert isinstance(provider, OneDriveProvider)
    root = app.account.sync_target.local_path
    for path in ("Docs/a:b.txt", "Docs/fine.txt", "Plan.txt", "plan.txt", "~$x.docx"):
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text("x")

    results: list[Result] = []
    SyncService(lambda _: provider).check_compatibility(app.account, results.append)
    assert results == []  # delivered later, from the event loop
    wait_until(lambda: bool(results))

    assert results == [
        CompatibilityReport(
            (
                issue(CompatibilityProblem.INVALID_NAME, "Docs/a:b.txt", "contains :"),
                issue(CompatibilityProblem.CASE_CONFLICT, "Plan.txt", "also plan.txt"),
            ),
            5,
        )
    ]
    assert app.runner.runs == []
    assert app.changes == []


def test_a_missing_onedrive_folder_is_reported(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    app = OneDriveHarness(tmp_path)
    results: list[Result] = []
    SyncService(lambda _: app.provider).check_compatibility(app.account, results.append)
    wait_until(lambda: bool(results))
    (result,) = results
    assert isinstance(result, CompatibilityFailure)


def test_a_cancelled_check_reports_nothing(
    qapp: QCoreApplication, tmp_path: Path
) -> None:
    app = OneDriveHarness(tmp_path)
    app.account.sync_target.local_path.mkdir()
    results: list[Result] = []
    finished: list[bool] = []
    cancel = app.provider.check_compatibility(app.account, results.append)
    cancel()
    # A second check, finished, shows the event loop has been running.
    app.provider.check_compatibility(app.account, lambda _: finished.append(True))
    wait_until(lambda: bool(finished))
    assert results == []
