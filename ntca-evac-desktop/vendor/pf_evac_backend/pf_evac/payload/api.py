"""Compatibility wrapper for ``pf_evac.api_payload.api``."""

from pf_evac.api_payload import api as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
