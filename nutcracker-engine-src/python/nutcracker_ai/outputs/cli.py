"""Command-line entry points for the shared runtime."""
import argparse
from importlib.util import find_spec

from .runtime import NutcrackerRuntime


def main() -> None:
    parser = argparse.ArgumentParser(prog="nutcracker")
    subcommands = parser.add_subparsers(dest="command", required=True)
    mcp = subcommands.add_parser("mcp", help="Serve scoped output tools over MCP stdio")
    mcp.add_argument("--workspace", required=True)
    mcp.add_argument("--integration", required=True)
    mcp.add_argument("--session", required=True)
    args = parser.parse_args()
    if find_spec("mcp") is None:
        parser.error("Install nutcracker-ai[mcp] to serve MCP tools")

    from .mcp import serve

    serve(NutcrackerRuntime(args.workspace, args.integration, args.session))


if __name__ == "__main__":
    main()
