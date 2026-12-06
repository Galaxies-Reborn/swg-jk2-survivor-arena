"""GPL-2.0-only. Deterministic 20 Hz survivor simulation. All state is JSON checkpointable."""

from . import versus

import ctypes
import json
import math
from pathlib import Path

DT = 0.05
# JK2 run and Bryar speeds share one world-to-metre scale.
UNIT_METRES = 0.025
RUN_SPEED = 250 * UNIT_METRES
BRYAR_SPEED = 1600 * UNIT_METRES
BRYAR_RANGE = 13.5
OPEN_TICKS = 9
LINK_TICKS = 6
SABER_CORE_RADIUS = 0.018  # Metres, matching the arena saber in action-pack.json.
EYE_HEIGHTS = json.loads((Path(__file__).resolve().parents[1] / "camera/character-eye-height-m.json").read_bytes())
PLAYER_GUARD_TICKS = 10
# The diagonal guard carries the hilt at the defending shoulder, with the
# blade forward across the incoming cut. Other cuts use the normal guard.
GUARD_STANCE = {"cut-left": "guard-low-left", "cut-right": "guard-low-right",
                "up-left": "guard-high-right", "down-left": "guard-high-right"}
VOLLEY_GAP_TICKS = 5
VOLLEY_RECOVERY_TICKS = 18
RIPOSTE_DAMAGE = 44
# Integrated root travel per 50 ms interval from anticipation through impact.
# The six weights preserve the distance of the original three full strides.
STAFF_LUNGE_TRAVEL = (0.15, 0.50, 0.85, 0.85, 0.50, 0.15)
STAFF_IMPACT_AGE = {"overhead": 7, "staff-sweep": 9}
AXE_IMPACT_AGE = {"overhead": 12, "staff-sweep": 13}
STAFF_IMPACT_SPACING = 8
JUMP_PREP = 4
JUMP_BUFFER_TICKS = 2  # 100 ms at the realm's 20 Hz simulation rate.
JUMP_FLIGHT = 15
JUMP_TICKS = 36  # Includes crouch, flight, impact and the return to stance.
# Include the interval from the final strike key to the first return key,
# allowing two intervals for a turn over 30 degrees. Round up to a realm tick.
RECOVERY_TICKS = {
    "cut-right": 9, "cut-left": 6, "up-right": 6, "up-left": 6,
    "down-right": 5, "down-left": 6, "overhead": 4,
}
SPAWN_RADIUS = 2.8
CUTS = (
    "overhead",
    "down-right",
    "up-right",
    "cut-right",
    "down-left",
    "up-left",
    "cut-left",
    "back",
)
SWEEPS = (
    (0, 0, 1.75, 0.65),
    (-1.0, 0.9, 1.7, 0.65),
    (-1.0, 0.9, 0.65, 1.7),
    (-1.35, 1.35, 1.15, 1.15),
    (1.0, -0.9, 1.7, 0.65),
    (1.0, -0.9, 0.65, 1.7),
    (1.35, -1.35, 1.15, 1.15),
    (math.pi - 0.55, math.pi + 0.55, 1.0, 1.0),
)
# Measured lateral swings from a moving sidestep. Entries give the active
# phase range and starting/finishing yaw (radians). The longer left wind-up
# reaches center later. Direct returns begin at the preceding side guard.
STRIDE_SWEEPS = {
    "opening": {"cut-left": (0.34, 0.80, 1.18, -0.98), "cut-right": (0.28, 0.80, -0.72, 1.25)},
    "return": {"cut-left": (0.285, 0.75, 1.30, -0.83), "cut-right": (0.24, 0.72, -1.15, 1.29)},
}
# A connected cut can reverse along its incoming arc. Neutral input alternates
# sides after the opener. Directional input still selects the next JK2 cut.
RETURN_CUT = dict(
    zip(
        CUTS,
        (
            "cut-right",
            "up-left",
            "down-left",
            "cut-left",
            "up-right",
            "down-right",
            "cut-right",
            "overhead",
        ),
    )
)
# Clockwise around the blade plane, starting at the top. Check the finish of
# the current arc against the start of the requested arc, as in bg_saber.c.
QUADRANTS = dict(
    zip(CUTS, ((0, 4), (7, 3), (5, 1), (6, 2), (1, 5), (3, 7), (2, 6), (4, 4)))
)
CONTACT_SECTORS = {"top": 0, "right": 2, "left": 6}
CONTACT_RETURN = {QUADRANTS[clip][0]: clip for clip in ("overhead", "cut-left", "cut-right")}
PARRY_RETURN = {"blocked-right": "cut-left", "blocked-left": "cut-right", "blocked-top": "overhead"}
PARRY_COUNTER = {"parry-left": "down-right", "parry-right": "down-left", "parry-top": "overhead"}
WALL_RETURN = {"wall-recoil-left": "cut-right", "wall-recoil-right": "cut-left"}
SCRAPE_RETURN = {"recover-cut-left": "cut-right", "recover-cut-right": "cut-left"}


def sector_delta(origin, target):
    return (target - origin + 4) % 8 - 4


def lateral_speed(p):
    return -p["vx"] * math.cos(p["yaw"]) + p["vz"] * math.sin(p["yaw"])


def prepared_attack(p, clip, now):
    # A late reversal can briefly enter a preparation before turning back.
    # Resolve the prepared guard only once the next strike commits.
    stride = None
    if (p.get("stride_swing") and clip in ("cut-left", "cut-right")
            and (p["side"] or abs(lateral_speed(p)) > 0.7)):
        if clip == RETURN_CUT.get(p.get("last_cut")):
            stride = "return"
        elif clip == p.get("last_cut"):
            # Rewinding to the same side guard starts a new moving sweep.
            stride = "opening"
    redirected = p.get("low_redirect", p.get("diagonal_right_return", False))
    from_overhead = p.get("overhead_forehand", False)
    high_forehand = p.get("high_forehand", False)
    attack(p, clip, LINK_TICKS, now, lead=1, linked=True)
    if from_overhead and clip == "cut-right":
        p["overhead_forehand"] = True
    if redirected and stride == "return":
        p["low_redirect"] = True
    if high_forehand and stride == "return" and clip == "cut-right":
        p["high_forehand"] = True
    if stride:
        p["stride_swing"] = stride


def prepare_cut(p, origin, clip, now, steer_until=None):
    held_preparation = p.get("held_preparation", False)
    distance = abs(sector_delta(origin, QUADRANTS[clip][0]))
    if distance:
        # A blade already preparing a cut can correct by one sector in a
        # single tick. Keep the approach beat for a fresh or wider turn.
        short_redirect = p["clip"].startswith("ready-") and distance <= 1
        ticks = math.ceil(distance / 2) + (0 if short_redirect else 1)
        stride = p.get("stride_swing")
        redirected = (p["clip"], clip) in (("ready-down-left", "cut-right"), ("ready-down-right", "cut-left"))
        high_forehand = p["clip"] == "ready-cut-left" and clip == "cut-right" and not p.get("short_preset")
        from_overhead = p["clip"] == "overhead" and clip == "cut-right" and not p.get("short_preset")
        start(p, "ready-" + clip, ticks, now)
        if from_overhead:
            p["overhead_forehand"] = True
        if held_preparation:
            p["held_preparation"] = True
        if redirected:
            p["low_redirect"] = True
        if high_forehand:
            p["high_forehand"] = True
        # A diagonal preparation can still be steered back to a lateral cut.
        # Keep the outgoing stride until prepared_attack resolves the choice.
        if stride:
            p["stride_swing"] = stride
        # Sample steering through the original preparation's closing tick.
        # Redirecting the wrist keeps that deadline, even on a longer arc.
        p.update(ready_origin=origin, steer_until=now + ticks if steer_until is None else steer_until)
    else:
        prepared_attack(p, clip, now)


def cut_targets(state, fighter):
    if state.get("versus"):
        return versus.opponents(state["versus"], fighter["slot"], state["players"].values())
    return state["enemies"]


def directional_cut(k, p, enemies, forward, side):
    behind = (
        forward < 0
        and not side
        and any(
            e["health"]
            and distance(p, e) < 1.9
            and (e["x"] - p["x"]) * math.sin(p["yaw"])
            + (e["z"] - p["z"]) * math.cos(p["yaw"])
            < 0
            for e in enemies
        )
    )
    return CUTS[k.lib.saber_cut(forward, side, int(behind))]


def attack(p, clip, ticks, now, *, counter=False, lead=0, linked=False):
    start(p, clip, ticks, now)
    p.update(
        linked_cut=linked or ticks == 8,  # Older 400 ms links are also valid on resume.
        age=lead,
        last_cut=clip,
        follow_until=now + ticks - lead + 2,
        strike_damage=(RIPOSTE_DAMAGE if counter else 32) + (
            p.get("training", [0, 0])[0] if (counter and p.get("discipline") == "jedi")
            or (clip == "overhead" and p.get("discipline") == "sith") else 0
        ),
        riposte_until=-1,
    )


VEC = ctypes.c_float * 3


class Kernel:
    def __init__(self, path, navigation=None):
        self.navigation = navigation
        self.lib = ctypes.CDLL(str(Path(path).resolve()))
        vec = ctypes.POINTER(ctypes.c_float)
        self.lib.PM_Accelerate.argtypes = [
            vec,
            vec,
            ctypes.c_float,
            ctypes.c_float,
            ctypes.c_float,
        ]
        self.lib.PM_Accelerate.restype = None
        self.lib.PM_ClipVelocity.argtypes = [vec, vec, vec, ctypes.c_float]
        self.lib.PM_ClipVelocity.restype = None
        self.lib.saber_cut.argtypes = [ctypes.c_int] * 3
        self.lib.bryar_damage.argtypes = [ctypes.c_int] * 2

    def move(self, p, forward, side, opponent=None):
        if not (forward or side or p["vx"] or p["vz"]) and (
            not self.navigation or p.get("cell") is not None
        ):
            return
        path = [movement_sample(p)]
        dx = forward * math.sin(p["yaw"]) - side * math.cos(p["yaw"])
        dz = forward * math.cos(p["yaw"]) + side * math.sin(p["yaw"])
        norm = max(1.0, math.hypot(dx, dz))
        v = VEC(p["vx"], 0, p["vz"])
        # JK2 PM_Friction uses a minimum control speed, so releasing a key
        # brakes to a stop. Subdivide the realm tick for stable turns/contacts.
        step = DT / 5
        if opponent is not None:
            radius, height, _ = hit_volume(p)
            other_radius, other_height, _ = hit_volume(opponent)
            clearance = radius + other_radius
            above = p.get("ground", 0.) + p["y"] - opponent.get("ground", 0.) - opponent["y"]
            if (not -height < above < other_height
                    or distance(p, opponent) > clearance + (RUN_SPEED + math.hypot(v[0], v[2])) * DT):
                opponent = None
        wish = VEC(dx / norm, 0, dz / norm)
        for _ in range(5):
            # The previous slide may have crossed a platform edge.
            grounded = p["y"] <= 0
            speed = math.hypot(v[0], v[2])
            if grounded and speed:
                stop_speed = 100 * UNIT_METRES
                friction = max(0.0, speed - 6 * max(speed, stop_speed) * step) / speed
                v[0] *= friction
                v[2] *= friction
            self.lib.PM_Accelerate(
                v,
                wish,
                RUN_SPEED if (side or forward) else 0.0,
                10.0 if grounded else 1.0,
                step,
            )
            if opponent is not None:
                # Clip inward velocity at body contact while retaining tangential footwork.
                rx, rz = p["x"] - opponent["x"], p["z"] - opponent["z"]
                gap = math.hypot(rx, rz)
                if 0.0001 < gap < clearance + math.hypot(v[0], v[2]) * step:
                    nx, nz = rx / gap, rz / gap
                    inward = -(v[0] * nx + v[2] * nz)
                    excess = inward - max(0., gap - clearance) / step
                    if excess > 0.:
                        v[0] += excess * nx
                        v[2] += excess * nz
            if self.navigation:
                wall_planes = {}
                clear = self.navigation.slide(p, v[0] * step, v[2] * step, wall_planes=wall_planes)
                for index, allowed in zip((0, 2), clear):
                    if not allowed:
                        plane = wall_planes.get("x" if index == 0 else "z")
                        if plane is None:
                            normal = VEC(0, 0, 0)
                            normal[index] = -math.copysign(1., v[index])
                        else:
                            normal = VEC(*plane)
                            if v[0] * normal[0] + v[2] * normal[2] >= 0.:
                                continue
                        self.lib.PM_ClipVelocity(v, normal, v, 1.001)
            else:
                p["x"] += v[0] * step
                p["z"] += v[2] * step
            path.append(movement_sample(p))
        p["vx"], p["vz"] = v[0], v[2]
        return path


def advance_height(p):
    p["y"] = max(0.0, p["y"] + DT * p["vy"])
    p["vy"] = p["vy"] - DT * 13.0 if p["y"] > 0 else 0.0


def ticks_until_ground(p):
    # Motion advances by the current velocity before gravity changes it.
    vy = p["vy"] + 0.5 * 13.0 * DT
    return max(1, math.ceil((vy + math.sqrt(vy * vy + 26. * p["y"])) / (13. * DT)))


def jump_sample(p, now):
    if "jump_landing" not in p:
        return (now - p["takeoff"]) * 50, JUMP_TICKS * 50
    landing, stretch = p["jump_landing"]
    if now >= landing:
        stretch = 1.
    contact = JUMP_PREP + JUMP_FLIGHT
    return round(contact * stretch * 50) + (now - landing) * 50, round(JUMP_TICKS * stretch * 50)


def coast_fallen(p, k):
    # No new steering after defeat. Keep the velocity the fighter had on
    # impact, including across a ledge, until floor friction stops the body.
    if p["y"] or p["vy"] or p["vx"] or p["vz"]:
        k.move(p, 0, 0)
        advance_height(p)


def movement_sample(p):
    ground = p.get("ground", 0.)
    return p["x"], p["z"], p.get("cell"), ground, p.get("floor_ground", ground), p["y"]


def sweep_pose(fighter, paths, fraction, look_starts=None):
    if fraction == 1.:
        return fighter
    if look_starts and fighter["slot"] in look_starts:
        yaw, pitch = look_starts[fighter["slot"]]
        fighter = dict(fighter, yaw=yaw + fraction * math.remainder(fighter["yaw"] - yaw, math.tau),
                       pitch=pitch + fraction * (fighter["pitch"] - pitch))
    path = paths.get(fighter["slot"]) if paths else None
    # An earlier resolved knockback supersedes this fighter's movement path.
    if not path or path[-1][:2] != (fighter["x"], fighter["z"]):
        return fighter
    position = fraction * (len(path) - 1)
    index = int(position)
    t = position - index
    x, z, cell, ground, floor, y = path[index]
    nx, nz, _, nground, nfloor, ny = path[index + 1]
    # Ground support is solved in the movement substeps. Jump travel is
    # integrated once after movement, across the full simulation tick.
    jump_travel = fighter["y"] - path[-1][5]
    return dict(
        fighter, cell=cell, x=x + (nx - x) * t, z=z + (nz - z) * t,
        y=y + (ny - y) * t + jump_travel * fraction,
        ground=ground + (nground - ground) * t, floor_ground=floor + (nfloor - floor) * t,
    )


def actor(slot, x, z, style):
    return dict(
        slot=slot,
        x=x,
        y=0.0,
        z=z,
        yaw=0.0,
        pitch=0.0,
        health=100,
        energy=100,
        style=style,
        clip="idle",
        serial=0,
        age=0,
        duration=0,
        vx=0.0,
        vy=0.0,
        vz=0.0,
        landed=[],
        epoch=0,
        forward=0,
        side=0,
        turn=0,
        last_input=-20,
        charge=0,
    )


def start(a, clip, ticks, now, *, carry_turn=False):
    a.pop("linked_cut", None)
    a.pop("held_preparation", None)
    a.pop("rifle_interrupted", None)
    a.pop("aim_entry_yaw", None)
    a.pop("riposte_step", None)
    a.pop("stride_swing", None)
    a.pop("backhand_forehand", None)
    a.pop("moving_backhand_restart", None)
    a.pop("moving_forehand_restart", None)
    a.pop("high_forehand", None)
    a.pop("overhead_forehand", None)
    a.pop("scrape_return", None)
    a.pop("wall_return", None)
    a.pop("wall_forehand", None)  # Earlier worker checkpoints.
    a.pop("low_redirect", None)
    a.pop("diagonal_right_return", None)  # Older worker checkpoints.
    a.pop("overlap_from_cut", None)
    a.pop("guard_press", None)
    a.pop("cut_guard", None)
    if clip in ("down", "stagger"):
        a.pop("secondary_since", None)
        a.pop("released_charge", None)
    if clip != "guard" or a.get("guard_lift_tick") != now - 1:
        a.pop("guard_lift_tick", None)
    a.pop("recovery_pose", None)
    a.pop("rebound_pose", None)
    a.pop("rebound_sector", None)
    a.pop("parry_pose", None)
    a.pop("bolt_brace_tick", None)
    a.pop("guard_stance", None)
    a.pop("ready_origin", None)
    a.pop("steer_until", None)
    if clip == "down":
        a.pop("drop_pose", None)
        a.pop("drop_clip", None)
    if clip in ("stagger", "down"):
        a.pop("jump_until", None)
        if not carry_turn:
            a.pop("recovery_turn_rate", None)
            if a["style"] == 0:
                a.pop("recover_facing", None)
        if "lift_tick" in a or clip == "down":
            a.pop("takeoff", None)
            a.pop("jump_clip", None)
            a.pop("jump_landing", None)
        a.pop("lift_tick", None)
        for field in (
            "queued",
            "queued_cut_axes",
            "switch_attack_axes",
            "follow_until",
            "riposte_until",
            "last_cut",
            "strafe_tick",
        ):
            a.pop(field, None)
    a.update(clip=clip, duration=ticks, age=0, serial=now, landed=[])


