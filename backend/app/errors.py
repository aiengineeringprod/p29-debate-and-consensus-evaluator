"""Domain errors carry an HTTP status and a stable, machine-readable code."""


class DomainError(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message


class DependencyError(Exception):
    """The model provider failed. `code` is DEPENDENCY_UNAVAILABLE or UNKNOWN_REMOTE_OUTCOME."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message
