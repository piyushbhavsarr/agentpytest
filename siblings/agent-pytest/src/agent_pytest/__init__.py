"""Reserved name. The real library is `agentpytest` (no dash).

    pip install agentpytest

https://github.com/piyushbhavsarr/agentpytest
"""

from __future__ import annotations
import warnings

__version__ = "0.0.0"

warnings.warn(
    "The 'agent-pytest' package is a reserved placeholder. "
    "You probably want: pip install agentpytest",
    UserWarning,
    stacklevel=2,
)
