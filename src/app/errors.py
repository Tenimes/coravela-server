"""An API refusal with its own HTTP status (the server answers ValueError with 400, FileNotFoundError with 404)."""
from __future__ import annotations


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
