# Warehouse Crate Sorter: Problem-Solving Pipeline

Fill the blanks in as you run experiments. Each stage answers one question and feeds the next.

## Stage 1: Define the problem (the agent)
| PEAS | Warehouse version |
|---|---|
| Performance | Fewest moves; every shelf holds one crate type |
| Environment | Shelves with fixed capacity, crates stacked bottom to top |
| Actuators | Move top crate(s) from one shelf to another |
| Sensors | Full view of every shelf's contents (fully observable) |

Properties: fully observable, deterministic, discrete, single agent, static.

## Stage 2: Size the problem (crates, shelves, capacity)
Decide the numbers before coding. Let:
- T = crate types, C = capacity per shelf, E = empty spare shelves
- Shelves S = T + E
- Crates N = T x C (shelves filled exactly, like water sort)

Rules of thumb found while testing:
- E >= 2 almost always solvable; E = 1 often has NO solution (the search proved it with "no solution").
- E = 0 is impossible (no space to move anything).
- Real warehouses have slack: use N < S x C and treat free space as the "empty tubes".

| Experiment | T | C | E | S | N |
|---|---|---|---|---|---|
| small demo | 2 | 4 | 2 | 4 | 8 |
| medium | 4 | 4 | 2 | 6 | 16 |
| large | 6 | 4 | 2 | 8 | 24 |
| my warehouse | ? | ? | ? | ? | ? |

## Stage 3: Represent the state
- State: tuple of shelves, each a tuple of crate types (bottom to top).
- Action: (source shelf, destination shelf, number of crates).
- Legal move: source not empty, destination has room, destination empty or same top type.
- Goal test: all shelves uniform and each type on exactly one shelf.
- Cost: 1 per move by default (use `--single` to count single-crate forklift trips).
- Cost with `--distance`: 1 + driving distance between the two shelves. Shelves sit on a grid (`columns N` in the layout file) and distance is Manhattan (aisle blocks).

## Stage 4: Choose the search (from maze.py)
| Algorithm | Frontier | Result |
|---|---|---|
| DFS | Stack | Fast, but long plans |
| BFS | Queue | Fewest moves, explores the most |
| UCS | Priority queue | Cheapest plan when moves have different costs |
| A* | Priority queue + heuristic | Same answer as UCS, explores fewer states |

A* heuristic: colour boundaries inside shelves x cheapest possible move. One move removes at most one boundary, so it never overestimates.

| Weighted A* (`wastar`) | Priority queue, heuristic x weight | Good plan, far fewer states; use for big warehouses |
| Greedy (`greedy`) | Priority queue, heuristic only | Fastest, plan quality not guaranteed |

Exact search (BFS, UCS, A*) stops scaling around 6 types x 4 crates. At 15 types x 4 (60 crates, 17 shelves) A* hit the 2,000,000-state limit, while `wastar` solved it in about 245 states (51 moves, drive cost 194). Choosing the algorithm by size is one of the findings to report.

Note: BFS finds the fewest moves, which is not always the least driving. Use `astar --distance` for the least driving.

## Stage 5: Shrink the state space
Problems hit and fixes:
1. Same layout reached with shelves in a different order: sort shelves to build the explored key. This merged lots of duplicates. With `--distance` this trick is switched off, because shelf position now matters (that is why distance runs explore more states).
2. Pointless moves (a sorted shelf into an empty one): skipped in `neighbors`.
3. Repeated states: explored set plus a "queued" set (replaces `contains_state`, which was slow).

## Stage 6: Run experiments
```
python warehouse.py layout2.txt astar              # fewest moves
python warehouse.py layout2.txt astar --distance   # least driving
python warehouse.py layout2.txt astar --distance --image   # also writes pictures
python warehouse.py --pipeline                     # grid of sizes, writes results.csv
```
Record per run: types, capacity, empty shelves, shelves, crates, algorithm, what it optimises, solved, moves, drive cost, states explored, seconds. `drive_cost` is measured the same way for every plan, so plans can be compared fairly.

Pictures (`--image`): `warehouse_start.png`, `warehouse_solved.png`, and `warehouse.gif` (one frame per step; red border = picked up, green = dropped).

## Stage 7: Analyse and decide
Results from my run (5 random layouts per size, averages over solved layouts):

| T x C, E=2 | Crates | BFS moves | BFS drive | A* distance drive | BFS states | A* distance states |
|---|---|---|---|---|---|---|
| 3 x 3 | 9 | 5.2 | 14.4 | 12.8 | 38 | 82 |
| 4 x 3 | 12 | 8.6 | 21.8 | 19.6 | 136 | 427 |
| 4 x 4 | 16 | 11.6 | 29.6 | 28.2 | 513 | 1,472 |
| 5 x 4 | 20 | 14.6 | 39.2 | 35.8 | 1,000 | 4,136 |
| 6 x 4 | 24 | 18.6 | 55.2 | 48.4 | 3,385 | 13,592 |

What this shows:
- Optimising distance cuts driving by about 10 to 12% at larger sizes, for a plan with about the same number of moves.
- It costs about 4x more states explored, because shelf order can no longer be merged.
- DFS explores very few states but drives much more (80 vs 55 at 6 x 4).
- With E = 1, 4 of 5 layouts at 6 x 4 had no solution; with E = 2 all 25 layouts across the five sizes were solved.

Questions to answer from results.csv:
- How does states explored grow as T or C increases?
- Where does BFS become too slow? (that is the limit for your warehouse size)
- How much does A* save over BFS?
- How many layouts with E = 1 were unsolvable?

Write your conclusion here: ______

## Stage 8: Limitations and next steps
- Distance is shelf to shelf only. The forklift's own position between jobs is not part of the state; adding it would model empty driving but makes the search much bigger.
- Crates have one dimension only: add weight or size rules.
- Pour assumes you can lift a block at once; use `--single` otherwise.
