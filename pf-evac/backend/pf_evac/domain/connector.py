"""Compatibility wrapper for ``pf_evac.data_structure.connector``."""

from pf_evac.data_structure import connector as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
