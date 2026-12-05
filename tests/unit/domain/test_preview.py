"""The totals of a dry run."""

from cloudsync_gui.domain.models import PreviewAction, PreviewTally, SyncPreview
from cloudsync_gui.domain.models.preview import MAX_EXAMPLES


def test_counts_and_a_few_examples() -> None:
    tally = PreviewTally()
    for number in range(MAX_EXAMPLES + 5):
        tally.add(PreviewAction.UPLOAD, f"file-{number}")
    tally.add(PreviewAction.DELETE_LOCAL, "old")
    tally.add(PreviewAction.DELETE_ONLINE, "older")
    preview = tally.result()
    assert preview.count(PreviewAction.UPLOAD) == MAX_EXAMPLES + 5
    assert len(preview.examples[PreviewAction.UPLOAD]) == MAX_EXAMPLES
    assert preview.examples[PreviewAction.UPLOAD][0] == "file-0"
    assert preview.deletions == 2
    assert preview.count(PreviewAction.DOWNLOAD) == 0
    assert not preview.is_empty


def test_nothing_to_do() -> None:
    assert SyncPreview().is_empty
    assert PreviewTally().result() == SyncPreview()
