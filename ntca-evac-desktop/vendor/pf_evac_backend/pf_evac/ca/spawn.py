"""Compatibility wrapper for ``pf_evac.ca_simulation.spawn``."""

from pf_evac.ca_simulation import spawn as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
