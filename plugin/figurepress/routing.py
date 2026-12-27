"""Deterministic layered placement and orthogonal paths in scene coordinates."""

from collections import defaultdict, deque
from heapq import heappop, heappush
from math import inf

from fields import is_guide


def layered(nodes, edges, origin, direction, gap, sibling_gap):
    """Use longest-path ranks and input order for siblings. Explicit routes take precedence."""
    if gap <= 0 or sibling_gap < 0:
        raise ValueError('layered graphs require positive gap and nonnegative siblingGap')
    degree = {n['id']: 0 for n in nodes}
    successors = defaultdict(list)
    for edge in edges:
        u, v = edge['from'], edge['to']
        if u not in degree or v not in degree:
            raise ValueError('layered edges must refer to nodes in the same graph')
        successors[u].append(v)
        degree[v] += 1
    ready = deque(k for k in degree if not degree[k])
    ranks = defaultdict(int)
    while ready:
        u = ready.popleft()
        for v in successors[u]:
            ranks[v] = max(ranks[v], ranks[u]+1)
            degree[v] -= 1
            if not degree[v]:
                ready.append(v)
    if any(degree.values()):
        raise ValueError('layered layout requires an acyclic graph; use linear layout with explicit feedback routes')
    layers = defaultdict(list)
    for node in nodes:
        layers[ranks[node['id']]].append(node)
    vertical = direction == 'vertical'
    axis, size, cross, depth = ('y', 'h', 'x', 'w') if vertical else ('x', 'w', 'y', 'h')
    pos, offset = reversed(origin) if vertical else origin
    spans = {r: sum(n[depth] for n in layer) + (len(layer)-1)*sibling_gap for r, layer in layers.items()}
    width = max(spans.values())
    for r in sorted(layers):
        layer = layers[r]
        extent = max(n[size] for n in layer)
        transverse = offset + (width-spans[r])/2
        for n in layer:
            n.setdefault(axis, pos + (extent-n[size])/2)
            n.setdefault(cross, transverse)
            transverse += n[depth]+sibling_gap
        pos += extent+gap
    for edge in edges:
        if 'via' not in edge and 'control' not in edge:
            edge.setdefault('route', 'orthogonal')
            edge.setdefault('fromSide', 'bottom' if vertical else 'right')
            edge.setdefault('toSide', 'top' if vertical else 'left')


def crosses(a, b, rect):
    """Test a segment against the open interior of a rectangle, excluding tangencies."""
    left, top, right, bottom = rect
    lo, hi = 0.0, 1.0
    for start, end, low, high in zip(a, b, (left, top), (right, bottom)):
        if start == end:
            if not low < start < high:
                return False
        else:
            t, u = (low-start)/(end-start), (high-start)/(end-start)
            lo, hi = max(lo, min(t, u)), min(hi, max(t, u))
            if hi <= lo:
                return False
    return True


def _simplify(path):
    result = []
    for p in path:
        if result and result[-1] == p:
            continue
        if len(result) >= 2 and any(result[-2][i] == result[-1][i] == p[i] for i in (0, 1)):
            result.pop()
        result.append(p)
    return result


def _detour(start, goal, blocks, width, height):
    """Search only when a direct elbow fails. Prefer fewer bends among short paths."""
    xs = sorted({start[0], goal[0]} | {x for rect in blocks for x in rect[::2] if 0 <= x <= width})
    ys = sorted({start[1], goal[1]} | {y for rect in blocks for y in rect[1::2] if 0 <= y <= height})
    first = (xs.index(start[0]), ys.index(start[1]), -1)
    queue, costs, prev = [(0, 0, first)], {first: 0}, {first: None}
    while queue:
        _, cost, state = heappop(queue)
        if cost > costs[state]:
            continue
        i, j, last = state
        point = (xs[i], ys[j])
        if point == goal:
            path = []
            while state is not None:
                path.append((xs[state[0]], ys[state[1]]))
                state = prev[state]
            return path[::-1]
        for di, dj in ((1, 0), (0, 1), (-1, 0), (0, -1)):
            u, v = i+di, j+dj
            if not (0 <= u < len(xs) and 0 <= v < len(ys)):
                continue
            other = (xs[u], ys[v])
            axis = abs(dj)
            key = u, v, axis
            total = cost + abs(xs[u]-xs[i]) + abs(ys[v]-ys[j]) + (12 if last not in (-1, axis) else 0)
            if total >= costs.get(key, inf) or any(crosses(point, other, rect) for rect in blocks):
                continue
            costs[key], prev[key] = total, state
            remaining = abs(xs[u]-goal[0]) + abs(ys[v]-goal[1])
            heappush(queue, (total+remaining, total, key))
    return []


