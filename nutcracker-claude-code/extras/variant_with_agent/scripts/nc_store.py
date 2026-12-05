"""Compatibility imports for the Claude Code launcher.

The engine is loaded on first use, never at import, so the hook and the MCP server still start (and fail open)
when it is missing or too old.
"""
import functools
import sys
from pathlib import Path


@functools.lru_cache(maxsize=None)
def load():
    """(store module, capture function) of the engine's `outputs` package. Raises ImportError if unavailable."""
    try:
        from nutcracker_ai.outputs import store
        from nutcracker_ai.outputs.processing import capture
    except ImportError:
        # A source checkout can use an older installed native wheel during development.
        sources = (parent / "nutcracker-engine-src" / "python" / "nutcracker_ai"
                   for parent in Path(__file__).resolve().parents)
        source = next((path for path in sources if (path / "outputs").is_dir()), None)
        if source is None:
            raise
        sys.path.insert(0, str(source))
        from outputs import store
        from outputs.processing import capture
    return store, capture


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    store, capture = load()
    return capture if name == "capture" else getattr(store, name)


def owner_id(path, entry_id):
    """Map a continuation hit to the output ref, including with older bundled wheels."""
    store, _ = load()
    for first, parts in store._load_parts(path).items():
        if entry_id in parts:
            return int(first)
    return entry_id
