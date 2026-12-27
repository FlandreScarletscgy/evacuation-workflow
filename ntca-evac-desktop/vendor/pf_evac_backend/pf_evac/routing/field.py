"""Compatibility wrapper for ``pf_evac.shortest_path.field``."""

from pf_evac.shortest_path import field as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