def _perpendicular(line):
    if 'fromSide' not in line or 'toSide' not in line:
        return False
    return (line['fromSide'] in ('top', 'bottom')) != (line['toSide'] in ('top', 'bottom'))


def _boundary(point, side, box):
    # A port on a diamond or ellipse can sit inside its rectangular obstacle.
    x, y = point
    if side in ('left', 'right'):
        return (box['x'] + (box['w'] if side == 'right' else 0), y)
    return (x, box['y'] + (box['h'] if side == 'bottom' else 0))


def _parallel(start, goal, vertical):
    x, y = start
    u, v = goal
    if vertical:
        x, y, u, v = y, x, v, u
    for shift in (12, -12, 24, -24, 36, -36):
        mid = (x+u)/2 + shift
        if min(x, u) < mid < max(x, u):
            yield [(y, mid), (v, mid)] if vertical else [(mid, y), (mid, v)]
    # Opposite connections may share both end runs. Use a separate middle channel.
    if abs(x-u) > 24 and abs(y-v) > 12:
        step = 12 if x < u else -12
        mid = (y+v)/2
        points = [(x+step, y), (x+step, mid), (u-step, mid), (u-step, v)]
        yield [(b, a) for a, b in points] if vertical else points


def route(line, boxes, width, height, lanes=None):
    start, goal = (line['x1'], line['y1']), (line['x2'], line['y2'])
    actual_start, actual_goal = start, goal
    blocks = []
    for box in boxes:
        x, y, w, h = (box[k] for k in 'xywh')
        if box['id'] in (line.get('from'), line.get('to')):
            pad = 0
            if box['id'] == line.get('from') and 'fromOffset' in line:
                start = _boundary(start, line['fromSide'], box)
            if box['id'] == line.get('to') and 'toOffset' in line:
                goal = _boundary(goal, line['toSide'], box)
        else:
            if is_guide(box):
                continue
            if any(x < px < x+w and y < py < y+h for px, py in (start, goal)):
                continue  # A panel enclosing an endpoint is not an obstacle.
            distance = min(max(x-px, px-x-w, y-py, py-y-h) for px, py in (start, goal))
            pad = max(0, min(6, distance/2))
        blocks.append((x-pad, y-pad, x+w+pad, y+h+pad))
    x, y = start
    u, v = goal
    mx, my = (x+u)/2, (y+v)/2
    middle = [[(mx, y), (mx, v)], [(x, my), (u, my)]]
    if line.get('fromSide') in ('top', 'bottom'):
        middle.reverse()
    elbows = [[(u, y)], [(x, v)]]
    if line.get('fromSide') in ('top', 'bottom'):
        elbows.reverse()
    # Try parallel lanes before changing the orientation of the port approach.
    vertical = line.get('fromSide') in ('top', 'bottom')
    alternatives = list(_parallel(start, goal, vertical))
    preferred = elbows + middle if _perpendicular(line) else middle + elbows
    path, best = None, inf
    for turns in preferred[:1] + alternatives + preferred[1:]:
        candidate = _simplify([start, *turns, goal])
        if any(crosses(a, b, rect) for a, b in zip(candidate, candidate[1:]) for rect in blocks):
            continue
        cost = lanes.cost(line, candidate) if lanes else 0
        if cost < best:
            best, path = cost, candidate
        if cost == 0:
            break
    if path is None:
        path = _simplify(_detour(start, goal, blocks, width, height))
    if not path:
        raise ValueError(f"{line['id']}: no orthogonal route; increase gaps or supply via")
    path = _simplify([actual_start, *path, actual_goal])
    if lanes is not None:
        lanes.reserve(line, path)
    if len(path) > 2:
        line['via'] = [list(p) for p in path[1:-1]]
