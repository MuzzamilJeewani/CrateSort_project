"""
Warehouse crate sorter: water sort rules + search (same structure as maze.py).

Mapping from water sort -> warehouse
    tube            -> shelf (a stack with a fixed capacity)
    colour          -> crate type
    pour            -> move the top block of same-type crates to another shelf
    solved puzzle   -> every shelf holds one crate type, each type on ONE shelf

Rules for a move (src -> dst):
    1. src is not empty
    2. dst has free space
    3. dst is empty OR its top crate has the same type as src's top crate
    4. with pour=True the whole top block moves (as many as fit);
       with pour=False only one crate moves (a forklift carrying one crate)

Cost of a move:
    default      : 1 per move (fewest moves)
    --distance   : 1 + driving distance between the two shelves (Manhattan,
                   shelves sit on a grid of aisles). Minimises forklift driving.

Usage:
    python warehouse.py layout.txt [bfs|dfs|astar|ucs|wastar|greedy] [--single] [--distance]
                        [--image] [--image-columns N] [--limit N] [--weight W]
    (big layouts: use wastar or greedy; bfs/astar/ucs only cope with small ones)
    python warehouse.py --pipeline          # runs experiments, writes results.csv
"""
import sys
import csv
import math
import time
import heapq
import random
import itertools
from collections import deque


# ----------------------------------------------------------------- search core
class Node():
    def __init__(self, state, parent, action, cost=0):
        self.state = state
        self.parent = parent
        self.action = action
        self.cost = cost


class StackFrontier():          # DFS
    def __init__(self):
        self.frontier = []

    def add(self, node):
        self.frontier.append(node)

    def empty(self):
        return len(self.frontier) == 0

    def remove(self):
        if self.empty():
            raise Exception("empty frontier")
        return self.frontier.pop()


class QueueFrontier(StackFrontier):     # BFS (fewest moves)
    def __init__(self):
        self.frontier = deque()

    def remove(self):
        if self.empty():
            raise Exception("empty frontier")
        return self.frontier.popleft()


class PriorityFrontier():       # UCS, A*, weighted A*, greedy: lowest priority first
    def __init__(self, priority=lambda node: node.cost):
        self.heap = []
        self.priority = priority
        self.counter = itertools.count()

    def add(self, node):
        heapq.heappush(self.heap, (self.priority(node), next(self.counter), node))

    def empty(self):
        return len(self.heap) == 0

    def remove(self):
        if self.empty():
            raise Exception("empty frontier")
        return heapq.heappop(self.heap)[2]