def scrape_recovery(a):
    pose = a.get("rebound_pose")
    if pose in SCRAPE_RETURN:
        return [pose, a["serial"], RECOVERY_TICKS[pose.removeprefix("recover-")]]
    return None


def finish(a, now):
    cut = a["clip"]
    scrape = scrape_recovery(a) if cut == "stagger" else None
    start(a, "idle", 0, now)
    if scrape:
        # Controls unlock before the hand reaches its rest pose. If no new
        # action replaces it, continue the same clip from the contact tick.
        a["recovery_pose"] = scrape
    elif cut in RECOVERY_TICKS and a["style"] == 0:
        a["recovery_pose"] = ["recover-" + cut, now, RECOVERY_TICKS[cut]]


def fresh():
    return dict(
        clock=0,
        wave=0,
        score=0,
        phase="intermission",
        wait=30,
        players={},
        enemies=[],
        bolts=[],
    )


ENCOUNTERS = ("Door breach", "Crossfire", "Imperial assault", "Pincer raid", "Hunter ambush")
ATLAS = json.loads((Path(__file__).resolve().parents[1] / "career/atlas.json").read_bytes())
MISSIONS = ATLAS["missions"]
FACTION_CHAPTERS = {f["discipline"]: f["story"]["chapters"] for f in ATLAS["factions"] if f.get("story")}
DUEL_KITS = {
    "staff": "Practice staff", "pike": "Military pike", "shock": "Shock lance",
    "breaker": "Vibro-ax", "crusher": "Heavy vibroaxe", "bowcaster": "Bowcaster",
    "carbine": "E-11 carbine", "suppressor": "T-21 repeater",
    "skirmisher": "D-18 skirmisher", "quickdraw": "D-18 quickdraw",
    "duelist": "Counter duelist", "surge": "Force lunge",
    "pull": "Force pull", "push": "Force push", "tempest": "Force combination",
}

def encounter_for(state):
    chapters = FACTION_CHAPTERS.get(state.get("discipline"), MISSIONS)
    return chapters[state["campaign"] - 1]


def career_start(chapter, seat, clock=0, previous=None):
    state = fresh()
    if previous and "discipline" in previous:
        state.update(discipline=previous["discipline"], training=previous["training"])
    state.update(campaign=chapter, career_seat=seat, clock=clock, wait=15, wave=chapter-1)
    return state


