"""Transport-neutral errors raised by topology construction code.

The original online editor used :class:`fastapi.HTTPException` inside the
compiler.  The formal desktop compiler must be usable without FastAPI, so the
core raises this small compatible exception instead.  API adapters may map it
to their transport-specific error type at the boundary.
"""

from __future__ import annotations


class TopologyConstructionError(ValueError):
    """A topology operation cannot be completed for the supplied geometry."""

    def __init__(self, *, status_code: int = 400, detail: str) -> None:
        super().__init__(detail)
        self.status_code = int(status_code)
        self.detail = str(detail)


# Keep the internal spelling used by the imported compiler modules.  It is an
# implementation alias, not a dependency on FastAPI.
HTTPException = TopologyConstructionError
