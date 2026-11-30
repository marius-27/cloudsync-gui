"""Shared folder selections and files for provider filtering checks."""

from cloudsync_gui.domain.models import SelectiveSync

FILES = (
    "notes.txt",
    "Work/report.txt",
    "Work/Old/draft.txt",
    "Work/Old/Deeper/x.txt",
    "Work/Older/y.txt",
    "Work/New/z.txt",
    "Workshop/w.txt",
    "Photos/a.jpg",
    "Photos/2023/b.jpg",
    "Photos/2024/c.jpg",
    "Photos/2024/Raw/d.raw",
    "Photos [2023]/e.jpg",
    "Photos 2023/f.jpg",
    "Music/Live/g.mp3",
    "Music/h.mp3",
    "Other/Work/Old/i.txt",
    "Other/Music/k.mp3",
    "Café/j.txt",
)

SELECTIONS = (
    SelectiveSync(),
    SelectiveSync.only(["Work"]),
    SelectiveSync.only(["Work"], ["Work/Old"]),
    SelectiveSync.only(["Work", "Photos/2024"], ["Work/Old", "Photos/2024/Raw"]),
    SelectiveSync.only(["Photos [2023]", "Café"]),
    SelectiveSync.only(["Work/Old"]),
    SelectiveSync.everything_except("Music"),
    SelectiveSync.everything_except("Work/Old", "Photos [2023]", "Music/Live"),
)
