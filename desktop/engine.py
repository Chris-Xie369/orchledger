"""One native entry point for the existing controller, guard and STDIO server."""
import os
import sys

from core import guard, mcp_bridge, orchctl


def main():
    # Restore the host's library search path for child processes (project tests, Git).
    if getattr(sys, "frozen", False) and sys.platform.startswith("linux"):
        if "LD_LIBRARY_PATH_ORIG" in os.environ:
            os.environ["LD_LIBRARY_PATH"] = os.environ["LD_LIBRARY_PATH_ORIG"]
        else:
            os.environ.pop("LD_LIBRARY_PATH", None)
    args = sys.argv[1:]
    if args == ["mcp"]:
        return mcp_bridge.main()
    if args[:1] == ["guard"]:
        return guard.main(args[1:])
    return orchctl.main(args)


if __name__ == "__main__":
    sys.exit(main())
