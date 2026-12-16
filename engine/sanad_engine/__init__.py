"""Self-contained server-side entry point for the assignment engine.

Two ways in:
    from sanad_engine import generate           # one call, returns the deck as bytes
    from sanad_engine import create_app         # a WSGI app to mount on its own route
Nothing in this package reads a key from disk, writes outside its own temp directory, or imports
the host application.
"""
from .api import create_app            # noqa: F401
from .runner import generate           # noqa: F401
