"""Compatibility wrapper for ``pf_evac.data_structure.state``."""

from pf_evac.data_structure import state as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
