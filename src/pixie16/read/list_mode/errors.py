"""Errors and warnings of the list-mode readers."""


class CorruptDataError(KeyError, ValueError):
    """An event header contains impossible or inconsistent values.

    This usually means that the data is corrupt or that files were
    given in the wrong order, so that we are not at the start of an
    event.

    Subclasses KeyError for backwards compatibility (invalid header
    lengths used to raise a plain KeyError) and ValueError, since that
    is what it actually is.

    ``offset`` is the position of the event in 32-bit words (within its
    file when reading files), if known.
    """

    def __init__(self, message: str = "", offset: int | None = None):
        super().__init__(message)
        self.offset = offset

    def __str__(self):
        # KeyError would show the repr() of the message
        return str(self.args[0]) if self.args else ""


class PartialEventWarning(UserWarning):
    """Data at the end of a file or stream does not form a complete event."""
