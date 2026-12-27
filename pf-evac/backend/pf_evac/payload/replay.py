"""Compatibility wrapper for ``pf_evac.api_payload.replay``."""

from pf_evac.api_payload import replay as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
