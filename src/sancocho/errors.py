"""Exceptions raised by sancocho."""


class SancochoError(Exception):
    """Base class for every error raised by sancocho."""


class SourceError(SancochoError):
    """A data source answered with an error or with data we could not read."""

    def __init__(self, message: str, *, status_code: int | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
