"""Read and atomically replace session files."""
from __future__ import annotations

import json
import os
import tempfile
from typing import Optional, Union

from .. import _core
from ..errors import BadSessionError
from ..types import Policy
from .core_gateway import call as _call


def save_session(core: _core.Core, path: Optional[Union[str, os.PathLike[str]]]) -> Optional[str]:
    data = _call(core.save)
    if path is None:
        return data
    # Sessions contain your text: create the file private (mkstemp is 0600) and swap it in atomically.
    target = os.path.abspath(os.fspath(path))
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".nutcracker-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return None


def read_session(source: Union[str, os.PathLike[str]]) -> str:
    """Return the session JSON: ``source`` itself, or the contents of the file it names."""
    text = str(source)
    if not text.lstrip().startswith("{"):
        try:
            with open(source, encoding="utf-8") as f:
                text = f.read()
        except UnicodeDecodeError:
            raise BadSessionError("BAD_SESSION", "the session file is not valid UTF-8 text; it is corrupt or not a session") from None
    return text


def load_session(
    text: str,
    audit_path: Optional[Union[str, os.PathLike[str]]] = None,
) -> tuple[_core.Core, Policy]:
    """Replay session JSON. Only a call with ``audit_path`` touches an audit file."""
    path = None if audit_path is None else os.fspath(audit_path)
    loaded = _call(_core.Core.load, text, path)
    policy = Policy.from_dict(json.loads(_call(loaded.policy)))
    return loaded, policy