# ------------------------------------------------------------------- the world
class Warehouse():
    """State = tuple of shelves; each shelf = tuple of crate types, bottom -> top.
    Shelf i stands at grid spot (i % columns, i // columns)."""

    def __init__(self, shelves, capacity, pour=True, use_distance=False, columns=None):
        self.start = tuple(tuple(s) for s in shelves)
        self.capacity = capacity
        self.pour = pour
        self.use_distance = use_distance
        self.num_shelves = len(self.start)
        self.columns = columns or max(1, math.ceil(math.sqrt(self.num_shelves)))
        # pictures: at most 3 rows of shelves (1 row up to 4 shelves, 2 up to 8, then 3),
        # so wide warehouses stay readable; driving distances still use `columns`
        picture_rows = min(3, max(1, math.ceil(self.num_shelves / 4)))
        self.image_columns = math.ceil(self.num_shelves / picture_rows)
        self.types = sorted({c for s in self.start for c in s})
        self.num_crates = sum(len(s) for s in self.start)
        self.solution = None
        self.num_explored = 0
        self.total_cost = None

        for s in self.start:
            if len(s) > capacity:
                raise Exception("a shelf holds more crates than the capacity")
        if self.num_crates > capacity * self.num_shelves:
            raise Exception("not enough shelf space for all crates")
        if len(self.types) > self.num_shelves:
            raise Exception("fewer shelves than crate types")

        # cheapest possible move (used to keep the A* heuristic admissible)
        if use_distance and self.num_shelves > 1:
            self.min_move_cost = 1 + min(
                self.distance(i, j)
                for i in range(self.num_shelves)
                for j in range(self.num_shelves) if i != j)
        else:
            self.min_move_cost = 1

    # ---- geometry ----
    def position(self, i):
        return (i % self.columns, i // self.columns)

    def distance(self, i, j):
        (x1, y1), (x2, y2) = self.position(i), self.position(j)
        return abs(x1 - x2) + abs(y1 - y2)

    def move_cost(self, action):
        """Cost used by the search."""
        i, j, _ = action
        return 1 + self.distance(i, j) if self.use_distance else 1

    def plan_cost(self, actions):
        """Driving cost of any plan (1 + distance per move), whichever search made it."""
        return sum(1 + self.distance(i, j) for i, j, _ in actions)

    # ---- loading from a text file (like maze1.txt) ----
    @classmethod
    def from_file(cls, filename, pour=True, use_distance=False):
        """
        capacity 4          <- required, first
        columns 3           <- optional: shelves per row in the warehouse floor plan
        then one line per shelf, crates bottom -> top, separated by spaces.
        An empty shelf is written as -   ('#' lines are comments)
        """
        with open(filename) as f:
            lines = [l.strip() for l in f if l.strip() and not l.startswith("#")]
        capacity, columns = None, None
        while lines and lines[0].split()[0].lower() in ("capacity", "columns"):
            key, value = lines.pop(0).split()
            if key.lower() == "capacity":
                capacity = int(value)
            else:
                columns = int(value)
        if capacity is None:
            raise Exception("file must start with: capacity N")
        shelves = [() if l == "-" else tuple(l.split()) for l in lines]
        return cls(shelves, capacity, pour, use_distance, columns)

    # ---- printing ----
    def print(self, state=None):
        state = state or self.start
        print()
        for level in range(self.capacity - 1, -1, -1):          # top row first
            row = ""
            for shelf in state:
                row += f" {shelf[level] if level < len(shelf) else '.'} "
            print(row)
        print("-" * (3 * self.num_shelves))
        print("".join(f"{i:^3}" for i in range(self.num_shelves)))
        print()

    # ---- rules ----
    def is_goal(self, state):
        seen = set()
        for shelf in state:
            if not shelf:
                continue
            if len(set(shelf)) != 1:
                return False
            if shelf[0] in seen:        # same type split over two shelves
                return False
            seen.add(shelf[0])
        return True

    def neighbors(self, state):
        result = []
        for i, src in enumerate(state):
            if not src:
                continue
            top = src[-1]
            src_uniform = len(set(src)) == 1

            block = 0                   # size of the top block
            for crate in reversed(src):
                if crate == top:
                    block += 1
                else:
                    break

            for j, dst in enumerate(state):
                if i == j or len(dst) >= self.capacity:
                    continue
                if dst and dst[-1] != top:
                    continue
                if not dst and src_uniform:
                    continue            # moving a sorted shelf to an empty one is pointless
                n = min(block, self.capacity - len(dst)) if self.pour else 1
                new = list(state)
                new[i] = src[:-n]
                new[j] = dst + src[-n:]
                result.append(((i, j, n), tuple(new)))
        return result

    def key(self, state):
        """Without distances shelves are interchangeable, so sort them to merge
        duplicate layouts. With distances, WHERE a shelf is matters, so don't."""
        return state if self.use_distance else tuple(sorted(state))

    def heuristic(self, state):
        """Colour boundaries inside shelves x cheapest move. One move removes at
        most one boundary, so this never overestimates (admissible)."""
        boundaries = sum(1 for s in state for a, b in zip(s, s[1:]) if a != b)
        return boundaries * self.min_move_cost

    def guide(self, state):
        """Stronger guess for the fast modes: boundaries + shelves used beyond one per
        type. A move improves at most one of the two, so it is still a safe estimate."""
        boundaries = sum(1 for s in state for a, b in zip(s, s[1:]) if a != b)
        used = sum(1 for s in state if s)
        return (boundaries + used - len(self.types)) * self.min_move_cost

    # ---- solving ----
    def solve(self, algorithm="bfs", max_states=2_000_000, weight=3):
        """bfs = fewest moves | dfs = any plan | ucs = cheapest | astar = cheapest, faster
        wastar = good plan, much faster (cost may be up to `weight` x the best)
        greedy = fastest, plan quality not guaranteed"""
        weighted = algorithm in ("ucs", "astar", "wastar")
        self.num_explored = 0
        if algorithm == "dfs":
            frontier = StackFrontier()
        elif algorithm == "astar":
            frontier = PriorityFrontier(lambda n: n.cost + self.heuristic(n.state))
        elif algorithm == "wastar":
            frontier = PriorityFrontier(lambda n: n.cost + weight * self.guide(n.state))
        elif algorithm == "greedy":
            frontier = PriorityFrontier(lambda n: self.guide(n.state))
        elif algorithm == "ucs":
            frontier = PriorityFrontier()
        else:
            frontier = QueueFrontier()

        frontier.add(Node(self.start, None, None))
        self.explored = set()
        best = {self.key(self.start): 0}        # cheapest known cost to each state

        while True:
            if frontier.empty():
                raise Exception("no solution")
            node = frontier.remove()
            k = self.key(node.state)
            if k in self.explored:              # stale duplicate from the heap
                continue
            self.num_explored += 1
            if self.num_explored > max_states:
                raise Exception("state limit reached")

            if self.is_goal(node.state):
                self.total_cost = node.cost
                actions, states = [], []
                while node.parent is not None:
                    actions.append(node.action)
                    states.append(node.state)
                    node = node.parent
                actions.reverse()
                states.reverse()
                self.solution = (actions, states)
                return

            self.explored.add(k)
            for action, state in self.neighbors(node.state):
                k2 = self.key(state)
                if k2 in self.explored:
                    continue
                g = node.cost + self.move_cost(action)
                if k2 in best and (not weighted or best[k2] <= g):
                    continue
                best[k2] = g
                frontier.add(Node(state, node, action, g))

    def print_solution(self):
        actions, states = self.solution
        self.print()
        for step, (a, s) in enumerate(zip(actions, states), 1):
            print(f"Step {step}: move {a[2]} crate(s) from shelf {a[0]} to shelf {a[1]}"
                  f"  (drive {self.distance(a[0], a[1])})")
            self.print(s)

    # ---- pictures (like output_image in maze.py) ----
    PALETTE = [(231, 76, 60), (52, 152, 219), (46, 204, 113), (241, 196, 15),
               (155, 89, 182), (230, 126, 34), (26, 188, 156), (236, 112, 190),
               (127, 140, 141), (52, 73, 94)]

    def draw_state(self, state, title="", highlight=None, columns=None):
        """Floor plan picture: each shelf is a stack drawn at its grid spot."""
        from PIL import Image, ImageDraw
        from PIL import ImageFont
        cols = columns or self.image_columns
        cell, pad, gap, head = 44, 12, 36, 44
        rows = math.ceil(self.num_shelves / cols)
        shelf_w, shelf_h = cell + 2 * pad, self.capacity * cell + 2 * pad + 26
        width = cols * (shelf_w + gap) + gap
        height = head + rows * (shelf_h + gap) + gap

        img = Image.new("RGB", (max(width, 300), height), (237, 240, 252))
        draw = ImageDraw.Draw(img)
        try:                                    # bigger text (Pillow 10.1+)
            font = ImageFont.load_default(size=18)
            small = ImageFont.load_default(size=15)
        except TypeError:
            font = small = ImageFont.load_default()
        draw.text((12, 12), title, fill=(30, 30, 30), font=font)
        colour = {t: self.PALETTE[i % len(self.PALETTE)] for i, t in enumerate(self.types)}

        for i, shelf in enumerate(state):
            x0 = gap + (i % cols) * (shelf_w + gap)
            y0 = head + gap // 2 + (i // cols) * (shelf_h + gap)
            border = (40, 40, 40)
            if highlight and i == highlight[0]:
                border = (255, 0, 0)            # picked up from here
            elif highlight and i == highlight[1]:
                border = (0, 171, 28)           # dropped here
            draw.rectangle([x0, y0, x0 + shelf_w, y0 + shelf_h - 26],
                           fill=(250, 250, 250), outline=border, width=3)
            for level, crate in enumerate(shelf):          # bottom -> top
                cy = y0 + pad + (self.capacity - 1 - level) * cell
                draw.rectangle([x0 + pad, cy + 2, x0 + pad + cell, cy + cell - 2],
                               fill=colour[crate], outline=(30, 30, 30))
                draw.text((x0 + pad + cell // 2, cy + cell // 2),
                          str(crate), fill=(255, 255, 255), font=font, anchor="mm")
            draw.text((x0 + shelf_w // 2, y0 + shelf_h - 12), f"#{i}",
                      fill=(30, 30, 30), font=small, anchor="mm")
        return img

    def output_image(self, prefix="warehouse", columns=None):
        """Writes <prefix>_start.png, <prefix>_solved.png and an animated <prefix>.gif."""
        actions, states = self.solution
        self.draw_state(self.start, "Start", columns=columns).save(f"{prefix}_start.png")
        self.draw_state(states[-1], f"Solved in {len(actions)} moves",
                        columns=columns).save(f"{prefix}_solved.png")

        frames = [self.draw_state(self.start, "Start", columns=columns)]
        for step, (a, s) in enumerate(zip(actions, states), 1):
            frames.append(self.draw_state(
                s, f"Step {step}: {a[2]} crate(s) {a[0]} -> {a[1]}", highlight=a,
                columns=columns))
        frames[0].save(f"{prefix}.gif", save_all=True, append_images=frames[1:],
                       duration=700, loop=0)


# ------------------------------------------------------------ instance builder
def generate(num_types, capacity, extra_shelves, seed=None, pour=True,
             use_distance=False, columns=None):
    """Fill `num_types` shelves completely with shuffled crates, add empty shelves."""
    rng = random.Random(seed)
    names = [chr(ord("A") + i) for i in range(num_types)]
    crates = [t for t in names for _ in range(capacity)]
    rng.shuffle(crates)
    shelves = [tuple(crates[i * capacity:(i + 1) * capacity]) for i in range(num_types)]
    shelves += [()] * extra_shelves
    return Warehouse(shelves, capacity, pour, use_distance, columns)


# ----------------------------------------------------------------- the pipeline
def run_pipeline(out="results.csv", trials=5):
    """Stage 1: choose sizes. Stage 2: generate. Stage 3: solve with each strategy.
    Stage 4: log metrics. 'drive_cost' is measured the same way for every plan,
    so you can see how much driving the fewest-moves plan wastes."""
    configs = [(3, 3, 2), (4, 3, 2), (4, 4, 2), (5, 4, 2), (6, 4, 2), (6, 4, 1)]
    runs = [("bfs", False), ("dfs", False), ("astar", False), ("astar", True)]
    fields = ["types", "capacity", "empty_shelves", "shelves", "crates", "seed",
              "algorithm", "optimises", "solved", "moves", "drive_cost",
              "states_explored", "seconds"]
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for t, cap, e in configs:
            for seed in range(trials):
                for algo, dist in runs:
                    wh = generate(t, cap, e, seed, use_distance=dist)
                    start = time.time()
                    try:
                        wh.solve(algo, max_states=100_000)
                        solved = True
                        moves = len(wh.solution[0])
                        drive = wh.plan_cost(wh.solution[0])
                    except Exception:
                        solved, moves, drive = False, "", ""
                    row = dict(types=t, capacity=cap, empty_shelves=e,
                               shelves=wh.num_shelves, crates=wh.num_crates, seed=seed,
                               algorithm=algo, optimises="distance" if dist else "moves",
                               solved=solved, moves=moves, drive_cost=drive,
                               states_explored=wh.num_explored,
                               seconds=round(time.time() - start, 3))
                    w.writerow(row)
                    print(row)
    print("Wrote", out)


# ------------------------------------------------------------------------ main
if __name__ == "__main__":
    if "--pipeline" in sys.argv:
        run_pipeline()
        sys.exit()

    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit("Usage: python warehouse.py layout.txt [bfs|dfs|astar|ucs] "
                 "[--single] [--distance] [--image]")
    algo = args[1] if len(args) > 1 else "bfs"

    def option(name, default):
        return type(default)(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else default
    limit = option("--limit", 2_000_000)
    weight = option("--weight", 3)

    w = Warehouse.from_file(args[0], pour="--single" not in sys.argv,
                            use_distance="--distance" in sys.argv)
    print(f"Crates: {w.num_crates} | Types: {len(w.types)} | "
          f"Shelves: {w.num_shelves} ({w.columns} per row) | Capacity: {w.capacity}")
    print("Start:")
    w.print()
    print("Solving with", algo, "...")
    try:
        w.solve(algo, max_states=limit, weight=weight)
    except Exception as e:
        if "limit" in str(e):
            sys.exit(f"Gave up after {limit:,} states: this layout is too big for '{algo}'.\n"
                     "Try:  wastar (add --weight 2 for better plans)  or  greedy  or a higher --limit")
        raise
    print("States explored:", w.num_explored)
    print("Moves:", len(w.solution[0]))
    print("Driving cost (1 + distance per move):", w.plan_cost(w.solution[0]))
    w.print_solution()
    if "--image" in sys.argv:
        w.output_image(columns=option("--image-columns", 0) or None)
        print("Wrote warehouse_start.png, warehouse_solved.png, warehouse.gif")
