"""Compatibility wrapper for ``pf_evac.data_structure.agent``."""

from pf_evac.data_structure import agent as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
