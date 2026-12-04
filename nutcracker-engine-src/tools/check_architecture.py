"""Check the Rust workspace dependency rules in docs/refactoring/TARGET_STRUCTURE.md."""

import json
from pathlib import Path
import subprocess
import sys


ALLOWED_LAYERS = {
    "domain": {"domain"},
    "application": {"domain", "application"},
    "infrastructure": {"domain", "application"},
    "interfaces": {"domain", "application"},
}
ALLOWED_DEV_LAYERS = {"domain", "application", "infrastructure"}
EXCEPTIONS = {
    ("context-manager", "context-memory"),
    ("context-manager", "context-audit"),
}
WORKSPACE = Path(__file__).resolve().parents[1]


def violations(metadata):
    workspace = Path(metadata["workspace_root"]) / "crates"
    members = set(metadata["workspace_members"])
    packages = {
        Path(package["manifest_path"]).parent: package
        for package in metadata["packages"]
        if package["id"] in members
    }
    layers = {}
    for directory, package in packages.items():
        relative = directory.relative_to(workspace) if directory.is_relative_to(workspace) else None
        if relative is None or len(relative.parts) != 2 or relative.parts[0] not in ALLOWED_LAYERS:
            yield f"{package['name']}: expected a crate under crates/<layer>/<crate>, found {directory}"
            continue
        layers[directory] = relative.parts[0]

    unused_exceptions = EXCEPTIONS.copy()
    for directory, source_layer in layers.items():
        package = packages[directory]
        for dependency in package["dependencies"]:
            path = dependency.get("path")
            if path is None or Path(path) not in layers:
                continue
            target = Path(path)
            target_layer = layers[target]
            edge = (package["name"], packages[target]["name"])
            kind = dependency["kind"] or "normal"
            if kind == "dev":
                allowed = target_layer in ALLOWED_DEV_LAYERS
            elif edge in EXCEPTIONS:
                unused_exceptions.discard(edge)
                allowed = True
            else:
                allowed = target_layer in ALLOWED_LAYERS[source_layer]
            if not allowed:
                target_condition = dependency.get("target")
                condition = f" for {target_condition}" if target_condition else ""
                yield (
                    f"{kind} dependency{condition}: {edge[0]} ({source_layer})"
                    f" -> {edge[1]} ({target_layer}) is forbidden"
                )

    for source, target in sorted(unused_exceptions):
        yield f"Stale exception: {source} -> {target}"


def main():
    # Package declarations include optional and target-specific edges without
    # downloading dependencies or resolving a graph for the host platform.
    try:
        result = subprocess.run(
            ["cargo", "metadata", "--no-deps", "--format-version", "1", "--offline"],
            cwd=WORKSPACE,
            check=True,
            capture_output=True,
            text=True,
        )
        errors = sorted(set(violations(json.loads(result.stdout))))
    except subprocess.CalledProcessError as error:
        print(error.stderr, file=sys.stderr, end="")
        return 1
    except (OSError, ValueError) as error:
        print(f"Could not read Cargo metadata: {error}", file=sys.stderr)
        return 1

    if errors:
        print("\n".join(errors), file=sys.stderr)
        return 1
    print("Rust workspace dependency rules passed.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
