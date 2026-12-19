"""Fixtures shared across test modules."""

from tests.api_support import client, fakes
from tests.storage_support import engine

__all__ = ["client", "engine", "fakes"]
