"""Compatibility wrapper for ``pf_evac.shortest_path.shortest_path``."""

from pf_evac.shortest_path import shortest_path as _impl

globals().update({
    name: getattr(_impl, name)
    for name in dir(_impl)
    if not name.startswith("__")
})
