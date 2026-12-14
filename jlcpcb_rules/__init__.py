"""Old name of fab_rules, kept so existing commands and imports keep working.

`python3 -m jlcpcb_rules ...` runs `python3 -m fab_rules ...` (the JLCPCB profile is the
default), and `jlcpcb_rules.<module>` is the same module object as `fab_rules.<module>`.
"""

import importlib
import sys

from fab_rules import *  # noqa: F401,F403
from fab_rules import __all__  # noqa: F401

for _name in ("board", "cli", "generator", "layers", "preflight", "profile", "viapad"):
    globals()[_name] = sys.modules[f"{__name__}.{_name}"] = importlib.import_module(f"fab_rules.{_name}")
del _name
