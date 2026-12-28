"""``type = "azure-blob"``: a container of Azure Blob Storage. Needs the extra ``azure``.

The container must exist. The connection string can hold an account key or a SAS; a SAS needs
read, create, write, list and delete on the container.

Errors name the key, the HTTP status and the error code only. The text of an SDK error can hold
the URL, and with it the SAS.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import urlsplit

from agent_logs.remote.stores import Setting, Stored, StoreError

_LOCAL = ("127.0.0.1", "localhost", "::1")  # an emulator


class AzureBlobStore:
    settings = (
        Setting("connection_string", "connection string, or env:NAME of a variable", secret=True),
        Setting("container", "container"),
    )

    def __init__(self, values: Mapping[str, str]) -> None:
        name = values["container"]
        if not re.fullmatch(r"[a-z0-9](-?[a-z0-9])+", name) or not 3 <= len(name) <= 63:
            raise ValueError("container is not a usable container name")
        try:
            from azure.storage.blob import ContainerClient
        except ImportError:
            raise ValueError(
                "the Azure SDK is not installed: install agent-logs with the extra, as in "
                'uv tool install "<path>/agent-logs[azure]"'
            ) from None
        for logger in ("azure", "urllib3"):  # their warnings can hold the URL
            logging.getLogger(logger).setLevel(logging.CRITICAL)
        try:
            self._container = ContainerClient.from_connection_string(
                values["connection_string"], name
            )
            url = urlsplit(self._container.url)
            host = url.hostname
        except Exception:
            host = None
        if not host:
            raise ValueError("connection_string is not usable")
        if url.scheme != "https" and host not in _LOCAL:
            raise ValueError("connection_string must use https")
        self._target = f"azure-blob:{host}{url.path}"

    def target(self) -> str:
        return self._target

    def create(self) -> None:
        # Makes nothing: a mistyped name would become a new container.
        next(self.list("v2/"), None)

    def put(self, key: str, path: Path) -> None:
        from azure.core.exceptions import ResourceExistsError
        from azure.storage.blob import StandardBlobTier

        with _errors(key), open(path, "rb") as src:
            try:
                # Hot: an object is replaced each time its session grows, and the cooler tiers
                # charge for an early delete.
                self._container.upload_blob(
                    key, src, overwrite=False, standard_blob_tier=StandardBlobTier.HOT
                )
            except ResourceExistsError as exc:
                # The key holds the hash of the content. Any other conflict is a failure.
                if _code(exc) != "BlobAlreadyExists":
                    raise

    def get(self, key: str, path: Path) -> None:
        with _errors(key):
            try:
                with open(path, "wb") as out:
                    self._container.download_blob(key).readinto(out)
            except BaseException:
                path.unlink(missing_ok=True)
                raise

    def list(self, prefix: str) -> Iterator[Stored]:
        with _errors(prefix):
            for blob in self._container.list_blobs(name_starts_with=prefix or None):
                yield Stored(blob.name, blob.size, blob.last_modified)

    def delete(self, key: str) -> None:
        from azure.core.exceptions import ResourceNotFoundError

        with _errors(key):
            try:
                self._container.delete_blob(key)
            except ResourceNotFoundError as exc:
                if _code(exc) != "BlobNotFound":
                    raise


def _code(exc: Exception) -> str:
    code = getattr(exc, "error_code", None)
    return str(getattr(code, "value", code) or "")


@contextmanager
def _errors(what: str) -> Iterator[None]:
    try:
        yield
    except Exception as exc:
        parts = [type(exc).__name__, str(getattr(exc, "status_code", None) or ""), _code(exc)]
        raise StoreError(f"{what}: {' '.join(p for p in parts if p)}") from None
