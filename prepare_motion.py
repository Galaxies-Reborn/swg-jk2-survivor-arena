"""Build private Survivor Arena saber motion from a player's JK2 installation."""

import argparse
import json
import math
import os
from pathlib import Path
import struct
import tempfile
from zipfile import ZipFile

# These are action identifiers from the JK2 multiplayer fast saber style.
ACTIONS = {
    "guard": "BOTH_P1_S1_T_",
    "guard-low-left": "BOTH_P1_S1_BL",
    "guard-low-right": "BOTH_P1_S1_BR",
    "guard-high-right": "BOTH_P1_S1_TR",
    "recover-cut-right": "BOTH_R1__R_S1",
    "recover-cut-left": "BOTH_R1__L_S1",
    "recover-up-right": "BOTH_R1_TR_S1",
    "recover-up-left": "BOTH_R1_TL_S1",
    "recover-down-right": "BOTH_R1_BR_S1",
    "recover-down-left": "BOTH_R1_BL_S1",
    "recover-overhead": "BOTH_R1_B__S1",
    "blocked-left": "BOTH_B1__L___",
    "blocked-right": "BOTH_B1__R___",
    "blocked-top": "BOTH_B1_T____",
    "rebound-left": "BOTH_B1__L___",
    "rebound-right": "BOTH_B1__R___",
    "rebound-top": "BOTH_B1_T____",
    "clash-left": "BOTH_D1__L___",
    "clash-right": "BOTH_D1__R___",
    "wall-recoil-left": "BOTH_B1__L___",
    "wall-recoil-right": "BOTH_B1__R___",
    "wall-recoil-top": "BOTH_B1_T____",
    "parry-top": "BOTH_K1_S1_T_",
    "parry-left": "BOTH_K1_S1_TL",
    "parry-right": "BOTH_K1_S1_TR",
    "cut-right": "BOTH_A1__L__R",
    "cut-left": "BOTH_A1__R__L",
    "up-right": "BOTH_A1_BL_TR",
    "up-left": "BOTH_A1_BR_TL",
    "down-right": "BOTH_A1_TL_BR",
    "down-left": "BOTH_A1_TR_BL",
    "overhead": "BOTH_A1_T__B_",
    # End each preparation at the authored start quadrant of its next strike.
    "ready-up-right": "BOTH_S1_S1_BL",
    "ready-up-left": "BOTH_S1_S1_BR",
    "ready-down-right": "BOTH_S1_S1_TL",
    "ready-down-left": "BOTH_S1_S1_TR",
    "ready-overhead": "BOTH_S1_S1_T_",
    "ready-cut-right": "BOTH_T1__R__L",
    "ready-cut-left": "BOTH_T1__L__R",
}
BONES = [
    "rhumerus",
    "rradius",
    "rhand",
    "lhumerus",
    "lradius",
    "lhand",
    "thoracic",
    "pelvis",
]


def product(a, b):
    return [
        [
            sum(a[i][k] * b[k][j] for k in range(3)) + (a[i][3] if j == 3 else 0)
            for j in range(4)
        ]
        for i in range(3)
    ]


def normalized(v):
    length = math.hypot(*v)
    if not math.isfinite(length) or length < 1e-5:
        raise ValueError("Degenerate bolt axis")
    return [x / length for x in v]


def weapon_axes(model, saber):
    # LOD 0 rigid hand attachment triangle in the humanoid bind pose.
    ident, version, _, _, _, _, _, lod, count, _, end = struct.unpack_from(
        "<4si64s64s7i", model
    )
    if ident != b"2LGM" or version != 6 or end != len(model) or not 0 < count <= 256:
        raise ValueError("Unsupported player mesh")
    for i in range(count):
        off = 164 + struct.unpack_from("<i", model, 164 + 4 * i)[0]
        if model[off : off + 64].split(b"\0")[0] == b"*r_hand":
            break
    else:
        raise ValueError("Right hand attachment missing")
    off = lod + 4 + struct.unpack_from("<i", model, lod + 4 + 4 * i)[0]
    _, _, _, verts, vo, tris, _, refs, bo, _ = struct.unpack_from("<10i", model, off)
    if (verts, tris, refs) != (3, 1, 1):
        raise ValueError("Expected a rigid bolt triangle")
    bone = struct.unpack_from("<i", model, off + bo)[0]
    p = [struct.unpack_from("<3f", model, off + vo + 32 * i + 12) for i in range(3)]
    short = normalized([a - b for a, b in zip(p[0], p[2])])
    long = [a - b for a, b in zip(p[1], p[0])]
    d = sum(a * b for a, b in zip(short, long))
    long = normalized([a - d * b for a, b in zip(long, short)])
    normal = [
        short[(i + 1) % 3] * long[(i + 2) % 3] - short[(i + 2) % 3] * long[(i + 1) % 3]
        for i in range(3)
    ]
    ident, version, _, _, frames, tags, _, _, _, tag_off, _, end = struct.unpack_from(
        "<4si64s9i", saber
    )
    if (
        ident != b"IDP3"
        or version != 15
        or frames < 1
        or not 1 <= tags <= 64
        or end != len(saber)
    ):
        raise ValueError("Unsupported saber model")
    for t in range(tags):
        name, *values = struct.unpack_from("<64s12f", saber, tag_off + 112 * t)
        if name.split(b"\0")[0] == b"tag_flash":
            # MD3 tag X is the emitter direction in weapon coordinates.

            def in_hand(v):
                x, y, z = v
                return normalized([x * short[i] + y * long[i] + z * normal[i] for i in range(3)])

            return bone, in_hand(values[3:6]), in_hand(values[6:9])
    raise ValueError("Saber emitter tag missing")


