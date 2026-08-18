"""Stable exception taxonomy for application boundary handling."""


class ArxivStreamError(Exception):
    """Base class for expected platform failures."""


class ConfigurationError(ArxivStreamError):
    """Configuration is absent, malformed, or unsafe."""


class DomainValidationError(ArxivStreamError):
    """A domain invariant was violated."""


class NotFoundError(ArxivStreamError):
    """A requested domain object does not exist."""


class ConflictError(ArxivStreamError):
    """An operation conflicts with current persisted state."""


class BackendUnavailableError(ArxivStreamError):
    """A required external backend cannot currently serve the request."""


class PolicyViolationError(ArxivStreamError):
    """Content or an action violates an enforced policy."""
