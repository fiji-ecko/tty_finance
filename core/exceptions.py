class DomainError(Exception):
    """Base error for business logic and domain rules."""


class NotFoundError(DomainError):
    """Requested entity does not exist or does not belong to the user."""


class ConflictError(DomainError):
    """Operation violates uniqueness or referential constraints."""


class ValidationError(DomainError):
    """Input fails domain validation."""


class AuthenticationError(DomainError):
    """Username or password is invalid."""


class PermissionDeniedError(DomainError):
    """User lacks permissions for the requested action."""