def decode(data, cfg, model, saber):
    bolt, blade_axis, grip_side = weapon_axes(model, saber)
    header = struct.Struct("<4si64sf6i")
    ident, version, _, _, frames, indices, bones, pool, _, end = header.unpack_from(
        data
    )
    if (ident, version) != (b"2LGA", 6) or not (
        0 < bones <= 256
        and end == len(data)
        and header.size + 4 * bones <= indices < pool <= end
        and indices + frames * bones * 3 <= pool
    ):
        raise ValueError("Unsupported humanoid GLA")
    skeleton = []
    names = {}
    for i in range(bones):
        off = header.size + struct.unpack_from("<i", data, header.size + 4 * i)[0]
        if not header.size + 4 * bones <= off <= indices - 168:
            raise ValueError("Invalid skeleton offset")
        raw, _, parent = struct.unpack_from("<64sii", data, off)
        name = raw.split(b"\0")[0].decode("ascii")
        if parent < -1 or parent >= bones or name in names:
            raise ValueError("Invalid bone")
        names[name] = i
        skeleton.append(
            (
                parent,
                [
                    list(struct.unpack_from("<4f", data, off + 72 + 16 * j))
                    for j in range(3)
                ],
            )
        )

    def pose(frame):
        cache = {}

        def skin(i, depth=0):
            if i in cache:
                return cache[i]
            if depth >= bones:
                raise ValueError("Cyclic skeleton")
            addr = indices + 3 * (frame * bones + i)
            index = int.from_bytes(data[addr : addr + 3], "little")
            qw, qx, qy, qz, tx, ty, tz = struct.unpack_from(
                "<7H", data, pool + 14 * index
            )
            w, x, y, z = [v / 16383.0 - 2 for v in (qw, qx, qy, qz)]
            local = [
                [
                    1 - 2 * (y * y + z * z),
                    2 * (x * y - z * w),
                    2 * (x * z + y * w),
                    tx / 64.0 - 512,
                ],
                [
                    2 * (x * y + z * w),
                    1 - 2 * (x * x + z * z),
                    2 * (y * z - x * w),
                    ty / 64.0 - 512,
                ],
                [
                    2 * (x * z - y * w),
                    2 * (y * z + x * w),
                    1 - 2 * (x * x + y * y),
                    tz / 64.0 - 512,
                ],
            ]
            parent = skeleton[i][0]
            cache[i] = product(skin(parent, depth + 1), local) if parent >= 0 else local
            return cache[i]

        points = {}
        for name in BONES:
            i = names[name]
            mat = product(skin(i), skeleton[i][1])
            x, y, z = [row[3] for row in mat]
            points[name] = (x, z, -y)  # model left, up, forward

        def diff(a, b):
            return [points[a][i] - points[b][i] for i in range(3)]

        def unit(a, b):
            d = diff(a, b)
            n = math.hypot(*d)
            if n < 0.001:
                raise ValueError("Degenerate arm segment")
            return [round(x / n, 6) for x in d]

        if not 0 <= bolt < bones:
            raise ValueError("Invalid hand bolt bone")
        orientation = skin(bolt)

        def rotate_axis(axis):
            x, y, z = normalized(
                [sum(row[j] * axis[j] for j in range(3)) for row in orientation]
            )
            return [round(v, 6) for v in (x, z, -y)]

        shoulders = unit("lhumerus", "rhumerus")
        spine = unit("thoracic", "pelvis")
        # Measure the torso's forward lean around the banked shoulder line.
        front = normalized([-shoulders[2], 0, shoulders[0]])
        up = [-front[2] * shoulders[1], front[2] * shoulders[0] - front[0] * shoulders[2],
              front[0] * shoulders[1]]
        pitch = math.atan2(sum(a * b for a, b in zip(spine, front)),
                           sum(a * b for a, b in zip(spine, up)))
        return dict(
            shoulders=shoulders,
            chest_pitch_rad=round(pitch, 6),
            arms=[
                unit("rradius", "rhumerus"),
                unit("rhand", "rradius"),
                unit("lradius", "lhumerus"),
                unit("lhand", "lradius"),
            ],
            blade=rotate_axis(blade_axis),
            grip_side=rotate_axis(grip_side),
            hand=[round(x / 40, 6) for x in diff("rhand", "thoracic")],
        )

    entries = {
        parts[0]: parts[1:]
        for line in cfg.decode("latin1").splitlines()
        if len(parts := line.split()) >= 5
    }

    def read_clip(name):
        first, count, _, fps = map(float, entries[name][:4])
        if not (
            first.is_integer()
            and count.is_integer()
            and first >= 0
            and 1 < count <= 128
            and first + count <= frames
            and 0 < abs(fps) <= 120
        ):
            raise ValueError(f"Unsupported frame range for {name}")
        track = [pose(i) for i in range(int(first), int(first + count))]
        return abs(fps), track if fps > 0 else track[::-1]

    clips = {}
    for clip, name in ACTIONS.items():
        fps, frames_out = read_clip(name)
        entry = 0
        first_interval_frames = 1
        if clip in ("cut-right", "cut-left"):
            start = "BOTH_S1_S1__L" if clip == "cut-right" else "BOTH_S1_S1__R"
            _, windup = read_clip(start)
            # The last windup key and first attack key have distinct wrist and
            # blade poses. Linked cuts enter at the first attack key.
            entry = len(windup)
            frames_out = windup + frames_out
        if clip.startswith("recover-"):
            # Release starts at the finished strike. The retail return occupies
            # a separate frame range and its first key is already moving home.
            _, strike = read_clip(ACTIONS[clip.removeprefix("recover-")])
            # Give a wide cross-range turn two sample intervals, then resume
            # the retail cadence for the return itself.
            if sum(a * b for a, b in zip(strike[-1]["blade"], frames_out[0]["blade"])) < math.cos(math.radians(30)):
                first_interval_frames = 2
            frames_out.insert(0, strike[-1])
        if clip.startswith("ready-"):
            # Starts and spinning transitions both end on a different GLA
            # range from the attack. Carry the actual strike pose into the
            # preparation so both views aim at the incoming wrist and emitter.
            _, strike = read_clip(ACTIONS[clip.removeprefix("ready-")])
            frames_out.append(strike[0])
        clips[clip] = dict(fps=fps, frames=frames_out, entry=entry)
        if first_interval_frames != 1:
            clips[clip]["first_interval_frames"] = first_interval_frames
    # BOTH_K1_S1_T_ approaches with the wrist low. Samples 2 and 3
    # raise the blade across the body. Hold the latter as the guard and
    # start the recoil on that same pose to preserve both arms and grip roll.
    knockaway = clips["parry-top"]
    frames_out = knockaway["frames"]
    if len(frames_out) < 5:
        raise ValueError("Overhead knockaway is missing its contact or recovery frames")
    clips["guard-from-cut"] = dict(fps=knockaway["fps"], frames=frames_out[2:4], entry=0)
    clips["parry-top-from-cut"] = dict(fps=knockaway["fps"], frames=frames_out[3:], entry=0)
    # Retail has no straight-up D1 deflection. Receive an overhead bind on
    # the high horizontal guard, then let the defending wrist yield.
    clips["clash-top"] = dict(clips["parry-top-from-cut"])
    # All moves start from the same calibration so a return keeps the palm
    # orientation of the preceding move even when it skips its windup.
    guard = clips["cut-left"]["frames"][0]
    for track in clips.values():
        track["guard_axes"] = [guard["blade"], guard["grip_side"]]
    return clips


def prepare(game, client):
    base = game / "GameData" / "base"
    assets = {}
    paths = [
        "models/players/_humanoid/_humanoid.gla",
        "models/players/_humanoid/animation.cfg",
        "models/players/kyle/model.glm",
        "models/weapons2/saber/saber_w.md3",
    ]
    for archive in sorted(base.glob("assets*.pk3")):
        with ZipFile(archive) as z:
            for path in paths:
                if path in z.namelist():
                    if z.getinfo(path).file_size > 32 * 1024 * 1024:
                        raise ValueError("Retail input exceeds budget")
                    assets[path] = z.read(path)
    if len(assets) != len(paths):
        raise ValueError("JK2 humanoid animation assets missing")
    clips = decode(*(assets[path] for path in paths))
    dest = client / ".local" / "action-motion" / "jk2-survivor-v1.json"
    dest.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(
        dir=dest.parent, delete=False, mode="w", encoding="utf8"
    ) as f:
        json.dump(clips, f, separators=(",", ":"), allow_nan=False)
    os.replace(f.name, dest)
    print(f"Prepared {len(clips)} retail saber tracks at {dest}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("game", type=Path)
    p.add_argument("client", type=Path)
    args = p.parse_args()
    prepare(args.game, args.client)
