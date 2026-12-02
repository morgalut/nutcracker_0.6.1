"""Shared storage for the Nutcracker Claude Code plugin.

One Nutcracker session file per Claude Code session:
    $NUTCRACKER_HOME/claude-code/<session_id>.json      (0600, written atomically by NutCracker.save)

Entries are referenced from the model's side as  nc:<first 8 chars of session id>:<entry id>,
so the MCP server needs no shared state with the hook: the ref names the file.
"""
# Re-export the formatting API used by existing hook and MCP launchers.
from .formatting import (
    CONTEXT_AFTER,
    HIGH_RE,
    LOW_RE,
    _HEX,
    _NUM,
    _clip,
    _json_gist,
    _shape_section,
    _signal_section,
    delta,
    gist,
    template,
)

from .parts import (
    ENTRY_MAX_BYTES,
    _load_parts,
    _parts_path,
    checked_restore,
    restore_output,
    split_parts,
    store_output,
)
from .sessions import (
    REF_RE,
    data_home,
    env_int,
    home,
    latest_session,
    load_engine,
    locked,
    make_ref,
    new_engine,
    parse_ref,
    prune,
    safe_session_id,
    session_files,
    session_path,
    short_id,
)
