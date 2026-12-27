"""Ask the server once what arrived for this session.

The hook calls the API itself, because an agent started from a GUI may not have the CLI
in its PATH. Nothing here may stop or noticeably delay the start of a session.
"""

from __future__ import annotations

import json
import os
import threading
import urllib.error
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import NamedTuple

from .place import Place, locate
from .settings import Settings, SettingsError, load_settings
from .text import context, summary

DISABLE_ENV = "AGENT_MAILBOX_DISABLE"
TOTAL_SECONDS = 4.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024
MAX_LOG_BYTES = 20_000


class Notice(NamedTuple):
    user: str  # one line for the screen
    context: str | None  # for the agent; None when only the user has something to do

    def for_agent(self) -> str:
        """For tools that cannot show the user a line: the agent has to pass it on."""

        if self.context is not None:
            return self.context
        return f"次の 1 行を、最初の返答の冒頭でユーザーに伝えてください。\n{self.user}"


class Refused(Exception):
    """The server does not accept the token of this device."""


class CheckFailed(Exception):
    """No usable answer. The message goes to the log, so it holds no text from outside."""


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args: object, **kwargs: object) -> None:
        return None  # urllib would send the Authorization header along


def _fetch(settings: Settings, session: dict) -> dict:
    request = urllib.request.Request(
        settings.url + "/api/device/inbox",
        data=json.dumps({"session": session}).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {settings.token}",
            "X-Agent-Mailbox-Device": settings.device,
            "User-Agent": "agent-mailbox-hook",
            "Accept": "application/json",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        opener = urllib.request.build_opener(_NoRedirect)
        with opener.open(request, timeout=TOTAL_SECONDS) as response:
            data = json.loads(response.read(MAX_RESPONSE_BYTES))
    except urllib.error.HTTPError as error:
        with error:
            if error.code in (401, 403):
                raise Refused from None
            raise CheckFailed(f"HTTP {error.code}") from None
    except Exception as error:  # URLError, timeouts, broken HTTP or JSON
        reason = getattr(error, "reason", error)
        raise CheckFailed(type(reason).__name__) from None
    for key in ("open", "claimed", "replies"):
        if not (
            isinstance(data, dict)
            and isinstance(data.get(key), list)
            and isinstance(data.get(f"{key}_total"), int)
        ):
            raise CheckFailed("unexpected answer")
    return data


def _fetch_in_time(settings: Settings, session: dict) -> dict:
    """The timeout of urllib covers neither name resolution nor a server that drips bytes."""

    result: list = []

    def work() -> None:
        try:
            result.append(_fetch(settings, session))
        except Exception as error:
            result.append(error)

    thread = threading.Thread(target=work, daemon=True)
    thread.start()
    thread.join(TOTAL_SECONDS)
    if not result:
        raise CheckFailed("no answer in time")
    if isinstance(result[0], Exception):
        raise result[0]
    return result[0]


def log_problem(agent: str, message: str) -> None:
    """``logs/agent_mailbox.log`` next to the installed hook. Never raises."""

    try:
        path = Path(__file__).resolve().parent / "logs" / "agent_mailbox.log"
        path.parent.mkdir(exist_ok=True)
        if path.is_file() and path.stat().st_size > MAX_LOG_BYTES:
            path.unlink()
        with path.open("a", encoding="utf-8") as file:
            file.write(f"{datetime.now().astimezone().isoformat()} {agent} {message}\n")
    except Exception:
        pass


def check_inbox(agent: str, cwd: object) -> Notice | None:
    """What to tell at the start of a session, or None. Never raises."""

    try:
        if os.environ.get(DISABLE_ENV, "").strip() not in ("", "0"):
            return None
        settings = load_settings()
        if settings is None:
            return None
        folder = cwd if isinstance(cwd, str) and cwd else None
        place: Place = locate(folder or os.getcwd())
        if place.problem:
            log_problem(agent, place.problem)
        session = {
            "origin": place.origin,
            "submodules": list(place.submodules),
            "branch": place.branch,
            "agent": agent,
        }
        if folder:
            # Without these the server ignores the folder of a target. The folder of this
            # process is only a guess, and a wrong one would hide requests.
            session |= {"cwd": place.cwd, "root": place.root}
        data = _fetch_in_time(settings, session)
        counts = summary(data)
        if not counts:
            return None
        return Notice(f"📬 {counts}", context(data, place.branch))
    except SettingsError as error:
        return Notice(f"📬 agent-mailbox の依頼を確認できません: {error}", None)
    except Refused:
        return Notice(
            "📬 agent-mailbox の依頼を確認できません: トークンが無効です"
            "（失効か再発行。`agent-mailbox init` で設定し直せます）",
            None,
        )
    except Exception as error:
        detail = str(error) if isinstance(error, CheckFailed) else type(error).__name__
        log_problem(agent, detail)
        return None
