"""Compatibility wrapper for ``pf_evac.network_construction.compiler``."""

from pf_evac.network_construction import compiler as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
