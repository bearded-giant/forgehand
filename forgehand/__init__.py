# Copyright 2024 BeardedGiant
# https://github.com/bearded-giant/gitlab-tools
# Licensed under Apache License 2.0

import os

# shell profiles and launchd jobs written before the rename still set GLMON_*
for _name, _value in list(os.environ.items()):
    if _name.startswith("GLMON_"):
        os.environ.setdefault("FORGEHAND_" + _name[len("GLMON_"):], _value)

try:
    from importlib.metadata import version as _pkg_version, PackageNotFoundError

    try:
        __version__ = _pkg_version("forgehand")
    except PackageNotFoundError:
        __version__ = "0.0.0+unknown"
except Exception:
    __version__ = "0.0.0+unknown"
