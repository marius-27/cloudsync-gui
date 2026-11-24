"""Errors raised when a use case cannot be carried out."""


class ApplicationError(Exception):
    """Base class for use-case failures the user should be told about."""


class EngineNotInstalledError(ApplicationError):
    """The sync engine an account needs is not installed."""


class SyncAlreadyRunningError(ApplicationError):
    """A synchronization is already active for the account."""
