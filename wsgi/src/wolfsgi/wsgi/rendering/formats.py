"""The formats of a WSGI application: those of `wolfsgi.core`, and the pages."""
from wolfsgi.core.formats import CSV, JSON, Format, Raw
from wolfsgi.wsgi.rendering.html import HTML


__all__ = ["CSV", "HTML", "JSON", "Format", "Raw"]
