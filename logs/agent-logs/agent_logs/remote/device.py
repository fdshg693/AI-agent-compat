"""What an archived session says about the machine it was uploaded from.

There is no field for the user name. Nothing here may change between two runs on the same
system, except by an update of it: it is part of the hash.
"""

from __future__ import annotations

import os
import platform
from typing import Any


def describe(name: str) -> dict[str, Any]:
    system, release = platform.system(), platform.release()
    version = {"Darwin": platform.mac_ver()[0], "Windows": platform.version()}.get(system)
    return {
        "name": name,
        "hostname": platform.node() or None,
        "os": {"Darwin": "macos"}.get(system, system.lower()) or None,
        "os_version": version or release or None,
        "cpu": platform.machine().lower() or None,
        "wsl": system == "Linux"
        and ("microsoft" in release.lower() or "WSL_DISTRO_NAME" in os.environ),
    }
