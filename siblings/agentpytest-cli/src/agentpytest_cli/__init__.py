"""Reserved name. The real library is `agentpytest` (CLI is bundled there).

    pip install agentpytest

https://github.com/piyushbhavsarr/agentpytest
"""

from __future__ import annotations
import warnings

__version__ = "0.0.0"

warnings.warn(
    "The 'agentpytest-cli' package is a reserved placeholder. "
    "The CLI ships in the main package: pip install agentpytest",
    UserWarning,
    stacklevel=2,
)
