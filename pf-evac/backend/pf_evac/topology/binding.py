"""Compatibility wrapper for ``pf_evac.network_construction.binding``."""

from pf_evac.network_construction import binding as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
