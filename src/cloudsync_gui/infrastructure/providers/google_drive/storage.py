"""Reads ``rclone about --json`` output."""

import json
from dataclasses import dataclass

from cloudsync_gui.domain.models import StorageUsage

_FIELDS = ("total", "used", "free", "trashed", "other")


def parse_about_json(text: str) -> StorageUsage:
    """Turn ``rclone about --json`` output into a StorageUsage.

    Fields rclone leaves out (not reported, or unlimited) become None.

    Raises:
        ValueError: The text is not a JSON object with whole, non-negative
            numbers for the known fields.
    """
    try:
        data = json.loads(text)
    except json.JSONDecodeError as error:
        raise ValueError(f"rclone about did not return JSON: {error}") from error
    if not isinstance(data, dict):
        raise ValueError("rclone about did not return a JSON object")

    values: dict[str, int | None] = {}
    for field in _FIELDS:
        value = data.get(field)
        # bool is a subclass of int in Python, so reject it explicitly.
        if value is not None and (
            not isinstance(value, int) or isinstance(value, bool)
        ):
            raise ValueError(f"rclone about returned a non-integer {field}: {value!r}")
        values[field] = value
    return StorageUsage(**values)


@dataclass(frozen=True, slots=True)
class StorageResult:
    """The outcome of asking for an account's storage usage."""

    usage: StorageUsage | None
    error: str | None = None
    sign_in_required: bool = False
    """The account's Google sign-in is missing, expired or revoked."""


def parse_folder_list_json(text: str) -> tuple[str, ...]:
    """The folder names in ``rclone lsjson --dirs-only`` output.

    Raises:
        ValueError: Not a JSON list of objects with a text ``Name``.
    """
    try:
        data = json.loads(text or "[]")
    except json.JSONDecodeError as error:
        raise ValueError(f"rclone lsjson did not return JSON: {error}") from error
    if not isinstance(data, list):
        raise ValueError("rclone lsjson did not return a JSON list")
    names: list[str] = []
    for entry in data:
        if not isinstance(entry, dict) or not isinstance(entry.get("Name"), str):
            raise ValueError(f"rclone lsjson returned an unexpected entry: {entry!r}")
        if entry.get("IsDir") is True:
            names.append(entry["Name"])
    return tuple(names)