def spawn_wave(s, nav=None):
    s["wave"] += 1
    if chapter := s.get("campaign"):
        mission = encounter_for(s)
        enemy = actor(3, 0., SPAWN_RADIUS, mission["style"])
        if nav:
            enemy.update(nav.entrances[(chapter-1) % len(nav.entrances)])
            fighter = s["players"][str(s["career_seat"])]
            spacing = 5.5 if enemy["style"] in (1, 4) else 3.1
            for eighth in (0, 1, -1, 2, -2, 3, -3, 4):
                angle = fighter["yaw"] + eighth * math.pi / 4
                x = fighter["x"] + spacing * math.sin(angle)
                z = fighter["z"] + spacing * math.cos(angle)
                floor = nav.locate(x, z)
                if floor and floor[0] == fighter.get("cell"):
                    candidate = dict(enemy, x=x, z=z, cell=floor[0], ground=floor[1])
                    if nav.clear(fighter, candidate):
                        enemy = candidate
                        enemy["yaw"] = math.remainder(angle + math.pi, math.tau)
                        break
        vitality = 88 + 10 * chapter
        enemy.update(health=vitality, duel_max_health=vitality, duel_rank=chapter, technique=mission["technique"],
                     cut_index=0 if "saber_cuts" in mission else chapter % 4)
        s.update(enemies=[enemy], arrivals=[], phase="fighting")
        return
    encounter = (s["wave"] - 1) % len(ENCOUNTERS)
    count = min(2 + s["wave"], 12)
    s["enemies"] = []
    s["arrivals"] = []
    for i in range(count):
        door = (i + s["wave"] - 1) % (len(nav.entrances) if nav else 2)
        e = actor(3 + i, 0, (-1 if door else 1) * SPAWN_RADIUS, 2)
        if nav:
            e.update(nav.entrances[door])
        if encounter == 4:
            e.update(style=(4, 3, 2)[i % 3], health=min(100, 48 + 4 * s["wave"]))
        elif encounter == 3:
            # Pairs enter on the same tick from separate doors. Alternate which
            # flank gets the rifle and which must be held against a melee rush.
            rifle = (i % 2) == ((i // 2) % 2)
            e.update(style=1 if rifle else 2, health=min(95, 42 + 4 * s["wave"]))
        elif encounter == 2 and i == 1:
            e.update(style=3, health=100)
        elif encounter == 2 and i % 3 != 1:
            e.update(style=1, health=min(80, 40 + 3 * s["wave"]))
        elif i % 4 == 0:
            e.update(style=0, health=min(100, 52 + 4 * s["wave"]))
        elif encounter == 1 and i % 4 == 2:
            e.update(style=1, health=min(80, 35 + 3 * s["wave"]))
        else:
            e["health"] = min(100, 38 + 5 * s["wave"])
        if i < 2:
            s["enemies"].append(e)
        else:
            s["arrivals"].append(e)
    s["next_arrival"] = s["clock"] + 18
    s["phase"] = "fighting"


def distance(a, b):
    return math.hypot(a["x"] - b["x"], a["z"] - b["z"])


def career_force(state, enemy, fighter, nav):
    """Late duelists telegraph a directional Force attack with their free hand."""
    chapter = state.get("campaign", 0)
    if chapter < 10 or enemy["style"] != 0 or not enemy["health"] or not fighter["health"]:
        return False
    now = state["clock"]
    final_phase = chapter == 12 and enemy["health"] <= enemy.get("duel_max_health", 100) // 2
    release = enemy.get("force_release")
    if release is None:
        if (now < enemy.get("force_ready", 45) or enemy["clip"] not in ("idle","walk")
                or not (0.65 if final_phase else 1.4) < distance(enemy, fighter) < 6.0 or (nav and not nav.clear(enemy, fighter))):
            return False
        start(enemy, "guard", 14, now)
        enemy["force_release"] = now + 10
        enemy["force_ready"] = now + 95 - chapter*2
        enemy["yaw"] = math.atan2(fighter["x"]-enemy["x"],fighter["z"]-enemy["z"])
        return True
    second = enemy.get("force_followup_health")
    if enemy["clip"] != ("parry-left" if second is not None else "guard") or (
        second is not None and enemy["health"] < second
    ):
        enemy.pop("force_followup_health", None)
        enemy.pop("force_release")
        return False
    enemy["age"] = now - enemy["serial"]
    if now >= release:
        enemy.pop("force_release")
        dx,dz = fighter["x"]-enemy["x"],fighter["z"]-enemy["z"]
        along = dx*math.sin(enemy["yaw"]) + dz*math.cos(enemy["yaw"])
        side = dx*math.cos(enemy["yaw"]) - dz*math.sin(enemy["yaw"])
        if 0.2 < along < 6.0 and abs(side)<0.9 and fighter["clip"]!="guard" and (not nav or nav.clear(enemy,fighter)):
            outward = second is not None or chapter==11 or (chapter==12 and enemy.get("reverse_force",False))
            push(fighter,enemy,min(0.85,along-0.2)*(1 if outward else -1),nav)
            if chapter==12:
                hurt(fighter,10,now)
                enemy["reverse_force"]=not outward
        if second is not None:
            del enemy["force_followup_health"]
        elif final_phase and fighter["health"] and distance(enemy, fighter) < 6.0:
            # Commit a new lane once. During the raised left guard the fighter
            # can sidestep, block, or interrupt the channel with a clean hit.
            enemy["yaw"] = math.atan2(fighter["x"]-enemy["x"], fighter["z"]-enemy["z"])
            start(enemy, "parry-left", 19, now)
            enemy["force_release"] = now + 12
            enemy["force_followup_health"] = enemy["health"]
    return True


def incoming_bolt(state, boss):
    # Only react once a visible bolt is in flight on a line through this fighter.
    for bolt in state["bolts"]:
        if not bolt.get("hostile") and faces(boss, {"x": bolt["pos"][0], "z": bolt["pos"][2]}):
            reach = min(bolt.get("remaining", 13.5), bolt.get("speed", 18.) * DT * 3)
            if bolt_body_entry(bolt["pos"], bolt["dir"], reach, boss) is not None:
                return True
    return False


def duel_braced(boss, now):
    """A frontal hit can trade during commitment. A recovery leaves an opening."""
    if not boss.get("duel_rank") or boss["clip"] == "stagger" or "force_release" in boss:
        return False
    if boss["style"] in (2, 3):
        if now < boss.get("staff_ready", 0):
            return False
        if boss["clip"] in STAFF_IMPACT_AGE:
            return boss["age"] <= boss.get("staff_impact_age", STAFF_IMPACT_AGE[boss["clip"]])
    if boss["style"] == 0 and boss["clip"] in CUTS:
        return boss["age"] <= math.ceil(boss["duration"] * 0.62)
    if boss["style"] in (1, 4):
        if boss["style"] == 4 and boss["duel_rank"] >= 9 and boss["clip"] == "fire" and "aim" in boss:
            # The second bolt stays on its original sightline. A flank or reflected hit can interrupt it.
            return True
        return boss["clip"] == "aim" or (boss["clip"] == "walk" and now >= boss.get("reload_until", 0))
    return boss["clip"] in ("idle", "walk", "guard")


def hurt(target, amount, now, reaction="stagger"):
    if amount <= 0 or not target["health"]:
        return
    role = target.get("discipline")
    protected = ((role == "jedi" and target["clip"] == "guard")
                 or (role == "sith" and target["clip"] == "overhead")
                 or (role == "rebel" and reaction == "staff-impact" and abs(target.get("side", 0)) > 0)
                 or (role == "imperial" and reaction == "staff-impact" and target["style"] == 1))
    if protected:
        amount = max(1, amount - target["training"][1])
    target["health"] = max(0, target["health"] - amount)
    if target["health"]:
        if reaction == "stagger" and target["style"] in (1, 4):
            # Retain the weapon grip for both blades and bolts. Only a
            # gunner already in stride should carry a step through the hit.
            if target["clip"] in ("idle", "aim", "fire") or target["clip"].startswith("jump") or target.get("rifle_interrupted"):
                reaction = "planted-stagger"
            elif target["clip"] == "walk":
                reaction = "gunner-stride-hit"
            elif target["clip"] == "stagger" and target.get("damage_pose"):
                reaction = target["damage_pose"][1]
        recovery = target.get("recovery_pose")
        if recovery and (recovery[0] == "rise" or (reaction == "saber-hit" and recovery[0].startswith("recover-"))):
            target.pop("recovery_pose")
        target["damage_pose"] = (now, reaction)
    else:
        target.pop("damage_pose", None)
        start(target, "down", 32, now)


def shoot(s, p, k, charge):
    cp = math.cos(p["pitch"])
    direction = [math.sin(p["yaw"]) * cp, math.sin(p["pitch"]), math.cos(p["yaw"]) * cp]
    trained = ((p.get("discipline") == "rebel" and not charge and p.get("side"))
               or (p.get("discipline") == "imperial" and charge > 0))
    bonus = p["training"][0] if trained else 0
    s["bolts"].append(
        dict(
            pos=[p["x"], p["y"] + p.get("ground", 0.0) + EYE_HEIGHTS.get(p.get("short_preset"), 1.42), p["z"]],
            dir=direction,
            cell=p.get("cell"),
            ground=p.get("floor_ground", p.get("ground", 0.0)),
            owner=p["slot"],
            damage=k.lib.bryar_damage(14, charge) + bonus,
            speed=BRYAR_SPEED, remaining=BRYAR_RANGE, life=math.ceil(BRYAR_RANGE / (BRYAR_SPEED * DT)),
        )
    )
    start(p, "fire", 6 + charge, s["clock"])


def controls(s, p, seat, k):
    now = s["clock"]
    round_over = s.get("phase") == "finished"
    if p["epoch"] != seat["epoch"] or round_over:
        p.pop("primary_down", None)
        p.pop("secondary_since", None)
        p.pop("released_charge", None)
        p.pop("jump_until", None)
        p.pop("guard_press", None)
        p.pop("cut_guard", None)
        p.pop("guard_lift_tick", None)
        p.pop("strafe_tick", None)
        p.pop("steer_until", None)
        p.pop("follow_until", None)
        p.pop("riposte_until", None)
        p.pop("queued", None)
        p.pop("queued_cut_axes", None)
        p.pop("switch_attack_axes", None)
        p.update(
            epoch=seat["epoch"], forward=0, side=0, turn=0, charge=0, last_input=-20
        )
    if round_over and p["clip"].startswith("ready-"):
        finish(p, now)
    if not p["health"]:
        coast_fallen(p, k)
        p.update(forward=0, side=0, turn=0, charge=0)
        return
    # Earlier checkpoints could carry a spent parry opening into hit recovery.
    if p["clip"] in ("stagger", "down"):
        p.pop("riposte_until", None)
    previous_guard_press = p.pop("guard_press", None)
    guard_attack = None
    taps = []
    cut_axes = None
    opening_press_ended = False
    last_attack_axes = None
    release_axes = None
    follow_axes = None
    new_primary_press = False
    switching = p.get("queued") == "switch"
    yaw_input = pitch_input = 0
    # Let committed strikes recover and airborne players land behind the
    # results screen. The restart command is handled before this update.
    for i in (() if round_over else seat["inputs"]):
        primary_down = i["button"] == "attack"
        if primary_down and not p.get("primary_down"):
            new_primary_press = True
        p["primary_down"] = primary_down
        axes = (i["forward"], i["side"])
        if cut_axes is not None and i["button"] != "attack":
            opening_press_ended = True
        # Held attack at neutral requests the natural return. A plain
        # key-up still preserves the direction of a single buffered tap.
        if i["button"] == "attack" or (any(axes) and axes != (p["forward"], p["side"])):
            follow_axes = axes
            if switching and "switch_attack_axes" in p:
                p["switch_attack_axes"] = axes
        p.update(forward=i["forward"], side=i["side"], turn=i["turn"], last_input=now)
        if i["side"]:
            p.update(strafe_axes=(i["forward"], i["side"]), strafe_tick=now)
        elif i["forward"]:
            p.pop("strafe_tick", None)
        yaw_input += i["look"]
        pitch_input += i["pitch"]
        button = i["button"]
        if button == "secondary":
            if p["style"] == 1:
                if not switching and p["clip"] != "stagger":
                    p["secondary_since"] = now
                continue
            button = "guard"
        if button == "release-charge":
            since = p.pop("secondary_since", None)
            if since is not None and p["style"] == 1 and not switching:
                p["released_charge"] = min(5, max(1, (now - since) // 4))
            continue
        if button:
            taps.append(button)
            if button in ("switch", "guard"):
                guard_attack = None
                switching = i["button"] == "switch"
                p.pop("switch_attack_axes", None)
            if i["button"] == "attack":
                guard_attack = axes
                last_attack_axes = axes
                recent_strafe = p["strafe_axes"] if now - p.get("strafe_tick", -10) <= 2 else None
                # Capture the wrist's opening direction at the click. The
                # draw can outlast the same release window used by a ready saber.
                if (switching or (p["clip"] == "idle" and p["duration"])) and not any(axes) and recent_strafe:
                    follow_axes = recent_strafe
                if switching:
                    p["switch_attack_axes"] = follow_axes
                # Until the first press ends, steer the unpublished opening
                # with its latest held sample. A second tap is a new command.
                if not opening_press_ended:
                    cut_axes = axes
                    release_axes = recent_strafe
    if "released_charge" in p and "switch" not in taps and "attack" not in taps:
        taps.append("attack")
    # Several render-frame samples can reach one simulation step. Allow a
    # fast turn while retaining an authority-side bound independent of packet count.
    max_look_per_tick = 5400  # hundredths of a degree
    yaw_delta = max(-max_look_per_tick, min(max_look_per_tick, yaw_input)) / 100
    pitch_delta = max(-max_look_per_tick, min(max_look_per_tick, pitch_input)) / 100
    p["yaw"] = math.remainder(p["yaw"] - math.radians(yaw_delta), math.tau)
    p["pitch"] = max(-1.28, min(1.28, p["pitch"] - math.radians(pitch_delta)))
    if now - p["last_input"] > 5:
        p.pop("primary_down", None)
        p.update(forward=0, side=0, turn=0)
    if p["side"]:
        p.update(strafe_axes=(p["forward"], p["side"]), strafe_tick=now)
    p["yaw"] = math.remainder(p["yaw"] - 0.10 * p["turn"], math.tau)
    was_grounded = p["y"] == 0
    previous_ground = p.get("ground")
    opponent = next((e for e in s["enemies"] if e["health"]), None) if s.get("campaign") else None
    path = (k.move(p, p["forward"], p["side"], opponent) if opponent else k.move(p, p["forward"], p["side"]))
    if path is None and (p["vy"] or now >= p.get("lift_tick", math.inf)):
        path = [movement_sample(p)] * 2
    advance_height(p)
    if not was_grounded and "takeoff" in p and "drop_pose" not in p:
        contact = JUMP_PREP + JUMP_FLIGHT
        remaining = ticks_until_ground(p) if p["y"] > 0 else 0
        landing = now + remaining
        expected = p["jump_landing"][0] if "jump_landing" in p else p["takeoff"] + contact
        if landing != expected:
            # Keep the current pose, then reach the authored foot plant at
            # physical contact. Resume the original playback rate on landing.
            elapsed, duration = jump_sample(p, now)
            pose_age = min(contact - 0.01, JUMP_TICKS * elapsed / duration)
            stretch = remaining / (contact - pose_age) if remaining else 1.
            p["jump_landing"] = (landing, stretch)
    # Walking off a platform starts at the descending part of the jump.
    # Keep this visual clock separate from takeoff, attacks and physics.
    # A fighter can step off the next ledge while still playing the
    # previous landing. Give that fall its own clock on loss of support.
    stepped_off = was_grounded and p["y"] > 0.15 and p["vy"] < 0.
    if stepped_off or "lift_tick" in p:
        p.pop("drop_pose", None)
        p.pop("drop_landed", None)
    if (p["y"] > 0.15 and p["vy"] < 0 and "drop_pose" not in p
            and "lift_tick" not in p and ("takeoff" not in p or stepped_off)):
        # Match the airborne portion to this drop's height.
        remaining = ticks_until_ground(p)
        contact = JUMP_PREP + JUMP_FLIGHT
        span = min(remaining, JUMP_FLIGHT // 2 + 1)
        scale = remaining / span
        p["drop_pose"] = (now, round((contact - span) * scale * 50), round(JUMP_TICKS * scale * 50))
        # Carry the departing stride through the descent and foot plant.
        # Releasing or reversing a key in midair must not restart the legs.
        forward_speed = p["vx"] * math.sin(p["yaw"]) + p["vz"] * math.cos(p["yaw"])
        if abs(forward_speed) >= 2.5:
            p["drop_clip"] = "jump-run" if forward_speed > 0 else "jump-back"
        elif abs(forward_speed) > max(0.18, 0.5 * math.hypot(p["vx"], p["vz"])):
            # A walking departure carries a shorter stride into the plant.
            # Ignore the small forward component of a mostly sideways step.
            p["drop_clip"] = "jump-forward" if forward_speed > 0 else "jump-back"
        else:
            p["drop_clip"] = "jump"
    elif "drop_pose" in p:
        pose = p["drop_pose"]
        if len(pose) == 2:  # A checkpoint from the original tick-based clock.
            tick, offset = pose
            pose = p["drop_pose"] = (tick, offset * 50, JUMP_TICKS * 50)
        tick, offset, duration = pose
        contact = JUMP_PREP + JUMP_FLIGHT
        age_ms = (now - tick) * 50
        if p["y"] > 0 and previous_ground is not None and p["ground"] != previous_ground:
            # Keep the previous displayed phase, then cover the remaining
            # descent keys in the time available above the new support.
            remaining = ticks_until_ground(p)
            prior_plant = round((contact * duration / JUMP_TICKS - offset) / 50)
            if now - tick + remaining != prior_plant:
                previous_phase = (age_ms - 50 + offset) / duration
                span = contact / JUMP_TICKS - previous_phase
                if span > 0:
                    duration = round((remaining + 1) * 50 / span)
                    offset = round(previous_phase * duration) - age_ms + 50
                    p["drop_pose"] = (tick, offset, duration)
        elif p["y"] == 0 and not p.get("drop_landed"):
            # The original serial keeps both animation layers on this fall
            # while the landing plays out at the authored rate.
            p["drop_pose"] = (tick, contact * 50 - age_ms, JUMP_TICKS * 50)
            p["drop_landed"] = True
        elif p["y"] == 0 and (now - tick) * 50 + offset >= duration:
            p.pop("drop_pose")
    # Keep the impact compression, then let a moving fighter plant the next
    # foot with the normal stride. The saber has its own action clock.
    if (("takeoff" in p or "drop_pose" in p) and p["y"] == 0
            and "lift_tick" not in p and (p["side"] or p["forward"])
            and math.hypot(p["vx"], p["vz"]) >= 0.45 * RUN_SPEED):
        plant = None
        if "drop_pose" in p and p.get("drop_landed"):
            tick, offset, _ = p["drop_pose"]
            plant = tick + JUMP_PREP + JUMP_FLIGHT - offset // 50
        elif "takeoff" in p and "drop_pose" not in p:
            plant = (p["jump_landing"][0] if "jump_landing" in p
                     else p["takeoff"] + JUMP_PREP + JUMP_FLIGHT)
        if plant is not None and now - plant >= 4:
            p.pop("drop_pose", None)
            p.pop("takeoff", None)
            p.pop("jump_landing", None)
            p.pop("jump_clip", None)
            if p["clip"].startswith("jump"):
                finish(p, now)
    if "drop_pose" not in p:
        p.pop("drop_clip", None)
    if "drop_pose" not in p or p["y"] > 0:
        p.pop("drop_landed", None)
    if now >= p.get("lift_tick", math.inf):
        p.pop("lift_tick")
        p.update(vy=4.4, y=0.001)
    # Jump is a movement action; it must not lock out a mid-air saber attack.
    if "jump" in taps and p["y"] > 0 and p["vy"] < 0 and p["clip"] != "stagger":
        p["jump_until"] = now + JUMP_BUFFER_TICKS
    if now > p.get("jump_until", math.inf):
        p.pop("jump_until")
    if (
        ("jump" in taps or "jump_until" in p)
        and p["y"] == 0
        and "lift_tick" not in p
        and p["clip"] != "stagger"
    ):
        jump = "jump"
        if p["forward"] > 0:
            jump = "jump-run" if math.hypot(p["vx"], p["vz"]) >= 0.45 * RUN_SPEED else "jump-forward"
        elif p["forward"] < 0:
            jump = "jump-back"
        p.pop("drop_pose", None)
        p.pop("drop_clip", None)
        p.pop("drop_landed", None)
        p.pop("jump_landing", None)
        p.pop("jump_until", None)
        p.update(lift_tick=now + JUMP_PREP, takeoff=now, jump_clip=jump)
        taps = [b for b in taps if b != "jump"]
        if (not p["duration"] or p["clip"].startswith("jump")) and "attack" not in taps:
            start(p, jump, JUMP_TICKS, now)
    if p["clip"].startswith("jump") and any(
        b in ("attack", "guard", "switch") for b in taps
    ):
        p["duration"] = 0
    current = p["clip"]
    if current in CUTS and p.get("queued") == "guard":
        # Older checkpoints stored block and attack in the same input slot.
        p.pop("queued")
        p["cut_guard"] = True
    if current.startswith("ready-") and current[6:] in CUTS:
        if new_primary_press:
            p.pop("held_preparation", None)
        if ("guard" in taps and p["energy"] >= 8) or "switch" in taps:
            taps = [button for button in taps if button in ("guard", "switch")]
            start(p, "idle", 0, now)
        elif p.get("held_preparation") and not p.get("primary_down"):
            # The wrist has started preparing an automatic repeat. The
            # damaging cut is still unpublished, so release can stop it.
            finish(p, now)
            taps = [button for button in taps if button != "attack"]
        else:
            dest = current[6:]
            redirect = (
                follow_axes is not None
                and now <= p.get("steer_until", -1)
                # Age includes the last published ready pose. Its closing
                # tick still consumes movement before committing a strike.
                and p["age"] <= p["duration"]
            )
            desired = dest
            if redirect:
                desired = (directional_cut(k, p, cut_targets(s, p), *follow_axes) if any(follow_axes)
                           else RETURN_CUT.get(p.get("last_cut"), dest))
            if desired != dest:
                # Turn from the current blade sector; the original deadline
                # stays fixed so fresh input cannot prolong recovery forever.
                origin = p["ready_origin"]
                fraction = p["age"] / p["duration"]
                repeat_side = dest == p.get("last_cut") and dest in ("cut-left", "cut-right")
                if repeat_side:
                    # The repeated lateral cut starts by winding the wrist
                    # back from its finishing guard. Ease that rotation at
                    # both ends when sampling a mid-windup direction change.
                    t = fraction
                    fraction = t ** 3 * (10 - 15 * t + 6 * t ** 2)
                sector = (
                    origin + sector_delta(origin, QUADRANTS[dest][0]) * fraction
                ) % 8
                # Within the first ready sample the wrist still occupies its finishing guard.
                if repeat_side and p.get("primary_down") and desired == RETURN_CUT[dest] and abs(sector_delta(sector, QUADRANTS[desired][0])) < 1.:
                    prepared_attack(p, desired, now)
                else:
                    prepare_cut(p, sector, desired, now, p["steer_until"])
            elif p["age"] >= p["duration"]:
                prepared_attack(p, dest, now)
            taps.clear()
        current = p["clip"]
    can_follow = current in CUTS and p["age"] >= math.ceil(p["duration"] * 0.72)
    automatic_link = False
    if current in CUTS and p.get("stride_swing") == "return" and not new_primary_press:
        # Reserve an early follow-up for a fresh click. A repeated held
        # sample can link on the release window only while primary is down.
        taps = [button for button in taps if button != "attack"]
        if p.get("primary_down") and can_follow and not taps:
            automatic_link = p.get("queued") is None
            taps.append("attack")
            follow_axes = (p["forward"], p["side"])
    # A prepared diagonal is already published when the last steering tick
    # passes. Buffer a reverse-strike press for the next legal link even if
    # primary comes up before the usual attack buffer opens.
    early_reverse = p.get("linked_cut", p["duration"] == 8) and (
        (current in ("up-left", "down-left") and last_attack_axes == (0, 1))
        or (current in ("up-right", "down-right") and last_attack_axes == (0, -1))
    )
    fresh_stride_press = p.get("stride_swing") in ("opening", "return") and new_primary_press
    if (
        current in CUTS
        and (early_reverse or fresh_stride_press or p["age"] >= math.ceil(p["duration"] * 0.35))
        and "attack" in taps
        and p.get("queued") in (None, "attack")
    ):
        p["queued"] = "attack"
    drawing = current == "idle" and p["duration"] > 0
    finishing_strike = current in CUTS or current == "fire"
    if (drawing or finishing_strike) and p["age"] >= p["duration"]:
        # A switch on the final tick still supersedes the outgoing attack.
        # Keep later inputs so the new weapon can pick up its own click.
        for index in reversed(range(len(taps))):
            if taps[index] == "switch" or (drawing and taps[index] == "guard"):
                p.pop("queued", None)
                p.pop("queued_cut_axes", None)
                taps = taps[index:]
                break
    # A held press can change direction before a block or hit reaction ends.
    # An isolated tap still carries its click direction through recovery.
    steering = follow_axes if current in CUTS or drawing else last_attack_axes
    if p.get("queued") == "attack" and steering is not None:
        p["queued_cut_axes"] = steering
    counter = p.get("riposte_until", -1) >= now
    parry = p.get("parry_pose") if current == "guard" and counter else None
    if current == "guard" and counter:
        # Contact resolves after controls. Honor the press from that exact
        # contact tick on the next update, after publishing the parry pose.
        if (previous_guard_press and parry and p.get("queued") not in ("switch", "guard")
                and not any(button in ("attack", "guard", "switch") for button in taps)
                and previous_guard_press[0] == parry[0] == now - 1):
            cut_axes = previous_guard_press[1:]
            taps.append("attack")
        elif last_attack_axes is not None:
            cut_axes = last_attack_axes
    impact_sector = p.get("rebound_sector")
    wall_return = WALL_RETURN.get(p.get("rebound_pose"))
    scrape_follow = SCRAPE_RETURN.get(p.get("rebound_pose"))
    requested = None
    if p["style"] == 0 and ("attack" in taps or p.get("queued") == "attack"):
        forward, side = (
            p.get("queued_cut_axes") or cut_axes or (p["forward"], p["side"])
        )
        follow_until = p.get("follow_until", -1)
        recovery = p.get("recovery_pose")
        if current in ("idle", "walk") and recovery and follow_until >= recovery[1]:
            # A fresh press can pick up the blade while the arm is still
            # returning. Use the published recovery clock, including on resume.
            follow_until = max(follow_until, recovery[1] + recovery[2] - 1)
        following = follow_until >= now and p.get("last_cut") in RETURN_CUT
        natural_return = RETURN_CUT[p["last_cut"]] if following else None
        # A scrape carries its contact serial through the unlock. An ordinary
        # recovery starts on the idle serial. Honor the contact side only while
        # that earlier pose is still playing and the new press is neutral.
        if (current in ("idle", "walk") and recovery and not (forward or side)
                and recovery[1] < p["serial"] and now < recovery[1] + recovery[2]
                and recovery[0] in SCRAPE_RETURN):
            natural_return = scrape_follow = SCRAPE_RETURN[recovery[0]]
            impact_sector = QUADRANTS[natural_return][0]
        if current == "stagger":
            # A wall, clash or parry leaves the wrist at a known guard.
            # Legacy parry checkpoints can carry only the presentation cue.
            natural_return = CONTACT_RETURN.get(p.get("rebound_sector"))
            if natural_return is None:
                natural_return = PARRY_RETURN.get(p.get("rebound_pose"))
        if not (forward or side) and natural_return is None and release_axes is not None:
            forward, side = release_axes
        if parry:
            # The incoming side supplies the start quadrant of a neutral
            # riposte. Directional input still chooses the player's cut.
            natural_return = PARRY_COUNTER.get(parry[1], natural_return)
        requested = (
            natural_return
            if natural_return and not (forward or side)
            else directional_cut(k, p, cut_targets(s, p), forward, side)
        )
    if (can_follow and p["style"] == 0 and p["energy"] >= 8
            and ("guard" in taps or p.get("cut_guard"))
            and "switch" not in taps and p.get("queued") != "switch"):
        # The damaging arc has finished. Give an explicit block the same
        # opening as the next cut, even if held primary already buffered one.
        p["queued"] = "guard"
        p["duration"] = 0
    chained = (
        can_follow and requested is not None
        and p.get("queued") in (None, "attack")
        and not ("guard" in taps and p["energy"] >= 8)
        and "switch" not in taps
    )
    if chained and QUADRANTS[current][1] != QUADRANTS[requested][0]:
        prepare_cut(p, QUADRANTS[current][1], requested, now)
        if automatic_link and p["clip"].startswith("ready-"):
            p["held_preparation"] = True
        p.pop("queued", None)
        p.pop("queued_cut_axes", None)
        taps.clear()
        chained = False
    if chained or (counter and p["clip"] == "guard" and "attack" in taps):
        p["duration"] = 0
    if p["duration"] and p["clip"].startswith("jump") and "jump_landing" in p:
        elapsed, duration = jump_sample(p, now)
        p["age"] = elapsed * JUMP_TICKS // duration
    if p["duration"] and p["age"] >= p["duration"]:
        finish(p, now)
    if p["duration"]:
        for button in taps:
            if current in CUTS and button == "guard":
                # Reserve the block until the chain window opens. Keep the
                # attack direction in case the block still lacks energy then.
                if p.get("queued") == "switch":
                    p.pop("queued")
                p["cut_guard"] = True
                continue
            if button == "switch":
                p.pop("cut_guard", None)
            if button in ("switch", "guard") or (
                button == "attack"
                and p["duration"] - p["age"] <= 3
                and not p.get("queued")
            ):
                p["queued"] = button
                if button == "attack":
                    p["queued_cut_axes"] = steering
                else:
                    p.pop("queued_cut_axes", None)
    else:
        queued = p.pop("queued", None)
        p.pop("queued_cut_axes", None)
        if queued:
            taps.insert(0, queued)
        for b in taps:
            if b == "switch":
                p.pop("secondary_since", None)
                p.pop("released_charge", None)
                p["style"] = 1 - p["style"]
                # The new grip takes over when the switch actually executes.
                p.pop("damage_pose", None)
                p["charge"] = 0
                start(p, "idle", 3, now)
                p.pop("follow_until", None)
                p.pop("riposte_until", None)
                after_switch = p.pop("switch_attack_axes", None)
                if after_switch is not None:
                    p["queued"] = "attack"
                    p["queued_cut_axes"] = after_switch
            elif b == "guard" and p["style"] == 0 and p["energy"] >= 8:
                p["energy"] -= 8
                start(p, "guard", PLAYER_GUARD_TICKS, now)
                incoming = (enemy for enemy in cut_targets(s, p)
                            if enemy["health"] and enemy["style"] == 0
                            and enemy["clip"] in GUARD_STANCE
                            and distance(p, enemy) <= 2. and faces(p, enemy) and faces(enemy, p))
                striker = min(incoming, key=lambda enemy: (distance(p, enemy), enemy["slot"]), default=None)
                if striker:
                    p["guard_stance"] = GUARD_STANCE[striker["clip"]]
            elif b == "guard" and p["style"] == 1:
                p["charge"] = now or 1
            elif b == "attack" and p["style"] == 1:
                levels = min(5, max(1, (now - p["charge"]) // 4)) if p["charge"] else 0
                p.pop("secondary_since", None)
                shoot(s, p, k, p.pop("released_charge", levels))
                p["charge"] = 0
            elif b == "attack":
                clip = requested
                if impact_sector is not None and not counter:
                    prepare_cut(p, impact_sector, clip, now)
                    if wall_return == p["clip"] and not p.get("short_preset"):
                        p["wall_return"] = True
                    if scrape_follow == p["clip"] and p.get("short_preset") not in SHORT_RETURN_REACH:
                        p["scrape_return"] = True
                    break
                if counter and forward > 0 and p["y"] == 0:
                    # Forward-only impulse, resolved by the regular movement and wall slide.
                    p["vx"] = 7.2 * math.sin(p["yaw"])
                    p["vz"] = 7.2 * math.cos(p["yaw"])
                    clip = "up-right" if side >= 0 else "up-left"
                ticks = 6 if counter else LINK_TICKS if following else OPEN_TICKS
                speed = lateral_speed(p)
                carrying = not following and side * speed > 0.7
                stride = p.get("stride_swing")
                # Key reversals can publish a neutral sample while the fighter
                # still has lateral momentum. Use the opening's release window.
                coasting = abs(speed) > 0.7 and now - p.get("strafe_tick", -10) <= 2
                reversing = (
                    chained and clip == RETURN_CUT[current]
                    and (stride == "opening" or (stride == "return" and (p["side"] or coasting)))
                )
                previous_hits = p["landed"] if chained else []
                recovery = p.get("recovery_pose")
                moving_restart = (
                    following and not counter and side * speed > 0.7
                    and ((clip == "cut-left" and side < 0) or (clip == "cut-right" and side > 0))
                    and p["y"] == 0. and not p.get("short_preset")
                    and recovery and recovery[0] == "recover-cut-right" and recovery[1] == p["serial"]
                    and now < recovery[1] + recovery[2]
                )
                attack(
                    p,
                    clip,
                    ticks,
                    now,
                    counter=counter,
                    linked=following and not counter,
                    lead=int(not counter and (chained or carrying)),
                )
                if moving_restart:
                    p["moving_backhand_restart" if clip == "cut-left" else "moving_forehand_restart"] = True
                elif carrying and not counter and clip in ("cut-left", "cut-right"):
                    p["stride_swing"] = "opening"
                elif reversing:
                    p["stride_swing"] = "return"
                elif chained and current == "cut-left" and clip == "cut-right" and not p.get("short_preset"):
                    p["backhand_forehand"] = True
                if previous_hits:
                    p["overlap_from_cut"] = previous_hits
            if p["duration"]:
                break
        if not p["duration"] and "takeoff" in p:
            elapsed, duration = jump_sample(p, now)
            jump_age = elapsed * JUMP_TICKS // duration
            if jump_age < JUMP_TICKS:
                # An overlapping cut can finish after touchdown. Resume the
                # remaining landing frames on the original jump timeline.
                start(p, p.get("jump_clip", "jump"), JUMP_TICKS, p["takeoff"])
                p["age"] = jump_age
            else:
                p.pop("takeoff")
                p.pop("jump_landing", None)
                p.pop("jump_clip", None)
        if not p["duration"]:
            p["clip"] = "walk" if math.hypot(p["vx"], p["vz"]) > 0.18 else "idle"
    if p.get("queued") != "switch":
        p.pop("switch_attack_axes", None)
    if p["clip"] == "guard" and guard_attack is not None:
        p["guard_press"] = [now, *guard_attack]
    p["age"] += 1
    if not round_over and now % 4 == 0:
        p["energy"] = min(100, p["energy"] + 1)
    # This interval still resolves the final sweep. Once it is published,
    # the arm can start lifting into the queued block for the next interval.
    if (p["clip"] in CUTS and p.get("cut_guard") and p["energy"] >= 8
            and p["age"] == math.ceil(p["duration"] * 0.72)):
        p["guard_lift_tick"] = now
    return path


def faces(actor, target):
    dx, dz = target["x"] - actor["x"], target["z"] - actor["z"]
    return dx * math.sin(actor["yaw"]) + dz * math.cos(
        actor["yaw"]
    ) >= 0.3 * math.hypot(dx, dz)


def move_recoil(actor, dx, dz, nav):
    if nav and actor["slot"] in versus.SLOTS and actor.get("saber_recoil"):
        nav.slide(actor, dx, dz, player_clearance=True)
    elif nav:
        nav.slide(actor, dx, dz)
    else:
        actor["x"] += dx
        actor["z"] += dz


def push(actor, attacker, amount, nav, *, struck_pose=None, saber_hit_tick=None, blade_velocity=None):
    # Determine direction at contact, then displace the actor from its current position.
    struck = struck_pose if struck_pose is not None else actor
    dx, dz = struck["x"] - attacker["x"], struck["z"] - attacker["z"]
    length = math.hypot(dx, dz)
    if length < 1e-6:
        dx, dz = math.sin(attacker["yaw"]), math.cos(attacker["yaw"])
    else:
        dx, dz = dx / length, dz / length
    if blade_velocity:
        # Carry the body along the cut while keeping the step away from the attacker.
        side = max(-1., min(1., (blade_velocity[0] * dz - blade_velocity[1] * dx) / 8.))
        dx, dz = dx + side * dz, dz - side * dx
        amount /= math.hypot(1., side)
    dx, dz = dx * amount, dz * amount
    if saber_hit_tick is not None:
        # Keep the target near the cutting edge while the flinch begins.
        # Store each impulse so simultaneous co-op blows keep their own direction.
        actor.setdefault("saber_recoil", []).append([saber_hit_tick, dx, dz])
        dx, dz = 0.20 * dx, 0.20 * dz
    move_recoil(actor, dx, dz, nav)


def advance_saber_recoil(actor, now, nav):
    remaining = []
    for tick, dx, dz in actor["saber_recoil"]:
        age = now - tick
        if age in (1, 2):
            amount = 0.48 if age == 1 else 0.32
            move_recoil(actor, dx * amount, dz * amount, nav)
        if age < 2:
            remaining.append([tick, dx, dz])
    if remaining:
        actor["saber_recoil"] = remaining
    else:
        del actor["saber_recoil"]


def compact_blade(actor, yaw, height, reach, tilt, *, edge_yaw=None):
    pitch = actor["pitch"]
    forward = reach * math.cos(pitch)
    hilt = (actor["x"] + forward * math.sin(yaw),
            actor["y"] + actor.get("ground", 0.) + height + reach * math.sin(pitch),
            actor["z"] + forward * math.cos(yaw))
    span = 0.99 * math.cos(pitch + tilt)
    if edge_yaw is None:
        edge_yaw = yaw
    return hilt, (hilt[0] + span * math.sin(edge_yaw), hilt[1] + 0.99 * math.sin(pitch + tilt),
                  hilt[2] + span * math.cos(edge_yaw))


def moving_backhand_blade(actor, phase):
    # Follow the higher grip of a backhand restarted from forehand recovery.
    if not 0.155 <= phase <= 0.75:
        return None
    u = phase - 0.40
    wrist = -0.07 + 3.0 * u * (1.0 - u)
    edge = 4.0 * u - u * u
    reach = 0.64 - 0.08 * u - 1.06 * u * u
    tilt = 0.02 + 10.0 * max(0.44 - phase, 0.) ** 2 + 2.4 * max(phase - 0.44, 0.) ** 2

    return aimed_recovery_blade(actor, reach * math.sin(wrist), 1.16, reach * math.cos(wrist), edge, tilt)


def aimed_recovery_blade(actor, x, y, z, edge, tilt):
    # The client aims the upper body around the fighter's right axis.
    # Both ends rotate around the same chest pivot, even late in a side cut.
    pitch = max(-1., min(1., actor["pitch"]))
    sin_pitch, cos_pitch = math.sin(pitch), math.cos(pitch)
    sin_yaw, cos_yaw = math.sin(actor["yaw"]), math.cos(actor["yaw"])
    chest = 1.30

    def world_point(x, y, z):
        forward = cos_pitch * z - sin_pitch * (y - chest)
        height = chest + cos_pitch * (y - chest) + sin_pitch * z
        return (actor["x"] + cos_yaw * x + sin_yaw * forward,
                actor["y"] + actor.get("ground", 0.) + height,
                actor["z"] - sin_yaw * x + cos_yaw * forward)

    span = 0.99 * math.cos(tilt)
    return (world_point(x, y, z),
            world_point(x + span * math.sin(edge), y + 0.99 * math.sin(tilt), z + span * math.cos(edge)))


def blade(actor, frame_fraction):
    """Return a hilt and tip at the same sub-frame time for both combatants."""
    if actor["clip"] not in CUTS:
        return None
    phase = (actor["age"] - 1 + frame_fraction) / (actor["duration"] or 9)
    linked_side = actor["slot"] in (1, 2, 31, 32) and actor.get("linked_cut", actor["duration"] == 8) and actor["clip"] in ("cut-left", "cut-right")
    stride = actor.get("stride_swing")
    if linked_side and actor["clip"] == "cut-right" and actor.get("moving_forehand_restart"):
        if not 0.22 <= phase <= 0.72:
            return None
        # On a repeated forehand the recovering wrist is already across the
        # chest. The raised tip rolls down before the hand pulls outwards.
        u = phase - 0.45
        return aimed_recovery_blade(actor, -0.38 - 0.47 * u - 0.96 * u * u,
                                    1.14 - 0.17 * u, 0.48 - 0.44 * u - 1.55 * u * u,
                                    -0.71 - 2.18 * u - 1.28 * u * u,
                                    9.0 * max(0.45 - phase, 0.) ** 2 + max(phase - 0.45, 0.) ** 2)
    wall_return = linked_side and (actor.get("wall_return") or (actor["clip"] == "cut-right" and actor.get("wall_forehand")))
    if linked_side and actor["clip"] == "cut-right" and actor.get("high_forehand"):
        # Steering from the left preparation lifts the elbow. The wrist
        # stays forward as the tip drops from above the defender's shoulder.
        if not 0.36 <= phase <= 0.78:
            return None
        u = (phase - 0.36) / 0.42
        turn = u * u * (3. - 2. * u)
        wrist = actor["yaw"] + 0.12 - 1.01 * turn
        edge = actor["yaw"] + 0.99 - 1.97 * turn
        return compact_blade(actor, wrist, 1.43 - 0.24 * u,
                             0.60 + 0.035 * math.sin(math.pi * u),
                             0.09 + 0.64 * (1. - u) ** 1.2, edge_yaw=edge)
    if wall_return and actor["clip"] == "cut-left":
        # The backhand opens beside the shoulder and extends through the
        # centerline. The emitter and tip follow different bearings.
        if not 0.25 <= phase <= 0.75:
            return None
        u = (phase - 0.25) / 0.50
        # The wrist stays at the outside guard for the first half of the
        # return, then reaches forward as the edge crosses the centerline.
        turn = u * u * (1.25 - 0.25 * u)
        wrist_yaw = actor["yaw"] - 0.75 + 1.16 * turn
        edge_yaw = actor["yaw"] - 1.30 + 2.22 * turn
        reach = 0.70 + 0.09 * math.sin(math.pi * u)
        tilt = 0.09 + 0.22 * math.sin(0.8 * math.pi * u)
        return compact_blade(actor, wrist_yaw, 1.17, reach, tilt, edge_yaw=edge_yaw)
    if linked_side and not stride and actor["clip"] == "cut-left" and not actor.get("scrape_return"):
        if not actor.get("short_preset"):
            if actor.get("moving_backhand_restart"):
                return moving_backhand_blade(actor, phase)
            # The outside guard keeps the grip near the left shoulder.
            # The tip overtakes the wrist as the hand sweeps across the chest.
            if not 0.295 <= phase <= 0.75:
                return None
            turn = max(0., min(1., (phase - 0.37) / 0.49))
            turn *= turn * (3. - 2. * turn)
            extension = 4. * turn * (1. - turn)
            wrist = actor["yaw"] - 1.14 + 1.80 * turn + 0.13 * extension
            edge = actor["yaw"] - 1.30 + 2.60 * turn
            height = 0.95 - 0.033 * extension
            reach = 0.63 - 0.13 * turn * turn + 0.036 * extension
            tilt = 0.12 + 0.10 * turn * turn - 0.185 * extension
            return compact_blade(actor, wrist, height, reach, tilt, edge_yaw=edge)
        # The backhand carries across the body later in both camera views.
        # After the center crossing, ease out the delay so the outer edge
        # resolves by tick six, when a held attack can link to the next cut.
        finish = max(0., min(1., (phase - 0.64) / (0.75 - 0.64)))
        phase -= 0.075 - 0.045 * finish * finish * (3. - 2. * finish)
    start_yaw, end_yaw, top, bottom = SWEEPS[CUTS.index(actor["clip"])]
    start_phase, end_phase = 0.22, 0.72
    raised_return = stride == "return" and actor["clip"] == "cut-right" and actor.get(
        "low_redirect", actor.get("diagonal_right_return")
    )
    direct_right_return = (
        linked_side and stride == "return" and actor["clip"] == "cut-right"
        and not raised_return and not actor.get("short_preset")
    )
    compact_right_return = (
        linked_side and stride == "return" and actor["clip"] == "cut-right"
        and not raised_return and actor.get("short_preset") in SHORT_RETURN_REACH
    )
    if stride:
        start_phase, end_phase, start_yaw, end_yaw = STRIDE_SWEEPS[stride][actor["clip"]]
        jawa = actor.get("short_preset") == "jawa"
        full_height = not actor.get("short_rig") and not actor.get("short_preset")
        if (full_height and stride == "opening" and actor["clip"] == "cut-left"
                and actor["duration"] in (OPEN_TICKS, 10) and actor["slot"] in (1, 2, 31, 32)):
            if not start_phase <= phase <= end_phase:
                return None
            # In the running backhand the elbow stays forward while the blade
            # crosses the aim line. The grip draws inward at the far guard.
            u = (phase - start_phase) / (end_phase - start_phase)
            wrist = actor["yaw"] - 0.74 + 1.16 * u
            edge = actor["yaw"] - 1.02 + 1.82 * u
            return compact_blade(actor, wrist, 1.19 - 0.08 * u * u,
                                 0.65 - 0.07 * u ** 3,
                                 0.05 - 0.12 * u + 0.15 * u ** 3, edge_yaw=edge)
        if (linked_side and stride == "opening" and actor["clip"] == "cut-left"
                and (jawa or full_height) and not wall_return and not actor.get("scrape_return")):
            if not start_phase <= phase <= end_phase:
                return None
            # The prepared repeat settles in the outside guard, then the tip
            # overtakes the hand. The full-height rig dips the wrist as the
            # elbow extends, reaching farthest around the middle of the cut.
            u = (phase - start_phase) / (end_phase - start_phase)
            turn = (u * u / 0.52 if u < 0.26 else u - 0.13) / 0.87
            middle = 4. * u * (1. - u)
            if full_height:
                return compact_blade(actor, actor["yaw"] - 0.56 + 1.05 * turn - 0.06 * middle,
                                     1.19 - 0.04 * u - 0.075 * middle, 0.57 - 0.025 * u + 0.052 * middle,
                                     0.29 - 0.12 * u - 0.09 * middle,
                                     edge_yaw=actor["yaw"] - 0.50 + 1.44 * turn - 0.10 * middle)
            return compact_blade(actor, actor["yaw"] - 0.69 + 1.15 * turn,
                                 0.64 - 0.028 * middle, 0.409 + 0.030 * middle,
                                 0.27 - 0.10 * u - 0.09 * middle,
                                 edge_yaw=actor["yaw"] - 0.65 + 1.50 * turn)
        if (linked_side and stride == "opening" and actor["clip"] == "cut-right"
                and full_height and not wall_return and not actor.get("scrape_return")
                and not actor.get("overhead_forehand")):
            # The prepared forehand starts with the wrist already across the
            # chest. The edge turns inward only after the outward pickup.
            if not 0.36 <= phase <= end_phase:
                return None
            u = (phase - 0.36) / (end_phase - 0.36)
            turn = u * u * (2.4 - 1.4 * u)
            middle = 4. * u * (1. - u)
            return compact_blade(actor, actor["yaw"] - 0.21 - 0.84 * turn,
                                 1.17 - 0.055 * u - 0.035 * middle, 0.62,
                                 0.25 * (1. - u) ** 2 + 0.035 * u * u,
                                 edge_yaw=actor["yaw"] + 0.27 - 1.45 * turn)
        if (stride == "opening" and actor["clip"] == "cut-right"
                and actor.get("short_preset") == "jawa" and actor["duration"] in (OPEN_TICKS, 10)):
            if not start_phase <= phase <= end_phase:
                return None
            # The grip passes the centerline before the edge. The Jawa's
            # shoulder stays low as the striding forehand levels out.
            u = (phase - start_phase) / (end_phase - start_phase)
            wrist = actor["yaw"] + 0.12 - 1.12 * u
            edge = actor["yaw"] + 0.69 - 1.80 * u
            return compact_blade(actor, wrist, 0.65 - 0.04 * u * u,
                                 0.405 + 0.035 * (1. - (1. - u) ** 3),
                                 0.16 * (1. - u) ** 2 - 0.015 * u, edge_yaw=edge)
        if (stride == "opening" and actor["clip"] == "cut-right" and not actor.get("short_preset")
                and actor["duration"] in (OPEN_TICKS, 10)):
            # On the running forehand the tip first travels outward into
            # guard. Start the damaging sweep when the edge turns inward.
            if not 0.36 <= phase <= end_phase:
                return None
            u = (phase - 0.36) / (end_phase - 0.36)
            turn = u * u * (2.55 - 1.55 * u)
            wrist = actor["yaw"] + 0.02 - 0.83 * turn
            edge = actor["yaw"] + 0.85 - 1.77 * turn
            extension = 4. * u * (1. - u)
            return compact_blade(actor, wrist, 1.19 - 0.09 * turn,
                                 0.56 + 0.05 * turn + 0.05 * extension,
                                 0.25 * (1. - u) ** 2, edge_yaw=edge)
        # Redirecting through the low diagonal brings the wrist forward
        # before the right return begins. The direct return starts wider.
        if raised_return:
            start_yaw, end_yaw = -0.32, 0.90
        top = bottom = 1.
    if not start_phase <= phase <= end_phase:
        return None
    t = (phase - start_phase) / (end_phase - start_phase)
    if linked_side and actor.get("overhead_forehand") and not (wall_return or actor.get("scrape_return")):
        # From the low overhead recovery the wrist is already forward of
        # the chest. The edge starts further outside and overtakes the hand.
        carry = max(0., min(1., (phase - 0.32) / 0.54))
        carry *= carry * (3. - 2. * carry)
        wrist = actor["yaw"] + 0.12 - 1.21 * carry
        edge = actor["yaw"] + 0.99 - 2.24 * carry
        return compact_blade(actor, wrist, 1.03 - 0.09 * carry, 0.59 + 0.035 * carry,
                             0.20 - 0.14 * carry, edge_yaw=edge)
    if linked_side and actor.get("backhand_forehand"):
        # Reverse from the backhand's outside grip. The tip crosses the
        # aim line as the wrist dips and draws back toward the left guard.
        turn = max(0., min(1., (phase - 0.27) / 0.54))
        turn *= turn * (3. - 2. * turn)
        center = 4. * turn * (1. - turn)
        wrist = actor["yaw"] + 0.44 - 1.62 * turn
        edge = actor["yaw"] + 0.87 - 2.22 * turn
        return compact_blade(actor, wrist, 0.96 - 0.04 * turn - 0.03 * center,
                             0.565 + 0.065 * turn, 0.12 - 0.20 * center, edge_yaw=edge)
    if wall_return:
        # The wrist leaves a square wall hit in front of the shoulder.
        # Rotate the blade about that moving grip through the return.
        ease = t * t * (2. - t)
        wrist_yaw = actor["yaw"] + 0.14 - 1.12 * ease
        edge_yaw = actor["yaw"] + 1.02 - 2.30 * ease
        return compact_blade(actor, wrist_yaw, 1.15, 0.59, 0.17 * (1. - ease), edge_yaw=edge_yaw)
    if actor.get("scrape_return") and linked_side:
        # After a shallow scrape the wrist starts near the centerline with
        # the blade raised. It never rewinds to the full outside guard.
        backhand = actor["clip"] == "cut-left"
        if phase < (0.34 if backhand else 0.43):
            return None
        ease = t * t * (3. - 2. * t)
        # The backhand starts across the wrist and passes through center;
        # the forehand travels outward from the same raised recovery.
        bearing = -0.65 + 1.38 * ease if backhand else -0.15 - 0.90 * ease
        yaw = actor["yaw"] + bearing
        reach = 0.48 + 0.20 * math.sin(math.pi * t)
        return compact_blade(actor, yaw, 1., reach, 0.68 * (1. - ease))
    if (linked_side and stride == "return" and actor["clip"] == "cut-left"
            and actor.get("short_preset") == "jawa" and not actor.get("low_redirect")):
        # Across the strafe reversal the short wrist stays low and forward.
        # The edge overtakes the wrist as the arm opens into the outside guard.
        turn = t * (0.80 + 0.20 * t)
        middle = 4. * turn * (1. - turn)
        wrist = actor["yaw"] - 1.22 + 1.69 * turn
        edge = actor["yaw"] - 1.30 + 2.16 * turn
        return compact_blade(actor, wrist, 0.65 - 0.059 * middle - 0.024 * turn,
                             0.435 + 0.020 * middle - 0.015 * turn,
                             0.055 - 0.14 * middle + 0.065 * turn, edge_yaw=edge)
    if (linked_side and stride == "return" and actor["clip"] == "cut-left"
            and not actor.get("short_preset") and not actor.get("low_redirect")):
        # The striding backhand opens at shoulder height. The tip turns
        # faster than the wrist, and dips just below it through center.
        turn = max(0., min(1., (phase - 0.30) / 0.54))
        turn *= turn * (3. - 2. * turn)
        turn += 0.16 * turn * (1. - turn)
        middle = 4. * turn * (1. - turn)
        wrist = actor["yaw"] - 1.06 + 1.65 * turn
        edge = actor["yaw"] - 1.25 + 2.40 * turn
        return compact_blade(actor, wrist, 1.105, 0.62 + 0.035 * middle - 0.095 * turn * turn,
                             0.06 - 0.13 * middle + 0.11 * turn * turn, edge_yaw=edge)
    # The wrist comes out of the diagonal with the tip above the hand.
    # Level the blade through the return while the hand stays on its aim line.
    lift = 0.50 * (1. - t * t * (3. - 2. * t)) if raised_return else 0.
    if direct_right_return and not actor.get("short_rig"):
        # The wrist leads the edge on the striding forehand. The arm
        # extends through center before folding into the opposite guard.
        t -= 0.15 * t * (1. - t)
        middle = 4. * t * (1. - t)
        wrist = actor["yaw"] + 0.51 - 1.42 * t - 0.14 * middle
        turn = t * (0.42 + 0.58 * t * (3. - 2. * t))
        edge = actor["yaw"] + 1.02 - 2.10 * turn
        return compact_blade(actor, wrist, 1.115 + 0.025 * middle,
                             0.54 + 0.07 * t + 0.09 * middle,
                             0.16 * (1. - t) ** 2 - 0.055 * middle, edge_yaw=edge)
    if direct_right_return:
        start_yaw = -0.77
        t = t * t * (1.6 - 0.6 * t)
    elif stride:
        # A moving opening spends longer at the side guard. Its direct return
        # is already in motion. Shift the mid-sweep timing while keeping both
        # ends of the damaging arc at their original time and position.
        phase_offset = -0.06 if stride == "opening" else 0.05
        if compact_right_return:
            phase_offset = 0.02 if actor["short_preset"] == "ewok" else 0.
        t += phase_offset * 4 * t * (1 - t) / (end_phase - start_phase)
    elif linked_side:
        # The player's linked lateral cut carries its outgoing guard before
        # accelerating across the body. Keep both active-window boundaries.
        t *= 0.15 + 0.85 * t
    bearing = -start_yaw - (end_yaw - start_yaw) * t
    yaw = actor["yaw"] + bearing
    pitch = actor["pitch"]
    if compact_right_return:
        # The striding wrist drops at center and lifts into the outer guard.
        side = math.sin(bearing)
        outer = side * side
        height, reach = SHORT_RETURN_REACH[actor["short_preset"]]
        if actor["short_preset"] == "jawa":
            # The moving Jawa forehand enters high on the right. Its wrist
            # and blade pitch drop together as the edge crosses to the left.
            return compact_blade(actor, yaw, height + 0.11 + 0.08 * side + 0.045 * outer,
                                 reach, 0.18 + 0.28 * side + 0.18 * outer)
        return compact_blade(actor, yaw, height + 0.06 * outer, reach, -0.08 + 0.19 * outer)
    if linked_side and not stride and (reach := SHORT_RETURN_REACH.get(actor.get("short_preset"))):
        # The compact wrists dip through center and lift at the outer guard.
        # Both directions visit the same two guards in reverse order.
        side_phase = t if actor["clip"] == "cut-right" else 1. - t
        bearing = 0.94 - 2.22 * side_phase
        yaw = actor["yaw"] + bearing
        outer = math.sin(bearing) ** 2
        height, extension = reach
        return compact_blade(actor, yaw, height + 0.05 * outer, extension, -0.07 + 0.28 * outer)
    if actor["clip"] == "overhead" and (profile := SHORT_OVERHEAD.get(actor.get("short_preset"))):
        # The compact rigs extend their wrists while rolling the blade down.
        # Apply aim pitch at hand height, including when the fighter jumps.
        high, low, near, extended, angle = profile
        reach = near + (extended - near) * t
        height = high + (low - high) * t
        return compact_blade(actor, yaw, height, reach, angle + (-0.44 - angle) * t)
    if actor["clip"] == "overhead" and actor["slot"] in versus.SLOTS:
        # The humanoid wrist extends above the chest, then draws back as
        # the blade rolls through level. The grip stays left of the aim line.
        descent = min(1., t / 0.80)
        descent *= descent * (3. - 2. * descent)
        height = 1.22 - 0.53 * descent
        reach = 0.77 - 0.28 * descent
        grip_yaw = yaw - math.atan2(OVERHEAD_GRIP_OFFSET, reach)
        return compact_blade(actor, grip_yaw, height, math.hypot(reach, OVERHEAD_GRIP_OFFSET),
                             0.65 - 1.08 * descent, edge_yaw=yaw)
    y = actor["y"] + actor.get("ground", 0.0) + top + (bottom - top) * t

    def point(distance):
        horizontal = distance * math.cos(pitch)
        return (
            actor["x"] + horizontal * math.sin(yaw),
            y + distance * math.sin(pitch),
            actor["z"] + horizontal * math.cos(yaw),
        )

    if stride:
        reach = 1.55
        if direct_right_return:
            # The SWG emitter is about 56 cm out on this cut, with 99 cm
            # of luminous blade beyond it. Keep the outer tip envelope.
            return point(reach - 0.99), point(reach)
        if raised_return:
            hilt = point(0.48)
            blade_pitch = min(math.pi / 2, pitch + lift)
            length = reach - 0.48
            horizontal = length * math.cos(blade_pitch)
            return hilt, (hilt[0] + horizontal * math.sin(yaw),
                          hilt[1] + length * math.sin(blade_pitch),
                          hilt[2] + horizontal * math.cos(yaw))
        if actor["clip"] == "cut-left" and actor.get("low_redirect"):
            # The retargeted backhand starts forward of the wide side guard.
            # Bound only its outer reach, preserving the time it crosses center.
            lateral = math.sin(actor["yaw"] - yaw) * math.cos(pitch)
            if reach * lateral > 1.05:
                reach = 1.05 / lateral
        return point(0.48), point(reach)
    return point(0.18), point(1.65)


def blade_contact(a, b):
    # Closest points on two finite 3D segments, including parallel overlap.
    (p, q), (r, s) = a, b
    u = tuple(y - x for x, y in zip(p, q))
    v = tuple(y - x for x, y in zip(r, s))
    w = tuple(x - y for x, y in zip(p, r))

    def dot(x, y):
        return sum(i * j for i, j in zip(x, y))

    def unit(t):
        return min(1.0, max(0.0, t))

    uu, uv, vv, uw, vw = dot(u, u), dot(u, v), dot(v, v), dot(u, w), dot(v, w)
    det = uu * vv - uv * uv
    along = unit((uv * vw - vv * uw) / det) if det > 1e-8 else 0.0
    other = unit((uv * along + vw) / vv)
    along = unit((uv * other - uw) / uu)
    left = tuple(x + along * d for x, d in zip(p, u))
    right = tuple(x + other * d for x, d in zip(r, v))
    if math.dist(left, right) <= 0.095:
        return [(x + y) * 0.5 for x, y in zip(left, right)]


def contact_traces(actor, now):
    event = actor.get("clash")
    if not event:
        return []
    tick, x, y, z = event
    age = now - tick
    hit = actor.get("contact_kind") in ("hit", "saber-hit", "bolt-hit")
    if age < 0 or age >= (3 if hit else 5):
        return []
    # Reconstruct short ballistic streaks from the resolved world-space point.
    # Tick and slot give every observer the same fan without advancing the RNG.
    heading = (tick * 0.73 + actor["slot"] * 1.63) % math.tau
    traces = []
    end = (age + 1) * DT
    start = end - 0.9 * DT
    for i in range(3 if hit else 6):
        angle = heading + i * 2.4
        speed = (1.1 + 0.42 * (i % 3)) * (0.75 if hit else 1.4)
        vx, vz = math.cos(angle) * speed, math.sin(angle) * speed
        vy = (0.65 + 0.55 * (i % 4)) * (0.8 if hit else 1.3)
        traces.append([
            x + vx * start, y + vy * start - 4.9 * start * start, z + vz * start,
            x + vx * end, y + vy * end - 4.9 * end * end, z + vz * end,
        ])
    return traces


def contact_side(fighter, x, z):
    lateral = (x - fighter["x"]) * math.cos(fighter["yaw"]) - (
        z - fighter["z"]
    ) * math.sin(fighter["yaw"])
    if fighter["clip"] == "overhead" and fighter["slot"] in versus.SLOTS and not fighter.get("short_preset"):
        # The humanoid vertical stroke is centered on the grip line.
        lateral += OVERHEAD_GRIP_OFFSET
    if abs(lateral) < 0.10:
        return "top"
    return "left" if lateral > 0 else "right"


def timed_parry(defender, now, x, z, contact_pose=None):
    pose = "parry-" + contact_side(contact_pose or defender, x, z)
    remaining = max(1, defender["duration"] - defender["age"])
    defender["parry_pose"] = [now, pose, remaining]
    defender["riposte_until"] = now + 7


# Upright melee radius, crown height, and rifle aim height in metres.
# Preset identity comes from the realm's selected costume for this seat.
SHORT_HIT_VOLUMES = {"jawa": (0.30, 1.05, 0.66), "ewok": (0.40, 1.35, 0.83)}
# Equipped overhead poses: high/low emitter height, initial/extended
# forward reach (metres), and initial blade pitch (radians).
SHORT_OVERHEAD = {"ewok": (0.60, 0.43, 0.38, 0.48, 0.55),
                  "jawa": (0.71, 0.44, 0.28, 0.45, 0.76)}
# Wrist height and extension at the center of an alternating held cut.
SHORT_RETURN_REACH = {"ewok": (0.56, 0.54), "jawa": (0.58, 0.43)}
# Local retail incapacitation clips span 15 and 22 frames at 30 Hz.
SHORT_FALL_MS = {"ewok": 500, "jawa": 733}
OVERHEAD_GRIP_OFFSET = 0.15
HUMANOID_HIT_VOLUME = (0.45, 1.88, 1.05)


def hit_volume(target):
    return SHORT_HIT_VOLUMES.get(target.get("short_preset"), HUMANOID_HIT_VOLUME)


def saber_body_contact(hilt, tip, target, *, core_radius=0., nav=None):
    """Find the finite blade's contact with the target's current melee volume."""
    dx, dy, dz = tip[0] - hilt[0], tip[1] - hilt[1], tip[2] - hilt[2]
    x, z = target["x"] - hilt[0], target["z"] - hilt[2]
    y = hilt[1] - target["y"] - target.get("ground", 0.)
    radius, crown, _ = hit_volume(target)
    # An idle humanoid duelist presents the broad side of the shoulders
    # across the aim line, with a shallower chest front to back.
    resting_duelist = (
        target["slot"] in versus.SLOTS and target["style"] == 0 and target["clip"] == "idle"
        and not target.get("short_preset") and target["y"] == 0.
        and math.hypot(target["vx"], target["vz"]) < 0.1
    )
    if resting_duelist:
        sine, cosine = math.sin(target["yaw"]), math.cos(target["yaw"])

        width, depth, shoulder = 0.32, 0.24, 1.51

        def in_stance(x, z):
            return ((cosine * x - sine * z) / width, (sine * x + cosine * z) / depth)

        x, z = in_stance(x, z)
        axis_x, axis_z = in_stance(dx, dz)
        radius = 1.
    else:
        axis_x, axis_z = dx, dz
    radius_sq = radius * radius
    horizontal = axis_x * axis_x + axis_z * axis_z
    entry, leave = -math.inf, math.inf
    if horizontal:
        cross = x * axis_z - z * axis_x
        discriminant = radius_sq * horizontal - cross * cross
        if discriminant < 0.:
            if not resting_duelist or core_radius <= 0.:
                return None
            # The side of a finite blade can touch the torso while its
            # centre line still misses. Find the ellipse's supporting
            # point facing the shaft, in metres in the defender's stance.
            hx, hz = -x * width, -z * depth
            sx, sz = axis_x * width, axis_z * depth
            length = math.hypot(sx, sz)
            nx, nz = -sz / length, sx / length
            distance = nx * hx + nz * hz
            if distance < 0.:
                nx, nz, distance = -nx, -nz, -distance
            support = math.hypot(width * nx, depth * nz)
            if distance - support > core_radius:
                return None
            wx, wz = width**2 * nx / support, depth**2 * nz / support
            t = ((wx - hx) * sx + (wz - hz) * sz) / (length * length)
            if not (0. <= t <= 1. and .1 <= y + t * dy <= shoulder):
                return None
            point = (target["x"] + cosine * wx + sine * wz,
                     hilt[1] + t * dy, target["z"] - sine * wx + cosine * wz)
            axis_point = (hilt[0] + t * dx, point[1], hilt[2] + t * dz)
            if nav and nav.blade_wall(target.get("cell"), axis_point, point):
                return None
            return point
        center = x * axis_x + z * axis_z
        half = math.sqrt(discriminant)
        entry, leave = (center - half) / horizontal, (center + half) / horizontal
    elif x * x + z * z > radius_sq:
        return None
    if dy:
        low, high = sorted(((0.1 - y) / dy, (crown - y) / dy))
        entry, leave = max(entry, low), min(leave, high)
    elif not 0.1 <= y <= crown:
        return None
    if max(0., entry) > min(1., leave):
        return None
    if resting_duelist:
        # The hood narrows above the shoulders. A half ellipsoid shares the
        # torso's cross section and tangent at the shoulder line.
        above_entry = y + dy * max(0., entry) > shoulder
        above_leave = y + dy * min(1., leave) > shoulder
        if above_entry or above_leave:
            height = (y - shoulder) / (crown - shoulder)
            rise = dy / (crown - shoulder)
            a = horizontal + rise * rise
            b = height * rise - x * axis_x - z * axis_z
            c = x * x + z * z + height * height - 1.
            disc = b * b - a * c
            if disc < 0. or (a == 0. and c > 0.):
                return None
            if a:
                root = math.sqrt(disc)
                if above_entry:
                    entry = max(entry, (-b - root) / a)
                if above_leave:
                    leave = min(leave, (-b + root) / a)
                if max(0., entry) > min(1., leave):
                    return None
    # If the hilt is inside, prefer the exposed exit when the blade reaches it.
    t = leave if entry < 0. and leave <= 1. else max(0., entry)
    return hilt[0] + t * dx, hilt[1] + t * dy, hilt[2] + t * dz


def melee(p, enemies, now, nav=None, paths=None, look_starts=None):
    if p["clip"] not in CUTS:
        return
    # Two tips moving in opposite directions can cross between body-hit samples.
    # Include a margin beyond melee range for movement during this tick.
    intervals = 8 if p["clip"] in ("cut-left", "cut-right") else 4
    if any(e["health"] and e["style"] == 0 and e["clip"] in CUTS and distance(p, e) <= 4.5
           for e in enemies):
        intervals = 16
    overlap = p.get("overlap_from_cut", [])
    previous_grip = previous_blade = None
    for sample in range(intervals + 1):
        fraction = sample / intervals
        attacker = sweep_pose(p, paths, fraction, look_starts)
        segment = blade(attacker, fraction)
        if not segment:
            continue
        hilt, tip = segment
        # Trace from the fighter too: at touching distance even the hilt may
        # have crossed the plane during a single simulation tick.
        root = (attacker["x"], hilt[1], attacker["z"])
        wall = nav.blade_wall(attacker.get("cell"), root, hilt, previous=previous_grip) if nav else None
        targets = () if wall else enemies
        if nav and not wall:
            wall = nav.blade_wall(attacker.get("cell"), hilt, tip, previous=previous_blade)
        incoming_blade = previous_blade
        previous_grip, previous_blade = (root, hilt), segment
        if wall:
            tip = wall[0]
            segment = hilt, tip
        for e in targets:
            if e["slot"] in p["landed"] or not e["health"]:
                continue
            defender = sweep_pose(e, paths, fraction, look_starts)
            if distance(attacker, defender) > 3.4:
                if e["slot"] in overlap:
                    overlap.remove(e["slot"])
                continue
            other = blade(defender, fraction) if e["style"] == 0 and hilt != tip else None
            if other:
                contact = blade_contact(segment, other)
                if contact and nav:
                    # The floor route may be open beneath a panel. Clip the
                    # opposing blade before accepting its side of the crossing.
                    grip, end = other
                    cell = defender.get("cell")
                    if nav.blade_wall(cell, (defender["x"], grip[1], defender["z"]), grip):
                        contact = None
                    else:
                        stop = nav.blade_wall(cell, grip, end)
                        if stop:
                            contact = blade_contact(segment, (grip, stop[0])) if grip != stop[0] else None
                        # Even two exposed tips within the clash radius can be
                        # on opposite faces of thin scenery.
                        if contact and (nav.blade_wall(cell, grip, contact)
                                        or nav.blade_wall(attacker.get("cell"), hilt, contact)):
                            contact = None
                if contact and (not nav or nav.clear(attacker, defender)):
                    for fighter, pose, role in ((p, attacker, "rebound"), (e, defender, "clash")):
                        side = contact_side(pose, contact[0], contact[2])
                        start(fighter, "stagger", 4, now)
                        fighter["rebound_pose"] = role + "-" + side
                        fighter["rebound_sector"] = CONTACT_SECTORS[side]
                        fighter["follow_until"] = -1
                    e["clash"] = [now, *contact]
                    e["contact_kind"] = "clash"
                    e["clash_source"] = p["slot"]
                    return
            contact = saber_body_contact(hilt, tip, defender, core_radius=0. if wall else SABER_CORE_RADIUS, nav=nav)
            if contact is None:
                if e["slot"] in overlap:
                    overlap.remove(e["slot"])
                continue
            # A direct reversal may start inside the body the outgoing blade
            # just struck. Require separation before a second body contact.
            if e["slot"] in overlap:
                continue
            if nav and not nav.clear(attacker, defender):
                continue
            p["landed"].append(e["slot"])
            if e["clip"] == "guard" and faces(defender, attacker):
                e["clash"] = [now, *contact]
                e["contact_kind"] = "saber-guard"
                e["clash_source"] = p["slot"]
                if e["age"] <= 4:
                    # A timed block turns the defender's blade into the incoming
                    # cut. Its visual recovery can be interrupted by a riposte.
                    _, x, _, z = e["clash"]
                    timed_parry(e, now, x, z, defender)
                    side = contact_side(attacker, x, z)
                    start(p, "stagger", 7, now)
                    p["rebound_pose"] = "blocked-" + side
                    p["rebound_sector"] = CONTACT_SECTORS[side]
                    p["follow_until"] = -1
                    push(p, defender, 0.20, nav, struck_pose=attacker)
                    return
                continue
            e["clash"] = [now, *contact]
            e["contact_kind"] = "saber-hit"
            e["saber_source"] = p["slot"]
            e["saber_contact_fraction"] = fraction
            velocity = None
            # Track the same point along the untrimmed blade across two
            # samples, including when contact starts at the active boundary.
            neighbor = incoming_blade
            dt = -DT / intervals
            if neighbor is None and sample < intervals:
                ahead = (sample + 1) / intervals
                neighbor = blade(sweep_pose(p, paths, ahead, look_starts), ahead)
                dt = -dt
            sampled_recoil = neighbor is not None
            basis = previous_blade
            if neighbor is None and sample == intervals:
                # A cut can first become active exactly at the tick boundary.
                # Take its outgoing authored tangent at this root pose. The
                # previous root sample includes the measured step and turn.
                basis = blade(sweep_pose(p, paths, 1. - 1. / intervals, look_starts), 1.)
                neighbor = blade(dict(attacker, age=attacker["age"] + 1), 1. / intervals)
                dt = DT / intervals
            if neighbor and basis:
                grip, end = previous_blade
                shaft = tuple(b - a for a, b in zip(grip, end))
                span_sq = sum(v * v for v in shaft)
                # A side graze reports a point on the clothing. Follow the
                # nearest shaft point when computing its recoil velocity.
                along = sum((c - a) * v for c, a, v in zip(contact, grip, shaft))
                u = max(0., min(1., along / span_sq)) if span_sq else 0.
                velocity = tuple(((1. - u) * (neighbor[0][i] - basis[0][i])
                                  + u * (neighbor[1][i] - basis[1][i])) / dt for i in range(3))
            e["saber_velocity"] = velocity if velocity and max(map(abs, velocity)) <= 128. else None
            damage = p.get("strike_damage", 32 if p["slot"] in (1, 2, 31, 32) else 12)
            planted = (e["style"] == 2 and (
                (e["clip"] == "overhead" and 4 <= e["age"] < 7)
                or (e["clip"] == "staff-sweep" and 6 <= e["age"] < 9)
            ))
            if e.get("duel_rank") and faces(defender, attacker) and damage < RIPOSTE_DAMAGE:
                # Keep the first clean opening. Repeated frontal cuts give the opponent
                # time to set their feet instead of renewing the stagger indefinitely.
                pressured = now <= e.get("brace_until", -1)
                e["brace_until"] = now + (13 if e["duel_rank"] == 1 else 22)
                if pressured or duel_braced(e, now):
                    hurt(e, max(1, damage // (6 if pressured else 3 if e["duel_rank"] >= 7 else 2)), now)
                    continue
            hurt(e, damage, now)
            # Once the feet plant, an ordinary cut can trade with the blow.
            # A kill or a timed riposte still stops it immediately.
            if planted and e["health"] and damage < RIPOSTE_DAMAGE:
                continue
            if e["health"]:
                start(e, "stagger", 4, now, carry_turn=e["style"] in (0, 2, 3))
                e["follow_until"] = -1
            # A player landing a cut carries the defender with the moving
            # blade, including against another player in a versus round.
            recoil_tick = now if p["slot"] in versus.SLOTS or e["slot"] not in versus.SLOTS else None
            horizontal = (velocity[0], velocity[2]) if recoil_tick is not None and sampled_recoil and velocity else None
            push(e, attacker, 0.18, nav, struck_pose=defender, saber_hit_tick=recoil_tick, blade_velocity=horizontal)
        if wall:
            point, incidence = wall
            side = contact_side(attacker, point[0], point[2])
            # A shallow scrape runs out along the surface. A square contact
            # stops the cut and knocks the wrist back before the next input.
            glancing = incidence < 0.45
            start(p, "stagger", 3 if glancing else 5, now)
            p["rebound_sector"] = CONTACT_SECTORS[side]
            if glancing:
                p["rebound_pose"] = "recover-" + {"top": "overhead", "right": "cut-right", "left": "cut-left"}[side]
            else:
                p["rebound_pose"] = "wall-recoil-" + side
            p["follow_until"] = -1
            return


def bolt_body_entry(origin, direction, length, actor):
    """First point on this bolt segment inside the upright body capsule."""
    x = origin[0] - actor["x"]
    y = origin[1] - actor["y"] - actor.get("ground", 0.)
    z = origin[2] - actor["z"]
    dx, dy, dz = direction
    radius = 0.38
    low, high = 0.32, 1.45
    if profile := SHORT_HIT_VOLUMES.get(actor.get("short_preset")):
        radius = min(radius, profile[0])
        low, high = radius, profile[1] - radius
    # Reject distant bodies before solving the cylinder and rounded caps.
    if (abs(x) > radius + abs(dx) * length or abs(z) > radius + abs(dz) * length
            or y < low - radius - abs(dy) * length or y > high + radius + abs(dy) * length):
        return None
    radial = x*x + z*z - radius*radius
    if radial + (y - min(high, max(low, y)))**2 <= 0.:
        return 0.

    def entry(speed_sq, projection, offset):
        disc = projection*projection - speed_sq*offset
        if speed_sq <= 0. or projection >= 0. or disc < 0.:
            return None
        # Rationalized smaller root remains accurate near the entry surface.
        t = offset / (-projection + math.sqrt(disc))
        return t if 0. <= t <= length else None

    horizontal = dx*dx + dz*dz
    projection = x*dx + z*dz
    side = entry(horizontal, projection, radial)
    nearest = side if side is not None and low <= y + dy*side <= high else None
    for cap in (low, high):
        delta = y - cap
        t = entry(horizontal + dy*dy, projection + delta*dy, radial + delta*delta)
        if t is not None and (nearest is None or t < nearest):
            nearest = t
    return nearest


def projectiles(s, nav=None, players=()):
    trails = []
    surviving = []
    for b in s["bolts"]:
        origin = b["pos"]
        direction = b["dir"]
        length = min(b.get("speed", 18.0) * DT, b.get("remaining", math.inf))
        end = [a + d * length for a, d in zip(origin, direction)]
        nearest = None
        best = length + 1.0
        wall = length + 1.0
        if nav:
            cell = b.get("cell")
            if cell is None:
                spot = nav.locate(origin[0], origin[2], cell, b.get("ground", 0.))
                cell = spot[0] if spot else None
            shell = nav.blade_wall(cell, origin, end)
            if shell:
                end = list(shell[0])
                wall = min(length, math.dist(origin, end))
            # Search for closer floor and tabletop hits only along exposed flight.
            travel = min(length, wall)
            samples = max(1, math.ceil(travel / (18.0 * DT / 17)))
            for j in range(1, samples + 1):
                t = travel * j / samples
                x, y, z = (a + d * t for a, d in zip(origin, direction))
                surface = nav.locate(x, z, b.get("cell"), b.get("ground", 0.0))
                if nav.platforms and not nav.furniture_bins and surface:
                    contact = nav.tabletop_crossing(origin, direction, travel*(j-1)/samples, t, surface[0])
                    if contact is not None:
                        wall = contact
                        end = [a + d*wall for a, d in zip(origin, direction)]
                        break
                if not surface or y < surface[1]:
                    # The first blocked sample can be over 5 cm past a jamb.
                    # Resolve the last clear point before comparing body hits.
                    clear, blocked = travel * (j - 1) / samples, t
                    cell, ground = b.get("cell"), b.get("ground", 0.0)
                    for _ in range(10):
                        mid = (clear + blocked) * 0.5
                        mx, my, mz = (a + d * mid for a, d in zip(origin, direction))
                        spot = nav.locate(mx, mz, cell, ground)
                        if spot and my >= spot[1]:
                            clear = mid
                            cell, ground = spot
                        else:
                            blocked = mid
                    wall = clear
                    # On a confirmed floor impact, the render mesh can sit
                    # below the walkable surface. Keep the sampled floor
                    # segment for decal placement. Damage still stops at wall.
                    end = [x, y, z] if surface else [a + d * wall for a, d in zip(origin, direction)]
                    break
                b["cell"], b["ground"] = surface
        targets = versus.opponents(s["versus"], b["owner"], players) if s.get("versus") else (
            players if b.get("hostile") else s["enemies"])
        for e in targets:
            if not e["health"]:
                continue
            t = bolt_body_entry(origin, direction, length, e)
            if t is not None and t < min(best, wall):
                nearest, best = e, t
        if nearest is not None:
            end = [a + d * best for a, d in zip(origin, direction)]
            guarding = ((s.get("versus") or b.get("hostile") or nearest.get("duel_rank")) and nearest["style"] == 0 and nearest["clip"] == "guard"
                        and math.sin(nearest["yaw"]) * direction[0] + math.cos(nearest["yaw"]) * direction[2] < -0.45)
            if guarding:
                nearest["clash"] = [s["clock"], *end]
                nearest["contact_kind"] = "guard"
                if nearest["age"] <= 4:
                    # A fresh guard sends the shot back along its incoming path.
                    # The bolt switches sides and can miss a moving shooter.
                    timed_parry(nearest, s["clock"], end[0], end[2])
                    returned = dict(b, pos=end, dir=[-d for d in direction], hostile=bool(nearest.get("duel_rank")), reflected=True, life=15, owner=nearest["slot"])
                    if "remaining" in returned:
                        returned["remaining"] = BRYAR_RANGE
                        returned["life"] = math.ceil(BRYAR_RANGE / (returned["speed"] * DT))
                    if nav:
                        surface = nav.locate(end[0], end[2], nearest.get("cell"), nearest.get("floor_ground", nearest.get("ground", 0.)))
                        if surface:
                            returned["cell"], returned["ground"] = surface
                    surviving.append(returned)
                else:
                    nearest["bolt_brace_tick"] = s["clock"]
            else:
                nearest["clash"] = [s["clock"], *end]
                nearest["contact_kind"] = "bolt-hit"
                nearest["bolt_direction"] = direction
                interrupt_rifle = b.get("reflected") and nearest["style"] == 4 and nearest["clip"] in ("aim", "fire")
                # An undeflected bolt jolts the chest without breaking the
                # player's ready grip or delaying the next swing.
                ready_saber = (b.get("hostile") and nearest["style"] == 0
                               and ((nearest["clip"] in ("idle", "walk") and not nearest["duration"])
                                    or nearest["clip"].startswith("jump")))
                damage = b["damage"]
                if duel_braced(nearest, s["clock"]) and faces(nearest, {"x": origin[0], "z": origin[2]}):
                    damage = max(1, damage // (3 if nearest["duel_rank"] >= 7 else 2))
                hurt(nearest, damage, s["clock"], "saber-hit" if ready_saber else "stagger")
                if interrupt_rifle and b["damage"] > 0 and nearest["health"]:
                    # Break the rifle stance on impact. Keep the original
                    # recovery deadline even if the second round is still loaded.
                    end_age = nearest["duration"]
                    if nearest["clip"] == "fire" and "aim" in nearest:
                        end_age = VOLLEY_GAP_TICKS + VOLLEY_RECOVERY_TICKS
                    nearest.pop("aim", None)
                    # pursue advances once later this tick. The first six
                    # snapshots show the existing hit pose before ready.
                    start(nearest, "idle", max(7, end_age - nearest["age"]), s["clock"])
                    nearest["rifle_interrupted"] = True
                if (nearest["health"] and nearest["style"] in (0, 2, 3) and nearest.get("recover_facing")
                        and nearest["clip"] in ("idle", "walk") and b["damage"] > 0):
                    # The turning pose would otherwise mask the hit. Let the
                    # fighter flinch and carry its planted step into recovery.
                    start(nearest, "stagger", 3, s["clock"], carry_turn=True)
        elif (
            wall > length
            and b.get("ground", 0.0) < end[1] < b.get("ground", 0.0) + 3.8
            and b["life"] > 1
        ):
            if "remaining" in b:
                b["remaining"] -= length
            b.update(pos=end, life=b["life"] - 1)
            surviving.append(b)
        trails.append(origin + end)
    s["bolts"] = surviving
    return trails


def advance_melee(e, players, nav, advance, fx, fz):
    for p in players:
        dx, dz = p["x"] - e["x"], p["z"] - e["z"]
        along = dx * fx + dz * fz
        across = abs(dx * fz - dz * fx)
        # The heavy axe reaches the defender before the two bodies meet.
        # Keep the planted feet behind the descending head of the axe.
        stop = 1.20 if e["style"] == 3 and e.get("staff_target") == p["slot"] and across <= 0.52 else 0.64
        if along > 0 and across < stop:
            clearance = along - math.sqrt(stop ** 2 - across ** 2)
            advance = min(advance, max(0.0, clearance))
    if nav:
        nav.slide(e, fx * advance, fz * advance)
    else:
        e["x"] += fx * advance
        e["z"] += fz * advance


def staff_attack(s, e, players, nav):
    """Resolve a committed staff or axe attack in its original facing."""
    sweeping = e["clip"] == "staff-sweep"
    age = e["age"]
    fx, fz = math.sin(e["yaw"]), math.cos(e["yaw"])
    # Older checkpoints can contain an axe blow that already dealt damage.
    strike_age = e.get("staff_impact_age", STAFF_IMPACT_AGE[e["clip"]])
    stride_frame = age - (strike_age - len(STAFF_LUNGE_TRAVEL) + 1)
    if not sweeping and 0 <= stride_frame < len(STAFF_LUNGE_TRAVEL):
        advance = e.get("staff_stride", 0.22) * STAFF_LUNGE_TRAVEL[stride_frame]
        # Stop at the first capsule in the line of travel. Someone standing
        # beside or behind the raider should not freeze its forward footwork.
        advance_melee(e, players, nav, advance, fx, fz)
    # The heavy overhead crosses an extended guard on its way down. Keep
    # testing the block until body contact so a late guard can still catch it.
    guard_lead = 1 if sweeping else 2 if e["style"] == 3 else 0
    intercept = strike_age - guard_lead <= age < strike_age
    if not intercept and age != strike_age:
        return
    for p in sorted(players, key=lambda target: (distance(e, target), target["slot"])):
        dx, dz = p["x"] - e["x"], p["z"] - e["z"]
        forward, lateral = dx * fx + dz * fz, abs(dx * fz - dz * fx)
        reach = 1.60 if sweeping else 1.52
        if not sweeping and e.get("technique") in ("pike", "shock"):
            reach += 0.48
        if (forward < 0 or distance(e, p) > reach
                or lateral > (1.32 if sweeping else 0.52)
                or p["y"] > (0.52 if sweeping else 0.95)
                or (nav and not nav.clear(e, p))):
            continue
        now = s["clock"]
        gap = max(0.01, distance(e, p))
        x, z = p["x"] - 0.20 * dx / gap, p["z"] - 0.20 * dz / gap
        foot = p.get("ground", 0.) + p["y"]
        body_height = hit_volume(p)[1] / HUMANOID_HIT_VOLUME[1]
        if p["clip"] == "guard" and faces(p, e):
            # Choose the reaction from the incoming strike at the body. The
            # blade intercepts it farther forward, before it reaches the torso.
            if p["age"] <= 4:
                timed_parry(p, now, x, z)
            reach = min(0.60, gap * 0.8)
            p["clash"] = [now, p["x"] - reach * dx / gap,
                          foot + body_height * (1.22 if sweeping else 1.45), p["z"] - reach * dz / gap]
            p["contact_kind"] = "guard"
            if p["age"] > 4 and e.get("technique") in ("breaker", "crusher"):
                push(p, e, 0.55, nav)
                start(p, "stagger", 5, now)
                p["rebound_pose"] = "staff-impact"
                # Consume this attack once, including the early interception sample.
                start(e, "idle", 6, now)
                return
            start(e, "stagger", 13, now)
            return
        if intercept:
            # The closest exposed target still gets the ordinary damage tick.
            return
        p["clash"] = [now, x, foot + body_height * (0.7 if sweeping else 1.1), z]
        p["contact_kind"] = "hit"
        damage = min(36, (24 if e["style"] == 3 else 13 if sweeping else 16) + s["wave"])
        hurt(p, damage + (5 if e.get("duel_rank") else 0), now, "staff-impact")
        if p["health"]:
            start(p, "stagger", 7 if e.get("technique") == "shock" else 3, now)
            p["rebound_pose"] = "staff-impact"
        push(p, e, 0.12 if sweeping else 0.20, nav)
        return


def staff_opening(enemies, target_slot, impact):
    # Only live, committed blows occupy an opening. A parry or kill during
    # anticipation lets a waiting raider step in on the next simulation tick.
    for ally in enemies:
        strike_age = (ally.get("staff_impact_age", STAFF_IMPACT_AGE[ally["clip"]])
                      if ally["clip"] in STAFF_IMPACT_AGE else None)
        if ally["health"] and ally.get("staff_target") == target_slot and strike_age is not None:
            if abs(impact - (ally["serial"] + strike_age)) < STAFF_IMPACT_SPACING:
                return False
    return True


def advance_duelist_cut(e, players, nav, paths):
    e["age"] += 1
    stride = e.get("riposte_step", 0.)
    if stride and 1 <= e["age"] <= 3:
        before = movement_sample(e)
        advance = stride * (0.25, 0.5, 0.25)[e["age"] - 1]
        advance_melee(e, players, nav, advance, math.sin(e["yaw"]), math.cos(e["yaw"]))
        paths[e["slot"]] = [before, movement_sample(e)]


RECOVERY_TURN = math.radians(18)  # per 50 ms simulation tick
LANDING_TURN = RECOVERY_TURN / 3


def recovery_turn_step(distance):
    # When the foot lands, the final three 50 ms steps can cover up to
    # 18, 12 and 6 degrees. Shorten each step for intermediate bearings.
    return min(distance, RECOVERY_TURN,
               (distance + RECOVERY_TURN) / 3,
               (distance + LANDING_TURN) / 2)


def pursue(s, e, players, nav=None, paths=None, advanced_cut=None, look_starts=None):
    if not e["health"] or not players:
        return
    now = s["clock"]
    if e.get("saber_recoil"):
        advance_saber_recoil(e, now, nav)
    p = min(players, key=lambda a: (distance(e, a), a["slot"]))
    parry = e.get("parry_pose")
    if (e["clip"] == "guard" and parry and e.get("riposte_until", -1) >= now
            and e.get("clash_source") and e.get("contact_kind") == "saber-guard"
            and e.get("clash", [None])[0] == parry[0]):
        # Another seat may have moved closer during the two-tick knockaway.
        source = next((fighter for fighter in players if fighter["slot"] == e.get("clash_source")), None)
        if source is None:
            e["riposte_until"] = -1
        else:
            p = source
    dx, dz = p["x"] - e["x"], p["z"] - e["z"]
    dist = math.hypot(dx, dz)
    rank = e.get("duel_rank", 0)
    technique = e.get("technique")
    arrival_yaw = e["yaw"]
    # Commit the facing at the beginning of a cut so its telegraph can be dodged.
    saber_rebound = e["style"] == 0 and e["clip"] == "stagger" and e.get("rebound_pose")
    # Plant the feet before opening on a flank. An outgoing cut keeps
    # its heading through its damaging window, then has the same pivot.
    incoming_cut = p["clip"] in CUTS and dist < 1.9 and now >= e.get("guard_ready", 0)
    releasing_guard = e["clip"] == "guard" and e["age"] + 1 >= e["duration"] and e.get("riposte_until", -1) < now
    if e["style"] == 0 and (dist <= 1.48 or incoming_cut or releasing_guard) and not e.get("recover_facing"):
        ready = e["clip"] in ("idle", "walk") and not e["duration"]
        ending_cut = e["clip"] in CUTS and e["age"] >= e["duration"] - (0 if advanced_cut == e["serial"] else 1)
        if ready or ending_cut or releasing_guard:
            target_yaw = math.atan2(dx, dz)
            if abs(math.remainder(target_yaw - e["yaw"], math.tau)) > RECOVERY_TURN:
                e["recover_facing"] = True
            elif ending_cut or releasing_guard:
                e["yaw"] = target_yaw
    if e["clip"] == "stagger" and e["style"] in (0, 2, 3):
        e["recover_facing"] = True
    if e.get("recover_facing"):
        # Keep the committed saber bearing throughout the published clash.
        # The final tick can begin the pivot into the next action.
        turn_age = e["duration"] - 1 if saber_rebound else min(2, e["duration"] - 1)
        if e["clip"] == "stagger" and e["age"] < turn_age:
            # A body hit can interrupt a planted step. Brake its existing
            # rotation while the struck shoulder reacts.
            rate = e.get("recovery_turn_rate", 0.)
            if rate:
                rate = math.copysign(max(0., abs(rate) - LANDING_TURN), rate)
                e["recovery_turn_rate"] = rate
                e["yaw"] = math.remainder(e["yaw"] + rate, math.tau)
        else:
            wanted = math.atan2(dx, dz)
            delta = math.remainder(wanted - e["yaw"], math.tau)
            desired = math.copysign(recovery_turn_step(abs(delta)), delta)
            # Carry the planted turn through a co-op target switch before
            # winding it back in the opposite direction.
            previous = e.get("recovery_turn_rate", 0.)
            turn = max(previous - LANDING_TURN, min(previous + LANDING_TURN, desired))
            aligned = abs(delta - turn) < 1e-9 and abs(turn) <= LANDING_TURN + 1e-9
            e["yaw"] = wanted if aligned else math.remainder(e["yaw"] + turn, math.tau)
            if aligned:
                del e["recover_facing"]
                e.pop("recovery_pose", None)
                e.pop("recovery_turn_rate", None)
            else:
                e["recovery_turn_rate"] = turn
    elif e["style"] == 0 and e["clip"] == "guard":
        # Track a visible opponent with the guard raised. A fighter crossing
        # behind the planted feet stays outside the blocking sector.
        if faces(e, p):
            delta = math.remainder(math.atan2(dx, dz) - e["yaw"], math.tau)
            e["yaw"] = math.remainder(e["yaw"] + max(-LANDING_TURN, min(delta, LANDING_TURN)), math.tau)
    # A struck gunner keeps the interrupted weapon bearing through the flinch.
    # The next raise already turns from that bearing toward the committed shot.
    elif not e.get("rifle_interrupted") and e["clip"] not in CUTS and e["clip"] not in ("staff-sweep", "aim", "fire", "stagger"):
        e["yaw"] = math.atan2(dx, dz)
    if e["style"] == 0 and e["clip"] in CUTS:
        if advanced_cut != e["serial"]:
            if paths is None:
                paths = {}
            advance_duelist_cut(e, players, nav, paths)
    else:
        e["age"] += 1
    if e["style"] == 0:
        if e["clip"] in CUTS:
            melee(e, players, now, nav, paths, look_starts)
        # Give the duelist two published ticks to show the knockaway before
        # starting its automatic counter. Player ripostes remain input-driven.
        if (
            e.get("riposte_until", -1) >= now
            and e["clip"] == "guard"
            and (not rank or dist <= 2.0)
            and (not parry or now - parry[0] >= 2)
        ):
            # Carry the blade down from the shoulder raised by the parry.
            counter = "cut-left"
            if parry:
                counter = "down-left" if parry[1] == "parry-left" else "down-right"
            start(e, counter, 9, now)
            if rank:
                e["strike_damage"] = 17 + rank if rank < 4 else 22 + rank
            # Commit a short approaching step at windup. A later sidestep can
            # evade the counter and a wall or another fighter can stop travel.
            e["riposte_step"] = min(0.45, max(0., dist - 1.15))
            e["riposte_until"] = -1
    ranged = e["style"] in (1, 4)
    if ranged and e["clip"] == "aim" and "aim_entry_yaw" in e:
        # Turn along the shortest arc while raising the weapon. Leave a
        # settled sight picture before releasing the already committed shot.
        entry = e["aim_entry_yaw"]
        heading = math.atan2(e["aim"][0], e["aim"][2])
        arc = math.remainder(heading - entry, math.tau)
        ticks = min(e["duration"] - 1, max(2, math.ceil(abs(arc) / math.radians(14))))
        t = min(1., e["age"] / ticks)
        e["yaw"] = math.remainder(entry + arc * t * t * (3. - 2. * t), math.tau)
    opening_shot = e["clip"] == "aim" and e["age"] >= e["duration"]
    gap_ticks = 3 if technique == "carbine" else VOLLEY_GAP_TICKS
    second_shot = e["clip"] == "fire" and e["age"] == gap_ticks and "aim" in e and (
        e["style"] == 4 or technique == "quickdraw")
    if ranged and (opening_shot or second_shot):
        # Both shots follow the sightline committed during the windup.
        direction = e["aim"]
        damage = 16 + rank + (rank // 2 if second_shot else 0) if rank else min(18, 8 + s["wave"])
        angles = (-0.16, 0., 0.16) if technique == "bowcaster" else (0.,)
        for angle in angles:
            x, y, z = direction
            trajectory = [x*math.cos(angle) + z*math.sin(angle), y, z*math.cos(angle) - x*math.sin(angle)]
            s["bolts"].append(dict(pos=[e["x"], e.get("ground", 0.) + 1.42, e["z"]],
                                   dir=trajectory, cell=e.get("cell"), ground=e.get("ground", 0.),
                                   damage=damage if not angle else max(1, damage // 2), life=15, hostile=True))
        if opening_shot:
            e["shots_left"] = {"bowcaster": 0, "suppressor": 2, "quickdraw": 1}.get(technique, int(e["style"] == 4))
        else:
            e["shots_left"] = max(0, e.get("shots_left", 1) - 1)
        finished_volley = not e["shots_left"]
        if finished_volley:
            del e["aim"]
        recoil_ticks = VOLLEY_RECOVERY_TICKS if second_shot else 12
        if rank and finished_volley:
            e["reload_until"] = now + max(8, 16 - rank // 2)
            if technique in ("bowcaster", "suppressor"):
                e["reload_until"] += 5
            recoil_ticks = 4
        start(e, "fire", recoil_ticks, now)
        return
    mission = encounter_for(s) if s.get("campaign") else {}
    pattern = mission.get("staff_exchange") if e["style"] in (2, 3) else None
    step = 0
    if e["duration"] and e["age"] >= e["duration"]:
        if pattern and e["clip"] in STAFF_IMPACT_AGE and "staff_step" in e:
            step = e["staff_step"] + 1
            if step >= len(pattern["cuts"]):
                e["staff_ready"] = now + pattern["recovery_ticks"]
                step = 0
        damage_pose = e.get("damage_pose") if e.get("recover_facing") else None
        finishing_hit = e["clip"] == "stagger" and damage_pose and damage_pose[0] >= e["serial"] and not e.get("rebound_pose")
        finish(e, now)
        if finishing_hit:
            tick, reaction = damage_pose
            e["recovery_pose"] = [reaction, tick, 6]
    if e["duration"]:
        if e["style"] in (2, 3) and e["clip"] in ("overhead", "staff-sweep"):
            staff_attack(s, e, players, nav)
        return
    if e.get("recover_facing"):
        remaining = math.remainder(math.atan2(dx, dz) - e["yaw"], math.tau)
        rate = e.get("recovery_turn_rate", 0.)
        side = "left" if remaining > 0. else "right"
        pose = e.get("recovery_pose")
        new_step = not pose or not pose[0].startswith(f"staff-turn-{side}-") or now >= pose[1] + pose[2]
        if (new_step and rate * remaining > 0. and (e["style"] == 0 or abs(rate) >= 2 * LANDING_TURN) - 1e-9
                and abs(remaining) >= math.radians(54) - 1e-9):
            arc = 180 if abs(remaining) > math.radians(120) else 90
            # Above 36 degrees, braking adds one tick to constant-speed travel.
            ticks = 1 + math.ceil(abs(remaining) / RECOVERY_TURN - 1e-9)
            e["recovery_pose"] = [f"staff-turn-{side}-{arc}", now, ticks]
        return
    # Decide once the previous action has finished. On its final tick a
    # duelist can now see the next incoming cut before committing to an attack.
    bolt_threat = (rank and e["style"] == 0 and now >= e.get("guard_ready", 0)
                   and incoming_bolt(s, e) and (not nav or nav.clear(e, p)))
    if e["style"] == 0 and ((incoming_cut and faces(e, p)) or bolt_threat):
        start(e, "guard", 7, now)
        if p["clip"] in GUARD_STANCE:
            e["guard_stance"] = GUARD_STANCE[p["clip"]]
        e["guard_ready"] = now + (max(10, 21 - rank) if rank else 28)
        return
    if ranged and rank and now < e.get("reload_until", 0):
        if 0.01 < dist < 5.5 and (not nav or nav.clear(e, p)):
            # Keep the sights on the fighter while giving ground between shots.
            stride = min(5.5 - dist, (2.5 + rank * 0.12) * DT)
            retreat_x, retreat_z = -dx * stride / dist, -dz * stride / dist
            if technique == "skirmisher":
                sign = 1 if e["reload_until"] % 2 else -1
                retreat_x, retreat_z = (retreat_x - sign*retreat_z)*0.71, (retreat_z + sign*retreat_x)*0.71
            if nav:
                nav.slide(e, retreat_x, retreat_z, avoid_shell=True)
            else:
                e["x"] += retreat_x
                e["z"] += retreat_z
            e["clip"] = "walk"
        return
    if ranged:
        muzzle = (e["x"], e.get("ground", 0.) + 1.42, e["z"])
        reach = 13. if e["style"] == 4 else 10.
        for target in sorted(players, key=lambda fighter: (distance(e, fighter), fighter["slot"])):
            if distance(e, target) > reach:
                break
            point = (target["x"], target.get("ground", 0.) + target["y"] + hit_volume(target)[2], target["z"])
            if nav and (nav.blade_wall(e.get("cell"), muzzle, point) or not nav.clear(e, target)):
                continue
            if technique == "carbine":
                # Lead the visible stride when raising the sights. Reversing after
                # the muzzle settles still dodges both shots.
                point = (point[0] + target["vx"] * 0.20, point[1], point[2] + target["vz"] * 0.20)
            direction = [end - start for start, end in zip(muzzle, point)]
            length = max(.01, math.hypot(*direction))
            e["aim"] = [component / length for component in direction]
            start(e, "aim", mission.get("aim_ticks", 15 if e["style"] == 4 else 11), now)
            e["aim_entry_yaw"] = e["yaw"] = arrival_yaw
            return
    if pattern and now < e.get("staff_ready", 0):
        return
    reach = (1.95 if rank else 1.48) if e["style"] == 0 else 2.50
    if technique in ("pike", "shock", "surge"):
        reach += 0.50
    if pattern and step == 0 and pattern["cuts"][0][0] == "staff-sweep":
        # A standing crosscut has no lunge. Close before committing to it.
        reach = 1.48
    if not ranged and dist <= reach and (not nav or nav.clear(e, p)):
        if e["style"] == 0:
            sequence = mission.get("saber_cuts", ("down-right", "cut-left", "overhead", "up-right"))
            index = e.get("cut_index", 0)
            start(e, sequence[index % len(sequence)], max(9, 13 - rank // 3), now)
            if rank:
                e["strike_damage"] = 17 + rank
                e["riposte_step"] = min(0.50, max(0., dist - 1.15))
                if technique == "surge":
                    e["riposte_step"] = min(0.95, max(0., dist - 1.15))
            e["cut_index"] = index + 1
        else:
            if pattern:
                attack_clip, duration = pattern["cuts"][step]
            else:
                sweep = dist <= 1.48 and e.get("last_staff") == "overhead"
                attack_clip = "staff-sweep" if sweep else "overhead"
            base_ticks = 24 if e["style"] == 3 else 19 if attack_clip == "staff-sweep" else 18
            if not pattern:
                duration = base_ticks
            ages = AXE_IMPACT_AGE if e["style"] == 3 else STAFF_IMPACT_AGE
            # Preserve the contact frame of the animation at each tempo.
            strike_age = round(duration * ages[attack_clip] / base_ticks)
            impact = now + strike_age
            if not staff_opening(s["enemies"], p["slot"], impact):
                if e["clip"] != "idle":
                    start(e, "idle", 0, now)
                return
            e["staff_impact_age"] = strike_age
            e["staff_target"] = p["slot"]
            e["low_overhead"] = e["style"] == 3 and attack_clip == "overhead" and p.get("short_rig", False)
            e["staff_stride"] = min(0.39, max(0.22, (dist - 1.35) / 3))
            start(e, attack_clip, duration, now)
            if pattern:
                e["staff_step"] = step
            e["last_staff"] = attack_clip
    else:
        speed = (2.6 if e["style"] == 0 else min(3.6, 2.85 + s["wave"] * 0.12)) * DT
        if rank and not ranged and p["style"] == 1 and dist > 2.5:
            speed = (5.4 + rank * 0.12) * DT
        if nav:
            avoid_shell = ranged and bool(nav.wall_bins)
            wx, wz = nav.waypoint(e, p, avoid_shell=avoid_shell)
            dx, dz = wx - e["x"], wz - e["z"]
            length = max(speed, math.hypot(dx, dz))
            dx, dz = dx / length, dz / length
            for ally in s["enemies"]:
                if ally is e or not ally["health"] or ally.get("cell") != e.get("cell"):
                    continue
                sx, sz = e["x"] - ally["x"], e["z"] - ally["z"]
                gap = math.hypot(sx, sz)
                if 0.001 < gap < 0.75:
                    weight = (0.75 - gap) / gap
                    dx += sx * weight
                    dz += sz * weight
            length = max(1.0, math.hypot(dx, dz))
            step_x, step_z = dx / length * speed, dz / length * speed
            before = (e["x"], e["z"])
            if not avoid_shell or not nav.shell_blocks_step(e, e["x"] + step_x, e["z"] + step_z):
                nav.slide(e, step_x, step_z, avoid_shell=avoid_shell)
            if avoid_shell and before == (e["x"], e["z"]):
                e["clip"] = "idle"
                return
            e["yaw"] = math.atan2(dx, dz)
        else:
            e["x"] += dx / max(0.001, dist) * speed
            e["z"] += dz / max(0.001, dist) * speed
        e["clip"] = "walk"


def step(state, seats, k):
    s = state or fresh()
    mode = s.get("versus")
    chapter = s.get("campaign")
    if chapter and "phase" not in s:
        s = career_start(chapter, s["career_seat"], previous=s)
    if mode and "phase" not in s:
        s = dict(fresh(), versus=mode, phase="waiting")
    if s["phase"] in ("defeat", "finished") and any(
        i["button"] == "restart" for seat in seats for i in seat["inputs"]
    ):
        old = s["clock"]
        s = career_start(chapter, s["career_seat"], previous=s) if chapter else fresh()
        s["clock"] = old
        if mode:
            s.update(versus=mode, phase="waiting")
    s["clock"] += 1
    if mode and s["phase"] == "waiting" and len(seats) == len(versus.TEAMS[mode]):
        s["phase"] = "dueling"
    active = []
    paths = {}
    look_starts = {}
    for seat in seats:
        n = seat["slot"]
        if str(n) not in s["players"]:
            x, z = k.navigation.deployment if k.navigation else (0., 0.)
            if mode:
                sx, sz, yaw = versus.spawn(mode, n, x, z)
                fighter = actor(n, sx, sz, 0)
                fighter["yaw"] = yaw
                if k.navigation and (spot := k.navigation.locate(sx, sz)):
                    fighter["cell"], fighter["ground"] = spot
                s["players"][str(n)] = fighter
            else:
                s["players"][str(n)] = actor(n, x + (-0.55 if n in (1,31) else 0.55), z - (1.1 if n >= 31 else 0.), 0)
        p = s["players"][str(n)]
        if chapter and n == s["career_seat"] and "discipline" in s:
            p.update(discipline=s["discipline"], training=s["training"])
        if k.navigation:
            k.navigation.recover_floor(p)
        p["short_rig"] = seat.get("short_rig", False)
        p["short_preset"] = seat.get("short_preset")
        active.append(p)
        if s["phase"] not in ("defeat", "waiting") or not p["health"]:
            bearing = (p["yaw"], p["pitch"])
            path = controls(s, p, seat, k)
            if bearing != (p["yaw"], p["pitch"]):
                look_starts[n] = bearing
            if path:
                paths[n] = path
    if chapter and s["enemies"]:
        s["enemies"][0].setdefault("duel_rank", chapter)  # Resume pre-balance checkpoints at their current health.
        s["enemies"][0].setdefault("technique", encounter_for(s)["technique"])
    trails = []
    if s["phase"] == "dueling":
        online = {p["slot"] for p in active}
        for p in s["players"].values():
            if p["health"] and p["slot"] not in online:
                hurt(p, p["health"], s["clock"])
        for p in active:
            if p["health"]:
                melee(p, versus.opponents(mode, p["slot"], active), s["clock"], k.navigation, paths, look_starts)
        trails = projectiles(s, k.navigation, active)
        versus.resolve(s, active)
    if s["phase"] == "intermission":
        if k.navigation:
            for p in active:
                if p["health"]:
                    melee(p, (), s["clock"], k.navigation, paths, look_starts)
        s["wait"] -= 1
        if s["wait"] <= 0:
            spawn_wave(s, k.navigation)
        else:
            trails = projectiles(s, k.navigation, active)
    if s["phase"] == "fighting":
        if s.get("arrivals") and s["clock"] >= s["next_arrival"]:
            encounter = ENCOUNTERS[(s["wave"] - 1) % len(ENCOUNTERS)]
            batch = 2 if encounter == "Pincer raid" else 1
            s["enemies"].extend(s["arrivals"][:batch])
            del s["arrivals"][:batch]
            interval = {"Pincer raid": 24, "Imperial assault": 8}.get(encounter, 12)
            s["next_arrival"] = s["clock"] + interval
        before = sum(e["health"] > 0 for e in s["enemies"])
        # Both weapons must cover the same tick when either fighter checks
        # for a crossing. Include the duelist's committed step in that sweep.
        live_players = [p for p in active if p["health"]]
        advanced_cuts = {}
        for e in s["enemies"]:
            if live_players and e["health"] and e["style"] == 0 and e["clip"] in CUTS:
                if k.navigation:
                    k.navigation.recover_floor(e)
                advance_duelist_cut(e, live_players, k.navigation, paths)
                advanced_cuts[e["slot"]] = e["serial"]
        for p in active:
            if p["health"]:
                melee(p, s["enemies"], s["clock"], k.navigation, paths, look_starts)
        trails = projectiles(s, k.navigation, active)
        for e in s["enemies"]:
            if k.navigation:
                k.navigation.recover_floor(e)
            if not (chapter and active and career_force(s,e,active[0],k.navigation)):
                pursue(s, e, [p for p in active if p["health"]], k.navigation, paths,
                       advanced_cuts.get(e["slot"]), look_starts)
        remaining = sum(e["health"] > 0 for e in s["enemies"])
        s["score"] += 100 * (before - remaining)
        if not any(p["health"] for p in active):
            s["phase"] = "defeat"
        elif not remaining and chapter:
            s.update(phase="finished", bolts=[])
        elif not remaining and not s.get("arrivals"):
            s.update(phase="intermission", wait=50, bolts=[])
            for p in s["players"].values():
                if not p["health"]:
                    start(p, "idle", 0, s["clock"])
                    # Match the 30 fps retail take for each rig. This pose is
                    # interruptible from the first tick of restored health.
                    ticks = {"ewok": 84, "jawa": 27}.get(p.get("short_preset"), 55)
                    p["recovery_pose"] = ["rise", s["clock"], ticks]
                p["health"] = min(100, p["health"] + 35)
    if mode:
        for fighter in active:
            if fighter.get("saber_recoil"):
                advance_saber_recoil(fighter, s["clock"], k.navigation)
    enemies = [e for e in s["enemies"] if e["health"]]
    upcoming = s["phase"] == "intermission"
    wave = s["wave"] + int(upcoming)
    sector, encounter = divmod(max(0, wave - 1), len(ENCOUNTERS))
    remaining = len(enemies) + len(s.get("arrivals", []))
    caption = f"Wave {wave}  |  Sector {sector + 1}: {ENCOUNTERS[encounter]}  |  Score {s['score']}"
    if s["phase"] == "fighting":
        noun = "hostile" if remaining == 1 else "hostiles"
        caption += f"  |  {remaining} {noun} left"
        if ENCOUNTERS[encounter] == "Hunter ambush" and any(e["style"] == 4 for e in enemies):
            caption += "  |  Dodge both sharpshooter bolts"
        if ENCOUNTERS[encounter] == "Pincer raid" and s.get("arrivals"):
            seconds = math.ceil(max(0, s["next_arrival"] - s["clock"]) * DT)
            caption += f"  |  Watch both doors: {seconds}s"
    if s["phase"] == "intermission":
        caption += f"  |  Next wave in {math.ceil(s['wait'] * DT)}s"
    if s["phase"] == "defeat":
        caption += "  |  Party defeated. Press R to restart."
    if mode:
        caption = versus.caption(s, active)
    if chapter:
        result = {"finished": "Victory", "defeat": "Defeat", "intermission": "Prepare"}.get(s["phase"], "Duel")
        caption = f"Campaign {chapter}/12 | {encounter_for(s)['opponent']} | {result}"
        if s["phase"] == "fighting" and enemies:
            boss = enemies[0]
            caption += f"  |  {boss['health']} HP  |  {DUEL_KITS[encounter_for(s)['technique']]}"
    actors = []
    falling = [
        e
        for e in s["enemies"]
        if not e["health"]
        and 0 <= s["clock"] - e["serial"] < e["duration"]
        and e["clip"] == "down"
    ]
    for e in falling:
        if e.get("saber_recoil"):
            advance_saber_recoil(e, s["clock"], k.navigation)
        e["age"] = s["clock"] - e["serial"]
        if e["age"] > 0:
            coast_fallen(e, k)
    bolt_trail_count = len(trails)
    contacts = []
    for a in active + enemies + falling:
        streaks = contact_traces(a, s["clock"])
        if streaks:
            tick, x, y, z = a["clash"]
            source = 0
            if a.get("contact_kind") == "saber-hit":
                source = a["saber_source"]
            elif a.get("contact_kind") in ("clash", "saber-guard"):
                source = a.get("clash_source", 0)
            contact = dict(slot=a["slot"], tick=tick, x=x, y=y, z=z, saber_source=source)
            if a.get("contact_kind") == "saber-hit" and a.get("saber_velocity") is not None:
                contact["saber_velocity"] = a["saber_velocity"]
                age_ticks = s["clock"] - tick + 1. - a.get("saber_contact_fraction", 1.)
                contact["saber_age_ms"] = round(1000. * DT * age_ticks)
            if a.get("contact_kind") == "bolt-hit" and tick == s["clock"]:
                contact["bolt_direction"] = a["bolt_direction"]
            contacts.append(contact)
        trails.extend(streaks[: max(0, 32 - len(trails))])
        view = {
            name: a[name]
            for name in (
                "slot",
                "x",
                "y",
                "z",
                "yaw",
                "pitch",
                "health",
                "energy",
                "style",
                "clip",
                "serial",
            )
        }
        view["y"] += a.get("ground", 0.0)
        if a["clip"] == "guard" and "guard_stance" in a:
            view["clip"] = a["guard_stance"]
        if a["style"] in (2, 3) and a["clip"] == "overhead":
            view["clip"] = "axe-strike-low" if a.get("low_overhead") else "staff-strike"
        if a["clip"] == "stagger" and "rebound_pose" in a:
            view["clip"] = a["rebound_pose"]
        view.update(
            elapsed_ms=min(
                max(0, a["age"] - int(a["clip"].startswith("jump"))), a["duration"]
            )
            * 50,
            duration_ms=a["duration"] * 50,
        )
        if a["clip"] == "stagger" and (scrape := scrape_recovery(a)):
            view["duration_ms"] = scrape[2] * 50
        lift = a.get("guard_lift_tick")
        if lift is not None:
            if a["clip"] in CUTS and lift == s["clock"]:
                view.update(clip="guard-from-cut", serial=lift, elapsed_ms=0, duration_ms=PLAYER_GUARD_TICKS * 50)
            elif a["clip"] == "guard" and lift == a["serial"] - 1:
                view.update(clip="guard-from-cut", serial=lift)
        if a["clip"] in ("walk", "idle") and "recovery_pose" in a:
            clip, tick, duration = a["recovery_pose"]
            elapsed = s["clock"] - tick
            # Keep the landed foot pose while the raider brakes through a
            # target change. The next step or attack takes over directly.
            hold_landing = a.get("recover_facing") and (clip.startswith("staff-turn-") or clip == "stagger")
            if elapsed >= 0 and (elapsed < duration or hold_landing) and (clip != "rise" or a["clip"] == "idle"):
                view.update(
                    clip=clip, serial=tick, elapsed_ms=min(elapsed, duration) * 50, duration_ms=duration * 50
                )
            else:
                a.pop("recovery_pose")
        if a["clip"] == "guard" and "parry_pose" in a:
            tick, clip, duration = a["parry_pose"]
            view.update(
                clip="parry-top-from-cut" if view["clip"] == "guard-from-cut" and clip == "parry-top" else clip,
                serial=tick,
                elapsed_ms=min(s["clock"] - tick, duration) * 50,
                duration_ms=duration * 50,
            )
        # A held guard absorbs the shot. Give its recoil a new presentation
        # serial without restarting guard or opening a counterattack window.
        brace = a.get("bolt_brace_tick")
        if brace is not None and a["clip"] == "guard" and view["serial"] <= brace <= s["clock"]:
            # The player's retail high-guard recoil has ten keys at 20 Hz.
            view.update(clip="parry-top-from-cut", serial=brace,
                        elapsed_ms=min(9, s["clock"] - brace) * 50, duration_ms=450)
        if a["clip"] == "down":
            view["duration_ms"] = SHORT_FALL_MS.get(a.get("short_preset"), view["duration_ms"])
            view["elapsed_ms"] = min(max(0, s["clock"] - a["serial"]) * 50, view["duration_ms"])
        elif "damage_pose" in a and (view["clip"] in ("idle", "walk", "stagger", "staff-impact")
                                     or view["clip"].startswith("jump")):
            tick, reaction = a["damage_pose"]
            age = s["clock"] - tick
            if 0 <= age < 6 and (view["clip"] in ("idle", "walk") or view["serial"] <= tick):
                if (reaction == "staff-impact" and (not a["duration"] or a["clip"].startswith("jump"))
                        and str(a["slot"]) in s["players"]):
                    reaction = "staff-impact-recovery"
                view.update(clip=reaction, serial=tick, elapsed_ms=age * 50, duration_ms=300)
        actors.append(view)
    lower_poses = []
    for p in active:
        if not p["health"] or "jump_clip" not in p or "takeoff" not in p or "drop_pose" in p:
            continue
        elapsed, duration = jump_sample(p, s["clock"])
        if 0 <= elapsed < duration:
            lower = dict(slot=p["slot"], clip=p["jump_clip"], serial=p["takeoff"],
                         elapsed_ms=elapsed, duration_ms=duration)
            lower_poses.append(lower)
            if "jump_landing" in p:
                view = next(row for row in actors if row["slot"] == p["slot"])
                if view["clip"].startswith("jump"):
                    view.update(lower)
    for p in active:
        if not p["health"] or "drop_pose" not in p:
            continue
        tick, offset, duration = p["drop_pose"]
        elapsed = min(duration - 1, (s["clock"] - tick) * 50 + offset)
        lower = dict(slot=p["slot"], clip=p.get("drop_clip", "jump"), serial=tick, elapsed_ms=elapsed, duration_ms=duration)
        lower_poses.append(lower)
        view = next(row for row in actors if row["slot"] == p["slot"])
        if view["clip"] in ("walk", "idle") or view["clip"].startswith("jump"):
            view.update(lower)
    return s, dict(actors=actors, caption=caption, trails=trails, lower_poses=lower_poses,
                   contacts=contacts, bolt_trail_count=bolt_trail_count)
