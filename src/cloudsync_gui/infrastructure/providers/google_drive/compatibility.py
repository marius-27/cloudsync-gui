"""Finds the Drive items rclone would skip or confuse, from a listing (D31).

The listing is ``rclone lsjson -R --drive-show-all-gdocs``: with that flag
rclone v1.76.0 lists every native Google document under its own name and
native type (``application/vnd.google-apps.*``), whether or not it can be
exported. Which ones a synchronization would export, and under which name,
is then worked out here with rclone's own rule (``findExportFormatByMimeType``
in backend/drive/drive.go):

- the account's extensions are tried in order; a link extension
  (``desktop``) exports every native type;
- otherwise an extension is used if Google lists its MIME type among the
  document's export formats (``rclone backend exportformats``);
- a document with no match is skipped, and the synchronized file is named
  ``<name><extension>``.

Drive allows several items with the same name in one folder. rclone's
listings keep all of them (a stable sort, no de-duplication), and a transfer
then uses only one ("Duplicate object found ... - ignoring"). An exported
document can also take the name of a file beside it (``Plan`` exported as
``Plan.docx`` next to an uploaded ``Plan.docx``).
"""

import json
from collections import Counter
from dataclasses import dataclass
from pathlib import PurePosixPath

from cloudsync_gui.domain.models import (
    CompatibilityIssue,
    CompatibilityProblem,
    CompatibilityReport,
    GoogleExportFormat,
)

NATIVE_PREFIX = "application/vnd.google-apps."
FOLDER_TYPE = "application/vnd.google-apps.folder"
DANGLING_SHORTCUT_TYPE = "application/vnd.google-apps.shortcut.dangling"
"""rclone's own type for a shortcut whose target is gone; it is listed as a
regular object (it is not a document), and fails if transferred."""

EXTENSION_TYPES: dict[str, str] = {
    "docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "pptx": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation"
    ),
    "svg": "image/svg+xml",
    "odt": "application/vnd.oasis.opendocument.text",
    "ods": "application/vnd.oasis.opendocument.spreadsheet",
    "odp": "application/vnd.oasis.opendocument.presentation",
}
"""The MIME type rclone v1.76.0 gives each extension the account may use.
rclone registers the ``application/x-vnd.oasis.*`` variants first, so the
ones above are what it compares with Google's export formats."""

LINK_EXTENSIONS = frozenset({"desktop", "link.html", "url", "webloc"})


@dataclass(frozen=True, slots=True)
class ListedItem:
    """One entry of ``rclone lsjson -R`` output."""

    path: PurePosixPath
    is_dir: bool
    mime_type: str


def _json(text: str, what: str) -> object:
    try:
        return json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(
            f"rclone did not return JSON for the {what}: {error}"
        ) from error


def parse_export_formats(text: str) -> dict[str, frozenset[str]]:
    """``rclone backend exportformats`` output: native type -> export types.

    Raises:
        ValueError: Not the expected JSON object.
    """
    data = _json(text, "export formats")
    if not isinstance(data, dict):
        raise ValueError("rclone did not return the export formats as an object")
    formats: dict[str, frozenset[str]] = {}
    for native, exports in data.items():
        if not isinstance(exports, list) or not all(
            isinstance(e, str) for e in exports
        ):
            raise ValueError(f"Unexpected export formats for {native!r}")
        formats[native] = frozenset(exports)
    return formats


def parse_listing(text: str) -> list[ListedItem]:
    """``rclone lsjson -R`` output, in order, duplicates included.

    Raises:
        ValueError: Not the expected JSON list, or an unsafe path.
    """
    data = _json(text, "listing")
    if not isinstance(data, list):
        raise ValueError("rclone did not return the listing as a list")
    items = []
    for entry in data:
        if not isinstance(entry, dict):
            raise ValueError(f"Unexpected listing entry: {entry!r}")
        path, is_dir = entry.get("Path"), entry.get("IsDir")
        mime_type = entry.get("MimeType", "")
        if (
            not isinstance(path, str)
            or not isinstance(is_dir, bool)
            or not isinstance(mime_type, str)
        ):
            raise ValueError(f"Unexpected listing entry: {entry!r}")
        relative = PurePosixPath(path)
        if not path or relative.is_absolute() or ".." in relative.parts:
            raise ValueError(f"Unexpected path in the listing: {path!r}")
        items.append(ListedItem(relative, is_dir, mime_type))
    return items


def export_extension(
    native_type: str,
    export_formats: dict[str, frozenset[str]],
    export_format: GoogleExportFormat,
) -> str | None:
    """The extension rclone would export this native type with; None: skipped."""
    offered = export_formats.get(native_type, frozenset())
    for extension in export_format.rclone_formats.split(","):
        if extension in LINK_EXTENSIONS:
            return extension
        if EXTENSION_TYPES.get(extension) in offered:
            return extension
    return None


def _is_document(item: ListedItem) -> bool:
    return (
        not item.is_dir
        and item.mime_type.startswith(NATIVE_PREFIX)
        and item.mime_type not in (FOLDER_TYPE, DANGLING_SHORTCUT_TYPE)
    )


def drive_compatibility(
    items: list[ListedItem],
    export_formats: dict[str, frozenset[str]],
    export_format: GoogleExportFormat,
) -> CompatibilityReport:
    """The unexportable documents and duplicate names among ``items``."""
    issues: list[CompatibilityIssue] = []
    synchronized: list[PurePosixPath] = []
    for item in items:
        if not _is_document(item):
            synchronized.append(item.path)
            continue
        extension = export_extension(item.mime_type, export_formats, export_format)
        if extension is None:
            issues.append(
                CompatibilityIssue(
                    CompatibilityProblem.UNEXPORTABLE_DOCUMENT,
                    item.path,
                    item.mime_type.removeprefix(NATIVE_PREFIX),
                )
            )
            continue
        synchronized.append(item.path.with_name(f"{item.path.name}.{extension}"))

    for path, count in Counter(synchronized).items():
        if count > 1:
            issues.append(
                CompatibilityIssue(
                    CompatibilityProblem.DUPLICATE_NAME, path, f"{count} items"
                )
            )
    return CompatibilityReport(tuple(issues), len(items))
