"""Compatibility wrapper for ``pf_evac.ca_simulation.executor``."""

from pf_evac.ca_simulation import executor as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
