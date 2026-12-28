"""The ``azure-blob`` store: the real SDK against a small imitation of the service."""

import re
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlsplit
from xml.sax.saxutils import escape

import pytest

from agent_logs import cli
from agent_logs.remote import config
from agent_logs.remote.stores import StoreError
from agent_logs.remote.stores.azure_blob import AzureBlobStore

SECRET = "FAKE-SECRET"
WHEN = "Thu, 01 Jan 2026 00:00:00 GMT"


class Service(BaseHTTPRequestHandler):
    """One container, ``logs``. ``server.fail``: (status, code) for every request."""

    protocol_version = "HTTP/1.1"

    def log_message(self, *_args):
        pass

    def _reply(self, status, body=b"", **headers):
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name.replace("_", "-"), value)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _error(self, status, code):
        # The real service can repeat the signature in its message.
        body = f"<Error><Code>{code}</Code><Message>{SECRET}</Message></Error>".encode()
        self._reply(status, body, x_ms_error_code=code, Content_Type="application/xml")

    def _serve(self):
        body = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        container, _, key = unquote(url.path).lstrip("/").partition("/")
        blobs = self.server.blobs
        if query.get("sig") != [SECRET]:
            return self._error(403, "AuthenticationFailed")
        if self.server.fail:
            return self._error(*self.server.fail)
        if container != "logs":
            return self._error(404, "ContainerNotFound")
        if query.get("comp") == ["list"]:
            return self._list(query)
        if self.command == "PUT":
            if key in blobs and self.headers.get("If-None-Match") == "*":
                return self._error(409, "BlobAlreadyExists")
            blobs[key] = body
            return self._reply(201, ETag='"1"', Last_Modified=WHEN)
        if key not in blobs:
            return self._error(404, "BlobNotFound")
        if self.command == "DELETE":
            del blobs[key]
            return self._reply(202)
        data = blobs[key]
        size = {"Content_Range": f"bytes 0-{len(data) - 1}/{len(data)}"}
        return self._reply(206, data, ETag='"1"', Last_Modified=WHEN, **size)

    do_GET = do_PUT = do_DELETE = do_HEAD = _serve

    def _list(self, query):
        """Two per page, so that a listing has to follow the marker."""
        prefix = query.get("prefix", [""])[0]
        start = int(query.get("marker", ["0"])[0])
        keys = sorted(k for k in self.server.blobs if k.startswith(prefix))
        rows = "".join(
            f"<Blob><Name>{escape(k)}</Name><Properties><Last-Modified>{WHEN}</Last-Modified>"
            f"<Content-Length>{len(self.server.blobs[k])}</Content-Length>"
            "<BlobType>BlockBlob</BlobType></Properties></Blob>"
            for k in keys[start : start + 2]
        )
        more = str(start + 2) if len(keys) > start + 2 else ""
        body = (
            # The SDK takes the prefix of the next page from here.
            f"<EnumerationResults><Prefix>{escape(prefix)}</Prefix><Blobs>{rows}</Blobs>"
            f"<NextMarker>{more}</NextMarker></EnumerationResults>"
        )
        self._reply(200, body.encode(), Content_Type="application/xml")


@pytest.fixture
def service():
    server = ThreadingHTTPServer(("127.0.0.1", 0), Service)
    server.daemon_threads = True
    server.blobs, server.fail = {}, None
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


def _connection(service, secret=SECRET):
    endpoint = f"http://127.0.0.1:{service.server_port}"
    return f"BlobEndpoint={endpoint};SharedAccessSignature=sv=2025-01-05&sig={secret}"


def _store(service, container="logs"):
    return AzureBlobStore({"connection_string": _connection(service), "container": container})


def test_put_list_get_delete(service, tmp_path):
    store = _store(service)
    src = tmp_path / "src"
    src.write_bytes(b"one")
    for key in ("v2/a/x/1", "v2/a/x/2", "v2/a/y/1", "v2/ab/x/1"):
        store.put(key, src)
    store.put("v2/a/x/1", src)  # already there: not an error
    assert [o.key for o in store.list("v2/a/")] == ["v2/a/x/1", "v2/a/x/2", "v2/a/y/1"]
    first = next(store.list("v2/a/"))
    assert first.size == 3 and first.modified.tzinfo is not None
    store.get("v2/a/x/1", tmp_path / "back")
    assert (tmp_path / "back").read_bytes() == b"one"
    store.delete("v2/a/x/1")
    store.delete("v2/a/x/1")
    assert "v2/a/x/1" not in service.blobs and len(service.blobs) == 3
    assert list(store.list("v2/none/")) == []


