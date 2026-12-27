"""``agent-logs init``: ask for the settings, check that the store answers, then save them."""

from __future__ import annotations

import getpass
import sys

from agent_logs import bundle
from agent_logs.remote import config, state
from agent_logs.remote.stores import TYPE_NAMES, Store, StoreError, store_type


def run() -> int:
    if not sys.stdin.isatty():
        print("error: init asks questions: run it yourself in a terminal", file=sys.stderr)
        return 1
    try:
        return _run()
    except (config.ConfigError, state.StateError, StoreError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except EOFError:
        print("\nerror: stopped; nothing was saved", file=sys.stderr)
        return 1


def _run() -> int:
    current = config.load() if config.config_path().exists() else config.Config()
    print("Name of this device. Use the same one as for agent-mailbox, if you have it.")
    print("Windows and WSL on one machine need two names.")
    device = _name("device", current.device)
    remote = _name("remote", next(iter(current.remotes), "main"))
    old = current.remotes.get(remote, {})
    kind = TYPE_NAMES[0]
    if len(TYPE_NAMES) > 1:
        kind = _ask(f"type ({', '.join(TYPE_NAMES)})", old.get("type", ""))
        if kind not in TYPE_NAMES:
            raise config.ConfigError(f"unknown type: {kind}")
    if old.get("type") != kind:
        old = {}
    table = {"type": kind}
    for setting in store_type(kind).settings:
        ask = _ask_secret if setting.secret else _ask
        table[setting.name] = ask(setting.prompt, old.get(setting.name, ""))
        if not table[setting.name]:
            raise config.ConfigError(f"{setting.name} is needed")

    new = config.Config(device, {**current.remotes, remote: table})
    store = config.open_store(new, remote)
    store.create()
    known = state.load(remote, device, store.target())
    if known is None:
        if not confirm_device(store, device):
            print("nothing was saved")
            return 1
        known = state.new(device, store.target())
    path = config.save(new)
    # Remembers the answer above, so the first push does not ask again.
    state.save(remote, known)
    print(f"The store answered. Saved to {path}")
    return 0


def device_in_use(store: Store, device: str) -> bool:
    return next(iter(store.list(bundle.prefix(device))), None) is not None


def confirm_device(store: Store, device: str) -> bool:
    """False when the name is taken there and the person does not say it is this device."""
    if not device_in_use(store, device):
        return True
    print(f"The store already has sessions of a device called {device!r}.")
    print("If that is another machine, the two would replace each other's sessions.")
    return input("Is it this same device (for example after a reinstall)? [y/N]: ").strip() in (
        "y",
        "Y",
        "yes",
    )


def _name(what: str, old: str) -> str:
    value = _ask(what, old)
    if not bundle.valid_device(value):
        raise config.ConfigError(f"{what}: not a usable name: {config.NAME_RULE}")
    return value


def _ask(prompt: str, old: str) -> str:
    return input(f"{prompt}{f' [{old}]' if old else ''}: ").strip() or old


def _ask_secret(prompt: str, old: str) -> str:
    keep = "; empty keeps the current one" if old else ""
    return getpass.getpass(f"{prompt} (not shown{keep}): ").strip() or old
