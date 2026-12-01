"""The Google Drive compatibility check (D31): rclone's export rule applied
to a full listing, and the two read-only rclone runs, with a fake runner."""

import json
from dataclasses import replace
from pathlib import Path, PurePosixPath

import pytest

from cloudsync_gui.domain.models import (
    CompatibilityFailure,
    CompatibilityIssue,
    CompatibilityProblem,
    CompatibilityReport,
    EngineInfo,
    GoogleExportFormat,
    SelectiveSync,
)
from cloudsync_gui.infrastructure.processes import (
    ExitStatus,
    OutputStream,
    ProcessResult,
)
from cloudsync_gui.infrastructure.providers.google_drive.compatibility import (
    ListedItem,
    drive_compatibility,
    export_extension,
    parse_export_formats,
    parse_listing,
)
from cloudsync_gui.infrastructure.providers.google_drive.detection import (
    RcloneDetection,
)
from tests.unit.infrastructure.google_drive.test_provider import Harness

UNEXPORTABLE = CompatibilityProblem.UNEXPORTABLE_DOCUMENT
DUPLICATE = CompatibilityProblem.DUPLICATE_NAME
OK = ProcessResult(exit_status=ExitStatus.NORMAL, exit_code=0)

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
ODT = "application/vnd.oasis.opendocument.text"
DOCUMENT = "application/vnd.google-apps.document"
SPREADSHEET = "application/vnd.google-apps.spreadsheet"
FORM = "application/vnd.google-apps.form"
SCRIPT = "application/vnd.google-apps.script"

FORMATS = {
    DOCUMENT: frozenset({DOCX, ODT, "application/pdf"}),
    SPREADSHEET: frozenset({XLSX, "application/x-vnd.oasis.opendocument.spreadsheet"}),
    SCRIPT: frozenset({"application/vnd.google-apps.script+json"}),
}
"""Shaped like Google's table: no entry for forms, and spreadsheets offered
in OpenDocument only under the ``x-vnd`` type rclone does not compare."""


def item(path: str, mime: str = "text/plain", is_dir: bool = False) -> ListedItem:
    return ListedItem(PurePosixPath(path), is_dir, mime)


def issue(problem: CompatibilityProblem, path: str, detail: str) -> CompatibilityIssue:
    return CompatibilityIssue(problem, PurePosixPath(path), detail)


class TestExportRule:
    def test_the_first_offered_extension_wins(self) -> None:
        office, odf = GoogleExportFormat.OFFICE, GoogleExportFormat.OPEN_DOCUMENT
        assert export_extension(DOCUMENT, FORMATS, office) == "docx"
        assert export_extension(DOCUMENT, FORMATS, odf) == "odt"
        assert export_extension(SPREADSHEET, FORMATS, office) == "xlsx"

    def test_types_without_a_matching_export_are_skipped(self) -> None:
        odf = GoogleExportFormat.OPEN_DOCUMENT
        assert export_extension(SPREADSHEET, FORMATS, odf) is None
        assert export_extension(FORM, FORMATS, GoogleExportFormat.OFFICE) is None
        assert export_extension(SCRIPT, FORMATS, GoogleExportFormat.OFFICE) is None

    def test_links_export_every_type(self) -> None:
        links = GoogleExportFormat.LINKS
        assert export_extension(FORM, FORMATS, links) == "desktop"
        assert export_extension(FORM, {}, links) == "desktop"


