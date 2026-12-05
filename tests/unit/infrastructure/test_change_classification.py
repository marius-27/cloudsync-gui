"""Which reported changes are surely the user's, from watchdog's events."""

import pytest
from watchdog.events import (
    DirCreatedEvent,
    DirMovedEvent,
    EventsLostEvent,
    FileClosedEvent,
    FileCreatedEvent,
    FileDeletedEvent,
    FileModifiedEvent,
    FileMovedEvent,
    FileSystemEvent,
)

from cloudsync_gui.domain.models import AccountId
from cloudsync_gui.infrastructure.watching.local_changes import _AccountHandler

WORK = AccountId("google-work")


def reported(event: FileSystemEvent) -> list[bool]:
    marks: list[bool] = []
    _AccountHandler(WORK, lambda _, by_user: marks.append(by_user)).dispatch(event)
    return marks


@pytest.mark.parametrize(
    "event",
    [
        FileModifiedEvent("/d/new.txt"),
        FileClosedEvent("/d/notes.txt"),
        FileMovedEvent("/d/a.txt", "/d/b.txt"),
        DirMovedEvent("/d/Docs", "/d/Documents"),
    ],
)
def test_only_a_user_makes_these(event: FileSystemEvent) -> None:
    assert reported(event) == [True]


@pytest.mark.parametrize(
    "event",
    [
        FileMovedEvent("/d/a.txt.1a2b3c4d.partial", "/d/a.txt"),  # a download
        FileDeletedEvent("/d/old.txt"),
        DirCreatedEvent("/d/Photos"),
        # Found in a new folder: perhaps a download renamed there earlier.
        FileCreatedEvent("/d/Year/plan.txt"),
        FileClosedEvent("/d/Year/plan.txt", is_synthetic=True),
        EventsLostEvent("/d", is_directory=True),  # unknown: assume a change
    ],
)
def test_the_engine_may_make_these(event: FileSystemEvent) -> None:
    assert reported(event) == [False]


def test_partial_files_alone_are_not_reported() -> None:
    assert reported(FileCreatedEvent("/d/a.txt.1a2b3c4d.partial")) == []
