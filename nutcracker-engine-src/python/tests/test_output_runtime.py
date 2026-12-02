import pytest

from nutcracker_ai import NutcrackerRuntime
from nutcracker_ai.outputs import store


def test_scoped_multipart_restore(tmp_path):
    runtime = NutcrackerRuntime("project", "python", "session-a", home=tmp_path)
    other = NutcrackerRuntime("project", "python", "session-b", home=tmp_path)
    original = "é output\n" * 110_000 + "final marker"
    result = runtime.capture("fixture", original, call_id="repeated")
    second = runtime.capture("fixture", "next output", call_id="repeated")
    assert result.replacement is not None
    assert runtime.restore(result.ref) == original
    assert runtime.grep(result.ref, "final marker") == [(110_001, "final marker")]
    assert runtime.restore(second.ref) == "next output"
    with pytest.raises(LookupError):
        other.restore(result.ref)
    assert other.search("marker") == []


def test_store_formatting_compatibility():
    previous = "boot\nworking\nERROR step 9\nstill working\nfinish"
    output = "boot\nworking\nERROR step 10\nstill working\nfinish"

    assert store.gist(output, head=1, tail=1, signals=1) == (
        "--- first 1 lines ---\n"
        "boot\n"
        "--- error/warning lines from the middle (1 distinct shapes; rarest first; xN = similar lines) ---\n"
        "L3 ERR: ERROR step 10\n"
        "    | L4: still working\n"
        "--- last 1 lines (from L5) ---\n"
        "finish"
    )
    assert store.delta(previous, output) == (
        "4 lines unchanged, 1 lines gone, 1 lines new.\n"
        "--- new lines ---\n"
        "L3 + ERROR step 10\n"
        "--- lines gone ---\n"
        "  - ERROR step 9\n"
        "--- last 5 lines ---\n"
        f"{output}"
    )