class TestAnalysis:
    def test_unexportable_documents_are_named_with_their_type(self) -> None:
        report = drive_compatibility(
            [item("Survey", FORM), item("Notes", DOCUMENT), item("a.txt")],
            FORMATS,
            GoogleExportFormat.OFFICE,
        )
        assert report == CompatibilityReport(
            (issue(UNEXPORTABLE, "Survey", "form"),), 3
        )

    def test_nothing_is_unexportable_as_links(self) -> None:
        report = drive_compatibility(
            [item("Survey", FORM)], FORMATS, GoogleExportFormat.LINKS
        )
        assert report.is_clean

    def test_items_with_the_same_name(self) -> None:
        report = drive_compatibility(
            [
                item("Photos", is_dir=True),
                item("Photos", is_dir=True),
                item("Photos/a.jpg"),
                item("x.txt"),
                item("x.txt"),
                item("x.txt"),
                item("y.txt"),
            ],
            FORMATS,
            GoogleExportFormat.OFFICE,
        )
        assert report.issues == (
            issue(DUPLICATE, "Photos", "2 items"),
            issue(DUPLICATE, "x.txt", "3 items"),
        )

    def test_an_exported_document_taking_a_file_name(self) -> None:
        items = [item("Plan", DOCUMENT), item("Plan.docx", DOCX)]
        office = drive_compatibility(items, FORMATS, GoogleExportFormat.OFFICE)
        assert office.issues == (issue(DUPLICATE, "Plan.docx", "2 items"),)
        odf = drive_compatibility(items, FORMATS, GoogleExportFormat.OPEN_DOCUMENT)
        assert odf.is_clean

    def test_folders_and_broken_shortcuts_are_not_documents(self) -> None:
        report = drive_compatibility(
            [
                item("Dir", "application/vnd.google-apps.folder", is_dir=True),
                item("Gone", "application/vnd.google-apps.shortcut.dangling"),
            ],
            {},
            GoogleExportFormat.OFFICE,
        )
        assert report.is_clean


class TestParsing:
    def test_listing_keeps_duplicates_in_order(self) -> None:
        text = json.dumps(
            [
                {"Path": "x.txt", "IsDir": False, "MimeType": "text/plain"},
                {"Path": "x.txt", "IsDir": False, "MimeType": "text/plain"},
                {"Path": "D", "IsDir": True, "MimeType": "inode/directory"},
            ]
        )
        assert parse_listing(text) == [
            item("x.txt"),
            item("x.txt"),
            item("D", "inode/directory", is_dir=True),
        ]

    @pytest.mark.parametrize(
        "text",
        [
            "not json",
            "{}",
            "[3]",
            '[{"IsDir": false}]',
            '[{"Path": "a", "IsDir": "no"}]',
            '[{"Path": "/abs", "IsDir": false}]',
            '[{"Path": "../up", "IsDir": false}]',
            '[{"Path": "", "IsDir": false}]',
        ],
    )
    def test_unexpected_listings_are_refused(self, text: str) -> None:
        with pytest.raises(ValueError):
            parse_listing(text)

    def test_export_formats(self) -> None:
        assert parse_export_formats(json.dumps({DOCUMENT: [DOCX, ODT]})) == {
            DOCUMENT: frozenset({DOCX, ODT})
        }

    @pytest.mark.parametrize(
        "text",
        ["nope", "[]", json.dumps({DOCUMENT: DOCX}), json.dumps({DOCUMENT: [1]})],
    )
    def test_unexpected_export_formats_are_refused(self, text: str) -> None:
        with pytest.raises(ValueError):
            parse_export_formats(text)


@pytest.fixture
def harness(tmp_path: Path) -> Harness:
    return Harness(tmp_path)


def answer(harness: Harness, text: str, result: ProcessResult = OK) -> None:
    run = harness.runner.last
    for line in text.splitlines():
        run.emit(line, OutputStream.STDOUT)
    run.finish(result)


def start(
    harness: Harness, selection: SelectiveSync | None = None, remote: str = "/"
) -> list[CompatibilityReport | CompatibilityFailure]:
    account = harness.account()
    target = replace(account.sync_target, remote_path=PurePosixPath(remote))
    if selection is not None:
        target = replace(target, selection=selection)
    account = replace(account, sync_target=target)
    harness.sign_in(account)
    results: list[CompatibilityReport | CompatibilityFailure] = []
    harness.provider.check_compatibility(account, results.append)
    return results


