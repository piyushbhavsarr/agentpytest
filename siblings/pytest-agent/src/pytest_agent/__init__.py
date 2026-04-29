"""Reserved name. The real library is `agentpytest`.

    pip install agentpytest

https://github.com/piyushbhavsarr/agentpytest
"""

from __future__ import annotations
import warnings

__version__ = "0.0.0"

warnings.warn(
    "The 'pytest-agent' package is a reserved placeholder. "
    "You probably want: pip install agentpytest",
    UserWarning,
    stacklevel=2,
)
