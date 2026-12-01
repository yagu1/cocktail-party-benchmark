"""Select the pinned MAPF library without modifying its repository.

The offline snapshot is used for the archived pilot. Set COCKTAIL_MAPF_SOURCE
 to 'fork' to import the installed, byte-verified upstream package instead.
"""
import hashlib
import os
from pathlib import Path

REVISION = '43537198294d884261ae8240c87517761ef0fa3b'
SOURCE = os.environ.get('COCKTAIL_MAPF_SOURCE', 'snapshot')


def _verify(module, expected):
    data = Path(module.__file__).read_bytes()
    sha = hashlib.sha1(f'blob {len(data)}\0'.encode() + data).hexdigest()
    if sha != expected:
        raise RuntimeError(f'MAPF source revision mismatch: {module.__name__}: {sha}')


if SOURCE == 'fork':
    from mrn_coord.mapf import grid, space_time_astar
    from importlib import import_module
    token_module = import_module("mrn_coord.lifelong.token_passing")
    _verify(grid, '26a99fade0ca43840857dc0e1a9d51686f1a9984')
    _verify(space_time_astar, '256a641bcfa2e7001d0139321a14ec4da979e96f')
    _verify(token_module, '662d6caefeddc76206cd49102a8d2075c317a515')
    GridWorld = grid.GridWorld
    plan_path = space_time_astar.plan_path
    _reservations = token_module._reservations
elif SOURCE == 'snapshot':
    from .vendor.mapf_zoo import grid, space_time_astar
    from .vendor.mapf_zoo.reservations import _reservations
    _verify(grid, '26a99fade0ca43840857dc0e1a9d51686f1a9984')
    _verify(space_time_astar, '256a641bcfa2e7001d0139321a14ec4da979e96f')
    GridWorld = grid.GridWorld
    plan_path = space_time_astar.plan_path
else:
    raise ValueError(f'unknown COCKTAIL_MAPF_SOURCE: {SOURCE}')