def _every_operation(store, tmp_path):
    src = tmp_path / "src"
    src.write_bytes(b"x")
    return (
        store.create,
        lambda: store.put("v2/k", src),
        lambda: list(store.list("v2/")),
        lambda: store.get("v2/k", tmp_path / "back"),
        lambda: store.delete("v2/k"),
    )


@pytest.mark.parametrize(
    ("status", "code"),
    ((403, "AuthorizationFailure"), (404, "ContainerNotFound"), (409, "ContainerBeingDeleted")),
)
def test_failures_say_the_code_and_no_secret(service, tmp_path, status, code):
    service.fail = status, code
    for operation in _every_operation(_store(service), tmp_path):
        with pytest.raises(StoreError, match=f"{status} {code}") as error:
            operation()
        assert SECRET not in str(error.value) and "sig=" not in str(error.value)
        assert error.value.__suppress_context__
    assert not (tmp_path / "back").exists()


def test_a_missing_container_is_not_made(service):
    with pytest.raises(StoreError, match="ContainerNotFound"):
        _store(service, "other").create()


def test_target_has_no_secret(service):
    assert _store(service).target() == "azure-blob:127.0.0.1/logs"
    key = "DefaultEndpointsProtocol=https;AccountName=acct;AccountKey=RkFLRQ==;"
    store = AzureBlobStore({"connection_string": key, "container": "logs"})
    assert store.target() == "azure-blob:acct.blob.core.windows.net/logs"


@pytest.mark.parametrize(
    ("connection", "container"),
    (
        (SECRET, "logs"),
        (f"AccountKey={SECRET}", "logs"),
        (f"BlobEndpoint=http://example.com;SharedAccessSignature=sig={SECRET}", "logs"),
        (f"BlobEndpoint=https://example.com;SharedAccessSignature=sig={SECRET}", f"x;{SECRET}"),
    ),
)
def test_unusable_values(connection, container):
    with pytest.raises(ValueError) as error:
        AzureBlobStore({"connection_string": connection, "container": container})
    assert SECRET not in str(error.value)


# ---------------------------------------------------------------- through the settings


def _settings(value):
    table = {"type": "azure-blob", "connection_string": value, "container": "logs"}
    return config.Config("mac-1", {"main": table})


def test_connection_string_from_a_variable(service, monkeypatch):
    monkeypatch.setenv("MY_STORE", _connection(service))
    config.open_store(_settings("env:MY_STORE"), "main").create()
    monkeypatch.delenv("MY_STORE")
    with pytest.raises(config.ConfigError, match="MY_STORE is not set"):
        config.open_store(_settings("env:MY_STORE"), "main")
    with pytest.raises(config.ConfigError) as error:
        config.open_store(_settings(f"env:AccountKey={SECRET}"), "main")
    assert SECRET not in str(error.value)


def test_init_and_push(service, fixture_home, monkeypatch, capsys):
    fixture_home("claude")
    answers = iter(["mac-1", "main", "azure-blob", "logs"])
    monkeypatch.setattr("sys.stdin.isatty", lambda: True, raising=False)
    monkeypatch.setattr("builtins.input", lambda _prompt: next(answers))
    monkeypatch.setattr("getpass.getpass", lambda _prompt: _connection(service))
    assert cli.main(["init"]) == 0
    assert cli.main(["push", "--tool", "claude"]) == 0
    assert service.blobs and all(
        re.fullmatch(r"v2/mac-1/claude/[^/]+/[0-9a-f]{64}\.jsonl\.gz", key) for key in service.blobs
    )
    service.fail = 403, "AuthenticationFailed"
    assert cli.main(["push", "--tool", "claude"]) == 1
    captured = capsys.readouterr()
    assert "403 AuthenticationFailed" in captured.err
    assert SECRET not in captured.out + captured.err


def test_without_the_sdk():
    """The settings can be read, and using the store says what to install."""
    code = (
        "import sys\n"
        "sys.modules['azure.storage.blob'] = None\n"
        "from agent_logs.remote import config\n"
        "table = {'type': 'azure-blob', 'connection_string': 'FAKE-SECRET', 'container': 'logs'}\n"
        "try:\n"
        "    config.open_store(config.Config('a', {'m': table}), 'm')\n"
        "except config.ConfigError as exc:\n"
        "    print(exc)\n"
    )
    done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True)
    assert "agent-logs[azure]" in done.stdout and SECRET not in done.stdout + done.stderr
    assert done.returncode == 0 and len(done.stdout.splitlines()) == 1
