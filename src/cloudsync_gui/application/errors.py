"""Errors raised when a use case cannot be carried out."""


class ApplicationError(Exception):
    """Base class for use-case failures the user should be told about."""


class EngineNotInstalledError(ApplicationError):
    """The sync engine an account needs is not installed."""


class UnsupportedEngineVersionError(ApplicationError):
    """The installed sync engine is too old, or its version is unknown."""


class SyncAlreadyRunningError(ApplicationError):
    """A synchronization is already active for the account."""


class LocalFolderError(ApplicationError):
    """The account's local folder cannot be synchronized now (missing,
    unreadable, or a place that must never be synchronized)."""


class EmptyFolderError(LocalFolderError):
    """The folder was emptied since the last run; going on would delete
    its files online too. Only the user can say it was on purpose."""


class OverlappingSyncError(ApplicationError):
    """Another account synchronizing now shares files with this one.

    Two engines working on the same files can overwrite or delete each
    other's changes, so only one of them may run at a time.
    """


class PreviewNotSupportedError(ApplicationError):
    """The account's engine cannot show what a run would do."""


class ConflictResolutionError(ApplicationError):
    """A conflict could not be resolved as asked; nothing was lost."""


class CompatibilityCheckNotSupportedError(ApplicationError):
    """The account's items cannot be checked before synchronizing (D31)."""


class ReconciliationNotSupportedError(ApplicationError):
    """The account's engine has no initial reconciliation to run."""


class ReconciliationNotConfirmedError(ApplicationError):
    """The initial reconciliation was requested without the user's consent."""


class ConfigurationBackupError(ApplicationError):
    """The settings could not be backed up, so the risky change that was
    about to follow was not made."""


class DeletionsNotConfirmedError(ApplicationError):
    """A run past the deletion limit was asked for without the user's
    explicit confirmation (D23)."""


class ForcedRunNotSupportedError(ApplicationError):
    """The account's engine has no run past the deletion limit."""


class BrowsingNotSupportedError(ApplicationError):
    """The account's engine cannot list its cloud folders."""


class SelectionNotSupportedError(ApplicationError):
    """The account's engine cannot synchronize only some folders yet."""


class InvalidSelectionError(ApplicationError):
    """The chosen folders cannot be synchronized by the account's service."""
