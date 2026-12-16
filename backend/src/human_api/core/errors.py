class DomainError(Exception):
    """Base class for rule violations in the core."""


class PermissionDenied(DomainError):
    """The actor is not allowed to perform this action."""


class InvalidTransition(DomainError):
    """The action is not allowed in the current state."""


class UnknownUser(DomainError):
    """The user is not a participant of this thread."""
