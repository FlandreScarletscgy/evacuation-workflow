"""Compatibility wrapper for ``pf_evac.network_construction.connectors``."""

from pf_evac.network_construction import connectors as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
