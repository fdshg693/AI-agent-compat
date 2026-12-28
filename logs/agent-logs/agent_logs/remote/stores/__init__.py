"""Where bundles are kept. A store only puts, gets, lists and deletes; it knows nothing about
sessions. To add a type, write the class and register it here."""

from __future__ import annotations

import importlib
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Protocol


class StoreError(Exception):
    """An operation failed. The message is shown and logged: never put a secret in it."""


@dataclass(frozen=True)
class Stored:
    key: str
    size: int
    modified: datetime


@dataclass(frozen=True)
class Setting:
    """One value of ``[remotes.<name>]``, asked for by ``init``. A secret one can also be
    ``env:NAME`` in the settings; the store gets the value of that variable."""

    name: str
    prompt: str
    secret: bool = False


class Store(Protocol):
    settings: tuple[Setting, ...]

    def __init__(self, values: Mapping[str, str]) -> None:
        """Raise ``ValueError`` for an unusable value, without quoting a secret one. Does not
        connect. Import an SDK here, not at the top of the module: the settings are checked
        without it."""

    def target(self) -> str:
        """What the settings point at, without secrets. ``push`` starts over when it changes."""

    def create(self) -> None:
        """Called by ``init`` only: make what the user would expect to be made, and fail when
        the store does not answer."""

    def put(self, key: str, path: Path) -> None:
        """Never leaves a partial object under ``key``."""

    def get(self, key: str, path: Path) -> None: ...

    def list(self, prefix: str) -> Iterator[Stored]:
        """Every object whose key starts with ``prefix``. A failure is a ``StoreError``, never
        an empty or shortened list."""

    def delete(self, key: str) -> None:
        """Not an error when the object is already gone."""


# type -> "module:Class"
_TYPES = {
    "dir": "agent_logs.remote.stores.directory:DirectoryStore",
    "azure-blob": "agent_logs.remote.stores.azure_blob:AzureBlobStore",
}
TYPE_NAMES = tuple(_TYPES)


def store_type(name: str) -> type[Store]:
    module_name, cls_name = _TYPES[name].split(":")
    return getattr(importlib.import_module(module_name), cls_name)
