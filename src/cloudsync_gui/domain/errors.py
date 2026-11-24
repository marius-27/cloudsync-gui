"""Errors raised when domain rules are violated."""


class DomainValidationError(ValueError):
    """A domain object was created with invalid data."""
