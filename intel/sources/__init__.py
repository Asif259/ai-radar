class SourceSkipped(Exception):
    """Raised by a source's fetch() when it cannot run, e.g. a required API key is missing."""
