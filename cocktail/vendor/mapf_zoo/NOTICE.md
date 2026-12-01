Source: Ryohei Sasaki, MultiRobotBattle / mapf-zoo, https://github.com/rsasaki0109/MultiRobotBattle/tree/43537198294d884261ae8240c87517761ef0fa3b (Apache-2.0).
Files grid.py and space_time_astar.py are taken from mrn_coord/mrn_coord/mapf/ at that revision. The original modules are kept in a separate namespace; the surrounding adapter is independently implemented for cocktail service, not upstream TP/TPTS. See LICENSE. No upstream NOTICE file was found in the inspected tree.

`reservations.py` is a marked excerpt of `mrn_coord/mrn_coord/lifelong/token_passing.py` (upstream blob 662d6caefeddc76206cd49102a8d2075c317a515), containing `_cell_at` and `_reservations`. No full upstream TP/TPTS simulation loop is included in this package.
