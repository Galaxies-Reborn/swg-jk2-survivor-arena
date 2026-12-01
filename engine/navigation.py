"""Queries host-local walkable surfaces and passable interior portals."""

import json
import math
import heapq
from collections import defaultdict, deque


def tabletop_edges(vertices):
    # A rotated tabletop can repeat corners across its rendering primitives.
    points = sorted(set((round(x, 5), round(z, 5)) for x, _, z in vertices))
    def half(points):
        hull = []
        for x, z in points:
            while len(hull) >= 2:
                (ax, az), (bx, bz) = hull[-2:]
                if (bx-ax)*(z-az) - (bz-az)*(x-ax) > 0:
                    break
                hull.pop()
            hull.append((x, z))
        return hull[:-1]
    hull = half(points) + half(reversed(points))
    if len(hull) < 3:
        raise ValueError("Degenerate tabletop in navigation")
    return [(x, z, bx-x, bz-z, (bx-x)**2 + (bz-z)**2)
            for (x,z), (bx,bz) in zip(hull, hull[1:] + hull[:1])]


class Navigation:
    def __init__(self, path):
        data = json.loads(path.read_bytes())
        self.recipe_hash = data.get("recipe_sha256")
        self.bins = defaultdict(list)
        self.wall_bins = defaultdict(list)
        for cell, (a, b, c) in data.get("walls", ()):
            ab = tuple(y-x for x, y in zip(a, b))
            ac = tuple(y-x for x, y in zip(a, c))
            face = (tuple(a), ab, ac)
            for x in range(math.floor(min(a[0], b[0], c[0])/2), math.floor(max(a[0], b[0], c[0])/2)+1):
                for z in range(math.floor(min(a[2], b[2], c[2])/2), math.floor(max(a[2], b[2], c[2])/2)+1):
                    self.wall_bins[cell, x, z].append(face)
        # Small 3D bins exclude furniture below a high cut or above a
        # low shot. Walking still uses the separate support footprints.
        self.furniture_bins = defaultdict(list)
        for cell, (a, b, c) in data.get("furniture_faces", ()):
            face = (tuple(a), tuple(y-x for x, y in zip(a, b)), tuple(y-x for x, y in zip(a, c)))
            xs, ys, zs = (range(math.floor(min(v)*2), math.floor(max(v)*2)+1) for v in zip(a,b,c))
            for x in xs:
                for y in ys:
                    for z in zs:
                        self.furniture_bins[cell, x, y, z].append(face)
        self.doors = defaultdict(list)
        self.deployment = data.get("deployment", (0., 0.))
        self.platforms = defaultdict(list)
        for cell, bottom, vertices in data.get("platforms", []):
            edges = tabletop_edges(vertices)
            xs, ys, zs = zip(*vertices)
            shape = (bottom, max(ys), edges)
            for x in range(math.floor((min(xs)-0.22)/2), math.floor((max(xs)+0.22)/2)+1):
                for z in range(math.floor((min(zs)-0.22)/2), math.floor((max(zs)+0.22)/2)+1):
                    self.platforms[cell, x, z].append(shape)
        for cell, points in data["floors"]:
            a, b, c = points
            det = (b[2] - c[2]) * (a[0] - c[0]) + (c[0] - b[0]) * (a[2] - c[2])
            if abs(det) < 1e-6:
                continue
            # Reuse each triangle's barycentric coefficients for every foot,
            # line-of-sight and path query during the match.
            triangle = (cell, c[0], c[2], b[2] - c[2], c[0] - b[0],
                        c[2] - a[2], a[0] - c[0], det, a[1], b[1], c[1])
            xs, _, zs = zip(*points)
            for x in range(math.floor(min(xs) / 2), math.floor(max(xs) / 2) + 1):
                for z in range(math.floor(min(zs) / 2), math.floor(max(zs) / 2) + 1):
                    self.bins[x, z].append(triangle)
        for a, b, vertices in data["portals"]:
            xs, _, zs = zip(*vertices)
            bounds = min(xs), max(xs), min(zs), max(zs)
            self.doors[a].append((b, bounds))
            self.doors[b].append((a, bounds))
        self.entrances = [
            self._entry_point(cell, vertices)
            for cell, vertices in data.get("entrances", [])
        ]
        if len(self.entrances) < 2:
            raise ValueError(
                "Arena navigation requires at least two exterior doors. Regenerate the navigation file with action-navigation."
            )

    def _entry_point(self, cell, vertices):
        x, z = (sum(p[i] for p in vertices) / len(vertices) for i in (0, 2))
        base = min(p[1] for p in vertices)
        edge = max(
            vertices,
            key=lambda p: math.hypot(p[0] - vertices[0][0], p[2] - vertices[0][2]),
        )
        dx, dz = edge[0] - vertices[0][0], edge[2] - vertices[0][2]
        length = math.hypot(dx, dz)
        for offset in (0.32, -0.32, 0.55, -0.55, 0.85, -0.85):
            px, pz = x + offset * dz / length, z - offset * dx / length
            spot = self.locate(px, pz, height=base)
            if (
                spot
                and spot[0] == cell
                and all(
                    self.locate(px + i, pz + j, cell, spot[1])
                    for i, j in ((0.19, 0), (-0.19, 0), (0, 0.19), (0, -0.19))
                )
            ):
                return dict(
                    x=px,
                    z=pz,
                    cell=cell,
                    ground=spot[1],
                    yaw=math.atan2(px - x, pz - z),
                )
        raise ValueError(f"No walkable entrance inside cell {cell}")

    def locate(self, x, z, cell=None, height=0.0):
        best = None
        for candidate, cx, cz, ux, uz, vx, vz, det, ay, by, cy in self.bins.get(
            (math.floor(x / 2), math.floor(z / 2)), ()
        ):
            dx, dz = x - cx, z - cz
            u = (ux * dx + uz * dz) / det
            if u < -0.00001:
                continue
            v = (vx * dx + vz * dz) / det
            w = 1 - u - v
            if v < -0.00001 or w < -0.00001:
                continue
            y = u * ay + v * by + w * cy
            delta = abs(y - height)
            if cell and delta > 0.45:
                continue
            if cell and candidate != cell and not any(
                dest == candidate and lo - 0.35 <= x <= hi + 0.35
                and near - 0.35 <= z <= far + 0.35
                for dest, (lo, hi, near, far) in self.doors[cell]
            ):
                continue
            match = (candidate != cell, delta, candidate, y)
            if best is None or match < best:
                best = match
        return best[2:] if best is not None else None

    def _wall_intersection(self, cell, hilt, tip, *, furniture=False):
        """Nearest segment hit in this cell and overlapping open portals."""
        if not cell:
            return None
        dx, dy, dz = (b-a for a, b in zip(hilt, tip))
        cells = [cell]
        x0, x1 = sorted((hilt[0], tip[0]))
        z0, z1 = sorted((hilt[2], tip[2]))
        for dest, (lo, hi, near, far) in self.doors[cell]:
            if x0 <= hi and x1 >= lo and z0 <= far and z1 >= near:
                cells.append(dest)
        nearest = None
        for x in range(math.floor(x0/2), math.floor(x1/2)+1):
            for z in range(math.floor(z0/2), math.floor(z1/2)+1):
                for owner in cells:
                    faces = self.wall_bins.get((owner, x, z))
                    if faces:
                        nearest = self._nearest_hit(faces, hilt, dx, dy, dz, nearest)
        if furniture and self.furniture_bins:
            y0, y1 = sorted((hilt[1], tip[1]))
            for owner in cells:
                for x in range(math.floor(x0*2), math.floor(x1*2)+1):
                    for y in range(math.floor(y0*2), math.floor(y1*2)+1):
                        for z in range(math.floor(z0*2), math.floor(z1*2)+1):
                            faces = self.furniture_bins.get((owner, x, y, z))
                            if faces:
                                nearest = self._nearest_hit(faces, hilt, dx, dy, dz, nearest)
        return nearest

    @staticmethod
    def _nearest_hit(faces, hilt, dx, dy, dz, nearest):
        for a, (bx, by, bz), (cx, cy, cz) in faces:
            px, py, pz = dy*cz-dz*cy, dz*cx-dx*cz, dx*cy-dy*cx
            det = bx*px + by*py + bz*pz
            if abs(det) < 1e-8:
                continue
            sx, sy, sz = hilt[0]-a[0], hilt[1]-a[1], hilt[2]-a[2]
            u = (sx*px + sy*py + sz*pz) / det
            if not 0 <= u <= 1:
                continue
            qx, qy, qz = sy*bz-sz*by, sz*bx-sx*bz, sx*by-sy*bx
            v = (dx*qx + dy*qy + dz*qz) / det
            if v < 0 or u+v > 1:
                continue
            t = (cx*qx + cy*qy + cz*qz) / det
            if 0 <= t <= 1 and (nearest is None or t < nearest[0]):
                nearest = (t, (by*cz-bz*cy, bz*cx-bx*cz, bx*cy-by*cx))
        return nearest

    def blade_wall(self, cell, hilt, tip, *, previous=None):
        hit = self._wall_intersection(cell, hilt, tip, furniture=True)
        if hit:
            fraction, normal = hit
            delta = tuple(b-a for a, b in zip(hilt, tip))
            point = tuple(a + fraction*d for a, d in zip(hilt, delta))
            # At first contact, follow the same point on the moving blade.
            # A blade parallel to a wall can still swing squarely into it.
            if previous is not None:
                old_hilt, old_tip = previous
                travel = tuple(p - (a + fraction*(b-a)) for p, a, b in zip(point, old_hilt, old_tip))
                if math.hypot(*travel) > 1e-5:
                    delta = travel
            incidence = abs(sum(n*d for n, d in zip(normal, delta))) / (math.hypot(*normal) * math.hypot(*delta))
            return point, incidence

    def platform_top(self, x, z, cell, floor, radius=0.19):
        highest = None
        for bottom, top, edges in self.platforms.get((cell, math.floor(x/2), math.floor(z/2)), ()):
            if top <= floor or bottom > floor + 0.45:
                continue
            inside = True
            for ax, az, dx, dz, length2 in edges:
                rx, rz = x-ax, z-az
                inside &= dx*rz - dz*rx >= 0.
                t = max(0., min(1., (rx*dx + rz*dz)/length2))
                if (rx-t*dx)**2 + (rz-t*dz)**2 <= radius**2:
                    inside = True
                    break
            if inside:
                highest = top if highest is None else max(top, highest)
        return highest

    def tabletop_crossing(self, origin, direction, start, end, cell):
        if not direction[1]:
            return None
        # A bolt's 5.3 cm sample interval fits inside the spatial bins' padding.
        x = origin[0] + direction[0]*end
        z = origin[2] + direction[2]*end
        first = None
        for _, top, edges in self.platforms.get((cell, math.floor(x/2), math.floor(z/2)), ()):
            t = (top - origin[1])/direction[1]
            if not start <= t <= end or (first is not None and t >= first):
                continue
            px, pz = origin[0] + direction[0]*t, origin[2] + direction[2]*t
            if all(dx*(pz-az) >= dz*(px-ax) for ax, az, dx, dz, _ in edges):
                first = t
        return first

    def recover_floor(self, actor):
        # Recheck saved feet once when the host installs new furniture supports.
        if not self.platforms or actor.get("cell") is None:
            return
        if "floor_ground" in actor and actor.get("floor_recipe") == self.recipe_hash:
            return
        actor["floor_recipe"] = self.recipe_hash
        x, z, cell = actor["x"], actor["z"], actor["cell"]
        floor = actor.get("floor_ground", actor.get("ground", 0.))
        top = self.platform_top(x, z, cell, floor)
        if top is not None and actor.get("ground", floor) + actor["y"] < top - 0.012:
            for ring in range(1, 13):
                for spoke in range(16):
                    angle = spoke * math.tau / 16
                    nx, nz = x + ring*0.2*math.cos(angle), z + ring*0.2*math.sin(angle)
                    spot = self._footing(nx, nz, cell, floor)
                    if spot and spot[0] == cell and self.platform_top(nx, nz, *spot) is None:
                        actor.update(x=nx, z=nz, ground=spot[1], floor_ground=spot[1])
                        return
        actor["floor_ground"] = floor

    def _footing(self, x, z, cell, ground):
        spot = self.locate(x, z, cell, ground)
        if spot and all(
            self.locate(x + i, z + j, spot[0], spot[1])
            for i, j in ((0.19, 0), (-0.19, 0), (0, 0.19), (0, -0.19))
        ):
            return spot
        return None

    @staticmethod
    def _set_support(actor, floor, support, on_platform=False):
        previous = actor.get("ground", floor)
        height = actor.get("y", 0.)
        # Grounded feet track ramps. Airborne feet keep their world height
        # as clearance changes beneath them. A newly placed actor has no
        # previous floor sample, so its first sample establishes the baseline.
        airborne = height > 0. and "ground" in actor
        if previous != support and (airborne or previous != floor or on_platform):
            actor["y"] = max(0., height + (previous - support))
        actor["ground"] = support

    def _slide_jamb(self, actor, axis, delta, tangent, cell, ground):
        # A capsule grazing the reveal can slide toward the clear part of
        # the opening. Require walkable floor on both sides of the jamb.
        x, z = actor["x"], actor["z"]
        across_x = axis == "x"
        for dest, (lo, hi, near, far) in self.doors.get(cell, ()):
            depth, width = (hi - lo, far - near) if across_x else (far - near, hi - lo)
            if depth >= width:
                continue
            cx, cz = (lo + hi) / 2, (near + far) / 2
            ahead, lateral = (cx - x, cz - z) if across_x else (cz - z, cx - x)
            if ahead * delta <= 0 or abs(ahead) > 0.4 or not 0.01 < abs(lateral) < width / 2:
                continue
            if tangent * math.copysign(1., lateral) < -0.12 * abs(delta):
                continue
            shift = math.copysign(min(abs(lateral), 0.19), lateral)
            past = math.copysign(0.22, delta)
            throat = (cx, z + shift) if across_x else (x + shift, cz)
            through = (cx + past, z + shift) if across_x else (x + shift, cz + past)
            exit_spot = self._footing(*through, cell, ground)
            if not exit_spot or exit_spot[0] != dest or not self._footing(*throat, cell, ground):
                continue
            # Spend this substep's blocked travel along the face. Every new
            # position still has to support the whole footprint.
            budget = math.hypot(delta, tangent) - abs(tangent)
            along = math.copysign(min(abs(shift), budget), shift)
            nx, nz = (x, z + along) if across_x else (x + along, z)
            spot = self._footing(nx, nz, cell, ground)
            if spot and self.platform_top(nx, nz, *spot) is None:
                if self.platforms:
                    actor["floor_ground"] = spot[1]
                self._set_support(actor, ground, spot[1])
                actor.update(x=nx, z=nz, cell=spot[0])
                return True
        return False

    def slide(self, actor, dx, dz, *, avoid_shell=False, player_clearance=False, wall_planes=None):
        cell, ground = actor.get("cell"), actor.get("floor_ground", actor.get("ground", 0.0))
        moved = []
        for axis, delta, tangent in (("x", dx, dz), ("z", dz, dx)):
            if delta == 0 and cell is not None:
                moved.append(True)
                continue
            x = actor["x"] + (delta if axis == "x" else 0)
            z = actor["z"] + (delta if axis == "z" else 0)
            if (player_clearance or wall_planes is not None) and delta and self.wall_bins:
                # Leave room for the head and the view near plane at angled
                # reveals. A floor sample alone can put the eye inside a pillar.
                height = actor.get("ground", ground) + actor.get("y", 0.) + 1.4
                ahead = math.copysign(.70, delta)
                target = (x + ahead, height, z) if axis == "x" else (x, height, z + ahead)
                hit = self._wall_intersection(cell, (actor["x"], height, actor["z"]), target)
                if hit:
                    fraction, (nx, ny, nz) = hit
                    component = nx if axis == "x" else nz
                    incidence = abs(component) / math.hypot(nx, ny, nz)
                    gap = fraction * abs(delta + ahead) - abs(delta)
                    if gap * incidence < .32:
                        # Preserve velocity along the actual face, including
                        # while airborne. Horizontal movement owns no lift.
                        if wall_planes is not None:
                            scale = -math.copysign(1., component * delta) / math.hypot(nx, nz)
                            wall_planes[axis] = (nx * scale, 0., nz * scale)
                        moved.append(False)
                        continue
            if avoid_shell and self.shell_blocks_step(actor, x, z):
                moved.append(False)
                continue
            spot = self._footing(x, z, cell, ground)
            if spot:
                previous = actor.get("ground", ground)
                feet = previous + actor.get("y", 0.)
                top = self.platform_top(x, z, *spot) if self.platforms else None
                if top is not None and feet < top - 0.012:
                    moved.append(False)
                    continue
                support = spot[1] if top is None else top
                self._set_support(actor, ground, support, top is not None)
                actor[axis] += delta
                cell, ground = spot
                actor["cell"] = cell
                if self.platforms:
                    actor["floor_ground"] = ground
                moved.append(True)
            elif abs(tangent) <= 0.25 * abs(delta) and self._slide_jamb(
                actor, axis, delta, tangent, cell, ground
            ):
                cell, ground = actor["cell"], actor["ground"]
                moved.append(True)
            else:
                moved.append(False)
        return moved

    def clear(self, actor, target, *, walking=False):
        dx, dz = target["x"] - actor["x"], target["z"] - actor["z"]
        count = max(1, math.ceil(math.hypot(dx, dz) / 0.12))
        cell, ground = actor.get("cell"), actor.get("floor_ground", actor.get("ground", 0.0))
        for step in range(1, count + 1):
            spot = self.locate(
                actor["x"] + dx * step / count,
                actor["z"] + dz * step / count,
                cell,
                ground,
            )
            if not spot:
                return False
            cell, ground = spot
            if walking and self.platforms and self.platform_top(
                actor["x"] + dx * step/count, actor["z"] + dz * step/count, cell, ground, 0.
            ) is not None:
                return False
        return True

    def waypoint(self, actor, target, *, avoid_shell=False):
        wx, wz = self._portal_target(actor, target)
        # A grounded pursuer can reach the near edge of a raised target's table.
        if target.get("floor_ground", target.get("ground")) != target.get("ground") and actor.get("cell") == target.get("cell"):
            dx, dz = actor["x"] - wx, actor["z"] - wz
            length = math.hypot(dx, dz)
            if length > 0.001:
                for step in range(1, 17):
                    x, z = wx + dx/length*step*0.12, wz + dz/length*step*0.12
                    spot = self._footing(x, z, target["cell"], target["floor_ground"])
                    if spot and self.platform_top(x, z, *spot, radius=0.22) is None:
                        wx, wz = x, z
                        break
        goal = dict(x=wx, z=wz)
        route = actor.get("detour")
        if (
            not route
            or route.get("avoid_shell", False) != avoid_shell
            or route["cell"] != actor.get("cell")
            or math.hypot(route["x"] - wx, route["z"] - wz) > 1.5
        ):
            if self._wide_clear(actor, goal, avoid_shell):
                actor.pop("detour", None)
                return wx, wz
            route = dict(
                cell=actor.get("cell"),
                x=wx,
                z=wz,
                avoid_shell=avoid_shell,
                points=self._floor_route(actor, goal, avoid_shell),
            )
            actor["detour"] = route
        points = route["points"]
        while (
            points
            and math.hypot(actor["x"] - points[0][0], actor["z"] - points[0][1]) < 0.26
        ):
            points.pop(0)
        return points[0] if points else (wx, wz)

    def shell_blocks_step(self, actor, x, z):
        # Walkable floor sometimes continues underneath a thin wall mesh.
        # Check the torso path as well as the floor support under the feet.
        y = actor.get("ground", 0.) + 1.
        return self._wall_intersection(actor.get("cell"), (actor["x"], y, actor["z"]), (x, y, z)) is not None

    def _wide_clear(self, actor, target, avoid_shell=False):
        dx, dz = target["x"] - actor["x"], target["z"] - actor["z"]
        length = math.hypot(dx, dz)
        if length < 0.01:
            return True
        for radius in (0, 0.22, -0.22):
            ox, oz = radius * dz / length, -radius * dx / length
            offset = dict(actor, x=actor["x"] + ox, z=actor["z"] + oz)
            if avoid_shell and self.shell_blocks_step(offset, target["x"] + ox, target["z"] + oz):
                return False
            if not self.clear(
                offset,
                dict(x=target["x"] + ox, z=target["z"] + oz), walking=True,
            ):
                return False
        return True

    def _floor_route(self, actor, goal, avoid_shell=False):
        # Search only the current room, on its native floor. Save the turning
        # points in the authoritative checkpoint so reconnects keep the route.
        sx, sz = actor["x"], actor["z"]
        cell = actor["cell"]
        todo = [(0.0, 0.0, 0, 0, actor.get("ground", 0.))]
        previous = {(0, 0): None}
        costs = {(0, 0): 0.0}
        samples = {}

        def floor(i, j, height):
            key = (i, j, round(height * 2))
            if key not in samples:
                x, z = sx + i * 0.6, sz + j * 0.6
                at = self.locate(x, z, cell, height)
                samples[key] = (
                    at
                    if at
                    and at[0] == cell
                    and self.platform_top(x, z, *at, radius=0.22) is None
                    and all(
                        self.locate(x + ox, z + oz, cell, at[1])
                        for ox, oz in ((0.22, 0), (-0.22, 0), (0, 0.22), (0, -0.22))
                    )
                    else None
                )
            return samples[key]

        while todo:
            _, cost, i, j, height = heapq.heappop(todo)
            if cost != costs[i, j]:
                continue
            x, z = sx + i * 0.6, sz + j * 0.6
            here = dict(x=x, z=z, cell=cell, ground=height)
            if math.hypot(x - goal["x"], z - goal["z"]) < 1.6 and self._wide_clear(
                here, goal, avoid_shell
            ):
                path = []
                node = (i, j)
                while previous[node] is not None:
                    path.append([sx + node[0] * 0.6, sz + node[1] * 0.6])
                    node = previous[node]
                return path[::-1]
            for di, dj in (
                (1, 0),
                (-1, 0),
                (0, 1),
                (0, -1),
                (1, 1),
                (1, -1),
                (-1, 1),
                (-1, -1),
            ):
                node = (i + di, j + dj)
                nx, nz = sx + node[0] * 0.6, sz + node[1] * 0.6
                dist = cost + 0.6 * math.hypot(di, dj)
                if dist >= costs.get(node, math.inf):
                    continue
                at = floor(*node, height)
                if not at or not floor(i + di / 2, j + dj / 2, height):
                    continue
                if avoid_shell and self.shell_blocks_step(here, nx, nz):
                    continue
                costs[node] = dist
                previous[node] = (i, j)
                heapq.heappush(
                    todo,
                    (
                        dist + math.hypot(nx - goal["x"], nz - goal["z"]),
                        dist,
                        *node,
                        at[1],
                    ),
                )
        return []

    def _portal_target(self, actor, target):
        source, goal = actor.get("cell"), target.get("cell")
        if not source or not goal or source == goal:
            return target["x"], target["z"]
        queue = deque([(source, None)])
        seen = {source}
        while queue:
            cell, first = queue.popleft()
            for dest, (lo, hi, near, far) in self.doors[cell]:
                if dest in seen:
                    continue
                point = first or ((lo + hi) / 2, (near + far) / 2)
                if dest == goal:
                    dx, dz = point[0] - actor["x"], point[1] - actor["z"]
                    if math.hypot(dx, dz) < 0.25:
                        # Pick a point just inside the next cell.
                        for ox, oz in ((0.32, 0), (-0.32, 0), (0, 0.32), (0, -0.32)):
                            at = self.locate(
                                point[0] + ox, point[1] + oz, source, actor["ground"]
                            )
                            if at and at[0] != source:
                                return point[0] + ox, point[1] + oz
                    return point
                seen.add(dest)
                queue.append((dest, point))
        return actor["x"], actor["z"]
