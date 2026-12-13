"""Helie: a coordinator for parallel Claude Code sessions, with a local front to follow them."""
import os

PACKAGE = os.path.dirname(os.path.abspath(__file__))


def source_dir():
    """The Helie folder: the package itself once installed, the repository in a clone."""
    if os.path.isfile(os.path.join(PACKAGE, "install-coordinator.sh")):
        return PACKAGE
    return os.path.dirname(PACKAGE)


def version():
    try:
        with open(os.path.join(source_dir(), "VERSION"), encoding="utf-8") as f:
            return f.read().strip()
    except OSError:
        return "0+unknown"


__version__ = version()
