"""Auto routes must approach a shared boundary from the edge's own leaf."""
from pathlib import Path
import sys

import pytest

from ntca_evac_desktop.algorithm.scenario import load_pathfinder_source
from ntca_evac_desktop.algorithm.scenario.topology import CompilerSession, _load_divisions

BACKEND = Path(__file__).resolve().parents[1] / 'vendor/pf_evac_backend'
sys.path.insert(0, str(BACKEND))
from pf_core import build_grid
from pf_evac.network_construction.pathing import _calculate_topology_path
from pf_evac.network_construction.errors import HTTPException


def split_room(tmp_path):
    path = tmp_path / 'split.txt'
    path.write_text('''[version]
8
[nodes]
1: "Corridor" 1, -1
[verts]
0: 0 0 0
1: 8 0 0
2: 8 5 0
3: 0 5 0
[navmesh]
0: 1 room 0 1 2
1: 1 room 0 2 3
''')
    source = load_pathfinder_source(path)
    sess = CompilerSession(source.model, path.name, source.text)
    grid = build_grid(source.model, 1.0)
    sess.grid_cache[1.0] = grid
    _load_divisions(sess, [dict(
        id='split', room_id=1, grid_size=1.0, axis='vertical', position=4.0,
        line_start=dict(x=4.0,y=0.0),line_end=dict(x=4.0,y=5.0),
        sub_regions=[dict(id=side,cell_keys=[c.key for c in grid.cells if (c.c<4)==(side=='L')]) for side in ['L','R']],
    )])
    sess.topology_nodes['boundary'] = dict(id='boundary',type='transition',x=4.0,y=2.5,
        binding=dict(kind='region_boundary',room_id=1,region_ids=['sub:split:L','sub:split:R'],
                     cell_keys_by_region={'sub:split:L':[f'3,{r},1' for r in range(5)],
                                          'sub:split:R':[f'4,{r},1' for r in range(5)]}))
    for side,x in [('L',1.5),('R',6.5)]:
        sess.topology_nodes[side] = dict(id=side,type='other',x=x,y=2.5,
            binding=dict(kind='sub_region',room_id=1,division_id='split',sub_region_id=side))
    return sess


@pytest.mark.parametrize('side', ['L','R'])
@pytest.mark.parametrize('reverse', [False,True])
def test_boundary_endpoint_uses_each_edges_own_side(tmp_path, side, reverse):
    sess = split_room(tmp_path)
    endpoints = [side,'boundary']
    if reverse: endpoints.reverse()
    path = _calculate_topology_path(sess,1.0,*endpoints)
    assert path['cell_keys']
    assert all((int(k.split(',')[0])<4)==(side=='L') for k in path['cell_keys'])


def test_route_cannot_detour_through_neighbor_leaf(tmp_path):
    sess = split_room(tmp_path)
    grid = sess.grid_cache[1.0]
    grid.cells[:] = [c for c in grid.cells if not (c.c>=4 and c.r==2)]
    sess.topology_nodes['R']['y'] = .5
    sess.topology_nodes['top'] = dict(id='top',type='other',x=6.5,y=4.5,
        binding=dict(kind='sub_region',room_id=1,division_id='split',sub_region_id='R'))
    with pytest.raises(HTTPException,match='没有可用格子路径'):
        _calculate_topology_path(sess,1.0,'R','top')


def test_unsplit_room_route_keeps_legacy_behavior(tmp_path):
    sess = split_room(tmp_path)
    sess.divisions.clear()
    for side in ['L','R']:
        sess.topology_nodes[side]['binding'] = dict(kind='room',room_id=1)
    path = _calculate_topology_path(sess,1.0,'L','R')
    assert path['cell_keys'] == [f'{c},2,1' for c in range(1,7)]