class TestProvider:
    def test_formats_then_a_full_listing(self, harness: Harness) -> None:
        results = start(harness, remote="/Shared")
        formats_run = harness.runner.last.spec.arguments
        assert formats_run[-3:] == ("backend", "exportformats", "gdrive:")
        answer(harness, json.dumps({DOCUMENT: [DOCX]}, indent=1))
        assert results == []

        listing = harness.runner.last.spec.arguments
        assert listing[listing.index("lsjson") + 1] == "gdrive:/Shared"
        assert "--recursive" in listing
        assert "--drive-show-all-gdocs" in listing
        assert "--filter" not in listing
        answer(
            harness,
            json.dumps(
                [
                    {"Path": "Survey", "IsDir": False, "MimeType": FORM},
                    {"Path": "Notes", "IsDir": False, "MimeType": DOCUMENT},
                ],
                indent=1,
            ),
        )
        assert results == [
            CompatibilityReport((issue(UNEXPORTABLE, "Survey", "form"),), 2)
        ]
        assert len(harness.runner.runs) == 2
        # A check is not a run: the account's status is untouched.
        assert harness.changes == []

    def test_only_the_chosen_folders_are_listed(self, harness: Harness) -> None:
        start(harness, SelectiveSync.only(["Work"]))
        answer(harness, "{}")
        arguments = harness.runner.last.spec.arguments
        rules = [arguments[i + 1] for i, a in enumerate(arguments) if a == "--filter"]
        assert rules[-2:] == ["+ /Work/**", "- **"]
        assert "--filter-from" not in arguments

    def test_an_expired_sign_in_is_reported(self, harness: Harness) -> None:
        results = start(harness)
        harness.runner.last.finish(
            ProcessResult(
                exit_status=ExitStatus.NORMAL,
                exit_code=1,
                error_output=("Failed to create file system: ... invalid_grant",),
            )
        )
        (result,) = results
        assert isinstance(result, CompatibilityFailure) and result.sign_in_required
        assert len(harness.runner.runs) == 1

    def test_a_failed_listing_is_explained(self, harness: Harness) -> None:
        results = start(harness)
        answer(harness, "{}")
        harness.runner.last.finish(
            ProcessResult(
                exit_status=ExitStatus.NORMAL,
                exit_code=3,
                error_output=("ERROR : directory not found",),
            )
        )
        assert results == [
            CompatibilityFailure(
                "Could not read the Google Drive items. ERROR : directory not found"
            )
        ]

    def test_unexpected_output_is_a_failure(self, harness: Harness) -> None:
        results = start(harness)
        answer(harness, "garbage")
        (result,) = results
        assert isinstance(result, CompatibilityFailure)
        assert "export formats" in result.message

    def test_cancelling_stops_the_current_run(self, harness: Harness) -> None:
        account = harness.account()
        harness.sign_in(account)
        results: list[object] = []
        cancel = harness.provider.check_compatibility(account, results.append)
        answer(harness, "{}")
        cancel()
        assert harness.runner.last.handle.stop_requests
        harness.runner.last.finish(OK)
        assert results == []
        assert len(harness.runner.runs) == 2

    def test_not_signed_in_starts_nothing(self, harness: Harness) -> None:
        results: list[object] = []
        harness.provider.check_compatibility(harness.account(), results.append)
        assert harness.runner.runs == []
        (result,) = results
        assert isinstance(result, CompatibilityFailure) and result.sign_in_required

    def test_without_rclone(self, tmp_path: Path) -> None:
        missing = RcloneDetection(
            info=EngineInfo(name="rclone", installed=False), executable=None
        )
        harness = Harness(tmp_path, missing)
        results: list[object] = []
        harness.provider.check_compatibility(harness.account(), results.append)
        assert harness.runner.runs == []
        assert results == [CompatibilityFailure("rclone is missing or unsupported.")]
