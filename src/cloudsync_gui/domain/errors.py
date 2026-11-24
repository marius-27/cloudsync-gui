"""Errors raised when domain rules are violated."""


class DomainError(Exception):
    """Base class for all domain rule violations."""


class DomainValidationError(DomainError, ValueError):
    """A domain object was created with invalid data."""


class InvalidStateTransitionError(DomainError):
    """A synchronization tried to move to a state not allowed from its current one."""
