"""What changing an account's synchronization direction means (FR-07).

Engines do not ask for confirmation when the direction changes, and the
change can propagate deletions the user does not expect: a file deleted on
this computer while the account was download-only is still known to the
engine, so once the account syncs both ways the deletion can be carried out
online. The user is told before anything changes.
"""

from dataclasses import dataclass
from enum import StrEnum

from cloudsync_gui.domain.models.provider import ProviderType
from cloudsync_gui.domain.models.sync_target import SyncDirection


class RiskLevel(StrEnum):
    NOTICE = "notice"
    """Worth knowing; nothing is lost."""
    DANGER = "danger"
    """Files can be deleted or overwritten; needs explicit confirmation."""


@dataclass(frozen=True, slots=True)
class DirectionChangeRisk:
    level: RiskLevel
    message: str


def direction_change_risks(
    provider: ProviderType, old: SyncDirection, new: SyncDirection
) -> list[DirectionChangeRisk]:
    """Every consequence of moving an account from ``old`` to ``new``."""
    if old is new:
        return []
    risks: list[DirectionChangeRisk] = []

    def add(level: RiskLevel, message: str) -> None:
        risks.append(DirectionChangeRisk(level, message))

    uploads_before = old is not SyncDirection.DOWNLOAD_ONLY
    downloads_before = old is not SyncDirection.UPLOAD_ONLY
    uploads_after = new is not SyncDirection.DOWNLOAD_ONLY
    downloads_after = new is not SyncDirection.UPLOAD_ONLY

    if uploads_before and not uploads_after:
        add(
            RiskLevel.NOTICE,
            "Changes made on this computer will no longer be uploaded.",
        )
    if downloads_before and not downloads_after:
        add(
            RiskLevel.NOTICE,
            "Changes made online will no longer be downloaded, and files deleted "
            "on this computer will stay online.",
        )
    if uploads_after and not uploads_before:
        add(
            RiskLevel.DANGER,
            "Files changed or deleted on this computer while the account was "
            "download-only can now be uploaded or deleted online.",
        )
    if downloads_after and not downloads_before:
        add(
            RiskLevel.DANGER,
            "Files changed or deleted online while the account was upload-only "
            "can now be downloaded over, or deleted from, this computer.",
        )
    if provider is ProviderType.GOOGLE_DRIVE and (
        SyncDirection.DOWNLOAD_ONLY in (old, new)
    ):
        add(
            RiskLevel.NOTICE,
            "The access granted to CloudSync GUI changes (read-only or full), "
            "so the account has to sign in to Google again.",
        )
    return risks


def needs_confirmation(risks: list[DirectionChangeRisk]) -> bool:
    """Whether any consequence can lose files."""
    return any(risk.level is RiskLevel.DANGER for risk in risks)
