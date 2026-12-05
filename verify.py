"""Run deterministic combat checks and a live two-identity survivor match."""

import argparse
import json
import math
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.error import HTTPError
from engine.arena import (
    CUTS,
    DT,
    BRYAR_SPEED, LINK_TICKS, OPEN_TICKS, RUN_SPEED,
    JUMP_TICKS,
    JUMP_PREP,
    JUMP_FLIGHT,
    RECOVERY_TICKS,
    RETURN_CUT,
    SABER_CORE_RADIUS,
    STRIDE_SWEEPS,
    Kernel,
    controls,
    blade,
    blade_contact,
    saber_body_contact,
    sweep_pose,
    bolt_body_entry,
    actor,
    attack,
    fresh,
    hurt,
    melee,
    projectiles,
    shoot,
    start as start_action,
    pursue,
    push,
    advance_saber_recoil,
    spawn_wave,
    start as start_action,
    step,
)
from server import Client, http, provision

ROOT = Path(__file__).resolve().parent


def staff_counters():
    def exchange(sweeping=False, dodge=0., jump=0., guard_at=None, turn=math.pi, gap=None, preset=None):
        s = fresh()
        s["wave"] = 1
        e = actor(3, 0., 0., 2)
        p = actor(1, 0., gap if gap is not None else (1.35 if sweeping else 1.85), 0)
        if sweeping:
            e["last_staff"] = "overhead"
        pursue(s, e, [p])
        assert e["clip"] == ("staff-sweep" if sweeping else "overhead")
        p.update(x=dodge, y=jump, yaw=turn, short_preset=preset)
        for age in range(1, 10 if sweeping else 8):
            s["clock"] = age
            if age == guard_at:
                p.update(clip="guard", age=2, duration=10)
            pursue(s, e, [p])
            assert e["yaw"] == 0.
            if age < (9 if sweeping else 7):
                assert p["health"] == 100
        return e, p

    raider, target = exchange()
    assert target["health"] == 83 and raider["z"] > 0.6 and target["contact_kind"] == "hit"
    assert exchange(dodge=0.8)[1]["health"] == 100
    assert exchange(gap=2.50)[1]["health"] == 83
    assert exchange(gap=2.50, dodge=0.8)[1]["health"] == 100
    assert exchange(gap=2.50, guard_at=7)[1]["health"] == 100
    for preset, height in ((None, 1.88), ("jawa", 1.05), ("ewok", 1.35)):
        for sweep, elevation in ((False, 1.45), (True, 1.22)):
            _, defender = exchange(sweeping=sweep, guard_at=7, jump=0.16, preset=preset)
            assert defender["health"] == 100 and defender["contact_kind"] == "guard"
            assert math.isclose(defender["clash"][2], 0.16 + elevation * height / 1.88)
    # The nearest co-op player crosses behind during a hit reaction. Keep
    # the impact facing and carry the turn across the return to ready.
    for style in (2, 3):
        state = fresh()
        raider = actor(4, 0., 0., style)
        start_action(raider, "stagger", 4, 0)
        front = actor(1, 0., 2., 0)
        behind = actor(2, 0., -1., 0)
        for tick in range(1, 15):
            state["clock"] = tick
            before = raider["yaw"]
            pursue(state, raider, [front, behind])
            turn = abs(math.remainder(raider["yaw"] - before, math.tau))
            assert turn <= math.radians(18) + 1e-8
            if tick <= 2:
                assert turn == 0.
            if 4 <= tick < 14:
                assert raider["recovery_pose"] == ["staff-turn-left-180", 4, 10]
            if raider["clip"] == "overhead":
                assert turn <= math.radians(6) + 1e-8
                assert "recovery_pose" not in raider
                assert math.isclose(abs(raider["yaw"]), math.pi)
                break
        else:
            raise AssertionError("Staff wielder never resumed its attack after turning")
    # During a quarter turn the player can cross back to the other side.
    state = fresh()
    raider = actor(4, 0., 0., 2)
    start_action(raider, "stagger", 4, 0)
    target = actor(1, math.sin(math.radians(-115)), math.cos(math.radians(-115)), 0)
    for tick in range(1, 5):
        state["clock"] = tick
        pursue(state, raider, [target])
    assert raider["recovery_pose"][0] == "staff-turn-right-90"
    target.update(x=0., z=1.)
    state["clock"] += 1
    pursue(state, raider, [target])
    assert math.isclose(math.degrees(raider["recovery_turn_rate"]), -6.)
    assert raider["recovery_pose"][0] == "staff-turn-right-90"
    for expected_rate in (0., 6., 12., 6.):
        state["clock"] += 1
        before = raider["yaw"]
        pursue(state, raider, [target])
        actual = math.degrees(math.remainder(raider["yaw"] - before, math.tau))
        assert math.isclose(actual, expected_rate, abs_tol=1e-7)
    assert raider["clip"] == "overhead" and "recovery_pose" not in raider
    # Commit to the distant player, then have a second player enter the scene.
    for peer_x, peer_z, stop in (
        (0., -0.60, 1.15),
        (0.66, 0.10, 1.15),
        (0., 1.40, 0.76),
        (0.48, 1.40, 1.40 - math.sqrt(0.64**2 - 0.48**2)),
    ):
        state = fresh()
        raider = actor(4, 0., 0., 2)
        target = actor(1, 0., 2.50, 0)
        peer = actor(2, peer_x, peer_z, 0)
        pursue(state, raider, [target])
        travel = []
        for tick in range(1, 9):
            state["clock"] = tick
            previous = raider["z"]
            pursue(state, raider, [target, peer])
            travel.append(raider["z"] - previous)
        assert math.isclose(raider["z"], stop)
        if stop == 1.15:
            assert target["health"] < 100 and peer["health"] == 100
            assert max(abs(b - a) for a, b in zip(travel, travel[1:])) < 0.14
    assert exchange(sweeping=True, dodge=0.65)[1]["health"] == 86
    assert exchange(sweeping=True, jump=0.6)[1]["health"] == 100
    raider, target = exchange(guard_at=7)
    assert target["health"] == 100 and target["contact_kind"] == "guard"
    assert raider["clip"] == "stagger" and target["riposte_until"] > 7
    assert target["parry_pose"] == [7, "parry-top", 8]
    _, x, y, z = target["clash"]
    assert math.isclose(y, 1.45) and math.isclose(target["z"] - z, 0.60)
    assert raider["z"] < z < target["z"] and x == target["x"]
    early = exchange(sweeping=True, guard_at=8)[1]
    assert early["health"] == 100 and early["clash"][0] == 8 and early["riposte_until"] == 15
    assert exchange(sweeping=True, guard_at=8, turn=0.)[1]["health"] == 86
    side_block = exchange(sweeping=True, dodge=0.83, guard_at=9)[1]
    assert side_block["parry_pose"] == [9, "parry-left", 8]
    assert exchange(guard_at=7, turn=0.)[1]["health"] == 83
    for clip, plant in (("overhead", 4), ("staff-sweep", 6)):
        for age, counter, health, result in (
            (plant - 1, False, 100, "stagger"),
            (plant, False, 100, clip),
            (plant + 2, True, 100, "stagger"),
            (plant + 1, False, 32, "down"),
            (plant + 3, False, 100, "stagger"),
        ):
            fighter = actor(1, 0., 0., 0)
            attack(fighter, "cut-left", 8, 10, counter=counter, lead=4)
            hilt, tip = blade(fighter, 0.5)
            raider = actor(3, (hilt[0] + tip[0]) / 2, (hilt[2] + tip[2]) / 2, 2)
            raider.update(clip=clip, age=age, duration=19, health=health)
            melee(fighter, [raider], 14)
            assert raider["clip"] == result
            assert raider["health"] == max(0, health - (44 if counter else 32))
    for distance, guard_age, facing, expected in (
        (1.2, 10, math.pi, (10, 100)), (1.2, 11, math.pi, (11, 100)),
        (1.2, 12, math.pi, (12, 100)), (1.2, 10, 0., (12, 75)),
        (2.5, None, 0., (12, 75)),
    ):
        state = fresh()
        state["wave"] = 1
        brute, target = actor(3, 0., 0., 3), actor(1, 0., distance, 0)
        pursue(state, brute, [target])
        for tick in range(1, 13):
            state["clock"] = tick
            if tick == guard_age:
                target.update(clip="guard", age=1, duration=10, yaw=facing)
            pursue(state, brute, [target])
            if "clash" in target:
                break
        assert (target["clash"][0], target["health"]) == expected
        assert brute["z"] <= distance - 1.2 + 1e-6
    # Resume an older axe checkpoint immediately after its original damage
    # tick. It must finish recovering without dealing the same blow again.
    state = fresh()
    brute, target = actor(3, 0., 0., 3), actor(1, 0., 1.2, 0)
    brute.update(clip="overhead", age=7, duration=24)
    target["health"] = 75
    for tick in range(8, 16):
        state["clock"] = tick
        pursue(state, brute, [target])
    assert target["health"] == 75
    for interrupted in ("stagger", "down"):
        state = fresh()
        leader, partner = [actor(i, 0., 0., 2) for i in (3, 4)]
        state["enemies"] = [leader, partner]
        target = actor(1, 0., 1.4, 0)
        pursue(state, leader, [target])
        pursue(state, partner, [target])
        assert partner["clip"] == "idle"
        state["clock"] += 1
        leader.update(clip=interrupted, health=0 if interrupted == "down" else 100)
        pursue(state, partner, [target])
        assert partner["clip"] == "overhead" and partner["serial"] == state["clock"]
    print("PASS committed Tusken lunge, sweep, sidestep, jump and facing parry")


def crossfire():
    s = fresh()
    for wave in range(1, 4):
        spawn_wave(s)
        roles = [e["style"] for e in s["enemies"] + s["arrivals"]]
        assert roles.count(1) == (0, 1, 3)[wave - 1]
        assert roles.count(3) == int(wave == 3)
    hunter = actor(3, 0., 0., 4)
    target = actor(1, 0., 12., 0)
    s.update(clock=0, bolts=[])
    pursue(s, hunter, [target])
    assert hunter["clip"] == "aim"
    target["x"] = 2.
    shots = []
    for tick in range(1, 38):
        s["clock"] = tick
        pursue(s, hunter, [target])
        if len(s["bolts"]) > len(shots):
            shots.append(tick)
    assert shots == [15, 20] and all(b["dir"][0] == 0 for b in s["bolts"])
    for dodge, guard, expected in ((False, False, 89), (True, False, 100), (False, True, 100)):
        player, ally = actor(1, 0., 5., 0), actor(2, 3., 5., 1)
        player["yaw"] = math.pi
        trooper = actor(3, 0., 0., 1)
        s.update(bolts=[], enemies=[trooper])
        pursue(s, trooper, [player, ally])
        assert trooper["clip"] == "aim"
        if dodge:
            player["x"] = 2.
        if guard:
            player.update(clip="guard", age=5)
        for _ in range(11):
            s["clock"] += 1
            pursue(s, trooper, [player, ally])
        assert len(s["bolts"]) == 1 and trooper["clip"] == "fire"
        for _ in range(15):
            projectiles(s, players=[player, ally])
        assert player["health"] == expected and ally["health"] == trooper["health"] == 100
        if guard:
            assert player["contact_kind"] == "guard"
    for age, expected in ((4, 89), (5, 100)):
        defender = actor(1, 0., 0., 0)
        defender.update(clip="guard", age=age, duration=10)
        ally, shooter = actor(2, 0., 1.5, 1), actor(3, 0., 4., 1)
        s.update(enemies=[shooter], bolts=[dict(pos=[0., 1.2, .7], dir=[0., 0., -1.],
                                                hostile=True, life=1, damage=11)])
        for _ in range(8):
            projectiles(s, players=[defender, ally])
        assert shooter["health"] == expected and defender["health"] == ally["health"] == 100
        if age == 5:
            assert defender["bolt_brace_tick"] == s["clock"]
            assert "parry_pose" not in defender and defender.get("riposte_until", -1) < s["clock"]
        else:
            assert "bolt_brace_tick" not in defender and defender["riposte_until"] > s["clock"]
        assert not s["bolts"]
    defender.update(age=1)
    s["bolts"] = [dict(pos=[0., 1.2, .7], dir=[0., 0., -1.], hostile=True, life=1, damage=11)]
    projectiles(s, players=[defender, ally])
    shooter["x"] = 2.
    blocker = actor(4, 0., 3., 2)
    s["enemies"].append(blocker)
    for _ in range(8):
        projectiles(s, players=[defender, ally])
    assert shooter["health"] == 100 and blocker["health"] == 89 and ally["health"] == 100
    # A reflected round can arrive on the very tick of the follow-up.
    # Restore the in-flight shot between the guard and the rifle hit.
    defender = actor(1, 0., 0., 0)
    defender.update(clip="guard", age=2, duration=10)
    for pending, expected_cooldown in ((True, 19), (False, 14)):
        shooter = actor(3, 0., 1., 4)
        shooter.update(clip="fire", duration=12 if pending else 18, age=4)
        if pending:
            shooter["aim"] = [0., 0., -1.]
        s.update(enemies=[shooter], bolts=[dict(pos=[0., 1.2, .7], dir=[0., 0., -1.],
                                                hostile=True, life=1, damage=11)])
        projectiles(s, players=[defender])
        s["bolts"] = json.loads(json.dumps(s["bolts"]))
        projectiles(s, players=[defender])
        assert shooter["health"] == 89 and shooter["damage_pose"] == (s["clock"], "planted-stagger")
        assert shooter["clip"] == "idle" and shooter["duration"] == expected_cooldown
        assert "aim" not in shooter and not s["bolts"]
        shooter = json.loads(json.dumps(shooter))
        s["enemies"] = [shooter]
        ally = actor(2, -.2, 1.5, 0)
        bearing = shooter["yaw"]
        for age in range(expected_cooldown):
            s["clock"] += 1
            if age == 2:
                s["bolts"] = [dict(pos=[0., 1.2, .4], dir=[0., 0., 1.], hostile=False, life=1, damage=5)]
                projectiles(s)
                assert shooter["damage_pose"] == (s["clock"], "planted-stagger")
            pursue(s, shooter, [defender, ally])
            assert shooter["yaw"] == bearing and not s["bolts"]
        assert shooter["clip"] == "aim" and shooter["aim"][0] < 0 < shooter["aim"][2]
        assert "rifle_interrupted" not in shooter and shooter["health"] == 84
    for style in (1, 4):
        runner = actor(3, 0., 1., style)
        runner["clip"] = "walk"
        s["enemies"] = [runner]
        for tick in range(2):
            s["clock"] += 1
            s["bolts"] = [dict(pos=[0., 1.2, .4], dir=[0., 0., 1.], hostile=False, life=1, damage=5)]
            projectiles(s)
            assert runner["damage_pose"] == (s["clock"], "gunner-stride-hit")
            assert runner["clip"] == "walk" and runner["health"] == 95 - 5 * tick
    print("PASS three encounter rosters and committed trooper shots, sidestep and frontal saber guard")


def blade_at_phase(fighter, phase):
    # Sample the same part of the authored animation at any authoritative cadence.
    sample = phase * fighter["duration"]
    age = math.ceil(sample)
    return blade(dict(fighter, age=age), sample - age + 1.)


def wall_reactions(kernel):
    from engine.navigation import Navigation
    from engine.arena import VOLLEY_GAP_TICKS
    # One solid panel with open floor on each side of its right edge.
    panel = [[-3, 0, .45], [3, 0, .45], [3, 4, .45], [-3, 4, .45]]
    floor = [[-10, 0, -10], [10, 0, -10], [10, 0, 10], [-10, 0, 10]]
    doorway = [[5, 0, 0], [6, 0, 0], [6, 2, 0], [5, 2, 0]]
    def tris(corners):
        return [[1, [corners[0], corners[i], corners[i+1]]] for i in (1, 2)]
    with tempfile.TemporaryDirectory() as directory:
        path = Path(directory) / "geometry.json"
        path.write_text(json.dumps(dict(floors=tris(floor), walls=tris(panel), portals=[],
                                        entrances=[[1, doorway], [1, doorway]])))
        nav = Navigation(path)
    # A struck player can slide along the panel, but the impulse must
    # preserve the same camera clearance as player movement on every tick.
    defender = actor(2, 0., .12, 0)
    defender.update(cell=1, ground=0.)
    push(defender, actor(1, -1., -.88, 0), .18, nav, saber_hit_tick=5)
    for tick in (6, 7):
        advance_saber_recoil(defender, tick, nav)
    assert math.isclose(defender["z"], .12) and math.isclose(defender["x"], .18 / math.sqrt(2.))
    for yaw, expected, ticks in ((0., "wall-recoil-top", 5), (math.acos(.35), "recover-overhead", 3)):
        p = actor(1, 0, 0, 0)
        p.update(clip="overhead", age=4, duration=10, cell=1, yaw=yaw)
        e = actor(3, 0, 1.3, 2)
        melee(p, [e], 10, nav)
        assert e["health"] == 100 and (p["rebound_pose"], p["duration"]) == (expected, ticks)
        state = fresh()
        for tick in range(11, 12+ticks):
            state["clock"] = tick
            controls(state, p, dict(epoch=0, inputs=[dict(forward=0, side=1, turn=0,
                     look=0, pitch=0, button="attack")]), kernel)
        assert p["clip"] == "ready-cut-right" and p["ready_origin"] == 0, p
    # The backhand passes just short of the panel at this separation.
    clear = actor(1, 0., .45 - 1.40, 0)
    clear.update(cell=1, clip="cut-left", duration=8, stride_swing="return", yaw=math.radians(-70))
    for age in range(1, 9):
        clear["age"] = age
        melee(clear, [], age, nav)
        assert "rebound_pose" not in clear
    # The blade's bearing and its direction of travel disagree on these
    # cuts. Each reaches the panel on tick six.
    for opening, side, yaw, gap, expected, ticks in (
        ("cut-left", 1, -120, .30, "wall-recoil-left", 5),
        ("cut-left", 1, -70, 1.34, "recover-cut-left", 3),
        ("cut-right", -1, 90, 1.30, "wall-recoil-right", 5),
        ("cut-right", -1, 75, 1.50, "recover-cut-right", 3),
    ):
        fighter = actor(1, 0., .45-gap, 0)
        fighter.update(cell=1, clip=opening, duration=8, stride_swing="return", yaw=math.radians(yaw))
        for age in range(1, 7):
            fighter["age"] = age
            melee(fighter, [], age, nav)
            if age < 6:
                assert "rebound_pose" not in fighter
        assert (fighter["rebound_pose"], fighter["duration"]) == (expected, ticks)
        if ticks == 3:
            # Releasing attack lets the wrist settle on its original timeline.
            # A worker restore must not restart that motion at the unlock tick.
            state = dict(fresh(), clock=6, players={"1": json.loads(json.dumps(fighter))})
            duration = RECOVERY_TICKS[opening]
            seat = dict(slot=1, epoch=0, seq=0, inputs=[])
            for age in range(1, duration + 1):
                state, frame = step(state, [seat], kernel)
                row = frame["actors"][0]
                if age < duration:
                    assert (row["clip"], row["serial"], row["elapsed_ms"], row["duration_ms"]) == (
                        expected, 6, age * 50, duration * 50
                    ), row
                else:
                    assert row["clip"] == "idle"
                state = json.loads(json.dumps(state))
                if age >= ticks + 1:
                    # A fresh click can arrive on either side of the last
                    # visible recovery frame, including after a worker restore.
                    for direction in (0, -side):
                        replay = json.loads(json.dumps(state))
                        press = dict(forward=0, side=direction, turn=0, look=0, pitch=0, button="attack")
                        replay, clicked = step(replay, [dict(seat, inputs=[press])], kernel)
                        settling = age + 1 < duration
                        expected_cut = opening if direction else RETURN_CUT[opening] if settling else "overhead"
                        row = clicked["actors"][0]
                        assert row["clip"] == expected_cut and row["serial"] == 7 + age, (age, direction, row)
                        assert bool(replay["players"]["1"].get("scrape_return")) == (settling and not direction)
        neutral = json.loads(json.dumps(fighter))
        for tick in range(7, 8 + ticks):
            controls(dict(fresh(), clock=tick), neutral, dict(epoch=0, inputs=[
                dict(forward=0, side=0, turn=0, look=0, pitch=0, button="attack")
            ]), kernel)
            if tick < 7 + ticks:
                assert neutral["rebound_pose"] == expected
        assert neutral["clip"] == RETURN_CUT[opening], (expected, neutral["clip"])
        assert bool(neutral.get("scrape_return")) == (ticks == 3)
        assert bool(neutral.get("wall_return")) == expected.startswith("wall-recoil-")
        if neutral.get("wall_return"):
            # The buffered return retains its extended grip through a worker restore.
            pose = dict(json.loads(json.dumps(neutral)), x=0., y=0., z=0., ground=0., yaw=0., pitch=0., age=2)
            grip, edge = blade_at_phase(pose, 2/8)
            if expected == "wall-recoil-left":
                assert grip[2] > 0.55 and edge[2] > 1.05 and edge[0] > grip[0]
                legacy = dict(pose, wall_forehand=True)
                del legacy["wall_return"]
                assert blade_at_phase(legacy, 2/8) == (grip, edge)
            else:
                assert grip[0] < -0.45 and edge[0] < grip[0] and grip[2] > 0.4
                mid_grip, mid_edge = blade_at_phase(pose, 4/8)
                assert mid_edge[0] < mid_grip[0] - 0.5 and mid_edge[2] > edge[2]
                assert mid_edge[1] > edge[1]
                # Targets on the outside, center and far side of the guard
                # are reached in order. A target behind the turn stays clear.
                striker = dict(pose, landed=[])
                targets = [actor(slot, x, z, 2) for slot, x, z in
                           ((3, -.7, 1.25), (4, 0., 1.55), (5, .6, 1.25), (6, 1., -.3))]
                for age in range(1, striker["duration"] + 1):
                    striker["age"] = age
                    melee(striker, targets, age)
                assert [target["health"] for target in targets] == [68, 68, 68, 100]
                assert [target["clash"][0] for target in targets[:3]] == [3, 4, 4]
            assert math.isclose(math.dist(grip, edge), 0.99)
            grip, edge = blade_at_phase(pose, 5/8)
            assert (edge[0] < grip[0]) == (expected == "wall-recoil-left")
            assert math.isclose(math.dist(grip, edge), 0.99)
            start_action(pose, "idle", 0, tick + 1)
            assert "wall_return" not in pose and "wall_forehand" not in pose
        state = fresh()
        for tick in range(7, 8 + ticks):
            state["clock"] = tick
            controls(state, fighter, dict(epoch=0, inputs=[dict(forward=0, side=side, turn=0,
                     look=0, pitch=0, button="attack")]), kernel)
            if fighter["clip"] == RETURN_CUT[opening]:
                break
        assert fighter["clip"] == RETURN_CUT[opening] and bool(fighter.get("scrape_return")) == (ticks == 3)
        assert bool(fighter.get("wall_return")) == expected.startswith("wall-recoil-")
        if ticks == 3:
            pose = dict(fighter, x=0., y=0., z=0., ground=0., yaw=0., pitch=0., age=3)
            assert blade_at_phase(pose, 2.5/8) is None
            assert (blade_at_phase(pose, 3/8) is not None) == (pose["clip"] == "cut-left")
            pose["age"] = 4
            segment = blade_at_phase(pose, 3.9/8)
            assert segment and math.isclose(math.dist(*segment), .99)
            for scrape, expected_side_health in ((True, 100), (False, 68)):
                striker = dict(pose, scrape_return=scrape, landed=[])
                outside, ahead = actor(3, side * 1.1, .65, 2), actor(4, -side * .25, 1., 2)
                for age in range(1, striker["duration"] + 1):
                    striker["age"] = age
                    melee(striker, [outside, ahead], age)
                assert (outside["health"], ahead["health"]) == (expected_side_health, 68)
            start_action(pose, "idle", 0, tick + 1)
            assert "scrape_return" not in pose
    print("PASS the returning saber knocks back on a square sweep and recovers early on a grazing sweep")
    # A committed counter-step cannot carry either the feet or the damage
    # through the panel. The same swing can advance through the open side.
    for x, blocked in ((0., True), (5.5, False)):
        duelist = actor(3, x, 0., 0)
        duelist.update(cell=1, clip="cut-left", duration=9, riposte_step=0.45)
        target = actor(1, x, 2.15, 0)
        target["cell"] = 1
        for tick in range(1, 9):
            pursue({"clock": tick, "enemies": [duelist]}, duelist, [target], nav)
            if duelist["clip"] != "cut-left":
                break
        if blocked:
            assert duelist["z"] < 0.45 and target["health"] == 100
        else:
            assert abs(duelist["z"] - 0.45) < 1e-5 and target["health"] == 88
    # Both roots stand on continuous floor. A saber from behind the panel
    # must not parry a cut on this side, including when only its tip emerges.
    for x, blocked in ((0., True), (5.5, False)):
        attacker = actor(1, x, -1.15, 0)
        attacker.update(cell=1, clip="overhead", age=4, duration=10)
        # Align the opposing edge with the humanoid wrist on this vertical cut.
        defender = actor(3, x - .15, .95, 0)
        defender.update(cell=1, clip="overhead", age=4, duration=10, yaw=math.pi)
        assert nav.clear(attacker, defender)
        melee(attacker, [defender], 10, nav)
        assert (defender.get("contact_kind") == "clash") != blocked
        assert attacker["health"] == defender["health"] == 100
    # The far end of the defender's blade touches the panel, while the
    # exposed part still crosses the attacker's blade in front of it.
    attacker = actor(1, -.6, -1.4, 0)
    defender = actor(3, .3, -.7, 0)
    for fighter, yaw in ((attacker, .6), (defender, -.6)):
        fighter.update(cell=1, clip="overhead", age=4, duration=10, yaw=yaw)
    assert nav.blade_wall(1, *blade(defender, 0.))
    melee(attacker, [defender], 10, nav)
    assert defender.get("contact_kind") == "clash" and defender["clash"][3] < .45
    # A bolt crosses this thin shell on continuous walkable floor. Resolve
    # the first surface or body in flight order on either side of the panel.
    for x, start_z, sign, target_z, blocked in (
        (0., 0., 1., .88, True), (0., .9, -1., .02, True),
        (5.5, 0., 1., .88, False), (0., 0., 1., .54, False),
    ):
        victim = actor(3, x, target_z, 2)
        state = fresh()
        state.update(enemies=[victim], bolts=[dict(pos=[x, 1., start_z], dir=[0., 0., sign],
                                                   cell=1, ground=0., damage=14, life=8)])
        ray, = projectiles(state, nav)
        assert not state["bolts"] and victim["health"] == (100 if blocked else 86)
        if blocked:
            assert math.isclose(ray[5], .45) and "damage_pose" not in victim
    # The nearest seat is behind the panel. The farther seat is exposed on
    # the shooter's side. Its windup and both rounds retain the same heading.
    for style in (1, 4):
        shooter = actor(3, 0., 0., style)
        covered = actor(1, 0., 1., 0)
        exposed = actor(2, 2., 0., 0)
        for fighter in (shooter, covered, exposed):
            fighter["cell"] = 1
        state = dict(clock=10, wave=1, enemies=[shooter], bolts=[])
        pursue(state, shooter, [covered, exposed], nav)
        assert shooter["clip"] == "aim" and shooter["aim"][0] > .9
        assert shooter["yaw"] == 0.
        searching = actor(3, 0., 0., style)
        searching["cell"] = 1
        pursue(dict(state, enemies=[searching]), searching, [covered], nav)
        assert searching["clip"] == "walk" and "aim" not in searching
        # Follow a single covered seat around the end of the panel. A
        # restored detour must not cut across it or acquire aim through it.
        for tick in range(11, 131):
            previous = (searching["x"], 1., searching["z"])
            pursue(dict(state, clock=tick, enemies=[searching]), searching, [covered], nav)
            current = (searching["x"], 1., searching["z"])
            assert nav.blade_wall(1, previous, current) is None
            if tick == 18:
                searching = json.loads(json.dumps(searching))
            if searching["clip"] == "aim":
                break
        assert searching["clip"] == "aim" and abs(searching["x"]) > 3.
        committed = list(shooter["aim"])
        exposed["z"] = 1.1
        headings = [shooter["yaw"]]
        for tick in range(11, 11 + shooter["duration"] + VOLLEY_GAP_TICKS):
            state["clock"] = tick
            pursue(state, shooter, [covered, exposed], nav)
            headings.append(shooter["yaw"])
            if tick == 13:
                shooter = json.loads(json.dumps(shooter))
                state["enemies"] = [shooter]
            if state["bolts"]:
                assert math.isclose(shooter["yaw"], math.pi / 2)
        changes = [b - a for a, b in zip(headings, headings[1:])]
        assert all(0. <= change < math.radians(26) for change in changes)
        assert 0. < changes[0] < max(changes) and changes[-1] == 0.
        assert len(state["bolts"]) == (2 if style == 4 else 1)
        assert all(b["dir"] == committed for b in state["bolts"])
    rifle = actor(3, 5., 2., 4)
    rifle.update(cell=1, yaw=math.radians(175))
    target = actor(1, 4.8, 0., 0)
    target["cell"] = 1
    state = dict(clock=1, wave=1, enemies=[rifle], bolts=[])
    turns = []
    for tick in range(16):
        state["clock"] = tick
        before = rifle["yaw"]
        pursue(state, rifle, [target], nav)
        turns.append(math.remainder(rifle["yaw"] - before, math.tau))
    assert rifle["clip"] == "fire" and min(turns) >= 0.
    assert math.radians(10) < sum(turns) < math.radians(11)
    # A saber interrupts a committed shot from behind. The flinch holds the
    # old bearing until the gunner raises the weapon onto the new sightline.
    for style, entry in ((1, -.30), (4, .30)):
        shooter = actor(3, 0., 1.15, style)
        shooter.update(yaw=entry, clip="aim", aim=[0., 0., 1.], duration=11, age=10)
        striker = actor(1, 0., 0., 0)
        striker.update(clip="overhead", age=4, duration=10)
        melee(striker, [shooter], 10)
        assert shooter["health"] == 68 and shooter["clip"] == "stagger"
        assert shooter["damage_pose"] == (10, "planted-stagger")
        # A second seat can strike during the same flinch. A running gunner
        # instead carries the moving hit animation through both contacts.
        for previous, expected in (("fire", "planted-stagger"), ("stagger", "planted-stagger"), ("walk", "gunner-stride-hit")):
            victim = json.loads(json.dumps(shooter))
            victim["clip"] = previous
            for tick, slot in ((11, 2), (12, 1)):
                melee(dict(striker, slot=slot, landed=[]), [victim], tick)
                assert victim["damage_pose"] == (tick, expected)
        state = dict(clock=10, wave=1, enemies=[shooter], bolts=[])
        headings = [entry]
        for tick in range(10, 35):
            state["clock"] = tick
            pursue(state, shooter, [striker])
            headings.append(shooter["yaw"])
            if shooter["clip"] == "stagger" or (shooter["clip"] == "aim" and shooter["age"] == 0):
                assert shooter["yaw"] == entry
            if state["bolts"]:
                break
        assert len(state["bolts"]) == 1 and state["bolts"][0]["dir"][2] < -.9
        assert abs(abs(shooter["yaw"]) - math.pi) < 1e-6
        turns = [abs(math.remainder(b - a, math.tau)) for a, b in zip(headings, headings[1:])]
        assert max(turns) < math.radians(26)
    assert nav.blade_wall(1, (5.5,1,0), (5.5,1,1)) is None
    assert nav.blade_wall(1, (0,1,.8), (0,1,0)) is not None
    assert nav.blade_wall(1, (0,5,0), (0,5,1)) is None
    print("PASS wall scrape, square stop, occlusion and buffered directional recovery")


def interrupted_duelist_turn(k):
    # A flanking player must see the planted pivot before the first cut,
    # both from an idle stance and when the preceding cut expires.
    for previous_clip in ("idle", "overhead"):
        player = actor(1, 1., -.5, 0)
        foe = actor(3, 0., 0., 0)
        if previous_clip == "overhead":
            foe.update(clip=previous_clip, duration=13, age=12)
        state = fresh()
        state.update(phase="fighting", wave=1, players={"1": player}, enemies=[foe])
        clips = []
        for _ in range(16):
            before = foe["yaw"]
            _, frame = step(state, [dict(slot=1, epoch=0, inputs=[])], k)
            row = next(a for a in frame["actors"] if a["slot"] == 3)
            assert abs(math.remainder(row["yaw"] - before, math.tau)) <= math.radians(18) + 1e-8
            clips.append(row["clip"])
            if row["clip"] in CUTS:
                break
        assert "staff-turn-left-90" in clips and clips[-1] in CUTS
        assert math.isclose(foe["yaw"], math.atan2(1., -.5))
    # A swing outside striking range can draw a guard, but a flanking
    # player sees the defender turn first if it was looking the other way.
    player = actor(1, 1.7, 0., 0)
    player.update(clip="overhead", age=1, duration=10)
    foe = actor(3, 0., 0., 0)
    for tick in range(1, 12):
        before = foe["yaw"]
        pursue(dict(clock=tick, enemies=[foe], wave=1), foe, [player])
        assert abs(foe["yaw"] - before) <= math.radians(18) + 1e-8
        if foe["clip"] == "guard":
            break
    assert foe["clip"] == "guard" and math.isclose(foe["yaw"], math.pi / 2)

    # A closer player stepping behind a planted guard cannot spin its
    # blocking sector around. The defender can reacquire them on release.
    for strike in (True, False):
        front = actor(1, 0., 1.4, 0)
        rear = actor(2, 0., -1., 0)
        foe = actor(3, 0., 0., 0)
        foe.update(clip="guard", age=0, duration=7)
        for tick in range(1, 24):
            previous = foe["yaw"]
            pursue(dict(clock=tick, wave=1, enemies=[foe]), foe, [front, rear])
            assert abs(math.remainder(foe["yaw"] - previous, math.tau)) <= math.radians(18) + 1e-8
            if tick < 7:
                assert foe["clip"] == "guard" and foe["yaw"] == 0.
            if strike and tick == 2:
                rear.update(clip="overhead", age=4, duration=10)
                melee(rear, [foe], tick)
                assert foe["health"] == 68 and foe["clip"] == "stagger"
                break
            if foe["clip"] in CUTS:
                break
        if not strike:
            assert foe["clip"] in CUTS and math.isclose(abs(foe["yaw"]), math.pi)

    for side in (-1, 1):
        foe = actor(3, 0., 0., 0)
        foe.update(clip="guard", age=1, duration=7)
        front = actor(1, side * .5, 1., 0)
        pursue(dict(clock=1, wave=1, enemies=[foe]), foe, [front])
        assert math.isclose(foe["yaw"], side * math.radians(6))

    for style in (0, 2, 3):
        for bolt in (False, True):
            attacker = actor(1, 0., -1., 0)
            peer = actor(2, 0.95, -0.1, 0)
            enemy = actor(3, 0., 0., style)
            enemy.update(yaw=math.radians(162), recover_facing=True, recovery_turn_rate=math.radians(-12),
                         recovery_pose=["staff-turn-right-90", 19, 6])
            state = fresh()
            state.update(clock=20, wave=1, phase="fighting", players={"1": attacker, "2": peer}, enemies=[enemy])
            seats = [dict(slot=i, epoch=0, inputs=[]) for i in (1, 2)]
            if bolt:
                state["bolts"] = [dict(pos=[0., 1.2, -0.55], dir=[0., 0., 1.], damage=14, life=2)]
            else:
                attacker.update(clip="overhead", age=3, duration=10, serial=17)
            turns = []
            for _ in range(15):
                previous = enemy["yaw"]
                _, frame = step(state, seats, k)
                row = next(a for a in frame["actors"] if a["slot"] == 3)
                turns.append(math.degrees(math.remainder(row["yaw"] - previous, math.tau)))
                assert row["health"] == (86 if bolt else 68)
                if row["clip"] in (*CUTS, "staff-strike"):
                    break
                assert row["clip"] == "stagger"
            assert row["clip"] in (*CUTS, "staff-strike")
            assert math.isclose(turns[0], -6.) and math.isclose(turns[1], 0., abs_tol=1e-7)
            assert max(abs(t) for t in turns) <= 18.000001
            assert all(abs(a - b) <= 6.000001 for a, b in zip(turns, turns[1:]))


def simultaneous_cuts(k):
    for enemy_age, should_clash in ((4, True), (5, False)):
        player = actor(1, 0., 0., 0)
        player.update(clip="cut-right", serial=10, age=2, duration=10)
        enemy = actor(3, 0.2, 2.18, 0)
        enemy.update(clip="cut-left", serial=11, age=enemy_age, duration=13, yaw=math.pi)
        state = fresh()
        state.update(clock=20, phase="fighting", wave=1, players={"1": player}, enemies=[enemy])
        _, frame = step(state, [dict(slot=1, epoch=0, inputs=[])], k)
        clips = {row["clip"] for row in frame["actors"]}
        if should_clash:
            assert enemy.get("contact_kind") == "clash" and enemy["clash_source"] == 1
            assert any(clip.startswith("rebound-") for clip in clips)
        else:
            assert clips == {"cut-right", "cut-left"} and not frame["contacts"]
            assert (player["age"], enemy["age"]) == (3, 6)

    # A second seat stands closer than the attacker. Keep the duelist on
    # its committed bearing until the clash ends, then reacquire that seat.
    player = actor(1, 0., 0., 0)
    player.update(clip="cut-right", serial=10, age=2, duration=10)
    peer = actor(2, 1., 2., 0)
    enemy = actor(3, 0.2, 2.18, 0)
    enemy.update(clip="cut-left", serial=11, age=4, duration=13, yaw=math.pi)
    state = fresh()
    state.update(clock=20, phase="fighting", wave=1, players={"1": player, "2": peer}, enemies=[enemy])
    seats = [dict(slot=i, epoch=0, inputs=[]) for i in (1, 2)]
    for _ in range(3):
        _, frame = step(state, seats, k)
        row = next(row for row in frame["actors"] if row["slot"] == 3)
        assert row["clip"].startswith("clash-") and math.isclose(row["yaw"], math.pi)
    path = []
    previous = enemy["yaw"]
    for _ in range(12):
        _, frame = step(state, seats, k)
        row = next(row for row in frame["actors"] if row["slot"] == 3)
        turn = math.degrees(math.remainder(row["yaw"] - previous, math.tau))
        assert -18.000001 <= turn <= 0.
        path.append(row["clip"])
        previous = row["yaw"]
        if row["clip"] in CUTS:
            assert abs(turn) <= 6.000001
            break
    assert path[0] == "staff-turn-right-90" and path[-1] in CUTS
    assert math.isclose(enemy["yaw"], math.atan2(peer["x"] - enemy["x"], peer["z"] - enemy["z"]))

    # Change the nearest player mid-pivot, then restore the worker checkpoint.
    # The first step after the switch must keep the momentum of the planted foot.
    state = fresh()
    enemy = actor(3, 0., 0., 0)
    start_action(enemy, "stagger", 4, 0)
    enemy["rebound_pose"] = "clash-right"
    left = actor(1, -1., 0., 0)
    right = actor(2, 1.2, 0., 0)
    steps = []
    for tick in range(1, 30):
        if tick == 7:
            right["x"] = 0.8
            enemy = json.loads(json.dumps(enemy))
        state["clock"] = tick
        previous = enemy["yaw"]
        pursue(state, enemy, [left, right])
        steps.append(math.degrees(math.remainder(enemy["yaw"] - previous, math.tau)))
        if enemy["clip"] in CUTS:
            break
    assert all(abs(b - a) <= 6.000001 for a, b in zip(steps, steps[1:]))
    assert steps[5] < steps[6] < 0. and math.isclose(enemy["yaw"], math.pi / 2)
    assert enemy["clip"] in CUTS and "recover_facing" not in enemy

    player = actor(1, 0., 0., 0)
    enemy = actor(3, 0., 3., 0)
    enemy.update(clip="down-left", serial=10, age=1, duration=9, yaw=math.pi, riposte_step=0.45)
    state = fresh()
    state.update(clock=11, phase="fighting", wave=1, players={"1": player}, enemies=[enemy])
    step(state, [dict(slot=1, epoch=0, inputs=[])], k)
    assert enemy["age"] == 2 and math.isclose(enemy["z"], 3. - 0.45 * 0.5)


def draw_strafe_release(kernel):
    def packet(button="", side=0):
        return dict(forward=0, side=side, turn=0, look=0, pitch=0, button=button)

    for side in (-1, 1):
        for click_tick in range(4):
            for resteer in (False, True):
                state = fresh()
                seat = dict(slot=1, epoch=0, inputs=[])
                state, _ = step(state, [seat], kernel)
                state["players"]["1"]["style"] = 1
                for _ in range(4):
                    state, _ = step(state, [dict(seat, inputs=[packet(side=-side)])], kernel)
                for tick in range(4):
                    inputs = [packet("switch" if tick == 0 else "", side if tick <= click_tick else 0)]
                    if tick == click_tick:
                        inputs.append(packet("attack"))
                    if resteer and tick > click_tick:
                        inputs.append(packet(side=-side))
                    state, frame = step(state, [dict(seat, inputs=inputs)], kernel)
                    state = json.loads(json.dumps(state))
                    row = frame["actors"][0]
                    wanted = -side if resteer and click_tick < 3 else side
                    expected = ("cut-right" if wanted > 0 else "cut-left") if tick == 3 else "idle"
                    assert row["clip"] == expected, (side, click_tick, tick, resteer, row)

    # A distinct second press during the first moving cut survives key-up.
    for side in (-1, 1):
        opening = "cut-right" if side > 0 else "cut-left"
        for repress_age in (1, 2):
            state = fresh()
            seat = dict(slot=1, epoch=0, inputs=[])
            state, _ = step(state, [seat], kernel)
            state["players"]["1"]["style"] = 1
            for inputs in ([packet("switch", side)], [packet("attack", side)],
                           [packet("attack", side)], [packet("attack", side)]):
                state, frame = step(state, [dict(seat, inputs=inputs)], kernel)
            fighter = state["players"]["1"]
            assert (fighter["clip"], fighter.get("stride_swing")) == (opening, "opening")
            first_serial = fighter["serial"]
            until_link = math.ceil(fighter["duration"] * 0.72) - fighter["age"] + 1
            for age in range(1, until_link + 1):
                inputs = [packet(side=-side)]
                if age == repress_age:
                    inputs.extend([packet("attack", -side), packet(side=-side)])
                state, frame = step(state, [dict(seat, inputs=inputs)], kernel)
                state = json.loads(json.dumps(state))
                fighter = state["players"]["1"]
                if age < until_link:
                    assert (fighter["clip"], fighter["serial"]) == (opening, first_serial)
            assert (fighter["clip"], fighter.get("stride_swing")) == (RETURN_CUT[opening], "return"), fighter["clip"]

    # Strafe memory expires at the click, even with the draw still running.
    state = fresh()
    seat = dict(slot=1, epoch=0, inputs=[])
    state, _ = step(state, [seat], kernel)
    state["players"]["1"]["style"] = 1
    for inputs in ([packet(side=1)], [packet()], [packet("switch")], [packet("attack")], [], []):
        state, frame = step(state, [dict(seat, inputs=inputs)], kernel)
    assert frame["actors"][0]["clip"] == "overhead"


def damage_animation(k):
    # A shot at the apex should read on the torso while the same jump
    # keeps playing on the legs. The player can still attack on the next tick.
    for style, reaction in ((0, "saber-hit"), (1, "planted-stagger")):
        state = fresh()
        seat = dict(slot=1, epoch=0, inputs=[])
        state, _ = step(state, [seat], k)
        fighter = state["players"]["1"]
        fighter["style"] = style
        jump = dict(forward=0, side=0, turn=0, look=0, pitch=0, button="jump")
        state, _ = step(state, [dict(seat, inputs=[jump])], k)
        takeoff = fighter["takeoff"]
        for _ in range(11):
            state, _ = step(state, [seat], k)
        assert fighter["y"] > 0.5
        state.update(phase="fighting", wave=1, enemies=[actor(3, fighter["x"], fighter["z"] + 12., 2)])
        state["bolts"] = [dict(pos=[fighter["x"], fighter.get("ground", 0.) + fighter["y"] + 1., fighter["z"] + .6],
                               dir=[0., 0., -1.], hostile=True, damage=9, life=4)]
        state, frame = step(state, [seat], k)
        hit = state["clock"]
        for age in range(6):
            row = next(a for a in frame["actors"] if a["slot"] == 1)
            legs, = frame["lower_poses"]
            actual = (row["health"], row["clip"], row["serial"], row["elapsed_ms"])
            assert actual == (91, reaction, hit, age * 50), (actual, reaction, age)
            assert (legs["clip"], legs["serial"]) == ("jump", takeoff)
            if age == 0:
                resumed = json.loads(json.dumps(state))
                _, attack_frame = step(resumed, [dict(seat, inputs=[dict(jump, button="attack")])], k)
                assert attack_frame["actors"][0]["clip"] == ("fire" if style else "overhead")
                assert attack_frame["lower_poses"][0]["serial"] == takeoff
            state, frame = step(state, [seat], k)
        assert frame["actors"][0]["clip"] == "jump"
        fighter = state["players"]["1"]
        hurt(fighter, 12, state["clock"], "staff-impact")
        start_action(fighter, "stagger", 3, state["clock"])
        fighter["rebound_pose"] = "staff-impact"
        for age in range(1, 7):
            state, frame = step(state, [seat], k)
            assert frame["lower_poses"][0]["serial"] == takeoff
            expected = "staff-impact" if age <= 3 else "staff-impact-recovery" if age < 6 else "jump"
            assert frame["actors"][0]["clip"] == expected, (age, frame["actors"][0])
    for style in (0, 1):
        for side in (-1, 0, 1):
            state = fresh()
            seat = dict(slot=2, epoch=0, inputs=[dict(forward=0, side=side, turn=0, look=0, pitch=0, button="")])
            state, _ = step(state, [seat], k)
            fighter = state["players"]["2"]
            fighter["style"] = style
            state.update(phase="fighting", wave=1, enemies=[actor(3, 0., 9., 2)])
            state["bolts"] = [dict(pos=[fighter["x"], 1., fighter["z"]+.6], dir=[0., 0., -1.],
                                   hostile=True, damage=9, life=4)]
            state, frame = step(state, [seat], k)
            row = frame["actors"][0]
            expected = ("gunner-stride-hit" if side else "planted-stagger") if style else "saber-hit"
            assert (row["health"], row["clip"]) == (91, expected)
            state = json.loads(json.dumps(state))
            swapped, drawn = step(json.loads(json.dumps(state)), [
                dict(seat, inputs=[dict(seat["inputs"][0], button="switch")])
            ], k)
            assert drawn["actors"][0]["style"] == 1 - style
            assert drawn["actors"][0]["clip"] == "idle" and "damage_pose" not in swapped["players"]["2"]
            seat["inputs"][0].update(side=-side, button="attack")
            state, frame = step(state, [seat], k)
            if style:
                assert frame["actors"][0]["clip"] == "fire" and state["bolts"]
            else:
                assert frame["actors"][0]["clip"] == {-1: "cut-right", 0: "overhead", 1: "cut-left"}[side]
    # A bolt can land during a committed cut with a weapon switch buffered.
    # Damage and the contact arrive during the cut. The new draw owns its pose.
    for cut in ("cut-left", "cut-right"):
        state = fresh()
        seat = dict(slot=1, epoch=0, inputs=[])
        state, _ = step(state, [seat], k)
        fighter = state["players"]["1"]
        attack(fighter, cut, 8, state["clock"])
        state.update(phase="fighting", wave=1, enemies=[actor(3, 0., 12., 2)])
        for age in range(1, 13):
            inputs = []
            if age == 7:
                state["bolts"] = [dict(pos=[fighter["x"], 1., fighter["z"] + .6], dir=[0., 0., -1.],
                                       hostile=True, damage=9, life=4)]
                inputs.append(dict(forward=0, side=0, turn=0, look=0, pitch=0, button="switch"))
            state, frame = step(state, [dict(seat, inputs=inputs)], k)
            row = frame["actors"][0]
            if age >= 7:
                assert row["health"] == 91
            if age == 7:
                assert any(c.get("bolt_direction") for c in frame["contacts"] if c["slot"] == 1)
                state = json.loads(json.dumps(state))
            if age <= 8:
                assert (row["style"], row["clip"]) == (0, cut)
            else:
                assert (row["style"], row["clip"]) == (1, "idle"), row
            if age == 9:
                # Damage on the new grip still plays its own reaction.
                replay = json.loads(json.dumps(state))
                defender = replay["players"]["1"]
                replay["bolts"] = [dict(pos=[defender["x"], 1., defender["z"] + .6], dir=[0., 0., -1.],
                                        hostile=True, damage=9, life=4)]
                _, struck = step(replay, [seat], k)
                assert (struck["actors"][0]["health"], struck["actors"][0]["clip"]) == (82, "planted-stagger")
    # A bolt landing as the saber winds down must be visible on that frame.
    # Keep the movement and input windows live through the torso reaction.
    for cut in ("cut-left", "cut-right"):
        state = fresh()
        seat = dict(slot=1, epoch=0, inputs=[])
        state, _ = step(state, [seat], k)
        fighter = state["players"]["1"]
        attack(fighter, cut, 8, state["clock"])
        for _ in range(10):
            state, frame = step(state, [seat], k)
            if frame["actors"][0]["clip"] == "recover-" + cut:
                break
        assert frame["actors"][0]["clip"] == "recover-" + cut
        state.update(phase="fighting", wave=1, enemies=[actor(3, 0., 12., 2)])
        state["bolts"] = [dict(pos=[fighter["x"], 1., fighter["z"] + .6], dir=[0., 0., -1.],
                               hostile=True, damage=9, life=4)]
        state, frame = step(state, [seat], k)
        hit = state["clock"]
        for age in range(7):
            row = frame["actors"][0]
            assert row["health"] == 91
            if age < 6:
                assert (row["clip"], row["serial"], row["elapsed_ms"]) == ("saber-hit", hit, age * 50), row
            else:
                assert row["clip"] == "idle"
            if age == 0:
                redirect = dict(forward=0, side=1, turn=0, look=0, pitch=0, button="attack")
                _, resumed = step(json.loads(json.dumps(state)), [dict(seat, inputs=[redirect])], k)
                assert resumed["actors"][0]["clip"] == "cut-right"
            state, frame = step(json.loads(json.dumps(state)), [seat], k)
    # A bolt can land during the recovery from a staff hit. The new flinch
    # starts on the bolt contact frame without extending the player's stun.
    state = fresh()
    p = actor(1, 0., 0., 0)
    hurt(p, 12, 7, "staff-impact")
    start_action(p, "stagger", 3, 7)
    p["rebound_pose"] = "staff-impact"
    state.update(clock=7, phase="fighting", wave=1, players={"1": p},
                 enemies=[actor(3, 0., 8., 2)],
                 bolts=[dict(pos=[0., 1., 0.6], dir=[0., 0., -1.], hostile=True, damage=9, life=4)])
    seat = dict(slot=1, epoch=0, inputs=[])
    for elapsed in (0, 50, 100, 150):
        state, frame = step(state, [seat], k)
        row = next(r for r in frame["actors"] if r["slot"] == 1)
        assert row["health"] == 79 and p["clash"][0] == 8
        assert (row["clip"], row["serial"], row["elapsed_ms"]) == ("stagger", 8, elapsed)
        if elapsed == 150:
            assert p["clip"] == "idle"
    state = fresh()
    state, _ = step(state, [seat], k)
    p = state["players"]["1"]
    hurt(p, 15, state["clock"], "staff-impact")
    for age in range(1, 7):
        state, frame = step(state, [seat], k)
        row = frame["actors"][0]
        assert p["clip"] == "idle" and p["health"] == 85
        if age < 6:
            assert (row["clip"], row["elapsed_ms"], row["duration_ms"]) == ("staff-impact-recovery", age * 50, 300)
        else:
            assert row["clip"] == "idle"
    hurt(p, 85, state["clock"])
    state["phase"] = "defeat"
    checkpoint = json.dumps(state)
    for preset, duration in ((None, 1600), ("ewok", 500), ("jawa", 733)):
        state = json.loads(checkpoint)
        defeated = dict(seat, short_preset=preset, short_rig=bool(preset))
        for age in range(1, 36):
            state, frame = step(state, [defeated], k)
            row = frame["actors"][0]
            assert row["health"] == 0 and row["clip"] == "down"
            assert (row["elapsed_ms"], row["duration_ms"]) == (min(age * 50, duration), duration)
    print("PASS damage flinch releases independently of controls and defeat holds the completed fall")
    # A revive restores control immediately, even for a rig with a long get-up.
    for preset, duration in ((None, 2750), ("jawa", 1350), ("ewok", 4200)):
        for event in ("strafe", "attack", "damage"):
            state = fresh()
            body = actor(1, 0., 0., 0)
            hurt(body, 100, 0)
            state.update(phase="fighting", wave=1, players={"1": body})
            seats = [dict(slot=1, epoch=0, short_preset=preset, short_rig=bool(preset), inputs=[]),
                     dict(slot=2, epoch=0, inputs=[])]
            state, frame = step(state, seats, k)
            row, ally = frame["actors"][:2]
            assert (row["health"], row["clip"], row["duration_ms"]) == (35, "rise", duration)
            assert ally["clip"] == "idle"
            state = json.loads(json.dumps(state))
            if event == "damage":
                hurt(state["players"]["1"], 10, state["clock"], "staff-impact")
            else:
                seats[0]["inputs"] = [dict(forward=0, side=int(event == "strafe"), turn=0, look=0,
                                           pitch=0, button="attack" if event == "attack" else "")]
            state, frame = step(state, seats, k)
            row = frame["actors"][0]
            assert row["clip"] == {"strafe": "walk", "attack": "overhead", "damage": "staff-impact-recovery"}[event], (event, row)
            assert "recovery_pose" not in state["players"]["1"]
    print("PASS restored fighters can move, swing or take a fresh hit on the first tick of each rig's get-up")

    for party_wipe in (False, True):
        state = fresh()
        state.update(phase="defeat" if party_wipe else "intermission", wait=100)
        p = actor(1, 0., 0., 0)
        p.update(y=0.6, vy=1.8, vx=1.4, yaw=0.3)
        hurt(p, 100, 0)
        state["players"]["1"] = p
        seats = [dict(slot=1, epoch=0, inputs=[dict(forward=1, side=1, turn=1, look=900, pitch=0, button="attack")])]
        if not party_wipe:
            seats.append(dict(slot=2, epoch=0, inputs=[]))
        heights = []
        for tick in range(45):
            if tick == 5:
                state = json.loads(json.dumps(state))
            state, frame = step(state, seats, k)
            row = next(r for r in frame["actors"] if r["slot"] == 1)
            heights.append(row["y"])
            assert row["clip"] == "down" and row["health"] == 0 and row["yaw"] == 0.3
            assert row["z"] == 0. and row["x"] > 0.
            if tick == 32:
                settled = row["x"]
        assert heights[1] > heights[0] and max(heights) > 0.7 and heights[-1] == 0.
        assert row["x"] == settled and state["players"]["1"]["vx"] == 0.
    state = fresh()
    state.update(phase="intermission", wait=100)
    enemy = actor(3, 1., 3., 2)
    enemy.update(y=0.5, vy=-0.8, vz=1.2)
    hurt(enemy, 100, 0)
    state["enemies"] = [enemy]
    for tick in range(1, 34):
        state, frame = step(state, [seat], k)
        fallen = [r for r in frame["actors"] if r["slot"] == 3]
        if tick < 32:
            assert len(fallen) == 1 and fallen[0]["clip"] == "down"
        else:
            assert not fallen
    assert enemy["y"] == 0. and enemy["z"] > 3.2 and enemy["vz"] == 0.
    print("PASS airborne defeat carries momentum to ground, ignores steering and settles across checkpoint restore")


def versus_combat(kernel):
    from engine.versus import SLOTS, TEAMS, opponents
    colors = json.loads((ROOT / "fx/match-beam-colors.json").read_bytes())
    assert colors.keys() == TEAMS.keys()
    for match, teams in TEAMS.items():
        slots = [str(slot) for slot in SLOTS[:len(teams)]]
        assert set(colors[match]) == set(slots)
        for i, slot in enumerate(slots):
            for j, peer in enumerate(slots):
                assert (colors[match][slot] == colors[match][peer]) == (teams[i] == teams[j])
    mode = "2v2"
    fighter = actor(1, 0., 0., 0)
    fighter.update(clip="cut-left", duration=8)
    ally = actor(2, 0., 1., 0)
    enemy = actor(31, 0., 1., 0)
    for age in range(1, 9):
        fighter["age"] = age
        melee(fighter, opponents(mode, 1, [fighter, ally, enemy]), age)
    assert ally["health"] == 100 and enemy["health"] == 68 and enemy["saber_source"] == 1

    # The defender becomes the source on a parry. The reflected shot can
    # hit the original shooter while the defender's teammates stay safe.
    state = dict(fresh(), versus=mode)
    fighter.update(style=1, clip="idle")
    enemy.update(clip="guard", age=1, yaw=math.pi)
    enemy["z"] = 1.
    ally["x"] = 2.
    defender_ally = actor(32, 0., 1.1, 0)
    shoot(state, fighter, kernel, 0)
    for _ in range(6):
        state["clock"] += 1
        projectiles(state, None, [fighter, ally, enemy, defender_ally])
    assert fighter["health"] == 86 and ally["health"] == 100 and enemy["health"] == 68
    assert defender_ally["health"] == 100
    print("PASS team saber damage and hostile bolt reflection")


def verify_worker_retry_clock():
    from io import BytesIO
    from unittest.mock import Mock, patch
    import server

    clock = Mock()
    now = 0.
    accepted = []
    rejected = []

    def advance(seconds):
        nonlocal now
        now += seconds

    def frame(client, kernel, career_kernels=None):
        if len(accepted) == 12:
            raise StopIteration
        advance(0.028 if len(accepted) == 3 else 0.008)
        if accepted and now - accepted[-1] < 0.040:
            rejected.append(now)
            raise HTTPError("", 530, "", {}, BytesIO(b"stale or early frame"))
        accepted.append(now)
        return True

    clock.monotonic.side_effect = lambda: now
    clock.sleep.side_effect = advance
    profile = Mock()
    profile.read_bytes.return_value = b"{}"
    with (patch.object(server, "time", clock), patch.object(server, "tick", frame),
          patch.object(server, "Client"), patch.object(server, "Kernel"),
          patch("engine.navigation.Navigation")):
        try:
            server.serve(profile, None, None)
        except StopIteration:
            pass
    assert len(accepted) == 12 and len(rejected) == 1
    assert all(math.isclose(b - a, 0.050) for a, b in zip(accepted[4:], accepted[5:]))
    print("PASS worker resumes 20 Hz after a rejected frame")


def moving_recovery_backhand(kernel):
    # At mid-cut the chase-camera saber crossed a standing duelist at
    # (+0.59, +1.43) relative to the moving fighter's root.
    for serial, side, vx, y, preset, crosses in (
        (10, -1, 5.8, 0., "", True), (10, 0, 0., 0., "", False),
        (10, -1, -5.8, 0., "", False), (10, -1, 5.8, 0., "jawa", False),
        (10, -1, 5.8, 0.5, "", False),
        (11, -1, 5.8, 0., "", False),  # A scrape retains the earlier recovery serial.
    ):
        fighter = actor(1, 0., 0., 0)
        fighter.update(clip="walk", epoch=0, serial=serial, recovery_pose=["recover-cut-right", 10, 9],
                       last_cut="cut-right", follow_until=11, vx=vx, y=y, short_preset=preset)
        packet = dict(forward=0, side=side, turn=0, look=0, pitch=0, button="attack")
        controls(dict(fresh(), clock=13, players={"1": fighter}), fighter, dict(epoch=0, inputs=[packet]), kernel)
        assert (fighter["clip"], fighter["duration"]) == ("cut-left", LINK_TICKS)
        fighter = json.loads(json.dumps(fighter))
        fighter.update(age=0.5 * LINK_TICKS, x=0., y=0., z=0.)
        segment = blade(fighter, 1.)
        for x, z, expected in ((0.59, 1.43, crosses), (1.50, 1.43, False), (0.59, 2.15, False)):
            point = saber_body_contact(*segment, actor(2, x, z, 0), core_radius=SABER_CORE_RADIUS)
            assert (point is not None) == expected, (serial, side, vx, preset, x, z, point)
        if crosses:
            # Seven displayed mid-cut samples crossed the inner probe and
            # cleared the outer one. Check both with the duelist facing us.
            for yaw in (0., math.pi / 2):
                fighter["yaw"] = yaw
                for lateral, expected in ((0.30, True), (1.0, False)):
                    target = actor(2, lateral * math.cos(yaw) + 1.45 * math.sin(yaw),
                                   1.45 * math.cos(yaw) - lateral * math.sin(yaw), 0)
                    target["yaw"] = yaw + math.pi
                    hit = saber_body_contact(*blade(fighter, 1.), target, core_radius=SABER_CORE_RADIUS)
                    assert (hit is not None) == expected, (yaw, lateral, hit)
            fighter.update(yaw=0., age=0.375 * LINK_TICKS)
            for pitch, x, z, expected in ((-0.55, 0.02, 1.45, True), (0.55, -0.27, 1.40, False)):
                fighter["pitch"] = pitch
                target = actor(2, x, z, 0)
                target["yaw"] = math.pi
                hit = saber_body_contact(*blade(fighter, 1.), target, core_radius=SABER_CORE_RADIUS)
                assert (hit is not None) == expected, (pitch, hit)
            # Aiming rotates the animated grip and edge about the same chest axis.
            fighter.update(x=-3., ground=2., z=4.)
            for yaw in (0., 0.73, math.pi / 2):
                fighter.update(yaw=yaw, pitch=0., age=0.625 * LINK_TICKS)
                level = blade(fighter, 1.)
                for pitch in (-1.28, -0.55, 0.55, 1.28):
                    fighter["pitch"] = pitch
                    aimed = blade(fighter, 1.)
                    assert math.isclose(math.dist(*aimed), 0.99)
                    for flat, tilted in zip(level, aimed):
                        dx, dy, dz = (b - a for a, b in zip(flat, tilted))
                        assert math.isclose(dx * math.cos(yaw) - dz * math.sin(yaw), 0., abs_tol=1e-9)
                        pivot = (fighter["x"], fighter["ground"] + fighter["y"] + 1.30, fighter["z"])
                        assert math.isclose(math.dist(flat, pivot), math.dist(tilted, pivot))
                        assert dy * pitch > 0.
                    fighter["pitch"] = max(-1., min(1., pitch))
                    assert blade(fighter, 1.) == aimed
        start_action(fighter, "idle", 0, 21)
        assert "moving_backhand_restart" not in fighter
    print("PASS moving backhand recovery crosses the rendered target and clears outside probes")


def moving_recovery_forehand(kernel):
    for velocity, height, preset, serial, repeats in (
        (-5.8, 0., "", 10, True), (5.8, 0., "", 10, False),
        (-5.8, 0.5, "", 10, False), (-5.8, 0., "jawa", 10, False),
        (-5.8, 0., "", 11, False),
    ):
        fighter = actor(1, 0., 0., 0)
        fighter.update(clip="walk", epoch=0, serial=serial, recovery_pose=["recover-cut-right", 10, 9],
                       last_cut="cut-right", follow_until=11, vx=velocity, y=height, short_preset=preset)
        command = dict(forward=0, side=1, turn=0, look=0, pitch=0, button="attack")
        controls(dict(fresh(), clock=13, players={"1": fighter}), fighter, dict(epoch=0, inputs=[command]), kernel)
        assert bool(fighter.get("moving_forehand_restart")) == repeats
        if repeats:
            fighter = json.loads(json.dumps(fighter))
            fighter.update(age=0.5 * LINK_TICKS, x=0., z=0.)
            for yaw in (0., math.pi / 2):
                fighter["yaw"] = yaw
                for x, z, expected in ((-0.9, 0.88, True), (0.6, 1.0, False)):
                    target = actor(2, x * math.cos(yaw) + z * math.sin(yaw),
                                   z * math.cos(yaw) - x * math.sin(yaw), 0)
                    target["yaw"] = yaw + math.pi
                    contact = saber_body_contact(*blade(fighter, 1.), target, core_radius=SABER_CORE_RADIUS)
                    assert (contact is not None) == expected, (yaw, x, z)
        start_action(fighter, "idle", 0, 21)
        assert "moving_forehand_restart" not in fighter
    print("PASS repeated moving forehand crosses the recovering arm's side and clears the opposite shoulder")


def charged_pistol(kernel):
    def frame(state, fighter, *buttons, epoch=0):
        state["clock"] += 1
        commands = [dict(forward=0, side=0, turn=0, look=0, pitch=0, button=b) for b in buttons]
        controls(state, fighter, dict(epoch=epoch, inputs=commands), kernel)

    for hold, power in ((0, 1), (7, 1), (8, 2), (16, 4), (20, 5), (28, 5)):
        state, fighter = fresh(), actor(1, 0., 0., 1)
        if hold:
            frame(state, fighter, "secondary")
            for _ in range(hold - 1):
                frame(state, fighter, "")
            fighter = json.loads(json.dumps(fighter))
            assert not state["bolts"]
            frame(state, fighter, "release-charge")
        else:
            frame(state, fighter, "secondary", "release-charge")
        assert len(state["bolts"]) == 1 and fighter["duration"] == 6 + power
        bolt, = state["bolts"]
        assert bolt["damage"] == kernel.lib.bryar_damage(14, power)
        z = 0.
        while state["bolts"]:
            trace, = projectiles(state)
            assert trace[2] == z and z < trace[5] <= z + BRYAR_SPEED * DT
            z = trace[5]
        assert math.isclose(z, 13.5)
        for _ in range(14):
            frame(state, fighter, "release-charge")
        assert not state["bolts"]
    for cancel in ("switch", "stagger", "epoch"):
        state, fighter = fresh(), actor(1, 0., 0., 1)
        frame(state, fighter, "secondary")
        if cancel == "stagger":
            start_action(fighter, cancel, 3, state["clock"])
        elif cancel == "switch":
            frame(state, fighter, cancel)
        for _ in range(12):
            frame(state, fighter, "release-charge", epoch=int(cancel == "epoch"))
        assert not state["bolts"]
    # A tap during recoil queues a single shot at the power it had on release.
    state, fighter = fresh(), actor(1, 0., 0., 1)
    frame(state, fighter, "attack")
    frame(state, fighter, "secondary", "release-charge")
    for _ in range(20):
        frame(state, fighter, "")
    assert [b["damage"] for b in state["bolts"]] == [14, kernel.lib.bryar_damage(14, 1)]
    print("PASS charged pistol release, recoil buffering, cancellation, exact range and restore")


def rules(kernel):
    verify_worker_retry_clock()
    # A shot fired between waves travels one segment per tick, including
    # the tick that opens the doors for the next wave.
    blaster = Kernel(kernel)
    charged_pistol(blaster)
    moving_recovery_backhand(blaster)
    moving_recovery_forehand(blaster)
    state = dict(fresh(), wait=2)
    state["players"]["1"] = actor(1, 0., 0., 1)
    state["players"]["1"]["yaw"] = math.pi / 2  # Clear of the incoming wave.
    shoot(state, state["players"]["1"], blaster, 0)
    origin = state["bolts"][0]["pos"]
    for phase in ("intermission", "fighting"):
        state, scene = step(state, [dict(slot=1, epoch=0, inputs=[])], blaster)
        assert state["phase"] == phase and scene["bolt_trail_count"] == 1
        trace = scene["trails"][0]
        assert trace[:3] == origin and math.isclose(math.dist(origin, trace[3:]), BRYAR_SPEED * DT)
        origin = trace[3:]
    versus_combat(Kernel(kernel))
    crossfire()
    staff_counters()
    # Two hits in one tick push toward a wall and along it. A checkpoint
    # between the hit and the recovery steps must preserve both impulses.
    class Wall:
        def slide(self, fighter, dx, dz, *, player_clearance=False):
            fighter["x"] = min(.05, fighter["x"] + dx)
            fighter["z"] += dz
    wall = Wall()
    raider = actor(3, 0., 0., 2)
    for attacker in (actor(1, -1., 0., 0), actor(2, .036, -1., 0)):
        push(raider, attacker, .18, wall, saber_hit_tick=5)
    for tick_number, displacement in ((5, .036), (6, .1224), (7, .18)):
        raider = json.loads(json.dumps(raider))
        advance_saber_recoil(raider, tick_number, wall)
        assert math.isclose(raider["x"], min(.05, displacement))
        assert math.isclose(raider["z"], displacement)
    assert "saber_recoil" not in raider

    # A fighter can pass through the target's center later in the hit tick.
    # Direction comes from the sampled contact, even for a finishing cut.
    for before, after in ((-.18, .12), (0., 0.)):
        attacker = actor(1, 0., after, 0)
        attacker.update(clip="cut-right", age=5, duration=8)
        target = actor(3, 0., 0., 2)
        target["health"] = 20
        path = {1: [(0., z, None, 0., 0., 0.) for z in (before, after)]}
        melee(attacker, [target], 5, paths=path)
        assert target["clip"] == "down"
        for tick in (6, 7):
            advance_saber_recoil(target, tick, None)
        assert target["z"] > .10 and target["x"] < -.10
        assert math.isclose(math.hypot(target["x"], target["z"]), .18)

    # Both cuts hit the same raider. The return carries it the other way
    # across the attacker's sightline, including at a rotated world heading.
    for yaw in (0., 1.2):
        fighter = actor(1, 0., 0., 0)
        fighter["yaw"] = yaw
        target = actor(3, 1.15 * math.sin(yaw), 1.15 * math.cos(yaw), 2)
        for clip, sign, tick in (("cut-left", 1, 0), ("cut-right", -1, 8)):
            start_action(fighter, clip, 8, tick)
            x, z = target["x"], target["z"]
            for age in range(1, 9):
                fighter["age"] = age
                melee(fighter, [target], tick + age)
                if fighter["landed"]:
                    break
            assert fighter["landed"]
            for offset in (1, 2):
                advance_saber_recoil(target, tick + age + offset, None)
            dx, dz = target["x"] - x, target["z"] - z
            assert sign * (dx * math.cos(yaw) - dz * math.sin(yaw)) > .10
            assert dx * math.sin(yaw) + dz * math.cos(yaw) > .10
            assert math.isclose(math.hypot(dx, dz), .18)

    for style in range(5):
        for health in (20, 100):
            attacker = actor(1, 0., -1., 0)
            attacker.update(clip="overhead", age=4, duration=10)
            target = actor(3, 0., 0., style)
            target["health"] = health
            melee(attacker, [target], 5, None)
            assert target["health"] == max(0, health - 32)
            assert math.isclose(target["z"], .036)
            for tick, distance in ((6, .1224), (7, .18)):
                target = json.loads(json.dumps(target))
                advance_saber_recoil(target, tick, None)
                assert math.isclose(target["z"], distance)

    for clip, sign in (("cut-left", 1), ("cut-right", -1)):
        fighter = actor(1, 0, 0, 0)
        fighter.update(clip=clip, duration=8)
        def at(phase):
            position = phase * fighter["duration"]
            fighter["age"] = math.floor(position) + 1
            return blade(fighter, position % 1)
        delay = 0.075 if clip == "cut-left" else 0.
        assert at(0.21 + delay) is None and at(0.73 + delay) is None
        assert at(0.54 + delay)[1][0] * sign < 0 < at(0.58 + delay)[1][0] * sign
        if clip == "cut-left":
            outside, outside_tip = at(.30)
            center, center_tip = at(.63)
            across, across_tip = at(.75)
            assert outside[0] < -.55 and outside_tip[0] < outside[0] - .90
            assert center[2] > .55 and center[1] < outside[1]
            assert across[0] > .20 and across_tip[0] > across[0] + .78
            # The edge has already crossed the aim line while the wrist
            # is still on the incoming side.
            assert center[0] < 0. < center_tip[0]
            for grip, end in ((outside, outside_tip), (center, center_tip), (across, across_tip)):
                assert math.isclose(math.dist(grip, end), .99)
    print("PASS linked saber sweeps cross forward during the displayed return cut")
    for stage, sweeps in STRIDE_SWEEPS.items():
        for clip, (start_phase, end_phase, start_yaw, end_yaw) in sweeps.items():
            fighter = actor(1, 0., 0., 0)
            fighter.update(clip=clip, duration=10 if stage == "opening" else 8, stride_swing=stage)
            if stage == "opening" and clip == "cut-left":
                assert blade(dict(fighter, age=4), .25) is None
                for age, limits in ((4, (-1.18, -.92)), (6, (-.10, .14)), (8, (.87, 1.08))):
                    grip, tip = blade(dict(fighter, age=age), 1.)
                    assert limits[0] < tip[0] < limits[1] and 1.09 < grip[1] < 1.21
                    assert math.isclose(math.dist(grip, tip), .99)
                fighter["short_preset"] = "ewok"
            if stage == "opening" and clip == "cut-right":
                fighter["age"] = 3
                assert blade(fighter, 1.) is None
                for position, bounds in ((4., (.60, .85)), (5.5, (-.05, .35)), (7.8, (-1.25, -.96))):
                    fighter["age"] = math.floor(position) + 1
                    hilt, tip = blade(fighter, position % 1.)
                    assert bounds[0] <= tip[0] <= bounds[1], (position, tip)
                    assert 1.08 < hilt[1] < 1.21 and math.isclose(math.dist(hilt, tip), .99)
                # The lower wrist on compact actors retains its earlier guard.
                fighter["short_preset"] = "ewok"
            if stage == "return" and clip == "cut-left":
                # Actor-local SWG backhand samples at 120, 200, 240 and
                # 300 ms. The tip overtakes the wrist across the aim line.
                for phase, (lo, hi) in ((.30, (-1.52, -1.40)), (.50, (-.78, -.30)),
                                        (.60, (-.14, .32)), (.75, (.89, 1.14))):
                    position = phase * fighter["duration"]
                    fighter["age"] = math.floor(position) + 1
                    grip, tip = blade(fighter, position % 1.)
                    assert 1.08 <= grip[1] <= 1.13 and lo <= tip[0] <= hi
                    assert math.isclose(math.dist(grip, tip), .99)
                    if phase == .50:
                        assert tip[1] < grip[1] and grip[2] > .55
                # Compact rigs keep the earlier side guards.
                fighter["short_preset"] = "ewok"
            progress = []
            for u in (0.0001, 0.25, 0.5, 0.75, 0.9999):
                position = (start_phase + u * (end_phase - start_phase)) * fighter["duration"]
                fighter["age"] = math.floor(position) + 1
                _, tip = blade(fighter, position % 1)
                yaw = -math.atan2(tip[0], tip[2])
                progress.append((yaw - start_yaw) / (end_yaw - start_yaw))
            if stage == "return" and clip == "cut-right":
                # Both humanoid views carry this guard about 1.08 m to the side.
                start = start_phase * fighter["duration"]
                fighter["age"] = math.floor(start) + 1
                grip, tip = blade(fighter, start % 1.)
                assert 1.05 < tip[0] < 1.12 and .20 < grip[0] < .32
                # Actor-local tip positions from the first-person and chase
                # traces at 150, 200 and 250 ms of the 400 ms moving return.
                for age, (low, high) in ((3, (.40, .70)), (4, (-.52, -.12)), (5, (-1.23, -.90))):
                    fighter["age"] = age
                    emitter, tip = blade(fighter, 1.)
                    assert low <= tip[0] <= high and math.isclose(math.dist(emitter, tip), .99)
                    assert 1.10 < emitter[1] < 1.17 and emitter[0] < .08
                for preset in ("jawa", "ewok"):
                    short = dict(fighter, age=math.floor(start) + 1, short_preset=preset)
                    _, tip = blade(short, start % 1)
                    assert math.isclose(-math.atan2(tip[0], tip[2]), start_yaw)
                # Check the tip against both camera traces at 150, 200 and
                # 250 ms, allowing for frame sampling between client poses.
                for preset, wrist_reach, bands in (
                    ("ewok", .54, ((.19, .71), (-.71, -.10), (-1.24, -.94))),
                    ("jawa", .43, ((.60, .68), (-.38, -.17), (-1.13, -.87))),
                ):
                    for age, (left, right) in enumerate(bands, 3):
                        short = dict(fighter, short_preset=preset, age=age)
                        hilt, tip = blade(short, 1.)
                        assert left <= tip[0] <= right
                        if preset == "jawa":
                            # The forehand descends through the three sampled
                            # bearings. Check both ends of the damaging segment.
                            wrist, edge = ((.74, 1.07), (.68, .82), (.66, .73))[age - 3]
                            assert abs(hilt[1] - wrist) < .035 and abs(tip[1] - edge) < .07
                        else:
                            assert .54 <= hilt[1] <= .62
                        assert math.isclose(math.hypot(hilt[0], hilt[2]), wrist_reach)
                        assert math.isclose(math.dist(hilt, tip), .99)
                        short.update(y=.35, ground=.75)
                        lifted_hilt, lifted_tip = blade(short, 1.)
                        assert all(math.isclose(b[1] - a[1], 1.10)
                                   for a, b in ((hilt, lifted_hilt), (tip, lifted_tip)))
            else:
                assert progress[0] < 0.001
            assert progress == sorted(progress)
            if stage == "return" and clip == "cut-right":
                finish = end_phase * fighter["duration"]
                _, end = blade(dict(fighter, age=math.floor(finish) + 1), finish % 1.)
                assert end[0] < -1.28
            else:
                assert progress[-1] > 0.999
            if stage == "opening":
                assert progress[2] < 0.5
            elif clip != "cut-right":
                assert progress[2] > 0.5
    print("PASS moving openers and returns reach both guards with distinct center timing")
    # Reconstruct the first 150 ms after the held-attack reversal. The wide
    # guard used to clear the previously struck body for one sample, then
    # damage it again. A fresh target in front still meets the return.
    fighter = actor(1, 2.3436, 8., 0)
    fighter.update(clip="cut-right", duration=8, serial=126, stride_swing="return",
                   overlap_from_cut=[3])
    outside = actor(3, 3.7302, 9.3243, 2)
    outside["health"] = 68
    inside = actor(4, 2.25, 9.45, 2)
    for age, x in enumerate((2.3239, 2.1867, 1.9576), 2):
        path = [(xx, 8., 1, 0., 0., 0.) for xx in (fighter["x"], x)]
        fighter.update(age=age, x=x)
        melee(fighter, [outside, inside], 124 + age, paths={1: path})
    assert (outside["health"], inside["health"]) == (68, 68)
    print("PASS humanoid strafe reversal clears the previous contact and reaches a fresh target")
    # Recorded travel through the center of the return. The front target
    # enters the blade on tick four. The farther target stays outside.
    fighter = actor(1, -.09, 0., 0)
    fighter.update(clip="cut-right", duration=8, serial=98, stride_swing="return")
    front, far = actor(3, .18, 1.62, 2), actor(4, -.05, 2.10, 2)
    for age, x in enumerate((0., .06, .01, -.14, -.39), 2):
        path = [(xx, 0., 1, 0., 0., 0.) for xx in (fighter["x"], x)]
        fighter.update(age=age, x=x)
        melee(fighter, [front, far], 98 + age, paths={1: path})
        assert front["health"] == (100 if age < 4 else 68) and far["health"] == 100
    print("PASS moving right return reaches the front target on the displayed crossing tick")
    pack = json.loads((ROOT / "action-pack.json").read_bytes())
    assert "gunner-stride-hit" in pack["moving_hit_clips"]
    for style in ("1", "4"):
        assert pack["overrides"][style]["gunner-stride-hit"] == pack["walk_upper"][style]
    swings = pack["view_swings"]
    for cut, opposite in (("cut-left", "cut-right"), ("cut-right", "cut-left")):
        start, end = swings[cut]
        assert end == swings[opposite][0] and swings["ready-" + cut] == [start, start]

        def blade_axis(angles):
            yaw, pitch, roll = map(math.radians, angles)
            x = -math.sin(roll)
            y = math.cos(pitch) * math.cos(roll)
            z = math.sin(pitch) * math.cos(roll)
            return (
                math.cos(yaw) * x + math.sin(yaw) * z,
                y,
                -math.sin(yaw) * x + math.cos(yaw) * z,
            )

        first, last = blade_axis(start), blade_axis(end)
        assert first[0] * last[0] < -0.25 and math.isclose(first[2], 0.62, abs_tol=1e-5)

        # The entire grip orientation rotates about view Z: all three entries
        # of its depth row must be identical for start and finish. This makes
        # slerp preserve the depth of every point on the rigid blade.
        def depth_row(angles):
            yaw, pitch, roll = map(math.radians, angles)
            return (
                -math.sin(yaw) * math.cos(roll)
                + math.cos(yaw) * math.sin(pitch) * math.sin(roll),
                blade_axis(angles)[2],
                math.cos(yaw) * math.cos(pitch),
            )

        assert (
            max(abs(a - b) for a, b in zip(depth_row(start), depth_row(end))) < 0.00001
        )
    print(
        "PASS horizontal swipes cross the view, preserve blade depth, and share their return poses"
    )
    target = actor(3, 0., 0., 2)
    target["ground"] = 2.
    for origin, direction, expected in (
        ([0., 4., 0.], [0., -1., 0.], 0.17),
        ([0., 1.5, 0.], [0., 1., 0.], 0.44),
        ([0., 3., 0.], [1., 0., 0.], 0.),
        ([0.381, 3., -0.45], [0., 0., 1.], None),
        ([0., 3., 1.4], [0., 0., -1.], None),
    ):
        t = bolt_body_entry(origin, direction, 0.9, target)
        assert (t is None if expected is None else math.isclose(t, expected, abs_tol=1e-9))
    # Both targets fall in one old sample bin. Resolve the nearer surface
    # regardless of which target appears first in the encounter roster.
    for order in ((0.81, 0.80), (0.80, 0.81)):
        state = fresh()
        state["enemies"] = [actor(i, 0., z, 2) for i, z in enumerate(order, 3)]
        state["bolts"] = [dict(pos=[0., 1., 0.], dir=[0., 0., 1.], life=2, damage=14)]
        trace = projectiles(state)[0]
        assert math.isclose(trace[5], 0.42)
        assert all(e["health"] == (86 if e["z"] == 0.80 else 100) for e in state["enemies"])
    k = Kernel(kernel)
    # An airborne teammate can be preparing another cut when the round
    # ends. Land from the existing velocity and discard the buffered inputs.
    teammate = actor(2, 0., 0., 0)
    teammate.update(clip="ready-cut-right", duration=2, age=1, y=.5, vy=1., energy=80,
                    primary_down=True, queued="switch", jump_until=8)
    for tick in range(1, 25):
        sample = dict(forward=1, side=1, turn=1, look=500, pitch=50, button="attack")
        controls(dict(phase="finished", clock=tick), teammate, dict(epoch=0, inputs=[sample]), k)
        assert teammate["clip"] == "idle" and teammate["style"] == 0 and teammate["energy"] == 80
        assert (teammate["x"], teammate["z"], teammate["yaw"], teammate["pitch"]) == (0., 0., 0., 0.)
    assert teammate["y"] == teammate["vy"] == 0.
    # Reverse strafe and turn against the moving blade mid-return. The first
    # target lies in the swept arc. Applying final aim to the whole interval
    # would strike the second instead.
    for clip, sign, age, inside, outside in (
        ("cut-left", 1, 5, (.85, 1.4), (-.63, 1.4)),
        ("cut-right", -1, 5, (-1.3, 1.), (.14, 1.)),
    ):
        fighter = actor(1, 0., 0., 0)
        fighter.update(clip=clip, serial=16, duration=8, age=age, stride_swing="return", vx=-2. * sign)
        targets = [actor(3, *inside, 2), actor(4, *outside, 2)]
        state = fresh()
        state.update(clock=20, wave=1, phase="fighting", players={"1": fighter}, enemies=targets)
        sample = dict(button="attack", side=-sign, forward=0, turn=0, look=sign * 800, pitch=200)
        step(state, [dict(slot=1, epoch=0, inputs=[sample] * 4)], k)
        assert [foe["health"] for foe in targets] == [68, 100]
        assert math.isclose(fighter["yaw"], math.radians(-sign * 32))

    wrap = actor(1, 0., 0., 0)
    wrap["yaw"] = math.radians(-175)
    middle = sweep_pose(wrap, None, .5, {1: (math.radians(175), 0.)})
    assert math.isclose(abs(middle["yaw"]), math.pi)
    for packets, degrees in [([1125, 1125, 1125], 33.75), ([1500, -1000], 5.),
                             ([1800] * 64, 54.), ([-1800] * 64, -54.)]:
        fighter = actor(1, 0., 0., 0)
        inputs = [dict(forward=0, side=0, turn=0, look=v, pitch=-v, button="") for v in packets]
        controls(fresh(), fighter, dict(epoch=0, inputs=inputs), k)
        assert math.isclose(fighter["yaw"], -math.radians(degrees))
        assert math.isclose(fighter["pitch"], math.radians(degrees))
    print("PASS fast mouse turn, reversal and bounded look across a full input queue")
    for drop in (False, True):
        for side in (-1, 1):
            state = fresh()
            state["wait"] = 100
            fighter = actor(1, 0., 0., 0)
            fighter["y"] = .8 if drop else 0.
            state["players"]["1"] = fighter
            plant = None
            previous_cut = None
            for tick in range(45):
                button = "jump" if tick == 0 and not drop else "attack"
                steering = side if plant is None else -side
                command = dict(forward=0, side=steering, turn=0, look=0, pitch=0, button=button)
                state, frame = step(state, [dict(slot=1, epoch=0, inputs=[command])], k)
                fighter = state["players"]["1"]
                if plant is None and tick > JUMP_PREP and fighter["y"] == 0:
                    plant = tick
                    position = (fighter["x"], fighter["z"])
                    state = json.loads(json.dumps(state))
                cut = (fighter["clip"], fighter["serial"])
                if plant is not None and not frame["lower_poses"]:
                    assert tick - plant == 4 and math.dist(position, (fighter["x"], fighter["z"])) < .7
                    assert cut == previous_cut and cut[0] in CUTS
                    assert "takeoff" not in fighter and "drop_pose" not in fighter
                    break
                assert frame["lower_poses"]
                previous_cut = cut
            else:
                raise AssertionError("Moving landing never returned to stride")
    print("PASS reversing a held saber cut through jump and ledge landings restores stride after impact")
    simultaneous_cuts(k)
    interrupted_duelist_turn(k)
    for preset, eye in ((None, 1.42), ("ewok", 1.08), ("jawa", .88)):
        state = fresh()
        shooter = actor(1, 0., 0., 1)
        shooter.update(short_preset=preset, y=.25, ground=1.5)
        shoot(state, shooter, k, 0)
        bolt = state["bolts"][0]
        assert math.isclose(bolt["pos"][1], 1.75 + eye)
        assert bolt["dir"] == [0., 0., 1.]
    draw_strafe_release(k)
    damage_animation(k)
    wall_reactions(k)
    v = actor(1, 0, 0, 0)
    k.move(v, 1, 1)
    assert 0 < math.hypot(v["vx"], v["vz"]) <= 3.6 and abs(v["vx"] + v["vz"]) < 0.001
    for _ in range(20):
        k.move(v, 1, 0)
    assert math.isclose(v["vz"], RUN_SPEED)
    for _ in range(10):
        k.move(v, 0, 0)
    assert v["vx"] == v["vz"] == 0
    k.move(v, 0, 1)
    assert v["vx"] < 0 and v["vz"] == 0
    print("PASS ground acceleration, finite braking and strafe response")
    for side, x, health in ((1, 0.75, 100), (-1, 0.6, 88)):
        duelist = actor(3, 0., 0., 0)
        duelist.update(clip="cut-right", age=4, duration=8)
        runner = actor(1, x, 0.35, 1)
        runner["vx"] = -5.8 * side
        paths = {1: k.move(runner, 0, -side)}
        melee(duelist, [runner], 5, paths=paths)
        assert runner["health"] == health
        if health < 100:
            # Contact pushed the player. Subsequent attacks in the same tick
            # must use that displacement instead of replaying the old path.
            assert sweep_pose(runner, paths, 0.5) is runner
    jumper = actor(1, 0., 0., 0)
    jumper.update(y=0.5, vy=3.)
    paths = {1: controls(fresh(), jumper, dict(epoch=0, inputs=[]), k)}
    assert math.isclose(sweep_pose(jumper, paths, 0.5)["y"], 0.575)
    assert math.isclose(jumper["y"], 0.65)
    # A key-up can arrive in the same worker tick as the mouse-down.
    tap = dict(forward=0, side=1, turn=0, look=0, pitch=0, button="attack")
    release = dict(tap, side=0, button="")
    swing = actor(1, 0, 0, 0)
    controls(fresh(), swing, dict(epoch=0, inputs=[tap, release]), k)
    assert swing["clip"] == CUTS[k.lib.saber_cut(0, 1, 0)] and swing["side"] == 0
    # One continuous contact at the turn deals damage once. A target that
    # moves clear and enters the return sweep can take the second hit.
    fighter = actor(1, 0., 0., 0)
    attack(fighter, "cut-left", 8, 0, lead=1)
    target = actor(3, 1.20, 0.75, 2)  # Outer guard shared by the two blades.
    for tick in range(1, 9):
        controls(dict(clock=tick, enemies=[target]), fighter,
                 dict(epoch=0, inputs=[dict(tap, side=0)]), k)
        if tick == 7:
            assert fighter["backhand_forehand"]
            fighter = json.loads(json.dumps(fighter))
            target["x"] = 4.
        elif tick == 8:
            _, tip = blade(fighter, 0.5)
            target.update(x=tip[0], z=tip[2])
        melee(fighter, [target], tick)
        assert target["health"] == (100 if tick < 5 else 68 if tick < 8 else 36)
    print("PASS backhand edge hit, continuous contact and return after separation")
    body = actor(3, 0., 0., 0)
    for hilt, tip, hit_y in (
        ((0., 2., 0.), (0., 1., 0.), 1.88),
        ((0., 0., 0.), (0., 1., 0.), 0.1),
        ((0., 1., 0.), (0., 2., 0.), 1.88),
        ((0., 1., 0.), (0., 1.1, 0.), 1.),
    ):
        assert math.isclose(saber_body_contact(hilt, tip, body)[1], hit_y)
    assert saber_body_contact((0.46, 0., 0.), (0.46, 2., 0.), body) is None
    duelist = actor(2, 0., 9.5, 0)
    weapon = next(p for p in json.loads((ROOT / "action-pack.json").read_bytes())["props"] if 0 in p["styles"])
    assert weapon["beams"][0]["radius"] == SABER_CORE_RADIUS
    # This forehand tip clipped the circular envelope outside the visible sleeve.
    opening = ((-1.163, 1.19, 8.911), (-.442, 1.432, 9.545))
    assert saber_body_contact(*opening, duelist) is None
    high_cut = ((-.484, 1.413, 8.955), (.150, 2.031, 9.398))
    assert saber_body_contact(*high_cut, duelist) is None
    for start, end, crown_y in ((2., 1.4, 1.88), (1.45, 2., 1.88)):
        hit = saber_body_contact((0., start, 9.5), (0., end, 9.5), duelist)
        assert hit and math.isclose(hit[1], crown_y)
    # A level pass enters and exits the same outline whichever way it sweeps.
    for direction in (-1, 1):
        hit = saber_body_contact((direction * .4, 1.84, 9.5), (-direction * .4, 1.84, 9.5), duelist)
        assert hit and .14 < direction * hit[0] < .15
    for yaw in (0., math.pi / 2, -0.8):
        duelist["yaw"] = yaw
        def at(x, z):
            return (x * math.cos(yaw) + z * math.sin(yaw), 1.4,
                    9.5 - x * math.sin(yaw) + z * math.cos(yaw))
        for start, boundary in ((at(0., .6), at(0., .24)), (at(.6, 0.), at(.32, 0.))):
            hit = saber_body_contact(start, at(0., 0.), duelist)
            assert hit and math.dist(hit, boundary) < 1e-6
        for side in (-1, 1):
            along = side * (.24 + .0165)
            shaft = (at(-.4, along), at(.4, along))
            assert saber_body_contact(*shaft, duelist) is None
            hit = saber_body_contact(*shaft, duelist, core_radius=SABER_CORE_RADIUS)
            assert hit and math.dist(hit, at(0., side * .24)) < 1e-6
            class ThinPanel:
                def blade_wall(self, cell, axis, surface):
                    assert math.dist(axis, at(0., along)) < 1e-6
                    assert math.dist(surface, hit) < 1e-6
                    return True
            assert saber_body_contact(*reversed(shaft), duelist, core_radius=SABER_CORE_RADIUS, nav=ThinPanel()) is None
            outside = side * (.24 + SABER_CORE_RADIUS + .001)
            assert saber_body_contact(at(-.4, outside), at(.4, outside), duelist, core_radius=SABER_CORE_RADIUS) is None
            assert saber_body_contact(at(.2, along), at(.4, along), duelist, core_radius=SABER_CORE_RADIUS) is None
    for preset, radius, crown, aim in (("jawa", .30, 1.05, .66), ("ewok", .40, 1.35, .83)):
        body = actor(1, 0., 3., 0)
        body.update(short_preset=preset, ground=.4, y=.25)
        base = body["ground"] + body["y"]
        for height, intersects in ((aim, True), (crown + .02, False)):
            hilt = (0., base + height, 2.5)
            tip = (0., base + height, 3.4)
            assert (saber_body_contact(hilt, tip, body) is not None) == intersects
            assert (bolt_body_entry(hilt, (0., 0., 1.), .9, body) is not None) == intersects
        contact = saber_body_contact((0., base + aim, 3.), (.5, base + aim, 3.), body)
        assert math.isclose(contact[0], radius)
        assert math.isclose(bolt_body_entry((0., base + crown + .2, 3.), (0., -1., 0.), .9, body), .2)
        rifle = actor(3, 0., 0., 1)
        pursue(fresh(), rifle, [body])
        _, dy, dz = rifle["aim"]
        assert math.isclose(1.42 + 3. * dy / dz, base + aim)
        # At the opening of the damaging arc, a compact rig can cut a
        # grounded Jawa. The humanoid's descending blade is still above it.
        body.update(clip="overhead", age=3, duration=10)
        target = actor(3, 0., 4., 0)
        target.update(ground=base, short_preset="jawa")
        hilt, tip = blade(body, .75)
        contact = saber_body_contact(hilt, tip, target)
        assert contact and base + .6 < contact[1] < base + 1.0
        human = dict(body, short_preset=None)
        assert saber_body_contact(*blade(human, .75), target) is None
        assert math.isclose(math.dist(hilt, tip), .99) and tip[1] > hilt[1]
        far = dict(target, z=4.98, short_preset=None)
        assert saber_body_contact(*blade(human, .75), far) is not None
        for age in range(3, 9):
            body["age"] = age
            for substep in (.0, .25, .5, .75, 1.):
                if segment := blade(body, substep):
                    assert saber_body_contact(*segment, far) is None
        body["age"] = 8
        hilt, tip = blade(body, .1)
        assert math.isclose(math.dist(hilt, tip), .99) and tip[1] < hilt[1]
        # A held reversal crosses a grounded Jawa at waist height on both
        # passes. Moving the target above the edge clears the whole sweep.
        for direction in ("cut-left", "cut-right"):
            body.update(clip=direction, duration=8)
            contacts = []
            for age in range(1, 9):
                body["age"] = age
                for substep in (.25, .5, .75, 1.):
                    if segment := blade(body, substep):
                        assert math.isclose(math.dist(*segment), .99)
                        assert saber_body_contact(*segment, dict(target, ground=base + .85)) is None
                        if contact := saber_body_contact(*segment, target):
                            contacts.append(contact)
            assert contacts and all(.45 < point[1] - base < .70 for point in contacts)
    print("PASS elevated Jawa and Ewok saber boundaries, projectile caps and committed rifle aim")
    opener = actor(1, 0., 0., 0)
    opener.update(short_preset="jawa", stride_swing="opening", clip="cut-right", duration=10, age=5)
    hilt, tip = blade(opener, .2)
    # At 42% of the running forehand the grip has crossed center, while
    # the tip is still on the other side. The saber passes below chest height.
    assert hilt[0] < 0. < tip[0] and .60 < hilt[1] < tip[1] < .80
    assert math.isclose(math.dist(hilt, tip), .99)
    assert blade(dict(opener, age=3), .7) is None
    assert blade(dict(opener, age=9), .1) is None
    backhand = dict(opener, stride_swing="return", clip="cut-left", duration=8, age=5, ground=1.5)
    grip, end = blade(backhand, .96)
    # At 62% the edge has overtaken the compact wrist. The crossing
    # stays at the Jawa's waist even when the fight is on a raised floor.
    assert grip[0] < 0. < end[0]
    assert all(.48 < point[1] - backhand["ground"] < .67 for point in (grip, end))
    assert math.isclose(math.dist(grip, end), .99)
    assert blade(dict(backhand, age=3), .2) is None
    assert blade(dict(backhand, age=7), .1) is None
    repeat = dict(backhand, stride_swing="opening")
    grip, end = blade(repeat, 0.)
    assert .58 < grip[1] - repeat["ground"] < .67
    assert grip[1] < end[1] and end[0] < grip[0] < 0.
    assert math.isclose(math.dist(grip, end), .99)
    assert blade(dict(repeat, age=3), .5) is None
    assert blade(dict(repeat, age=7), .5) is None
    standing = dict(repeat, short_preset=None, short_rig=False)
    wrist, tip = blade(standing, 0.)
    assert 1.08 < wrist[1] - standing["ground"] < 1.16
    assert tip[0] < wrist[0] < 0. and tip[1] > wrist[1]
    assert math.isclose(math.dist(wrist, tip), .99)
    assert blade(dict(standing, age=3), .5) is None
    forehand = dict(standing, clip="cut-right")
    assert blade(dict(forehand, age=3), .75) is None
    wrist, tip = blade(dict(forehand, age=4), 0.)
    assert wrist[0] < 0. < tip[0] and tip[1] > wrist[1]
    wrist, tip = blade(dict(forehand, age=6), .25)
    assert tip[0] < wrist[0] < 0. and 1.07 < wrist[1] - forehand["ground"] < 1.13
    assert math.isclose(math.dist(wrist, tip), .99)
    assert blade(dict(forehand, age=7), .5) is None
    neutral_attack = dict(release, button="attack")
    hint = pack["windups"]["0"]["attack"]["recovery"]
    assert hint["neutral"] == {"recover-" + clip: RETURN_CUT[clip] for clip in RECOVERY_TICKS}
    for clip, length in RECOVERY_TICKS.items():
        fighter = actor(1, 0, 0, 0)
        state = fresh()
        attack(fighter, clip, 10, 0)
        fighter["age"] = state["clock"] = 10
        controls(state, fighter, dict(epoch=0, inputs=[]), k)
        for age in range(length + 1):
            restored = json.loads(json.dumps(fighter))
            state["clock"] = 10 + age
            controls(state, restored, dict(epoch=0, inputs=[neutral_attack]), k)
            if age < length:
                assert restored["clip"] == RETURN_CUT[clip]
                assert restored["duration"] * 50 == hint["duration_ms"]
            else:
                assert restored["clip"] == "overhead" and restored["duration"] == OPEN_TICKS
        restored = json.loads(json.dumps(fighter))
        state["clock"] = 11
        controls(state, restored, dict(epoch=1, inputs=[neutral_attack]), k)
        assert restored["clip"] == "overhead"
    print("PASS fresh neutral press matches the preview throughout each authored recovery and resets at rest")
    strafe = dict(tap, button="")
    for inputs, expected in (
        ([strafe, release, neutral_attack], "cut-right"),
        ([neutral_attack, strafe], "overhead"),
        ([tap, dict(tap, side=-1)], "cut-left"),
        ([dict(tap, side=-1), tap], "cut-right"),
        ([tap, release, dict(tap, side=-1)], "cut-right"),
    ):
        swing = actor(1, 0, 0, 0)
        controls(fresh(), swing, dict(epoch=0, inputs=inputs), k)
        assert swing["clip"] == expected
    for side in (-1, 1):
        for forward in (-1, 1):
            swing = actor(1, 0, 0, 0)
            state = fresh()
            inputs = [dict(strafe, side=side), dict(release, forward=forward)]
            controls(state, swing, dict(epoch=0, inputs=inputs), k)
            swing = json.loads(json.dumps(swing))
            controls(dict(state, clock=1), swing, dict(epoch=0, inputs=[neutral_attack]), k)
            assert swing["clip"] == "overhead"
    print("PASS directional swing survives same-tick strafe release")

    for side in (-1, 1):
        directed = dict(tap, side=side)
        for commands, natural in (
            ([directed, neutral_attack], True),
            ([directed, release], False),
            ([neutral_attack, dict(strafe, side=side)], False),
        ):
            fighter = actor(1, 0, 0, 0)
            state = fresh()
            first = "cut-right" if side > 0 else "cut-left"
            mirrored = "cut-left" if side > 0 else "cut-right"
            for tick in range(1, math.ceil(OPEN_TICKS * 0.72) + 1):
                state["clock"] = tick
                inputs = [directed] if tick < 6 else commands if tick == 6 else []
                controls(state, fighter, dict(epoch=0, inputs=inputs), k)
                if tick == 6:
                    fighter = json.loads(json.dumps(fighter))
                if tick < math.ceil(OPEN_TICKS * 0.72):
                    assert fighter["clip"] == first
            assert fighter["clip"] == (mirrored if natural else "ready-" + first)
    print("PASS neutral held attack and ordered steering survive buffered combo restore")

    for side in (-1, 1):
        held = dict(tap, side=side)
        released = dict(held, button="")
        for early_inputs, window_inputs, ready_inputs, expect_ready, expect_cut in (
            ([held], [released], [released], False, False),
            ([held], [held, released], [released], False, False),
            ([held], [], [released], True, False),
            ([held], [], [held], True, True),
            ([held], [], [released, held, released], True, True),
            ([held], [released, held, released], [released], True, True),
            ([released, held, released], [released], [released], True, True),
        ):
            fighter = actor(1, 0., 0., 0)
            cut = "cut-right" if side > 0 else "cut-left"
            attack(fighter, cut, 8, 100)
            fighter.update(age=3, stride_swing="return", primary_down=True)
            for tick, inputs in enumerate(
                ([held], [held], early_inputs, window_inputs, ready_inputs, [], [], [], [], []), 101
            ):
                controls(dict(fresh(), clock=tick), fighter, dict(epoch=0, inputs=inputs), k)
                if tick == 103:
                    assert (fighter.get("queued") == "attack") == (early_inputs != [held])
                    fighter = json.loads(json.dumps(fighter))
                if tick == 104:
                    assert fighter["clip"] == ("ready-" + cut if expect_ready else cut)
                    fighter = json.loads(json.dumps(fighter))
                if tick > 104 and fighter["clip"] == cut and fighter["serial"] != 100:
                    assert expect_cut
                    break
            else:
                assert not expect_cut and fighter["clip"] in ("walk", "idle")
    print("PASS releasing a held return stops the chain; a held or freshly clicked link survives restore")

    # A second click near the start of a moving return belongs to the next
    # swing. Preserve it through key-up without shortening the active cut.
    for side in (-1, 1):
        clip = "cut-right" if side > 0 else "cut-left"
        for press_age in (1, 2):
            fighter = actor(1, 0., 0., 0)
            attack(fighter, clip, 8, 100)
            fighter.update(age=1, stride_swing="return", primary_down=True)
            for age in range(1, 7):
                commands = []
                if age == press_age:
                    commands = [dict(tap, button="", side=side), dict(tap, side=-side),
                                dict(tap, button="", side=-side)]
                controls(dict(fresh(), clock=100 + age), fighter, dict(epoch=0, inputs=commands), k)
                if age == press_age:
                    fighter = json.loads(json.dumps(fighter))
                if age < 6:
                    assert fighter["clip"] == clip and fighter["serial"] == 100
            assert fighter["clip"] == RETURN_CUT[clip] and fighter["serial"] == 106, fighter["clip"]
    print("PASS early re-press during a moving return commits a mirrored cut at the link window")

    for clip in ("guard", "stagger"):
        for side in (-1, 1):
            for reverse_tick in (8, 9, 10, 11):
                fighter = actor(1, 0., 0., 0)
                start_action(fighter, clip, 10, 0)
                state = fresh()
                for tick in range(1, 12):
                    state["clock"] = tick
                    commands = [dict(tap, side=side)] if tick == 8 else []
                    if tick == reverse_tick:
                        commands.append(dict(tap, side=-side))
                    controls(state, fighter, dict(epoch=0, inputs=commands), k)
                    if tick == 9:
                        fighter = json.loads(json.dumps(fighter))
                    if tick <= 10:
                        assert fighter["clip"] == clip
                assert fighter["clip"] == ("cut-left" if side > 0 else "cut-right"), (clip, side, reverse_tick)
    print("PASS buffered held attack tracks reversals through guard and stagger recovery")

    for duration in (6, 8, 10):
        for guard_age in range(1, duration + 1):
            fighter = actor(1, 0., 0., 0)
            attack(fighter, "cut-right", duration, 0)
            fighter["age"] = 1
            state = fresh()
            block_at = max(guard_age, math.ceil(duration * 0.72))
            for age in range(1, block_at + 1):
                state["clock"] = age
                inputs = [tap, dict(tap, button="guard")] if age == guard_age else []
                controls(state, fighter, dict(epoch=0, inputs=inputs), k)
                assert fighter["clip"] == ("guard" if age == block_at else "cut-right")
            assert blade(fighter, 0.5) is None and not fighter.get("queued")
    print("PASS guard after the active arc at every input tick of all three saber durations")
    for duration in (6, 8, 10):
        link = math.ceil(duration * 0.72)
        for side, opening, returning in ((1, "cut-right", "cut-left"), (-1, "cut-left", "cut-right")):
            for press in (link - 1, link):
                fighter = actor(1, 0., 0., 0)
                attack(fighter, opening, duration, 0)
                fighter.update(age=link - 1, energy=0, stride_swing="opening")
                for age in (link - 1, link):
                    inputs = [dict(tap, side=-side)] if age == link - 1 else []
                    if age == press:
                        inputs.append(dict(tap, side=-side, button="guard"))
                    controls(dict(fresh(), clock=age), fighter, dict(epoch=0, inputs=inputs), k)
                    fighter = json.loads(json.dumps(fighter))
                assert (fighter["clip"], fighter.get("stride_swing")) == (returning, "return")
    # The last point regenerates on the final active tick. A previously
    # saved guard should visibly lift and win over the buffered return.
    fighter = actor(1, 0., 0., 0)
    attack(fighter, "cut-right", 6, 0)
    fighter.update(age=4, energy=7, queued="guard")
    controls(dict(fresh(), clock=4), fighter, dict(epoch=0, inputs=[dict(tap, side=-1)]), k)
    assert fighter["energy"] == 8 and fighter["guard_lift_tick"] == 4
    controls(dict(fresh(), clock=5), fighter, dict(epoch=0, inputs=[]), k)
    assert fighter["clip"] == "guard" and fighter["energy"] == 0
    for incoming in (False, True):
        fighter = actor(1, 0., 0., 0)
        attack(fighter, "cut-right", 10, 0, lead=7)
        state = fresh()
        state.update(clock=7, players={"1": fighter})
        if incoming:
            raider = actor(4, 0., 1.4, 2)
            raider.update(clip="overhead", age=6, duration=18, yaw=math.pi)
            state.update(phase="fighting", wave=1, enemies=[raider])
        seat = dict(slot=1, epoch=0, inputs=[dict(tap, button="guard")])
        state, frame = step(state, [seat], k)
        pose = frame["actors"][0]
        if incoming:
            assert pose["health"] == 83 and pose["clip"] == "staff-impact"
            assert "guard_lift_tick" not in fighter
            impact = pose["serial"]
            pack = json.loads((ROOT / "action-pack.json").read_bytes())
            for style, button, outcomes in ((0, "attack", CUTS), (0, "secondary", {"guard"}), (1, "attack", {"fire"})):
                hint = pack["windups"][str(style)][button]["interruptible_clips"]
                assert "staff-impact" not in hint and "staff-impact-recovery" in hint
                for press_age in (1, 5):
                    replay = json.loads(json.dumps(state))
                    replay["players"]["1"]["style"] = style
                    for age in range(1, max(4, press_age) + 1):
                        inputs = [dict(tap, button=button)] if age == press_age else []
                        replay, sample = step(replay, [dict(seat, inputs=inputs)], k)
                        row = sample["actors"][0]
                        if age < 4 or (age == 4 and press_age == 5):
                            clip = "staff-impact" if age < 4 else "staff-impact-recovery"
                            assert (row["clip"], row["serial"], row["elapsed_ms"], row["duration_ms"]) == (
                                clip, impact, age * 50, 300
                            )
                        else:
                            assert row["clip"] in outcomes, row
                            assert row["serial"] == impact + age
        else:
            assert (pose["clip"], pose["elapsed_ms"]) == ("guard-from-cut", 0)
            assert fighter["clip"] == "cut-right" and fighter["energy"] == 100
            seat["inputs"] = []
            state, confirmed = step(json.loads(json.dumps(state)), [seat], k)
            blocked = confirmed["actors"][0]
            assert (blocked["clip"], blocked["serial"], blocked["elapsed_ms"]) == (
                "guard-from-cut", pose["serial"], 50
            )
    print("PASS guard lift carries its pose across confirmation and yields to a late hit")

    # A diagonal input during a moving cut may be replaced by a reverse
    # strafe before the prepared swing commits. Only the final cut deals damage.
    for side in (-1, 1):
        for forward in (-1, 1):
            for redirect in (False, True):
                state = fresh()
                fighter = actor(1, 0., 0., 0)
                opening = "cut-left" if side < 0 else "cut-right"
                for tick in range(1, 19):
                    state["clock"] = tick
                    reverse = redirect and tick >= 11
                    command = dict(tap, button="attack" if tick > 3 else "",
                                   side=-side if reverse else side,
                                   forward=forward if tick >= 9 and not reverse else 0)
                    controls(state, fighter, dict(epoch=0, inputs=[command]), k)
                    if tick == 10:
                        assert fighter["clip"].startswith("ready-")
                        assert blade(fighter, 1.) is None
                        fighter = json.loads(json.dumps(fighter))
                    if tick > 10 and fighter["clip"] in CUTS:
                        if redirect:
                            assert fighter["clip"] == RETURN_CUT[opening]
                            assert fighter.get("stride_swing") == "return"
                            if side < 0 and forward > 0:
                                assert fighter.get("low_redirect")
                                probe = dict(fighter, age=2, x=0., z=0., yaw=0., pitch=0.)
                                assert blade_at_phase(probe, 1.90/8) is None
                                hilt, tip = blade_at_phase(probe, 1.92/8)  # Start of the 0.24 phase window.
                                assert 0.43 < tip[0] < 0.47 and tip[2] > 1.33
                                assert 0.50 < tip[1] - hilt[1] < 0.52
                                assert math.isclose(math.dist(hilt, tip), 1.07)
                                high_hilt, high_tip = blade_at_phase(dict(probe, pitch=1.28, yaw=0.8), 1.92/8)
                                assert math.isclose(high_tip[1] - high_hilt[1], 1.07)
                                end_hilt, end_tip = blade_at_phase(probe, math.nextafter(0.72, 0.))
                                assert math.isclose(end_hilt[1], end_tip[1])
                                direct_hilt, direct_tip = blade_at_phase(dict(probe, low_redirect=False), 1.92/8)
                                assert .13 < direct_tip[1] - direct_hilt[1] < .18
                                legacy = probe.copy()
                                legacy["diagonal_right_return"] = legacy.pop("low_redirect")
                                assert blade_at_phase(legacy, 1.92/8)[1] == tip
                                start_action(legacy, "stagger", 4, tick)
                                assert "diagonal_right_return" not in legacy
                            if side > 0 and forward > 0:
                                probe = dict(fighter, age=3, x=0., z=0., yaw=0., pitch=0.)
                                hilt, tip = blade_at_phase(probe, 2.28/8)
                                assert math.isclose(tip[0], -1.05)
                                direct = dict(probe, low_redirect=False)
                                direct_hilt, direct_tip = blade_at_phase(direct, 2.28/8)
                                assert direct_hilt[2] > hilt[2] and direct_tip[0] < -1.4
                                tilted = dict(probe, yaw=math.pi / 2, pitch=0.35)
                                _, tilted_tip = blade_at_phase(tilted, 2.28/8)
                                assert math.isclose(tilted_tip[2], 1.05)
                                probe["age"] = direct["age"] = 5
                                # The low redirect crosses center sooner than
                                # the direct stroke carried from the outside guard.
                                assert blade_at_phase(probe, 4.5/8)[1][0] > .25
                                assert blade_at_phase(direct, 4.5/8)[1][0] < 0.
                        else:
                            assert fighter["clip"] not in ("cut-left", "cut-right")
                            assert "stride_swing" not in fighter
                        break
                else:
                    raise AssertionError("Prepared diagonal or return failed to commit")

    # A brief reverse attack arriving just after a diagonal commits belongs to
    # the next link, including when primary is released before the buffer opens.
    for side in (-1, 1):
        for forward in (-1, 1):
            state = fresh()
            fighter = actor(1, 0., 0., 0)
            diagonal = ("up-" if forward < 0 else "down-") + ("left" if side < 0 else "right")
            returning = "cut-right" if side < 0 else "cut-left"
            for tick in range(1, 21):
                state["clock"] = tick
                command = dict(tap, button="attack" if tick > 3 else "", side=side,
                               forward=forward if tick >= 9 else 0)
                controls(state, fighter, dict(epoch=0, inputs=[command]), k)
                if fighter["clip"] == diagonal:
                    break
            assert fighter["clip"] == diagonal and fighter["age"] == 2
            serial = fighter["serial"]
            neutral = dict(tap, button="", side=0, forward=0)
            for ignored in (dict(neutral, side=-side), dict(tap, side=side, forward=0)):
                probe = json.loads(json.dumps(fighter))
                controls(dict(state, clock=tick + 1), probe, dict(epoch=0, inputs=[ignored]), k)
                assert probe["clip"] == diagonal and not probe.get("queued")
            for offset in range(1, 17):
                state["clock"] += 1
                command = dict(tap, side=-side, forward=0) if offset == 1 else neutral
                controls(state, fighter, dict(epoch=0, inputs=[command]), k)
                if offset == 1:
                    assert fighter["clip"] == diagonal and fighter["serial"] == serial
                    assert fighter.get("queued") == "attack", (diagonal, fighter["age"])
                    fighter = json.loads(json.dumps(fighter))
                if fighter["clip"] == returning:
                    break
            assert fighter["clip"] == returning
            serial = fighter["serial"]
            for _ in range(14):
                state["clock"] += 1
                controls(state, fighter, dict(epoch=0, inputs=[neutral]), k)
                assert fighter["serial"] == serial or fighter["clip"] in ("walk", "idle")
    print("PASS brief post-commit strafe reversals link from all four diagonals after release and restore")

    # Reverse during a committed preparation using movement alone. The current
    # strike stays immutable and the redirected preparation survives a reload.
    state = fresh()
    fighter = actor(1, 0, 0, 0)

    def advance(command):
        state["clock"] += 1
        controls(state, fighter, dict(epoch=0, inputs=[command]), k)

    advance(tap)
    opening = fighter["serial"]
    while fighter["clip"] == "cut-right" and state["clock"] < 15:
        advance(tap)
    assert fighter["clip"] == "ready-cut-right"
    advance(dict(strafe, side=-1))
    assert fighter["clip"] == "ready-cut-left" and blade(fighter, 0.5) is None
    fighter = json.loads(json.dumps(fighter))
    for _ in range(4):
        advance(release)
        if fighter["clip"] == "cut-left":
            break
    assert fighter["clip"] == "cut-left" and fighter["serial"] > opening
    print(
        "PASS movement-only redirect during saber preparation after checkpoint restore"
    )

    # Real input selects the moving volume. An old checkpoint or a fresh
    # standing attack keeps the ordinary arc, and a new clip clears the link.
    for side, opening, following in ((1, "cut-right", "cut-left"), (-1, "cut-left", "cut-right")):
        fighter = actor(1, 0., 0., 0)
        state = fresh()
        for tick in range(1, 14):
            state["clock"] = tick
            command = dict(tap, side=side if tick <= 5 else -side, button="" if tick < 5 else "attack")
            controls(state, fighter, dict(epoch=0, inputs=[command]), k)
            if tick == 5:
                assert fighter["clip"] == opening and fighter["stride_swing"] == "opening"
                fighter = json.loads(json.dumps(fighter))
            elif fighter["clip"] == following:
                break
        assert fighter["clip"] == following and fighter["stride_swing"] == "return"
        # The reversal can arrive just after another cut in the same direction
        # has begun preparing. Replay the steering across a saved checkpoint.
        late = json.loads(json.dumps(fighter))
        late_state = dict(state)
        for _ in range(8):
            late_state["clock"] += 1
            controls(late_state, late, dict(epoch=0, inputs=[dict(tap, side=-side)]), k)
            if late["clip"].startswith("ready-"):
                break
        assert late["clip"] == "ready-" + following and blade(late, 0.5) is None
        # Reverse as soon as the automatic same-side windup appears. The
        # wrist is still within one sector of the opposite cut's start.
        early = json.loads(json.dumps(late))
        change = dict(epoch=0, inputs=[dict(tap, side=side)])
        controls(dict(late_state, clock=late_state["clock"] + 1), early, change, k)
        assert early["clip"] == opening and early["duration"] == LINK_TICKS
        early = json.loads(json.dumps(early))
        controls(dict(late_state, clock=late_state["clock"] + 2), early, change, k)
        assert early["clip"] == opening and early.get("stride_swing") == "return"
        # A failed block during a hand change should leave the same cut
        # timeline as movement alone. An affordable block still takes over.
        for energy in (0, 7, 8):
            for steer in (side, -side):
                actual = dict(json.loads(json.dumps(late)), energy=energy)
                plain = json.loads(json.dumps(actual))
                next_tick = dict(late_state, clock=late_state["clock"] + 1)
                for fighter_copy, button in ((actual, "guard"), (plain, "")):
                    controls(next_tick, fighter_copy, dict(epoch=0, inputs=[
                        dict(tap, side=steer, button=button)
                    ]), k)
                if energy < 8:
                    assert actual == plain, (energy, steer, actual["clip"], plain["clip"])
                else:
                    assert actual["clip"] == "guard" and actual["energy"] < 8
        # Press the opposite strafe on the last preparation tick. A press one
        # tick later belongs to the next link: the strike is already visible.
        closing = json.loads(json.dumps(late))
        closing_state = dict(late_state)
        while closing["age"] < closing["duration"]:
            closing_state["clock"] += 1
            controls(closing_state, closing, dict(epoch=0, inputs=[dict(tap, side=-side)]), k)
        for reverse_on_close in (True, False):
            turn = json.loads(json.dumps(closing))
            turn_state = dict(closing_state)
            turn_state["clock"] += 1
            command = dict(tap, side=side if reverse_on_close else -side)
            controls(turn_state, turn, dict(epoch=0, inputs=[command]), k)
            if reverse_on_close:
                assert turn["clip"] == "ready-" + opening and blade(turn, 0.5) is None
                deadline = turn["steer_until"]
                for _ in range(turn["duration"]):
                    turn_state["clock"] += 1
                    controls(turn_state, turn, dict(epoch=0, inputs=[dict(tap, side=-side)]), k)
                assert turn["clip"] == opening and turn.get("stride_swing") == "return"
                assert deadline == closing_state["clock"] + 1
            else:
                assert turn["clip"] == following
                assert turn["stride_swing"] == "opening"
                # At one quarter of the repeated cut the wrist is still
                # preparing. At mid-cut it uses the moving blade's reach.
                pose = dict(turn, age=2, landed=[])
                assert blade(pose, 1.) is None
                pose["age"] = 4
                segment = blade(pose, 1.)
                assert math.isclose(math.dist(*segment), .99)
                tip = segment[1]
                in_reach = actor(3, tip[0], tip[2], 2)
                melee(pose, [in_reach], turn_state["clock"])
                assert in_reach["health"] == 68 and in_reach["saber_source"] == pose["slot"]
                committed = turn["serial"]
                turn_state["clock"] += 1
                controls(turn_state, turn, dict(epoch=0, inputs=[dict(tap, side=side)]), k)
                assert turn["clip"] == following and turn["serial"] == committed
        for next_side, stopped in ((side, False), (0, False), (0, True)):
            turn = json.loads(json.dumps(late))
            turn_state = dict(late_state)
            # One more ready tick moves the wrist farther into preparation.
            turn_state["clock"] += 1
            controls(turn_state, turn, dict(epoch=0, inputs=[dict(tap, side=-side)]), k)
            if stopped:
                turn["vx"] = turn["vz"] = 0.
            for _ in range(5):
                turn_state["clock"] += 1
                controls(turn_state, turn, dict(epoch=0, inputs=[dict(tap, side=next_side)]), k)
                if turn["clip"] == opening:
                    break
            assert turn["clip"] == opening
            assert turn.get("stride_swing") == (None if stopped else "return")
        # Reverse on each subsequent cut, then release strafe while keeping
        # attack held. The neutral return goes back to the ordinary sweep.
        chain = json.loads(json.dumps(fighter))
        for next_side, expected, profile in (
            (side, opening, "return"), (-side, following, "return"), (0, opening, None)
        ):
            serial = chain["serial"]
            for _ in range(8):
                state["clock"] += 1
                # Release on the first link's commit tick, as can happen
                # between opposite key events while the body is still moving.
                changing_keys = next_side == side and chain["age"] >= math.ceil(chain["duration"] * 0.72)
                command = dict(tap, side=0 if changing_keys else next_side)
                controls(state, chain, dict(epoch=0, inputs=[command]), k)
                if chain["serial"] != serial:
                    break
            assert chain["serial"] != serial and chain["clip"] == expected
            assert chain.get("stride_swing") == profile, (expected, chain.get("stride_swing"), profile)
        fighter["age"] = 4
        hilt, tip = blade(fighter, 0.5)
        assert math.isclose(math.dist(hilt, tip), .99)
        attack(fighter, opening, 10, tick + 1)
        fighter["age"] = 4
        hilt, tip = blade(fighter, 0.5)
        assert math.isclose(math.dist(hilt, tip), 1.47)
    def combo(next_side):
        fighter = actor(1, 0, 0, 0)
        state = fresh()

        def frame(inputs):
            state["clock"] += 1
            controls(state, fighter, dict(epoch=0, inputs=inputs), k)

        frame([dict(tap, button="")])
        frame([release])
        assert fighter["clip"] == "walk" and fighter["side"] == 0
        frame([dict(release, button="attack")])
        assert fighter["clip"] == "cut-right" and fighter["vx"] < 0
        first = fighter["serial"]
        preparing = []
        for tick in range(1, 13):
            frame([dict(tap, side=next_side)] if tick == 5 else [release])
            if fighter["clip"].startswith("ready-"):
                assert blade(fighter, 0.5) is None
                preparing.append(fighter["clip"])
                fighter = json.loads(json.dumps(fighter))
            elif fighter["serial"] != first:
                return tick, fighter["clip"], preparing
        raise AssertionError("Buffered cut did not start")

    returning, mirrored, direct = combo(-1)
    rewinding, repeated, link = combo(1)
    assert not direct and link == ["ready-cut-right"] * 3
    assert (mirrored, repeated) == ("cut-left", "cut-right") and returning < rewinding
    # Action age includes the tick on which the first pose is published.
    # Check the configured endpoint against the next actual linked cut.
    for ticks, lead in [(6, 0), (LINK_TICKS, 1), (8, 1), (OPEN_TICKS, 0), (OPEN_TICKS, 1), (10, 0), (10, 1)]:
        fighter = actor(1, 0, 0, 0)
        state = fresh()
        attack(fighter, "cut-right", ticks, state["clock"], lead=lead)
        fighter["age"] += 1
        first_age = fighter["age"]
        for elapsed in range(1, ticks + 1):
            state["clock"] += 1
            controls(state, fighter, dict(epoch=0, inputs=[dict(tap, side=-1)]), k)
            if fighter["clip"] == "cut-left":
                break
        assert fighter["clip"] == "cut-left"
        # The long opener still has 30 ms of follow-through at the link.
        # Shorter cuts hand off at their authored endpoint.
        follow_through_ms = 30 if ticks in (OPEN_TICKS, 10) else 0
        link_ms = (first_age + elapsed) * 50
        assert pack["cut_playback_ms"][str(ticks * 50)] == link_ms + follow_through_ms
    print("PASS held cuts link on time and retain the long opener's follow-through")
    print(
        "PASS braking strafe into cut and buffered opposite/same-side links",
        returning,
        rewinding,
    )
    from engine.navigation import Navigation

    nav = Navigation(ROOT / ".local/navigation.json")
    # A target below the floor cannot take a hit inside the extra segment
    # used by the renderer to find the visible floor triangle.
    cell, ground = nav.locate(0., 0.)
    below = actor(3, 0., 0., 2)
    below["ground"] = ground - 1.85
    shot = fresh()
    shot.update(enemies=[below], bolts=[dict(pos=[0., ground+0.45, 0.],
                dir=[0., -1., 0.], life=3, damage=14, cell=cell, ground=ground)])
    floor_trace = projectiles(shot, nav)[0]
    assert below["health"] == 100 and ground-0.053 < floor_trace[4] < ground-0.02
    wave = fresh()
    spawn_wave(wave, nav)
    assert len(wave["enemies"]) == 2 and len(wave["arrivals"]) == 1
    for i, foe in enumerate(wave["enemies"] + wave["arrivals"]):
        door = nav.entrances[i % 2]
        assert all(foe[field] == door[field] for field in ("cell", "x", "z", "ground"))
    k.navigation = nav
    if nav.wall_bins:
        # Strafe into the diagonal pillar beside the deployment lane, then
        # reverse. Test the shell distance at standing and jumping head height.
        for altitude in (0., .75):
            fighter = actor(1, 4., 8., 0)
            cell, floor = nav.locate(4., 8.)
            fighter.update(cell=cell, ground=floor, y=altitude)
            distances = []
            for _ in range(13):
                k.move(fighter, 0, -1)
                head = (fighter["x"], fighter["ground"] + altitude + 1.4, fighter["z"])
                hit = nav.blade_wall(cell, head, (head[0] + 1., head[1], head[2]))
                if hit:
                    point, incidence = hit
                    distances.append((point[0] - head[0]) * incidence)
            assert .32 <= min(distances) < .39
            assert fighter["z"] < 7.9 and fighter["vz"] < -1.
            assert abs(fighter["y"] - altitude) < .001
            for _ in range(24):
                k.move(fighter, 0, 1)
            assert fighter["x"] < head[0] - .5
        # With no velocity along the face a head-on run must stop.
        fighter = actor(1, 5.4, 6.9, 0)
        fighter["cell"], fighter["ground"] = nav.locate(fighter["x"], fighter["z"])
        fighter["yaw"] = math.pi / 4
        for _ in range(30):
            k.move(fighter, 1, 0)
        lateral = ((fighter["x"] - 5.4) - (fighter["z"] - 6.9)) / math.sqrt(2.)
        assert abs(lateral) < .05 and math.hypot(fighter["vx"], fighter["vz"]) < .01
        print("PASS grounded and airborne strafes carry tangent velocity and clear the angled cantina pillar")
    # Cross the cantina ramp in both directions at running speed. Horizontal
    # travel must not move an airborne actor or its swept hitbox vertically.
    for direction in (-1, 1):
        for height in (0., .4):
            x, z = -35.15, 18.
            cell, ground = nav.locate(x, z, height=.6)
            runner = actor(1, x, z, 0)
            runner.update(cell=cell, ground=ground, floor_ground=ground,
                          y=height, yaw=direction * math.pi / 2, vx=direction * 5.8)
            path = k.move(runner, 1, 0)
            assert abs(runner["ground"] - ground) > .15
            if height:
                assert all(abs(sample[3] + sample[5] - (ground + height)) < 1e-6 for sample in path)
            else:
                assert all(sample[5] == 0. for sample in path)
    print("PASS running follows the cantina ramp and an airborne saber sweep retains its world height")
    for forward, speed, clip in [
        (0, 0, "jump"),
        (-1, 0, "jump-back"),
        (1, 0, "jump-forward"),
        (1, 4, "jump-run"),
    ]:
        jumper = actor(1, nav.deployment[0] - 0.55, nav.deployment[1], 0)
        jumper["vz"] = speed
        seat = dict(
            slot=1,
            epoch=0,
            inputs=[
                dict(forward=forward, side=0, turn=0, look=0, pitch=0, button="jump")
            ],
        )
        state = fresh()
        for tick in range(JUMP_TICKS + 1):
            state["clock"] = tick
            controls(state, jumper, seat, k)
            seat["inputs"] = []
            assert (jumper["y"] > 0) == (JUMP_PREP <= tick < JUMP_PREP + JUMP_FLIGHT), (
                tick,
                jumper,
            )
            if tick < JUMP_TICKS:
                assert jumper["clip"] == clip, (tick, jumper)
        assert jumper["y"] == 0 and jumper["clip"] in ("walk", "idle")
    print("PASS standing, forward, running and backward jump clips through landing")
    for height in (0.45, 2.0, 7.0):
        state = fresh()
        fighter = actor(1, 0., 0., 0)
        fighter.update(y=height)
        state["players"]["1"] = fighter
        previous = 0.
        landed = False
        for _ in range(80):
            state, frame = step(state, [dict(slot=1, epoch=0, inputs=[])], k)
            if not frame["lower_poses"]:
                assert landed
                break
            lower = frame["lower_poses"][0]
            phase = lower["elapsed_ms"] / lower["duration_ms"]
            touchdown = (JUMP_PREP + JUMP_FLIGHT) / JUMP_TICKS
            assert phase >= previous - 0.001
            if fighter["y"] > 0:
                assert phase < touchdown
            elif not landed:
                assert abs(phase - touchdown) < 0.001
                landed = True
            previous = phase
        assert landed and previous > 0.95
    state = fresh()
    restored = actor(1, 0., 0., 0)
    restored.update(y=0.6, vy=-1.0, drop_pose=[0, JUMP_PREP + JUMP_FLIGHT // 2])
    state["players"]["1"] = restored
    _, frame = step(state, [dict(slot=1, epoch=0, inputs=[])], k)
    lower = frame["lower_poses"][0]
    assert lower["elapsed_ms"] == (1 + JUMP_PREP + JUMP_FLIGHT // 2) * 50
    assert lower["duration_ms"] == JUMP_TICKS * 50
    print("PASS short and high ledge drops reach the landing key on actual ground contact and legacy clocks resume")
    for cut, duration in RECOVERY_TICKS.items():
        match = fresh()
        match.update(wait=100)
        fighter = actor(1, 0, 0, 0)
        fighter.update(clip=cut, age=10, duration=10)
        match["players"]["1"] = fighter
        seat = dict(slot=1, epoch=0, inputs=[])
        for age in range(duration + 1):
            match, frame = step(match, [seat], k)
            pose = frame["actors"][0]
            if age == duration:
                assert pose["clip"] == "idle"
            else:
                assert pose["clip"] == "recover-" + cut and pose["elapsed_ms"] == age * 50
                assert fighter["duration"] == 0 and blade(fighter, 0.5) is None
    print("PASS seven directional saber recoveries finish without extending the hit window")
    for action_tick in (0, JUMP_PREP + JUMP_FLIGHT - 3):
        jumper = actor(1, nav.deployment[0] - 0.55, nav.deployment[1], 0)
        state = fresh()
        saw_cut = saw_recovery = False
        for tick in range(JUMP_TICKS + 1):
            buttons = (["jump"] if tick == 0 else []) + (
                ["attack"] if tick == action_tick else []
            )
            inputs = [
                dict(forward=-1, side=0, turn=0, look=0, pitch=0, button=b)
                for b in buttons
            ]
            state["clock"] = tick
            controls(state, jumper, dict(slot=1, epoch=0, inputs=inputs), k)
            saw_cut |= jumper["clip"] in CUTS
            if saw_cut and jumper["clip"] not in CUTS and tick < JUMP_TICKS:
                assert jumper["clip"] == "jump-back", (tick, jumper)
                assert jumper["age"] == tick + 1
                saw_recovery |= jumper["y"] == 0
        assert saw_cut and saw_recovery and jumper["clip"] == "idle"
    print("PASS saber cut across touchdown resumes the original landing phase")
    for height, velocity, interruption, expected in (
        (.07, -1., "", 2), (.15, -1., "", 3), (.27, -1., "", None),
        (.06, 1., "", None), (.15, -1., "stagger", None), (.15, -1., "reconnect", None),
    ):
        state = fresh()
        jumper = actor(1, *nav.deployment, 0)
        jumper.update(y=height, vy=velocity, clip="cut-right", serial=0, duration=9)
        starts = []
        for tick in range(1, JUMP_TICKS + 10):
            state["clock"] = tick
            inputs = [dict(forward=0, side=0, turn=0, look=0, pitch=0, button="jump")] if tick == 1 else []
            epoch = int(interruption == "reconnect" and tick > 1)
            controls(state, jumper, dict(slot=1, epoch=epoch, inputs=inputs), k)
            if tick == 1:
                jumper = json.loads(json.dumps(jumper))
                if interruption == "stagger":
                    start_action(jumper, "stagger", 7, tick)
            if jumper.get("takeoff") == tick:
                starts.append(tick)
                assert jumper["y"] == 0 and jumper["clip"] == "cut-right"
                assert jumper["lift_tick"] == tick + JUMP_PREP
        assert starts == ([] if expected is None else [expected]), (height, velocity, interruption, starts)
    print("PASS landing jump input survives two descending ticks and expires on a miss, stagger or reconnect")
    if nav.platforms:
        # Find a real platform in the deployment room and approach its edge
        # in small movement substeps, then move onto and off the support.
        cell, ground = nav.locate(*nav.deployment)
        bottom, top, edges = next(shape for key, shapes in nav.platforms.items()
                                  if key[0] == cell for shape in shapes)
        cx = sum(edge[0] for edge in edges) / len(edges)
        cz = sum(edge[1] for edge in edges) / len(edges)
        edge_x = max(edge[0] for edge in edges)
        fighter = actor(1, edge_x + .5, cz, 0)
        fighter.update(cell=cell, ground=ground)
        for _ in range(40):
            nav.slide(fighter, -.04, 0.)
        contact = fighter["x"]
        assert contact > cx and not nav.slide(fighter, -.04, 0.)[0]
        fighter["y"] = top - ground + .1
        for _ in range(40):
            nav.slide(fighter, -.04, 0.)
            if fighter["x"] <= cx:
                break
        assert abs(fighter["ground"] - top) < 1e-6 and abs(fighter["y"] - .1) < 1e-4
        fighter["y"] = 0.
        for _ in range(40):
            last_supported = fighter.copy()
            nav.slide(fighter, .04, 0.)
            if fighter["ground"] != top:
                break
        assert abs(fighter["y"] + fighter["ground"] - top) < 1e-4
        # Reverse strafe while momentum carries the fighter over the lip.
        # Air acceleration starts on the substep immediately after departure.
        for reverse in (0, 1):
            runner = dict(last_supported, vx=5.8, vz=0., yaw=0.)
            path = k.move(runner, 0, reverse)
            departure = next(i for i, sample in enumerate(path) if sample[5] > .15)
            assert 1 <= departure < len(path) - 1
            substep = DT / (len(path) - 1)
            edge_speed = (path[departure][0] - path[departure - 1][0]) / substep
            air_time = (len(path) - 1 - departure) * substep
            expected = edge_speed - reverse * RUN_SPEED * air_time
            assert abs(runner["vx"] - expected) < 1e-5, (runner["vx"], expected)
        print("PASS airborne reverse strafe preserves takeoff momentum after the tabletop lip")
        falling = fresh()
        falling["players"]["1"] = fighter
        _, snapshot = step(falling, [dict(slot=1, epoch=0, inputs=[])], k)
        legs = snapshot["lower_poses"][0]
        assert legs["clip"] == "jump" and legs["elapsed_ms"] >= JUMP_PREP * 50
        assert snapshot["actors"][0]["elapsed_ms"] == legs["elapsed_ms"]
        assert "takeoff" not in fighter
        # The same world-space departure can be a forward run, backpedal
        # or sidestep. Preserve its landing even if heading changes in air.
        for speed, yaw, expected in (
            (5.8, math.pi/2, "jump-run"), (5.8, -math.pi/2, "jump-back"), (5.8, 0., "jump"),
            (1.8, math.pi/2, "jump-forward"), (1.8, -math.pi/2, "jump-back"),
            (1.8, 0.1, "jump"),
        ):
            state = fresh()
            state.update(clock=100, wait=200)
            state["players"]["1"] = dict(last_supported, vx=speed, vz=0., yaw=yaw,
                                          forward=0, side=0, last_input=100)
            for i in range(24):
                state, frame = step(state, [dict(slot=1, epoch=0, inputs=[])], k)
                lower, = frame["lower_poses"]
                assert (lower["clip"], lower["serial"]) == (expected, 101)
                if i == 0:
                    state = json.loads(json.dumps(state))
                    state["players"]["1"]["yaw"] = -yaw
                if state["players"]["1"]["y"] == 0:
                    assert i > 0 and lower["elapsed_ms"] == (JUMP_PREP + JUMP_FLIGHT) * 50
                    break
            else:
                raise AssertionError("Directional ledge fall did not land")
        # Leave the support during either kind of landing, including under a cut.
        for recovery in ("jump", "drop", "cut"):
            state = fresh()
            state["clock"] = 100
            p = dict(last_supported, vx=5.8, yaw=math.pi/2, forward=1, last_input=100)
            if recovery == "drop":
                p.update(drop_pose=(98, 950, 1800), drop_landed=True)
            else:
                p.update(takeoff=80, jump_clip="jump-run", clip="jump-run",
                         serial=80, duration=JUMP_TICKS, age=20)
                if recovery == "cut":
                    p.update(clip="cut-right", serial=100, duration=9, age=0)
            state["players"]["1"] = p
            for _ in range(16):
                state, frame = step(state, [dict(slot=1, epoch=0, inputs=[])], k)
                lower, = frame["lower_poses"]
                pose = frame["actors"][0]
                contact = (JUMP_PREP + JUMP_FLIGHT) / JUMP_TICKS
                phase = lower["elapsed_ms"] / lower["duration_ms"]
                if p["y"] == 0:
                    assert abs(phase - contact) < 0.001
                    break
                assert lower["serial"] == 101 and phase < contact
                if p["clip"] in CUTS:
                    assert pose["clip"] == p["clip"]
                else:
                    assert pose["serial"] == lower["serial"] and pose["elapsed_ms"] == lower["elapsed_ms"]
            else:
                raise AssertionError("Second drop did not land")
        print("PASS stepping off during jump or drop recovery resets the fall pose through touchdown")
        for entering in (False, True):
            state = fresh()
            state.update(clock=100, wait=200)
            start = fighter if entering else last_supported
            direction = -1 if entering else 1
            p = actor(1, start["x"], start["z"], 0)
            p.update(cell=cell, ground=start["ground"], floor_ground=ground,
                     y=top-ground+.20 if entering else .62, vy=-1.4 if entering else .5,
                     vx=direction*5.8, yaw=direction*math.pi/2, forward=1, last_input=100,
                     takeoff=90, jump_clip="jump-run", clip="cut-right", serial=100, duration=9, age=0)
            state["players"]["1"] = p
            phases = []
            contact = (JUMP_PREP + JUMP_FLIGHT) / JUMP_TICKS
            for i in range(45):
                state, frame = step(state, [dict(slot=1, epoch=0, inputs=[])], k)
                p = state["players"]["1"]
                if not frame["lower_poses"]:
                    break
                lower, = frame["lower_poses"]
                phase = lower["elapsed_ms"] / lower["duration_ms"]
                assert lower["clip"] == "jump-run" and lower["serial"] == 90, (entering, i, p, lower)
                assert (phase < contact - .001) == (p["y"] > 0)
                if not i:
                    assert frame["actors"][0]["clip"] == "cut-right" and "jump_landing" in p
                    state = json.loads(json.dumps(state))
                    state["players"]["1"].update(vx=0., vz=0., forward=0)
                phases.append(phase)
            assert any(abs(v-contact) < .001 for v in phases) and phases[-1] > .95
            assert all(b > a for a, b in zip(phases, phases[1:]))
        print("PASS running jump lands on higher and lower support under a cut through checkpoint restore")
        # Cross the same platform edge during a ledge fall, without a takeoff.
        # The legs must retain their fall serial beneath an independent saber cut.
        from engine.arena import ticks_until_ground
        for entering in (False, True):
            state = fresh()
            state.update(clock=100, wait=200)
            start = fighter if entering else last_supported
            direction = -1 if entering else 1
            p = actor(1, start["x"], start["z"], 0)
            p.update(cell=cell, ground=start["ground"], floor_ground=ground,
                     y=top-ground+.20 if entering else .30, vy=-1.4,
                     vx=direction*5.8, yaw=direction*math.pi/2, forward=1, last_input=100,
                     clip="cut-right", serial=100, duration=9, age=0)
            plant = JUMP_PREP + JUMP_FLIGHT
            old_phase = (plant - ticks_until_ground(p)) / JUMP_TICKS
            p["drop_pose"] = (96, round(old_phase * JUMP_TICKS * 50) - 200, JUMP_TICKS * 50)
            state["players"]["1"] = p
            phases = [old_phase]
            for i in range(50):
                state, frame = step(state, [dict(slot=1, epoch=0, inputs=[])], k)
                p = state["players"]["1"]
                if not frame["lower_poses"]:
                    break
                lower, = frame["lower_poses"]
                assert lower["serial"] == 96, (entering, i, lower)
                phase = lower["elapsed_ms"] / lower["duration_ms"]
                assert (phase < plant / JUMP_TICKS - .001) == (p["y"] > 0), (entering, i, phase, p["y"])
                if not i:
                    assert frame["actors"][0]["clip"] == "cut-right" and p["ground"] != start["ground"]
                    state = json.loads(json.dumps(state))
                    state["players"]["1"].update(vx=0., vz=0., forward=0)
                phases.append(phase)
            assert any(abs(v-plant/JUMP_TICKS) < .001 for v in phases) and phases[-1] > .95
            assert all(b > a for a, b in zip(phases, phases[1:]))
        print("PASS ledge fall keeps one leg clock across a support change, touchdown and recovery")
        shot = fresh()
        shot["bolts"] = [dict(pos=[cx, top + .32, cz], dir=[0., -1., 0.],
                              cell=cell, ground=ground, damage=10, life=10)]
        trace = projectiles(shot, nav)[0]
        assert not shot["bolts"] and abs(trace[4] - top) < 1e-6
        if nav.furniture_bins:
            # The pedestal occupies the original center ray under the table.
            # A parallel ray passes through the opening beside it.
            shot["bolts"] = [dict(pos=[cx, top - .12, cz], dir=[1., 0., 0.],
                                  cell=cell, ground=ground, damage=10, life=10)]
            trace, = projectiles(shot, nav)
            assert not shot["bolts"] and cx < trace[3] < cx + .4
            hit = nav.blade_wall(3, (-25.6, .82, 12.), (-23.7, .82, 12.))
            assert hit and -24.87 < hit[0][0] < -24.84 and hit[1] > .45
            assert nav.blade_wall(3, (-25.6, 1.20, 12.), (-23.7, 1.20, 12.)) is None
            for x, protected in [(-24.25, True), (-25.1, False)]:
                victim = actor(3, x, 12., 2)
                shot["enemies"] = [victim]
                health = victim["health"]
                shot["bolts"] = [dict(pos=[-25.45, .82, 12.], dir=[1., 0., 0.],
                                      cell=3, ground=0., damage=10, life=10)]
                projectiles(shot, nav)
                assert victim["health"] == (health if protected else health - 10)
            shot["enemies"] = []
            print("PASS chair back intercepts a low sweep, high sweep clears, table pedestal stops a bolt")
        shot["bolts"] = [dict(pos=[cx, top - .12, cz + .35], dir=[1., 0., 0.],
                              cell=cell, ground=ground, damage=10, life=10)]
        projectiles(shot, nav)
        assert shot["bolts"]
        embedded = actor(1, cx, cz, 0)
        embedded.update(cell=cell, ground=bottom)
        nav.recover_floor(embedded)
        assert nav.platform_top(embedded["x"], embedded["z"], cell, embedded["ground"]) is None
        print("PASS tabletop edge, jump support, step-off height and checkpoint recovery")
    if nav.recipe_hash:
        runner = actor(1, -25.4, 12., 0)
        for _ in range(10):
            k.move(runner, 0, -1)
        stopped = runner["x"]
        assert -25.4 < stopped < -25.0 and nav.platform_top(stopped, 12., 3, 0.) is None
        for _ in range(8):
            k.move(runner, 0, 1)
        assert runner["x"] < stopped - 1.
        seat = nav.platform_top(-24., 12., 3, 0.)
        back = nav.platform_top(-24.8, 12., 3, 0.)
        assert 0.3 < seat < 0.6 and back > seat + 0.4
        embedded = actor(1, -25.03, 12., 0)
        embedded.update(cell=3, floor_ground=0., ground=0.)
        nav.recover_floor(embedded)
        assert nav.platform_top(embedded["x"], embedded["z"], 3, 0.) is None
        supported = actor(1, -24., 12., 0)
        supported.update(cell=3, floor_ground=0., ground=seat)
        nav.recover_floor(supported)
        assert (supported["x"], supported["z"], supported["ground"]) == (-24., 12., seat)
        print("PASS cantina chair seat, backrest, reverse strafe and checkpoint recovery")
    # Cross the portal along the open aisle beside the seating.
    v = actor(1, -4.0, 0.0, 0)
    for _ in range(30):
        k.move(v, 1, 0)
    assert v["cell"] == 3 and v["z"] > 4
    for _ in range(150):
        k.move(v, -1, 0)
    assert v["cell"] == 8 and -6.5 < v["z"] < -5.5
    print("PASS spawn to main room, return through portal, stop at solid wall")
    wall_z = v["z"]
    v.update(y=0.65, vy=1.8, vz=-4.)
    hurt(v, 100, 0)
    match = fresh()
    match.update(phase="defeat", players={"1": v})
    for _ in range(45):
        match, _ = step(match, [dict(slot=1, epoch=0, inputs=[])], k)
        assert v["cell"] == 8 and v["z"] >= wall_z - 0.02 and v["y"] >= 0.
    assert v["y"] == 0. and abs(v["vz"]) < 1e-6
    print("PASS an airborne casualty stops at the cantina wall and settles on its walkable floor")

    lo, hi, near, far = next(bounds for dest, bounds in nav.doors[3] if dest == 12)
    for direction, source in [(1, 3), (-1, 12)]:
        for fraction, expected in [(0.2, True), (0.1, False), (-0.2, False)]:
            doorway = (lo + hi) / 2
            fighter = actor(1, doorway - direction * 1.1, near + fraction * (far - near), 0)
            cell, ground = nav.locate(fighter["x"], fighter["z"])
            assert cell == source
            fighter.update(cell=cell, ground=ground, yaw=math.pi)
            for _ in range(20):
                k.move(fighter, 0, direction)
            assert (fighter["cell"] != source) == expected
            assert (direction * (fighter["x"] - doorway) > 0) == expected
    print("PASS glancing strafe slides through the doorway and deeper wall contact stops")
    # Check the upstream clip response against a perpendicular wall.
    from engine.arena import VEC

    vel = VEC(6.0, 0.0, 0.0)
    k.lib.PM_ClipVelocity(vel, VEC(-1.0, 0.0, 0.0), vel, 1.001)
    assert abs(vel[0]) < 0.01
    assert k.lib.bryar_damage(14, 10) == 119 and k.lib.bryar_damage(14, 0) == 14
    assert sorted(
        set(k.lib.saber_cut(f, s, 1) for f in (-1, 0, 1) for s in (-1, 0, 1))
    ) == list(range(8))
    s = fresh()
    spawn_wave(s)
    p = actor(1, 0, 0, 0)
    # The overhead-to-forehand transition carries the extended wrist through
    # both checkpoint boundaries. Redirects and interruptions clear the carry.
    from engine.arena import QUADRANTS, prepare_cut, prepared_attack
    steered = dict(actor(2, 0., 0., 0), clip="ready-cut-left", last_cut="cut-left",
                   stride_swing="return", side=1)
    prepare_cut(steered, QUADRANTS["cut-left"][0], "cut-right", 9)
    steered = json.loads(json.dumps(steered))
    prepared_attack(steered, "cut-right", 12)
    steered = json.loads(json.dumps(steered))
    assert blade_at_phase(steered, 2/8) is None
    grip, tip = blade_at_phase(steered, 3/8)
    assert grip[1] > 1.4 and tip[1] > 2. and tip[0] > grip[0] + 0.6
    grip, tip = blade_at_phase(steered, 6/8)
    assert grip[0] < -0.4 and tip[0] < -1.1 and tip[1] < 1.4
    assert math.isclose(math.dist(grip, tip), 0.99)
    start_action(steered, "stagger", 4, 19)
    assert "high_forehand" not in steered
    pose = actor(32, 0., 0., 0)
    attack(pose, "overhead", 10, 1)
    prepare_cut(pose, QUADRANTS["overhead"][1], "cut-right", 9)
    assert pose["clip"] == "ready-cut-right"
    ready = json.loads(json.dumps(pose))
    prepared_attack(pose, "cut-right", 11)
    pose = json.loads(json.dumps(pose))
    grip, tip = blade_at_phase(pose, 2/8)
    assert 0.02 < grip[0] < 0.12 and grip[2] > 0.55 and tip[0] > grip[0] + 0.7
    grip, tip = blade_at_phase(pose, 5/8)
    assert grip[0] < -0.25 and grip[2] > 0.4 and tip[0] < grip[0]
    assert abs(math.dist(grip, tip) - 0.99) < 1e-6
    prepared_attack(ready, "down-left", 11)
    assert "overhead_forehand" not in ready
    start_action(pose, "stagger", 4, 15)
    assert "overhead_forehand" not in pose
    # An equipped overhead rolls from a raised wrist to a low forward guard.
    # Exercise the fourth seat as well as the ordinary player slot.
    for slot in (1, 32):
        pose = actor(slot, 0., 0., 0)
        pose.update(clip="overhead", age=2, duration=8)
        high, high_tip = blade(pose, 1.)
        pose["age"] = 6
        low, low_tip = blade(pose, .5)
        assert high_tip[1] > high[1] + .5 and low_tip[1] < low[1] - .3
        assert high[1] > low[1] + .4 and high[2] > low[2] > 0.
        assert high[0] < -.1 and abs(high[0] - low[0]) < 1e-6
        for grip, end in ((high, high_tip), (low, low_tip)):
            assert abs(math.dist(grip, end) - .99) < 1e-6 and end[2] > grip[2]
    # The overhead first touches this target on the last substep of the tick.
    # The old radial push still applies while the visible wound carries the cut.
    tangents = []
    for yaw in (0., math.pi / 2):
        striker = actor(1, 0., 0., 0)
        striker.update(clip="overhead", age=2, duration=8, yaw=yaw)
        victim = actor(2, 1.05 * math.sin(yaw), 1.05 * math.cos(yaw), 0)
        victim["yaw"] = yaw + math.pi
        melee(striker, [victim], 20)
        assert victim["saber_contact_fraction"] == 1. and victim["health"] == 68
        assert math.dist(victim["saber_recoil"][0][1:], (.18 * math.sin(yaw), .18 * math.cos(yaw))) < 1e-7
        tangents.append(victim["saber_velocity"])
    x, y, z = tangents[0]
    assert y < -1. and math.dist(tangents[1], (z, y, -x)) < 1e-7
    e = actor(3, -.15, 1.4, 2)
    p.update(clip="overhead", age=4)
    melee(p, [e], 5)
    melee(p, [e], 5)
    from engine.arena import contact_traces
    assert e["contact_kind"] == "saber-hit" and e["saber_source"] == p["slot"]
    assert len(contact_traces(e, 5)) == 3
    assert contact_traces(e, 6) != contact_traces(e, 5) and not contact_traces(e, 8)
    assert e["health"] == 68
    assert abs(e["clash"][3] - (1.4 - 0.45)) < 1e-6
    inside = actor(5, -.15, 0.65, 2)
    melee(p, [inside], 5)
    assert abs(inside["clash"][3] - (0.65 + 0.45)) < 1e-6
    rear = actor(4, 0, -1.0, 2)
    melee(p, [rear], 5)
    assert rear["health"] == 100 and not contact_traces(rear, 5)
    s["enemies"] = [e]
    s["bolts"] = [dict(pos=[0, 1.4, 0.5], dir=[0, 0, 1], damage=14, life=3)]
    s["clock"] = 6
    trace = projectiles(s)[0]
    assert e["health"] == 54 and e["clash"] == [6, *trace[3:]] and e["contact_kind"] == "bolt-hit"
    duel = fresh()
    spawn_wave(duel)
    assert duel["enemies"][0]["style"] == 0
    attacker = actor(3, -.15, 2.1, 0)
    attacker.update(yaw=math.pi, clip="overhead", age=4, duration=10)
    crossed = actor(1, 0, 0, 0)
    crossed.update(clip="overhead", age=4, duration=10)
    melee(crossed, [attacker], 9)
    assert (crossed["clip"], attacker["clip"]) == ("stagger", "stagger")
    assert crossed["health"] == attacker["health"] == 100 and attacker["clash"][0] == 9
    assert attacker["clash_source"] == crossed["slot"]
    assert (crossed["rebound_pose"], attacker["rebound_pose"]) == ("rebound-top", "clash-top")
    for side in ("top", "left", "right"):
        wall = "wall-recoil-" + side
        assert wall in pack["clips"] and wall in pack["view_swings"]
        assert wall not in pack["sounds"] and wall not in pack["contact_clips"]
    for fighter in (crossed, attacker):
        cue = fighter["rebound_pose"]
        assert (cue in pack["sounds"]) == (cue in pack["contact_clips"]) == cue.startswith("clash-")
        assert cue in pack["clips"] and cue in pack["view_swings"]
    assert blade_contact(((0, 0, 0), (1, 0, 0)), ((0.5, 1, -1), (0.5, 1, 1))) is None
    # The return tip crosses a diagonal blade between the eighth-tick samples.
    for offset, clashes in ((0., True), (.25, False)):
        returning = actor(1, 0., 0., 0)
        returning.update(clip="cut-left", age=4, duration=8, pitch=.518, stride_swing="return")
        diagonal = actor(3, -2.229, 1.915 + offset, 0)
        diagonal.update(clip="down-left", age=5, duration=9, y=.232, pitch=.38, yaw=2.331)
        for sample in range(9):
            a, b = blade(returning, sample / 8), blade(diagonal, sample / 8)
            assert not (a and b and blade_contact(a, b))
        melee(returning, [diagonal], 10)
        assert returning["health"] == diagonal["health"] == 100
        assert (returning["clip"] == diagonal["clip"] == "stagger") == clashes
        if clashes:
            assert diagonal["contact_kind"] == "clash" and diagonal["clash"][0] == 10
            assert returning["rebound_pose"].startswith("rebound-")
            assert diagonal["rebound_pose"].startswith("clash-")
    attacker.update(x=0., z=1., clip="overhead", age=4, duration=10, landed=[])
    defender = actor(1, 0, 0, 0)
    defender.update(clip="guard", age=2, duration=10)
    melee(attacker, [defender], 10)
    assert attacker["clip"] == "stagger" and defender["health"] == 100
    assert defender["contact_kind"] == "saber-guard" and defender["clash_source"] == attacker["slot"]
    assert len(contact_traces(defender, 10)) == 6
    assert defender["riposte_until"] == 17
    # A duelist may guard on the first actionable tick out of a stagger.
    # While staggered, and while guard is on cooldown, the opening stays punishable.
    striker = actor(1, 0., 1., 0)
    striker.update(clip="cut-left", age=2, duration=8)
    duelist = actor(3, 0., 0., 0)
    start_action(duelist, "stagger", 2, 10)
    for tick, expected in ((11, "stagger"), (12, "guard")):
        pursue({"clock": tick}, duelist, [striker])
        assert duelist["clip"] == expected
    assert duelist["guard_ready"] == 40
    assert duelist["guard_stance"] == "guard-low-left"
    for cut, z, facing, stance in (("cut-left", 1., math.pi, "guard-low-left"),
                                    ("cut-right", 1., math.pi, "guard-low-right"),
                                    ("up-left", 1., math.pi, "guard-high-right"),
                                    ("down-left", 1., math.pi, "guard-high-right"),
                                    ("up-right", 1., math.pi, None),
                                    ("down-right", 1., math.pi, None),
                                    ("overhead", 1., math.pi, None),
                                    ("cut-right", -1., 0., None),
                                    ("cut-left", 1., 0., None)):
        player = actor(1, 0., 0., 0)
        ally = actor(2, 0., 0.5, 0)
        foe = actor(31, 0., z, 0)
        ally.update(clip="cut-left", yaw=math.pi)
        foe.update(clip=cut, yaw=facing)
        match = dict(duel, versus="2v2", players={str(f["slot"]): f for f in (player, ally, foe)})
        controls(match, player, dict(epoch=0, inputs=[dict(tap, button="guard")]), k)
        assert player["clip"] == "guard" and player.get("guard_stance") == stance
    start_action(duelist, "stagger", 1, 14)
    assert "guard_stance" not in duelist
    pursue({"clock": 15}, duelist, [striker])
    assert duelist["clip"] in CUTS
    for cut, stance in (("cut-right", "guard-low-right"), ("up-left", "guard-high-right"),
                        ("down-left", "guard-high-right"), ("up-right", "guard"),
                        ("down-right", "guard"), ("overhead", "guard")):
        striker["clip"] = cut
        duelist = actor(3, 0., 0., 0)
        pursue({"clock": 10}, duelist, [striker])
        assert duelist["clip"] == "guard" and duelist.get("guard_stance", "guard") == stance
        assert stance in pack["view_guard"]["clips"] and stance not in pack["contact_clips"]
    for cut, side, counter_cut in (
        ("cut-left", "right", "down-left"),
        ("cut-right", "left", "down-right"),
        ("overhead", "top", "down-right"),
    ):
        striker = actor(3, 0, 1, 0)
        striker.update(yaw=math.pi, clip=cut, age=4, duration=10)
        guard = actor(1, 0, 0, 0)
        guard.update(clip="guard", age=2, duration=10)
        melee(striker, [guard], 10)
        blocked = "blocked-" + side
        assert striker["rebound_pose"] == blocked and striker["duration"] == 7
        held_side = -1 if side == "left" else 1
        follow = "cut-left" if held_side < 0 else "cut-right"
        recovering = json.loads(json.dumps(striker))
        for age in range(8):
            controls(dict(duel, clock=11 + age), recovering,
                     dict(epoch=0, inputs=[dict(tap, side=held_side)]), k)
        assert recovering["clip"] == "ready-" + follow, (side, recovering["clip"])
        assert recovering["ready_origin"] == {"top": 0, "right": 2, "left": 6}[side]
        recovering = json.loads(json.dumps(striker))
        for age in range(8):
            controls(dict(duel, clock=11 + age), recovering,
                     dict(epoch=0, inputs=[dict(tap, side=held_side if age < 6 else 0)]), k)
        assert recovering["clip"] == {"right": "cut-left", "left": "cut-right", "top": "overhead"}[side]
        assert blocked in pack["sounds"] and blocked not in pack["contact_clips"]
        assert guard["health"] == 100 and guard["riposte_until"] == 17
        for tick in (10, 11, 12):
            duel["clock"] = tick
            pursue(duel, guard, [striker])
            assert guard["clip"] == ("guard" if tick < 12 else counter_cut)
    for offset, clip in ((-0.25, "parry-right"), (0, "parry-top"), (0.25, "parry-left")):
        foe = actor(3, offset, 1, 0)
        foe.update(yaw=math.pi, clip="overhead", age=4, duration=10)
        guard = actor(1, 0, 0, 0)
        guard.update(clip="guard", age=2, duration=10)
        melee(foe, [guard], 10)
        match = fresh()
        match.update(clock=10, players={"1": guard})
        _, frame = step(match, [dict(slot=1, epoch=0, inputs=[])], k)
        pose = frame["actors"][0]
        assert (pose["clip"], pose["serial"], pose["elapsed_ms"]) == (clip, 10, 50)
        assert pose["health"] == 100 and guard["clip"] == "guard"
        neutral_cut = {"parry-right": "down-left", "parry-top": "overhead", "parry-left": "down-right"}[clip]
        for forward, side, expected in ((0, 0, neutral_cut), (1, -1, "up-left")):
            countering_guard = json.loads(json.dumps(guard))
            controls(dict(duel, clock=12), countering_guard,
                     dict(epoch=0, inputs=[dict(tap, forward=forward, side=side)]), k)
            assert (countering_guard["clip"], countering_guard["duration"],
                    countering_guard["strike_damage"]) == (expected, 6, 44)
    # The worker handles controls before resolving blade contact in the same tick.
    for response, expected in [
        ([], "up-left"),
        ([dict(tap, forward=1, side=-1), dict(tap, forward=1, side=1)], "up-right"),
        ([dict(tap, button="jump")], "up-left"),
        ([dict(tap, button="switch")], "guard"),
    ]:
        guard = actor(1, 0, 0, 0)
        start_action(guard, "guard", 10, 8)
        foe = actor(3, 0, 1, 0)
        foe.update(yaw=math.pi, clip="overhead", age=4, duration=10)
        duel["clock"] = 10
        controls(duel, guard, dict(epoch=0, inputs=[dict(tap, forward=1, side=-1)]), k)
        assert guard["clip"] == "guard"
        melee(foe, [guard], 10)
        assert guard["riposte_until"] == 17
        guard = json.loads(json.dumps(guard))
        duel["clock"] = 11
        controls(duel, guard, dict(epoch=0, inputs=response), k)
        assert guard["clip"] == expected, (response, guard["clip"])
        if expected != "guard":
            assert guard["duration"] == 6 and guard["strike_damage"] == 44
    # A press on an earlier tick cannot be banked across a later parry.
    for press_tick, next_epoch in [(9, 0), (10, 1)]:
        guard = actor(1, 0, 0, 0)
        start_action(guard, "guard", 10, 8)
        for tick in (9, 10):
            duel["clock"] = tick
            controls(duel, guard, dict(epoch=0, inputs=[tap] if tick == press_tick else []), k)
        foe = actor(3, 0, 1, 0)
        foe.update(yaw=math.pi, clip="overhead", age=4, duration=10)
        melee(foe, [guard], 10)
        assert guard["riposte_until"] == 17
        duel["clock"] = 11
        controls(duel, guard, dict(epoch=next_epoch, inputs=[]), k)
        assert guard["clip"] == "guard"
    print("PASS a same-tick attack and parry survive restore and accept fresh direction or switch")
    # A second duelist can land a rear hit during a successful front parry.
    for legacy in (False, True):
        guard = actor(1, 0, 0, 0)
        start_action(guard, "guard", 10, 8)
        interrupted_parry(guard, 10)
        if legacy:
            guard["riposte_until"] = 17
        guard = json.loads(json.dumps(guard))
        for tick in range(11, 16):
            duel["clock"] = tick
            controls(duel, guard, dict(epoch=0, inputs=[dict(tap, forward=1, side=-1)]), k)
            if tick < 15:
                assert guard["clip"] == "stagger"
        assert (guard["clip"], guard["duration"], guard["strike_damage"]) == ("down-left", OPEN_TICKS, 32), guard
    print("PASS a rear stagger cancels the front parry bonus through checkpoint restore")
    duel["clock"] = 11
    seat = dict(
        slot=1,
        epoch=0,
        inputs=[dict(forward=1, side=0, turn=0, look=0, pitch=0, button="attack")],
    )
    controls(duel, defender, seat, k)
    assert (
        defender["clip"] == "up-right"
        and "parry_pose" not in defender
        and defender["duration"] == 6
        and defender["vz"] > 6
    )
    defender.update(age=4)
    melee(defender, [attacker], 12)
    assert attacker["health"] == 56
    defender.update(age=5)
    seat["inputs"][0]["forward"] = 0
    controls(duel, defender, seat, k)
    assert defender["clip"] == "down-left" and defender["duration"] == LINK_TICKS
    attacker.update(clip="overhead", duration=10, age=4, landed=[], x=0, z=1)
    defender.update(clip="guard", age=1, yaw=math.pi, x=0, z=0)
    melee(attacker, [defender], 14)
    assert defender["health"] < 100
    print(
        "PASS duelist spawn, frontal parry, forward riposte, return cut, rear guard exposure"
    )
    p.update(health=0, clip="down")
    s["players"] = {"1": p}
    s, _ = step(s, [dict(slot=1, epoch=2, seq=0, inputs=[])], k)
    assert s["phase"] == "defeat"
    print(
        "PASS JK2 movement, wall clipping, directional saber volumes, Bryar scaling, projectile sweep and party defeat",
        flush=True,
    )


class Seat:
    def __init__(self, profile, ruleset="jk2-survivor-v1"):
        self.ruleset = ruleset
        self.client = Client(profile)
        self.enter()

    def enter(self):
        self.client.call("enter", [self.ruleset])
        self.epoch = next(r["epoch"] for r in self.rows() if r["mine"])
        self.seq = 0

    def rows(self):
        return self.client.rows("action_scene")

    def send(self, button="", forward=0, side=0, look=0, pitch=0):
        self.client.call(
            "input", [self.epoch, self.seq + 1, forward, side, 0, look, pitch, button]
        )
        self.seq += 1

    def leave(self):
        self.client.call("leave", [self.epoch])


def denied(call):
    try:
        call()
    except HTTPError as e:
        if 400 <= e.code < 600:
            return
        raise
    raise AssertionError("Expected server rejection")


def verify_pistol_release(worker, a, b, kernel):
    # Keep a stationary target five metres away while both seats observe the shot.
    state = dict(fresh(), wait=80, players={"1": actor(1, 0., 0., 1)},
                 enemies=[actor(3, 0., 5., 2)])
    for tick in range(1, 36):
        a.send("secondary" if tick == 1 else "release-charge" if tick in (21, 22) else "")
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        acks = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], acks, json.dumps(state), json.dumps(frame)])
        if tick == 19:
            state = json.loads(json.dumps(state))
        for observer in (a, b):
            rows = {r["slot"]: r for r in observer.rows()}
            assert rows[3]["health"] == (100 if tick < 23 else max(0, 100 - kernel.lib.bryar_damage(14, 5))), tick
            if 21 <= tick < 32:
                assert (rows[1]["clip"], rows[1]["duration_ms"], rows[1]["serial"]) == ("fire", 550, 21)
            assert next(r for r in rows.values() if r["mine"])["bolt_trail_count"] == int(21 <= tick <= 23), tick
    print("PASS two identities see one charged shot on release and its hit five metres downrange")


def verify_weapon_draw(worker, a, b, kernel):
    for initial_style in (0, 1):
        for click_tick in (1, 2):
            state = fresh()
            state["players"]["1"] = actor(1, 0., 0., initial_style)
            attacks = set()
            for tick in range(1, 16):
                if tick == 1:
                    a.send("switch")
                if tick == click_tick:
                    a.send("attack", side=1)
                if tick == 2:
                    a.send(side=-1)
                if tick == 3:
                    a.send()
                b.send()
                job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
                state, frame = step(state, job["seats"], kernel)
                seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
                time.sleep(0.05)
                worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
                # A worker may resume the draw from its persisted checkpoint.
                state = json.loads(json.dumps(state))
                for observer in (a, b):
                    rows = observer.rows()
                    row = next(r for r in rows if r["slot"] == 1)
                    if tick <= 3:
                        assert row["clip"] == "idle", (tick, row)
                    if tick == 4:
                        assert row["clip"] == ("fire" if initial_style == 0 else "cut-left"), row
                        assert next(r for r in rows if r["mine"])["bolt_trail_count"] == int(initial_style == 0)
                    if row["clip"] in ("fire", "cut-left"):
                        attacks.add(row["serial"])
            assert len(attacks) == 1 and not state["bolts"]
    print("PASS both seats observe one steered attack after same-job and next-tick weapon draws")

    # A change of intent on the draw's closing tick must beat an older click.
    for initial_style, override, follow_click in [(0, "switch", False), (0, "switch", True), (1, "guard", False)]:
        state = fresh()
        state["players"]["1"] = actor(1, 0., 0., initial_style)
        for tick in range(1, 8):
            if tick == 1:
                a.send("switch")
                a.send("attack", side=1)
            elif tick == 4:
                a.send(override)
                if follow_click:
                    a.send("attack", side=-1)
            b.send()
            job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
            state, frame = step(state, job["seats"], kernel)
            seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
            time.sleep(0.05)
            worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
            state = json.loads(json.dumps(state))
            for observer in (a, b):
                row = next(r for r in observer.rows() if r["slot"] == 1)
                if tick >= 4:
                    expected = {"guard"} if override == "guard" else {"idle"}
                    if override == "switch" and tick == 7:
                        expected = {"cut-left"} if follow_click else {"idle", "walk"}
                    assert row["style"] == 0 and row["clip"] in expected, (tick, row)
            assert not state["bolts"]
    print("PASS both identities see a closing-tick draw cancellation without a stray shot or cut")

    # A press immediately before switching belongs to the outgoing weapon.
    # Only a later press can start the incoming weapon after its draw.
    for style, clip, duration in ((0, "cut-right", 8), (1, "fire", 6)):
        for follow_click in (False, True):
            fighter = actor(1, 0., 0., style)
            start_action(fighter, clip, duration, 100)
            fighter.update(epoch=a.epoch, age=duration)
            state = dict(fresh(), clock=100, players={"1": fighter})
            for tick in range(1, 5):
                if tick == 1:
                    a.send("attack", side=1)
                    a.send("switch")
                    if follow_click:
                        a.send("attack", side=-1)
                b.send()
                job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
                state, frame = step(state, job["seats"], kernel)
                seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
                time.sleep(0.05)
                worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
                state = json.loads(json.dumps(state))
                for observer in (a, b):
                    row = next(r for r in observer.rows() if r["slot"] == 1)
                    expected = {"idle", "walk"}
                    if tick == 4 and follow_click:
                        expected = {"cut-left" if style else "fire"}
                    assert row["style"] == 1 - style and row["clip"] in expected, (tick, row)
                assert len(state["bolts"]) == int(tick == 4 and follow_click and style == 0)
    print("PASS both seats switch on the final swing or firing tick and honor the post-switch click")


def verify_strafing_doorway(worker, a, b, kernel):
    from engine.navigation import Navigation

    nav = Navigation(ROOT / ".local/navigation.json")
    kernel.navigation = nav
    lo, hi, near, far = next(bounds for dest, bounds in nav.doors[3] if dest == 12)
    doorway = (lo + hi) / 2
    for direction, source, dest in [(1, 3, 12), (-1, 12, 3)]:
        player = actor(1, doorway - direction * 1.1, near + 0.20 * (far - near), 0)
        cell, ground = nav.locate(player["x"], player["z"])
        assert cell == source
        player.update(cell=cell, ground=ground, yaw=math.pi)
        state = fresh()
        state["players"]["1"] = player
        cuts = set()
        for tick in range(28):
            side = direction if tick < 12 else -direction
            a.send("attack", side=side)
            b.send()
            job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
            state, frame = step(state, job["seats"], kernel)
            seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
            time.sleep(0.05)
            worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
            fighter = state["players"]["1"]
            pose = next(r for r in frame["actors"] if r["slot"] == 1)
            for observer in (a, b):
                row = next(r for r in observer.rows() if r["slot"] == 1)
                assert abs(row["x"] - fighter["x"]) < 1e-4 and abs(row["z"] - fighter["z"]) < 1e-4
                assert (row["serial"], row["clip"]) == (pose["serial"], pose["clip"])
            if pose["clip"] in CUTS:
                cuts.add(pose["clip"])
            if tick == 11:
                assert fighter["cell"] == dest and direction * (fighter["x"] - doorway) > 0.25
                state = json.loads(json.dumps(state))
        assert fighter["cell"] == source and direction * (fighter["x"] - doorway) < -0.25
        assert {"cut-left", "cut-right"} <= cuts
    print("PASS both seats see held attacks and reversed strafes through the cantina jamb")


def interrupted_parry(guard, tick):
    for slot, z, yaw in [(3, 1., math.pi), (4, -1., 0.)]:
        attacker = actor(slot, 0., z, 0)
        attacker.update(yaw=yaw, clip="overhead", age=4, duration=10)
        melee(attacker, [guard], tick)
        if slot == 3:
            assert guard["clip"] == "guard" and guard["riposte_until"] == tick + 7
    assert guard["clip"] == "stagger" and guard["health"] == 88


def verify_bolt_cover(worker, a, b, kernel):
    from engine.navigation import Navigation

    nav = Navigation(ROOT / ".local/navigation.json")
    kernel.navigation = nav
    lo, hi, jamb_z, far = next(bounds for dest, bounds in nav.doors[3] if dest == 12)
    door = (lo + hi) / 2
    left, right = door - 0.5, door
    assert nav.locate(left, jamb_z, 3, 0.) and not nav.locate(right, jamb_z, 3, 0.)
    for _ in range(30):
        mid = (left + right) * 0.5
        if nav.locate(mid, jamb_z, 3, 0.):
            left = mid
        else:
            right = mid
    wall = left
    for covered in (True, False):
        z = jamb_z if covered else (jamb_z + far) / 2
        # The raider stands on valid floor. Its capsule intersects the ray
        # two centimeters beyond the jamb, inside the old sampling interval.
        offset = 0.35
        target = actor(3, wall + 0.02 + math.sqrt(0.38**2 - offset**2), z + offset, 2)
        target["cell"], target["ground"] = nav.locate(target["x"], target["z"])
        state = fresh()
        state.update(phase="fighting", wave=1, enemies=[target],
                     bolts=[dict(pos=[wall-0.45, 1., z], dir=[1., 0., 0.],
                                 life=3, damage=14, cell=3, ground=0.)])
        a.send()
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for observer in (a, b):
            rows = observer.rows()
            target_row = next(r for r in rows if r["slot"] == 3)
            trail = next(r for r in rows if r["mine"])["trails"][0]
            assert target_row["health"] == (100 if covered else 86)
            assert math.dist(trail[3:], [wall if covered else wall+0.02, 1., z]) < 0.00006
            assert bool(target_row["contact_point"]) != covered
    print("PASS both seats see the bolt stop on the cantina jamb and hit through the open doorway")


def verify_airborne_defeat(worker, a, b, kernel):
    state = fresh()
    state.update(phase="fighting", wave=1, enemies=[actor(3, 0., 28., 2)])
    hit = None
    for tick in range(43):
        if tick == 8:
            p = state["players"]["1"]
            assert p["y"] > 0.4 and p["clip"] in CUTS
            state["bolts"] = [dict(pos=[p["x"] - 0.65, p["y"] + 1., p["z"] + DT * p["vz"]],
                                   dir=[1., 0., 0.], hostile=True, damage=100, life=3)]
        a.send("jump" if tick == 0 else "attack" if tick == 6 else "",
               forward=int(tick <= 8), side=int(tick > 8), look=900 if tick > 8 else 0)
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        if tick < 8:
            continue
        poses = [next(row for row in seat.rows() if row["slot"] == 1) for seat in (a, b)]
        parameters = ("x", "y", "z", "yaw", "clip", "health", "serial", "elapsed_ms")
        assert all(poses[0][key] == poses[1][key] for key in parameters)
        row = poses[0]
        assert row["clip"] == "down" and row["health"] == 0
        if hit is None:
            hit = row
        assert row["x"] == hit["x"] and row["yaw"] == hit["yaw"] and row["serial"] == hit["serial"]
        if tick == 39:
            settled = row["z"]
    assert hit["y"] > 0.4 and row["y"] == 0 and row["z"] == settled and row["z"] - hit["z"] > 0.5
    print("PASS both seats see a running jump cut interrupted by a lethal bolt, shared landing and settled fall")


def verify_bolt_graze(worker, a, b, kernel):
    for offset, hits in ((0.3798, True), (0.3802, False)):
        state = fresh()
        target = actor(3, offset, 0.478125, 2)
        state.update(phase="fighting", wave=1, enemies=[target],
                     bolts=[dict(pos=[0., 1., 0.], dir=[0., 0., 1.], life=3, damage=14)])
        a.send()
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        expected_z = 0.478125 - math.sqrt(0.38**2 - offset**2) if hits else 0.9
        for observer in (a, b):
            rows = observer.rows()
            victim = next(r for r in rows if r["slot"] == 3)
            mine = next(r for r in rows if r["mine"])
            assert victim["health"] == (86 if hits else 100)
            assert math.dist(mine["trails"][0][3:], [0., 1., expected_z]) < 1e-5
            if hits:
                assert math.dist(victim["contact_point"], mine["trails"][0][3:]) < 1e-5
            else:
                assert not victim["contact_point"]
    print("PASS both seats see a grazing bolt end at body contact and a near miss continue")
    # Start from the surviving near-miss target. Retain the cause after the
    # original bolt and all short-lived contact streaks have left the scene.
    state["bolts"] = [dict(pos=[target["x"], 1., 0.], dir=[0., 0., 1.], life=3, damage=14)]
    retained = None
    for tick in range(6):
        if tick == 5:
            hurt(target, 4, state["clock"] + 1, "staff-impact")
        a.send()
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        if tick == 0:
            retained = frame["trails"][0]
        if tick == 4:
            assert not frame["contacts"] and not frame["bolt_trail_count"]
        for seat in (a, b):
            hit = next(r["bolt"] for r in seat.client.rows("action_impact_scene") if r["slot"] == 3)
            if tick < 5:
                assert len(hit) == 6 and math.dist(hit, retained) < 1e-5
            else:
                assert hit == []
    for point_blank in (True, False):
        if point_blank:
            state["bolts"] = [dict(pos=[target["x"], target["y"] + 1., target["z"]],
                                   dir=[1., 0., 0.], life=3, damage=5)]
        else:
            target["health"] = 100
        a.send()
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for seat in (a, b):
            hit = next(r["bolt"] for r in seat.client.rows("action_impact_scene") if r["slot"] == 3)
            if point_blank:
                assert frame["trails"][0][:3] == frame["trails"][0][3:]
                assert len(hit) == 6 and abs(hit[3] - hit[0] - 0.05) < 1e-5 and hit[1:3] == hit[4:6]
            else:
                assert hit == []
    print("PASS both observers retain the confirmed bolt path, including point-blank shots, until the next wound or heal")



def verify_backhand_finish(worker, a, b, kernel, *, final_enemy=False):
    state = fresh()
    fighter = actor(1, 0., 0., 0)
    fighter["epoch"] = a.epoch
    attack(fighter, "cut-left", 8, 0, lead=1)
    target = actor(3, 1.20, 0.75, 2)  # Outer guard shared by the two blades.
    initial_position = (target["x"], target["z"])
    start_action(target, "stagger", 12, 0)
    state.update(players={"1": fighter}, enemies=[target], phase="fighting", wave=1)
    if final_enemy:
        target["health"] = 32
        ally = actor(2, 3., 0., 0)
        ally["health"] = 0
        start_action(ally, "down", 16, 0)
        state["players"]["2"] = ally
    for tick in range(1, 38 if final_enemy else 8):
        a.send("attack")
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        if final_enemy and tick == 20:
            state = json.loads(job["state"])
        state, frame = step(state, job["seats"], kernel)
        seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for observer in (a, b):
            rows = {r["slot"]: r for r in observer.rows()}
            if final_enemy and tick >= 5:
                assert rows[2]["health"] == 35
                assert (rows[2]["clip"], rows[2]["elapsed_ms"]) == ("rise", (tick - 5) * 50)
                if tick == 37:
                    assert 3 not in rows
                    continue
                assert (rows[3]["clip"], rows[3]["serial"], rows[3]["duration_ms"], rows[3]["elapsed_ms"]) == (
                    "down", 5, 1600, (tick - 5) * 50)
                if tick > 7:
                    continue
            assert rows[1]["clip"] == ("cut-right" if tick >= 6 else "cut-left")
            initial_health = 32 if final_enemy else 100
            assert rows[3]["health"] == initial_health - (32 if tick >= 5 else 0)
            if final_enemy and tick >= 5:
                caption = next(row["caption"] for row in rows.values() if row["mine"])
                assert "Score 100" in caption and "Next wave" in caption
            displacement = math.dist((rows[3]["x"], rows[3]["z"]), initial_position)
            expected = {5: .036, 6: .1224, 7: .18}.get(tick, 0.)
            assert math.isclose(displacement, expected, abs_tol=1e-5), (tick, displacement)
            if tick == 5:
                x, _, z = rows[3]["contact_point"]
                assert math.isclose(math.dist((x, z), initial_position), 0.45, abs_tol=1e-5)
    if final_enemy:
        print("PASS lethal backhand carries into the held return during wave clear, with replicated fall, score and revive")
    else:
        print("PASS both seats see the backhand hit at the outside edge and three successive recoil positions")


def verify_pitched_return(worker, a, b, kernel):
    for clip, x, z in (("cut-left", -0.90, 0.60), ("cut-right", -0.45, 0.7)):
        for pitch in (-0.85, 0.85):
            state = fresh()
            fighter = actor(1, 0., 0., 0)
            fighter.update(epoch=a.epoch, clip=clip, age=3, duration=8, pitch=pitch, stride_swing="return")
            target, clear = (actor(slot, x, z, 2) for slot in (3, 4))
            # Stage the downward swing above the floor on the same relative geometry.
            fighter["y"] = target["y"] = 1.1
            clear["y"] = target["y"] - math.copysign(0.35, pitch)
            enemies = [target, clear]
            if clip == "cut-right":
                # Both chase views show the striding forehand crossing the
                # outer shoulder. Keep the original probes and also test
                # clear space beyond the wrist's horizontal and vertical arc.
                for slot, lateral, elevation in ((5, -0.6, 0.), (6, -1.25, 0.),
                        (7, x, -math.copysign(1., pitch))):
                    probe = actor(slot, lateral, z, 2)
                    probe["y"] = target["y"] + elevation
                    enemies.append(probe)
            for enemy in enemies:
                start_action(enemy, "stagger", 12, 0)
            state.update(players={"1": fighter}, enemies=enemies, phase="fighting", wave=1)
            a.send()
            b.send()
            job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
            state, frame = step(state, job["seats"], kernel)
            seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
            time.sleep(0.05)
            worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
            for observer in (a, b):
                rows = {row["slot"]: row for row in observer.rows()}
                assert rows[3]["health"] == 68
                assert rows[4]["health"] == (68 if clip == "cut-right" and pitch < 0 else 100)
                if clip == "cut-right":
                    assert [rows[slot]["health"] for slot in (5, 6, 7)] == [68, 100, 100]
                cx, cy, cz = rows[3]["contact_point"]
                assert 0.1 <= cy - target["y"] <= 1.88
                assert math.isclose(math.hypot(cx - x, cz - z), 0.45, abs_tol=1e-5)
    print("PASS both seats see high and low grazing return cuts and vertical near misses")


def verify_strafe_pivot(worker, a, b, kernel):
    for forward in (-1, 1):
        state = fresh()
        for tick in range(1, 4):
            if tick == 1:
                a.send(side=-forward)
            elif tick == 2:
                a.send(forward=forward)
            else:
                a.send("attack")
            b.send()
            job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
            state, frame = step(state, job["seats"], kernel)
            seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
            time.sleep(0.05)
            worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for observer in (a, b):
            row = next(r for r in observer.rows() if r["slot"] == 1)
            assert row["clip"] == "overhead" and row["duration_ms"] == OPEN_TICKS * 50
    print("PASS a straight step supersedes the previous strafe in both players' opening cut")


def verify_moving_sweep(worker, a, b, kernel):
    # At 5.8 m/s, reversing input brakes through five distinct root positions.
    # The moving tip grazes the forward pair during braking. Sampling only
    # the final root loses those hits and adds contacts beyond the sweep.
    for clip, old_side, x, z, health in (
        ("cut-right", 1, 0.45, 1.925, 68), ("cut-left", -1, -1.45, 0.40, 68),
        ("cut-right", 1, 1.0, 1.05, 100),
        ("cut-right", -1, 0.85, 1.85, 100), ("cut-left", 1, -1.60, 1.475, 100),
    ):
        fighter = actor(1, 0., 0., 0)
        fighter.update(epoch=a.epoch, vx=-5.8 * old_side, clip=clip, duration=8, age=3, stride_swing="return")
        target = actor(3, x, z, 2)
        start_action(target, "stagger", 12, 0)
        state = fresh()
        state.update(players={"1": fighter}, enemies=[target], phase="fighting", wave=1)
        a.send(side=-old_side)
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for observer in (a, b):
            victim = next(row for row in observer.rows() if row["slot"] == 3)
            assert victim["health"] == health, (clip, old_side, victim["health"], health)
            if health == 68:
                cx, _, cz = victim["contact_point"]
                assert math.isclose(math.hypot(cx - x, cz - z), 0.45, abs_tol=1e-5)
    print("PASS both seats see moving return hits and clear passes while reversing strafe")


def verify_guard_exit(worker, a, b, kernel):
    for side, reverse_tick, held in [(1, 8, True), (-1, 11, True), (1, 10, False)]:
        state = fresh()
        for tick in range(1, 12):
            if tick == 1:
                a.send("guard")
            if tick == 8:
                a.send("attack", side=side)
            if tick == reverse_tick:
                a.send("attack" if held else "", side=-side)
            b.send()
            job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
            state, frame = step(state, job["seats"], kernel)
            seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
            time.sleep(0.05)
            worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
            strike_side = -side if held else side
            expected = "guard" if tick <= 10 else "cut-right" if strike_side > 0 else "cut-left"
            for seat in (a, b):
                observed = next(r for r in seat.rows() if r["slot"] == 1)
                assert observed["clip"] == expected, (tick, observed["clip"], expected)
    print("PASS both seats see the held reversal or the original tap on the first tick out of guard")

    state = fresh()
    guard = actor(1, 0, 0, 0)
    guard["epoch"] = a.epoch
    start_action(guard, "guard", 10, 8)
    interrupted_parry(guard, 10)
    state.update(clock=10, players={"1": guard})
    for tick in range(11, 16):
        a.send("attack", forward=1, side=-1)
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for observer in (a, b):
            row = next(r for r in observer.rows() if r["slot"] == 1)
            assert row["health"] == 88 and row["clip"] == ("stagger" if tick < 15 else "down-left"), row
            if tick == 15:
                assert row["duration_ms"] == OPEN_TICKS * 50
    print("PASS both identities see stagger resolve into the normal held cut after an interrupted parry")


def verify_closing_redirect(worker, a, b, kernel):
    # Both seats reverse their held attack before the worker publishes the
    # opening. Check the remote pose as well as each seat's own pose.
    state = fresh()
    for tick in range(1, 8):
        for seat, side in ((a, 1), (b, -1)):
            if tick == 1:
                seat.send("attack", side=-side)
            seat.send("attack", side=side if tick < 6 else 0)
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        expected = {1: "cut-right", 2: "cut-left"} if tick < 7 else {1: "cut-left", 2: "cut-right"}
        for observer in (a, b):
            seen = {r["slot"]: r["clip"] for r in observer.rows() if r["slot"] in expected}
            assert seen == expected, (tick, seen, expected)
    print("PASS both seats see the latest held opening direction and its natural return")

    for side in (-1, 1):
        for forward, redirect_tick in ((-1, 9), (0, 9), (1, 9), (0, 10)):
            state = fresh()
            lateral = "cut-right" if side > 0 else "cut-left"
            mirrored = "cut-left" if side > 0 else "cut-right"
            diagonal = ("down-" if forward > 0 else "up-") + ("left" if side > 0 else "right")
            for tick in range(1, redirect_tick + 4):
                if not forward:
                    return_side = -side if redirect_tick == 10 else 0
                    a.send("attack", side=side if tick < redirect_tick else return_side)
                elif tick < 5:
                    a.send("attack", side=side)
                elif tick <= 9:
                    a.send("attack", forward=forward, side=-side)
                if forward and tick >= 9:
                    # At tick nine both packets arrive in sequence in one job.
                    a.send(side=side)
                b.send()
                job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
                state, frame = step(state, job["seats"], kernel)
                time.sleep(0.05)
                seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
                worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
                expected = lateral
                if 7 <= tick < redirect_tick:
                    expected = "ready-" + (diagonal if forward else lateral)
                elif redirect_tick <= tick < redirect_tick + 3:
                    expected = "ready-" + (lateral if forward else mirrored)
                elif tick == redirect_tick + 3 and not forward:
                    expected = mirrored
                for observer in (a, b):
                    row = next(row for row in observer.rows() if row["slot"] == 1)
                    assert row["clip"] == expected, (tick, side, forward, row["clip"], expected)
    print("PASS both identities observe diagonal redirects, neutral returns and final-tick strafe reversals")

    for sign, opening, intermediate, returning in (
        (1, "down-right", "down-left", "up-left"),
        (-1, "up-left", "up-right", "down-right"),
    ):
        state = fresh()
        for tick in range(1, 10):
            a.send("attack", forward=sign if tick <= 7 else -sign, side=sign if tick < 7 else -sign)
            b.send()
            job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
            state, frame = step(state, job["seats"], kernel)
            seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
            time.sleep(0.05)
            worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
            if tick == 8:
                # Resume from the same serialized checkpoint the worker uses.
                state = json.loads(json.dumps(state))
            expected = {7: ("ready-" + intermediate, 100), 8: ("ready-" + returning, 50),
                        9: (returning, 50 * LINK_TICKS)}.get(tick, (opening, 50 * OPEN_TICKS))
            for observer in (a, b):
                row = next(row for row in observer.rows() if row["slot"] == 1)
                assert (row["clip"], row["duration_ms"]) == expected, (tick, sign, row["clip"], expected)
    print("PASS both seats see the one-sector correction resolve on the next tick after restore")



def verify_melee_pressure(worker, a, b, kernel, heavy=False):
    # One overhead and one sweep want the left seat. A third attacker has a
    # clear swing on the right seat at the same time.
    state = fresh()
    style = 3 if heavy else 2
    foes = [actor(3, -2.5, 1.25, 2), actor(4, -3.5, 1.25, style), actor(5, 3., 1.25, style)]
    sweep_start, sweep_age = (2, 13) if heavy else (6, 9)
    foes[1]["last_staff"] = "overhead"
    state.update(phase="fighting", wave=12, enemies=foes,
                 players={"1": actor(1, -3., 0., 0), "2": actor(2, 3., 0., 0)})
    for tick in range(16):
        a.send()
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [s["seq"] for s in sorted(job["seats"], key=lambda seat: seat["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for seat in (a, b):
            actors = {r["slot"]: r for r in seat.rows()}
            assert actors[3]["clip"] == "staff-strike"
            # The right seat is an Ewok. Only the heavy overhead has a lower arc.
            assert actors[5]["clip"] == ("axe-strike-low" if heavy else "staff-strike")
            assert actors[4]["clip"] == ("idle" if tick < sweep_start else "staff-sweep")
            if tick >= sweep_start:
                assert actors[4]["serial"] + sweep_age - (actors[3]["serial"] + 7) == 8
            if heavy:
                assert actors[2]["health"] == (100 if tick < 12 else 64)
    print("PASS both seats see spaced same-target blows and simultaneous separate-target windups")


def verify_pincer_publication(worker, a, b, kernel):
    state = fresh()
    state.update(wave=3, wait=1)
    for tick in range(43):
        a.send()
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [s["seq"] for s in sorted(job["seats"], key=lambda seat: seat["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        if tick in (0, 17, 18, 41, 42):
            count = 2 + 2 * (tick >= 18) + 2 * (tick >= 42)
            for seat in (a, b):
                rows = seat.rows()
                enemies = sorted((r for r in rows if r["slot"] > 2), key=lambda r: r["slot"])
                assert len(enemies) == count
                assert [r["style"] for r in enemies] == [1, 2, 2, 1, 1, 2][:count]
                caption = next(r["caption"] for r in rows if r["mine"])
                assert "Pincer raid" in caption and ("Watch both doors" in caption) == (count < 6)
                if tick in (0, 18, 42):
                    assert enemies[-1]["z"] * enemies[-2]["z"] < 0
    print("PASS two identities see three synchronized opposite-door pincer pairs and warnings")


def verify_crossfire_publication(worker, a, b, kernel):
    state = fresh()
    state.update(phase="fighting", wave=3, enemies=[actor(3, -0.55, 5., 1), actor(4, 8., 8., 3)])
    seen = set()
    for _ in range(22):
        a.send()
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        time.sleep(0.05)
        seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        views = [observer.rows() for observer in (a, b)]
        for rows in views:
            shooter = next(r for r in rows if r["slot"] == 3)
            assert shooter["style"] == 1 and any(r["slot"] == 4 and r["style"] == 3 for r in rows)
            mine = next(r for r in rows if r["mine"])
            assert "Imperial assault" in mine["caption"]
        for rows in views:
            assert next(r for r in rows if r["slot"] == 2)["costume"] == "ewok"
            imported = next(r for r in rows if r["slot"] == 1)["costume"]
            assert json.loads(imported)["design"]["hair"] == "Bald"
        for field in ("health", "clip", "serial"):
            assert {r["slot"]: r[field] for r in views[0]} == {r["slot"]: r[field] for r in views[1]}
        seen.add(shooter["clip"])
        if state["players"]["1"]["health"] < 100:
            break
    assert {"aim", "fire"} <= seen and state["players"]["1"]["health"] == 89
    assert state["players"]["2"]["health"] == 100
    # Exercise the real guard input and publish both legs of the bolt path.
    state = fresh()
    state.update(phase="fighting", wave=3, enemies=[actor(3, -.55, 4., 1)],
                 bolts=[dict(pos=[-.55, 1.2, .7], dir=[0., 0., -1.], life=1, damage=11, hostile=True)])
    return_seen = False
    impact_seen = set()
    for tick in range(9):
        a.send("guard" if tick == 0 else "")
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for observer in (a, b):
            rows = {r["slot"]: r for r in observer.rows()}
            assert rows[1]["health"] == rows[2]["health"] == 100
            if tick == 0:
                assert rows[1]["clip"].startswith("parry-") and rows[1]["contact_point"]
            assert rows[3]["health"] == state["enemies"][0]["health"]
            if rows[3]["contact_tick"] == state["clock"] and rows[3]["health"] == 89:
                assert math.dist(rows[3]["contact_point"], frame["trails"][0][3:]) < 1e-5
                impact_seen.add(next(r["slot"] for r in rows.values() if r["mine"]))
            mine = next(r for r in rows.values() if r["mine"])
            if tick == 1:
                assert any(trail[5] > trail[2] for trail in mine["trails"])
                return_seen = True
    assert return_seen and impact_seen == {1, 2} and state["enemies"][0]["health"] == 89
    print("PASS both seats observe the saber parry, outgoing bolt and returned damage")
    print("PASS both seats observe the Imperial assault, blaster telegraph and same bolt damage")


def verify_staff_publication(worker, a, b, kernel):
    state = fresh()
    striker = actor(1, 0., 0., 0)
    attack(striker, "cut-right", 10, 0, lead=7)
    raider = actor(4, 0., 1.4, 2)
    raider.update(clip="overhead", age=5, duration=18, yaw=math.pi)
    state.update(clock=7, phase="fighting", wave=1, enemies=[raider], players={"1": striker})
    for expected in ("guard-from-cut", "parry-top-from-cut", "up-left"):
        if expected == "guard-from-cut":
            a.send("attack", side=-1)
            a.send("guard", side=-1)
        elif expected == "parry-top-from-cut":
            a.send("attack", forward=1, side=-1)
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        if expected == "guard-from-cut":
            assert state["players"]["1"]["clip"] == "cut-right"
            lifted = next(row for row in frame["actors"] if row["slot"] == 1)
            assert lifted["elapsed_ms"] == 0 and lifted["serial"] == state["clock"]
        time.sleep(0.05)
        seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for seat in (a, b):
            rows = {r["slot"]: r for r in seat.rows()}
            assert (rows[1]["clip"], rows[1]["health"]) == (expected, 100)
            if expected == "parry-top-from-cut":
                assert rows[4]["clip"] == "stagger" and rows[1]["contact_point"]
            elif expected == "up-left":
                assert rows[1]["duration_ms"] == 300
                assert state["players"]["1"]["strike_damage"] == 44
    print("PASS both players see the guard lift, staff parry and buffered forward riposte on consecutive ticks")

    # Both players must see damage on the same frame as the continuing staff blow.
    state = fresh()
    striker = actor(1, 0., 0., 0)
    attack(striker, "cut-left", 8, 0, lead=4)
    hilt, tip = blade(striker, 0.5)
    raider = actor(4, (hilt[0] + tip[0]) / 2, (hilt[2] + tip[2]) / 2, 2)
    raider.update(clip="overhead", duration=18, age=4, yaw=math.atan2(-raider["x"], -raider["z"]))
    state.update(phase="fighting", wave=1, enemies=[raider], players={"1": striker})
    for _ in range(3):
        a.send()
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        time.sleep(0.05)
        seq = [seat["seq"] for seat in sorted(job["seats"], key=lambda seat: seat["slot"])]
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        for seat in (a, b):
            rows = {r["slot"]: r for r in seat.rows()}
            assert (rows[4]["clip"], rows[4]["health"]) == ("staff-strike", 68)
            assert rows[1]["health"] == (83 if raider["age"] == 7 else 100)

    # Publish a sequence of real simulated frames through the authority boundary.
    # Place the target at staff range to exercise both attacks in a short test.
    state = fresh()
    raider = actor(4, -0.55, 1.65, 2)
    state.update(phase="fighting", wave=1, enemies=[raider])
    seen = set()
    saw_parry = False
    for _ in range(56):
        enemy = state["enemies"][0]
        guarding = (("staff-sweep", 69) in seen and enemy["clip"] == "overhead"
                    and enemy["age"] == 5 and not saw_parry)
        a.send("guard" if guarding else "")
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        state, frame = step(state, job["seats"], kernel)
        time.sleep(0.05)
        seq = [0, 0]
        for seat in job["seats"]:
            seq[seat["slot"] - 1] = seat["seq"]
        worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
        observations = []
        for seat in (a, b):
            rows = seat.rows()
            raider_row = next(r for r in rows if r["slot"] == 4)
            target = next(r for r in rows if r["slot"] == 1)
            observations.append((raider_row["clip"], target["health"], target["contact_point"], target["clip"]))
        assert observations[0] == observations[1]
        clip, health, point, target_clip = observations[0]
        if clip == "stagger" and target_clip == "parry-top" and health == 69 and point:
            assert math.isclose(point[1] - target["y"], 1.45, abs_tol=1e-4)
            assert 0.45 < math.hypot(point[0] - target["x"], point[2] - target["z"]) <= 0.601
            saw_parry = True
        if point:
            seen.add((clip, health))
    assert ("staff-strike", 83) in seen and ("staff-sweep", 69) in seen, seen
    assert saw_parry, seen
    print("PASS both identities observe Tusken lunge, sweep and timed overhead parry")


def verify_contact_publication(worker, a, b, kernel):
    def next_job():
        a.send()
        b.send()
        job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
        return job, [seat["seq"] for seat in sorted(job["seats"], key=lambda row: row["slot"])]

    # Resolve a real blade clash before stepping the normal scene publisher.
    state = fresh()
    state["clock"] = 9
    target = actor(3, -.15, 2.1, 0)
    target.update(yaw=math.pi, clip="overhead", age=4, duration=10)
    striker = actor(1, 0, 0, 0)
    striker.update(clip="overhead", age=4, duration=10)
    melee(striker, [target], state["clock"])
    assert target["contact_kind"] == "clash" and target["health"] == 100
    tick, *point = target["clash"]
    state["enemies"] = [target]
    state.update(phase="fighting", bolts=[dict(pos=[3., 1.4, 0.], dir=[1., 0., 0.], damage=14, life=15)])
    for age in (1, 2, 5):
        state["clock"] = tick + age - 1
        job, acks = next_job()
        state, frame = step(state, job["seats"], kernel)
        time.sleep(0.05)
        if age == 1:
            for invalid_fields in (dict(slot=32), dict(saber_source=0, saber_velocity=[1., 0., 0.]),
                                   dict(saber_velocity=[0., 129., 0.]), dict(saber_velocity=[1., 0., 0.], saber_age_ms=151)):
                invalid = dict(frame, contacts=[dict(frame["contacts"][0], **invalid_fields)])
                denied(lambda: worker.call("commit_frame", [
                    job["revision"], acks, json.dumps(state), json.dumps(invalid)
                ]))
        worker.call("commit_frame", [job["revision"], acks, json.dumps(state), json.dumps(frame)])
        for seat in (a, b):
            rows = seat.rows()
            owner = next(r for r in rows if r["mine"])
            assert owner["bolt_trail_count"] == 1 and owner["trails"][0][0] >= 3.
            row = next(r for r in rows if r["slot"] == 3)
            assert row["bolt_trail_count"] == 0
            sources = seat.client.rows("action_contact_scene")
            source = next(r["saber_source"] for r in sources if r["slot"] == 3)
            assert source == (striker["slot"] if age < 5 else 0)
            if age < 5:
                assert len(owner["trails"]) == 7
                assert row["contact_tick"] == tick and len(row["contact_point"]) == 3
                assert math.dist(row["contact_point"], point) < 1e-5
            else:
                assert row["contact_point"] == []
    # The same contact must carry the attacking seat through the authorized
    # scene. A later bolt/staff hit can reuse the victim's checkpoint.
    target = actor(3, 0, 1.1, 2)
    striker = actor(2, 0, 0, 0)
    striker.update(clip="overhead", age=4)
    melee(striker, [target], state["clock"])
    assert target["health"] == 68
    state["enemies"] = [target]
    for kind, source in (("saber-hit", 2), ("clash", 1), ("clash", 0), ("hit", 0)):
        if kind == "clash":
            target = state["enemies"][0]
            target.update(clash=[state["clock"], 0., 1., 1.], contact_kind=kind)
            if source:
                target["clash_source"] = source
            else:
                # Older persisted clashes may still carry the prior body hit source.
                target.pop("clash_source")
        elif not source:
            target = state["enemies"][0]
            target.update(clash=[state["clock"], 0., 1., 1.], contact_kind="hit")
        job, acks = next_job()
        state, frame = step(state, job["seats"], kernel)
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], acks, json.dumps(state), json.dumps(frame)])
        for seat in (a, b):
            rows = seat.client.rows("action_contact_scene")
            assert next(r for r in rows if r["slot"] == 3)["saber_source"] == source
            strike = next(r for r in seat.client.rows("action_strike_scene") if r["slot"] == 3)
            if kind == "saber-hit":
                assert math.dist(strike["saber_velocity"], target["saber_velocity"]) < 1e-4
                assert math.dist(strike["saber_velocity"], (0., 0., 0.)) > 0.01
                assert strike["saber_age_ms"] == round(50 * (state["clock"] - target["clash"][0] + 1 - target["saber_contact_fraction"]))
            else:
                assert strike["saber_velocity"] == [] and strike["saber_age_ms"] == 0
    # Resolve an actual held guard and a timed parry. Both observers need the
    # attacking blade even when the defender stays in its guard animation.
    for guard_age in (6, 2):
        target = actor(3, 0, 1, 0)
        target.update(yaw=math.pi, clip="guard", age=guard_age, duration=10)
        striker = actor(2, 0, 0, 0)
        striker.update(clip="overhead", age=4, duration=10)
        melee(striker, [target], state["clock"])
        assert target["health"] == 100 and target["contact_kind"] == "saber-guard"
        assert (striker["clip"] == "stagger") == (guard_age == 2)
        state["enemies"] = [target]
        job, acks = next_job()
        state, frame = step(state, job["seats"], kernel)
        time.sleep(0.05)
        worker.call("commit_frame", [job["revision"], acks, json.dumps(state), json.dumps(frame)])
        for seat in (a, b):
            rows = seat.client.rows("action_contact_scene")
            assert next(r for r in rows if r["slot"] == 3)["saber_source"] == striker["slot"]
    # A closer bystander must not redirect the riposte during the knockaway.
    # Commit the full counter through the realm, including a checkpoint reload.
    for dodge in (False, True):
        defender = actor(3, 0., 0., 0)
        defender.update(clip="guard", age=2, duration=10)
        striker = actor(2, -.15, 1., 0)
        striker.update(yaw=math.pi, clip="overhead", age=4, duration=10)
        tick = state["clock"]
        melee(striker, [defender], tick)
        striker.update(x=0., z=2.15)
        state["players"] = {"1": actor(1, 0., -0.8, 0), "2": striker}
        state.update(enemies=[defender], phase="fighting", bolts=[], arrivals=[])
        for age in range(1, 9):
            if age == 3 and dodge:
                state["players"]["2"]["x"] = 1.9
            job, acks = next_job()
            state, frame = step(state, job["seats"], kernel)
            time.sleep(0.05)
            worker.call("commit_frame", [job["revision"], acks, json.dumps(state), json.dumps(frame)])
            if age == 3:
                state = json.loads(json.loads(worker.rows("simulation_work")[0]["snapshot"])["state"])
            for seat in (a, b):
                actors = {row["slot"]: row for row in seat.rows()}
                if age == 2:
                    assert actors[3]["clip"] == "down-right" and abs(actors[3]["yaw"]) < 1e-5
                if age == 8:
                    assert abs(actors[3]["z"] - 0.45) < 1e-5 and abs(actors[3]["x"]) < 1e-5
                    assert actors[1]["health"] == 100 and actors[2]["health"] == (100 if dodge else 88)
    print("PASS both seats see the committed riposte step, its original target and a lateral evade", flush=True)
    job, acks = next_job()
    state, frame = step(fresh(), job["seats"], kernel)
    time.sleep(0.05)
    worker.call("commit_frame", [job["revision"], acks, json.dumps(state), json.dumps(frame)])
    print("PASS two players receive the resolved blade crossing and its expiry", flush=True)


def verify_venue(endpoint, wasm, kernel, level):
    from server import tick
    from levels import manifest
    from install import install
    with tempfile.TemporaryDirectory() as temp:
        root = Path(temp)
        profiles = root / "profiles"
        provision(endpoint, wasm, profiles, level=level)
        ruleset = manifest(level)["ruleset"]
        operator = Client(json.loads((profiles / "operator.json").read_bytes()))
        denied(lambda: operator.call("set_venue", [ruleset]))
        seats = []
        for i in (1, 2):
            path = profiles / f"player-{i}.json"
            install(root, path)
            profile = json.loads(path.read_bytes())
            denied(lambda: Seat(profile))
            seats.append(Seat(profile, ruleset))
        installed = root / "mods" / f"swg-jk2-survivor-{level}" / "action-pack.json"
        assert json.loads(installed.read_bytes()) == manifest(level)
        ui = json.loads((installed.parent / "ui/interface.json").read_bytes())
        assert ui == json.loads((ROOT / "ui/interface.json").read_bytes()) | json.loads(
            (ROOT / "ui" / f"{level}.json").read_bytes())
        assert (installed.parent / "ui/lobby-banner.jpg").read_bytes() == (ROOT / "ui" / f"{level}-banner.jpg").read_bytes()
        for fighter_id in [fighter[0] for fighter in ui["fighters"]] + ["default"]:
            portrait = Path("ui/portraits") / f"{fighter_id}.jpg"
            assert (installed.parent / portrait).read_bytes() == (ROOT / portrait).read_bytes()
        roster = json.loads((installed.parent / "ui/roster-style.json").read_bytes())
        assert roster == json.loads((ROOT / "ui/roster-style.json").read_bytes()) | json.loads(
            (ROOT / "ui" / f"{level}-roster.json").read_bytes())
        for name in ("deployment.json", "dossier.json", "lobby.json", "insignia.json", "insignia.ttf", "fighter-cards.json", "bindings.json", "Orbitron-Bold.ttf", "OFL.txt", "InterVariable.ttf", "Inter-OFL.txt"):
            assert (installed.parent / "ui" / name).read_bytes() == (ROOT / "ui" / name).read_bytes()

        worker = Client(json.loads((profiles / "worker.json").read_bytes()))
        assert tick(worker, Kernel(kernel))
        assert all({r["slot"] for r in seat.rows()} == {1, 2} for seat in seats)
        if level == "infirmary":
            state = fresh()
            state.update(wave=4, wait=1)
            for seat in seats:
                seat.send()
            job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
            state, frame = step(state, job["seats"], Kernel(kernel))
            seq = [s["seq"] for s in sorted(job["seats"], key=lambda s: s["slot"])]
            time.sleep(0.05)
            worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
            for seat in seats:
                rows = seat.rows()
                assert {r["style"] for r in rows if r["slot"] > 2} == {3, 4}
                assert "Hunter ambush" in next(r["caption"] for r in rows if r["mine"])
        for seat in seats:
            seat.leave()
        print(f"PASS installed {level}, two authorized seats, wrong venue rejection")


def versus_matches(endpoint, wasm, kernel):
    from engine.versus import SLOTS, TEAMS
    from server import tick

    with tempfile.TemporaryDirectory() as directory:
        profiles = Path(directory) / "profiles"
        provision(endpoint, wasm, profiles)
        read = lambda name: json.loads((profiles / (name + ".json")).read_bytes())
        clients = [Client(read(f"player-{n}")) for n in range(1, 5)]
        worker = Client(read("worker"))
        k = Kernel(kernel)
        ruleset = "jk2-survivor-v1"
        denied(lambda: clients[0].call("enter_versus", [ruleset, "invalid"]))
        for mode, teams in TEAMS.items():
            seats = clients[:len(teams)]
            epochs, seq = [], [0] * len(seats)
            for i, client in enumerate(seats):
                client.call("enter_versus", [ruleset, mode])
                epochs.append(next(r["epoch"] for r in client.rows("action_scene") if r["mine"]))
                time.sleep(.052)
                assert tick(worker, k)
                if i + 1 < len(seats):
                    assert "Waiting for players" in next(r["caption"] for r in client.rows("action_scene") if r["mine"])
            denied(lambda: seats[0].call("enter", [ruleset]))
            if len(seats) < 4:
                denied(lambda: clients[-1].call("enter_versus", [ruleset, mode]))
            def advance(button=""):
                for i, client in enumerate(seats):
                    seq[i] += 1
                    client.call("input", [epochs[i], seq[i], 0, 0, 0, 0, 0, button if i == 0 else ""])
                time.sleep(.052)
                assert tick(worker, k)
            def checkpoint():
                return json.loads(json.loads(worker.rows("simulation_work")[0]["snapshot"])["state"])
            def check_result(expected):
                for client in seats:
                    rows = client.rows("action_scene")
                    assert {r["slot"] for r in rows} == set(SLOTS[:len(seats)])
                    assert expected in next(r["caption"] for r in rows if r["mine"])
            assert checkpoint()["phase"] == "dueling"
            if mode == "1v1":
                # Bring the duelists within saber reach, then run ordinary
                # peer input and the authoritative worker from this checkpoint.
                job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
                state = json.loads(job["state"])
                state["players"]["2"]["z"] = state["players"]["1"]["z"] + 1.15
                state, scene = step(state, job["seats"], k)
                time.sleep(.052)
                worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(scene)])
                origin = state["players"]["2"]
                advance("attack")
                for _ in range(18):
                    if checkpoint()["players"]["2"]["health"] < 100:
                        break
                    advance()
                for expected in (.036, .1224, .18):
                    for client in seats:
                        row = next(r for r in client.rows("action_scene") if r["slot"] == 2)
                        assert row["health"] == 68, row
                        if expected == .036:
                            contact = next(r for r in client.rows("action_contact_scene") if r["slot"] == 2)
                            assert contact["saber_source"] == 1
                        assert math.isclose(math.hypot(row["x"] - origin["x"], row["z"] - origin["z"]),
                                            expected, abs_tol=1e-5), row
                    advance()
                for _ in range(24):
                    if checkpoint()["players"]["1"]["clip"] in ("idle", "walk"):
                        break
                    advance()
                advance("switch")
                for n in range(160):
                    advance("attack" if n % 2 == 0 else "")
                    if checkpoint()["phase"] == "finished":
                        break
                check_result("Result Red team wins")
            else:
                # Keep the real roster and checkpoint; stage low-health opponents
                # along one live shot, with an ally in front in the 2v2 fixture.
                job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
                state = json.loads(job["state"])
                for i, team_id in enumerate(teams):
                    fighter = state["players"][str(SLOTS[i])]
                    fighter.update(x=0., z=.7*i, yaw=0., health=100 if team_id==1 else 1)
                state["players"]["1"]["style"] = 1
                state, scene = step(state, job["seats"], k)
                time.sleep(.052)
                worker.call("commit_frame", [job["revision"], seq if len(seq)!=3 else seq+[0], json.dumps(state), json.dumps(scene)])
                for n in range(150):
                    advance("attack" if n % 2 == 0 else "")
                    if checkpoint()["phase"] == "finished":
                        break
                check_result("Result P1 wins" if mode.startswith("ffa") else "Result Red team wins")
                if mode == "2v2":
                    assert checkpoint()["players"]["2"]["health"] == 100
            advance("restart")
            assert checkpoint()["phase"] == "dueling"
            assert all(p["health"] == 100 for p in checkpoint()["players"].values())
            if mode == "1v1":
                job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
                state = json.loads(job["state"])
                winner, rival = state["players"]["1"], state["players"]["2"]
                rival.update(x=winner["x"], z=winner["z"] + 1.15, health=32)
                state, frame = step(state, job["seats"], k)
                time.sleep(.052)
                worker.call("commit_frame", [job["revision"], seq, json.dumps(state), json.dumps(frame)])
                for _ in range(16):
                    advance("attack")
                    if checkpoint()["phase"] == "finished":
                        break
                assert checkpoint()["winner"] == 1
                strike = checkpoint()["players"]["1"]
                assert strike["clip"] == "overhead" and strike["age"] < strike["duration"]
                for age in range(strike["age"], strike["duration"] + 1):
                    for client in seats:
                        row = next(r for r in client.rows("action_scene") if r["slot"] == 1)
                        assert (row["clip"], row["serial"], row["elapsed_ms"]) == ("overhead", strike["serial"], age * 50)
                    advance("attack")
                for elapsed in range(RECOVERY_TICKS["overhead"]):
                    for client in seats:
                        row = next(r for r in client.rows("action_scene") if r["slot"] == 1)
                        assert (row["clip"], row["elapsed_ms"]) == ("recover-overhead", elapsed * 50)
                    advance("attack")
                for client in seats:
                    rows = {r["slot"]: r for r in client.rows("action_scene")}
                    assert rows[1]["clip"] == "idle" and rows[2]["health"] == 0
                check_result("Result Red team wins")
                advance("restart")
                assert checkpoint()["phase"] == "dueling"
                print("PASS both identities see the winning saber complete, recover and settle through held input", flush=True)
            for i in range(1, len(seats)):
                seats[i].call("leave", [epochs[i]])
            time.sleep(.052)
            assert tick(worker, k)
            assert checkpoint()["phase"] == "finished" and checkpoint()["winner"] == 1
            assert all(p["health"] == 0 and p["clip"] == "down" for slot, p in checkpoint()["players"].items() if slot != "1")
            seats[0].call("leave", [epochs[0]])
            print("PASS live versus roster, elimination, result, rematch and forfeit", mode, flush=True)
        clients[0].call("enter", [ruleset])
        time.sleep(.052)
        assert tick(worker, k)
        assert "Wave 1" in next(r["caption"] for r in clients[0].rows("action_scene") if r["mine"])


def four_player_party(endpoint, wasm, kernel):
    from server import tick
    with tempfile.TemporaryDirectory() as temp:
        profiles = Path(temp) / "profiles"
        provision(endpoint, wasm, profiles)
        def profile(name):
            return json.loads((profiles / (name + ".json")).read_bytes())
        seats = []
        choices = ("jedi-male", "jedi-female", "ewok", "jawa")
        for i, choice in enumerate(choices, 1):
            credential = profile(f"player-{i}")
            Client(credential).call("select_character", [choice])
            seats.append(Seat(credential))
        worker = Client(profile("worker"))
        k = Kernel(kernel)
        slots = (1, 2, 31, 32)
        for _ in range(6):
            for i, seat in enumerate(seats):
                seat.send(forward=1 if i%2 else -1)
            time.sleep(.052)
            assert tick(worker, k)
        for slot, seat in zip(slots, seats):
            rows = seat.rows()
            assert [r["slot"] for r in rows if r["mine"]] == [slot]
            assert {r["slot"]:r["costume"] for r in rows} == dict(zip(slots,choices))
            assert seat.client.rows("simulation_work") == []
        for i, seat in enumerate(seats):
            own = next(r for r in seat.rows() if r["mine"])
            spawn_z = 0. if i < 2 else -1.1
            direction = 1 if i%2 else -1
            assert (own["z"] - spawn_z)*direction > .05, own
        state = fresh()
        state.update(wave=1, phase="fighting")
        for height, expected_damage in ((1.55, (14, 14, 0, 0)), (1.18, (14, 14, 14, 0)), (.66, (14, 14, 14, 14))):
            for seat in seats:
                seat.send()
            job = json.loads(worker.rows("simulation_work")[0]["snapshot"])
            ordered = sorted(job["seats"], key=lambda seat: seat["slot"])
            assert [seat["short_preset"] for seat in ordered] == [None, None, "ewok", "jawa"]
            state["players"] = {str(slot): actor(slot, 3. * i, 0., 0) for i, slot in enumerate(slots)}
            state["bolts"] = [dict(pos=[3. * i, height, -.55], dir=[0., 0., 1.], damage=14, life=4, hostile=True) for i in range(4)]
            state["enemies"] = [actor(3, 12., 12., 2)]
            state, frame = step(state, ordered, k)
            time.sleep(.052)
            worker.call("commit_frame", [job["revision"], [seat["seq"] for seat in ordered], json.dumps(state), json.dumps(frame)])
            for seat in seats:
                health = {row["slot"]:row["health"] for row in seat.rows()}
                assert [health[slot] for slot in slots] == [100 - damage for damage in expected_damage], health
        print("PASS four identities see height-dependent bolt hits for human, Ewok and Jawa targets")
        seats[-1].leave()
        assert seats[-1].rows() == [] and all(r["slot"] != 32 for r in seats[0].rows())
        print("PASS four independently controlled identities with replicated costumes, motion and leave")


def live(endpoint, wasm, kernel):
    with tempfile.TemporaryDirectory() as temp:
        directory = Path(temp) / "profiles"
        db = provision(endpoint, wasm, directory)

        def profile(n):
            return json.loads((directory / (n + ".json")).read_bytes())

        first, second = Client(profile("player-1")), Client(profile("player-2"))
        imported = json.dumps({"race":"rodian", "sex":"female", "design":{"hair":"Bald"}})
        denied(lambda: first.call("select_character", [json.dumps({"race":"human","sex":"male","design":{"health":100}})]))
        first.call("select_character", [imported])
        second.call("select_character", ["ewok"])
        a, b = Seat(profile("player-1")), Seat(profile("player-2"))
        assert next(r for r in a.rows() if r["mine"])["costume"] == imported
        assert next(r for r in b.rows() if r["mine"])["costume"] == "ewok"
        denied(lambda: a.client.call("select_character", ["jawa"]))
        worker = Client(profile("worker"))
        outsider = Client(
            dict(
                endpoint=endpoint,
                database=db,
                token=http(endpoint + "/v1/identity")["token"],
            )
        )
        assert (
            outsider.rows("action_scene") == []
            and a.client.rows("simulation_work") == []
        )
        denied(lambda: outsider.call("select_character", ["ewok"]))
        denied(lambda: outsider.call("enter", ["jk2-survivor-v1"]))
        denied(lambda: a.client.call("commit_frame", [0, [0, 0], "{}", "{}"]))
        denied(lambda: outsider.rows("arena"))
        assert outsider.rows("action_impact_scene") == []
        assert outsider.rows("action_strike_scene") == []
        denied(lambda: outsider.rows("last_bolt_hit"))
        denied(lambda: outsider.rows("contact"))
        denied(lambda: a.client.rows("contact"))
        old = b.epoch
        b.enter()
        denied(lambda: b.client.call("input", [old, 1, 0, 0, 0, 0, 0, "attack"]))
        denied(lambda: a.client.call("input", [a.epoch, 7, 0, 0, 0, 0, 0, "attack"]))

        def launch():
            return subprocess.Popen(
                [
                    sys.executable,
                    str(ROOT / "server.py"),
                    "serve",
                    "--profile",
                    str(directory / "worker.json"),
                    "--kernel",
                    str(kernel.resolve()),
                ]
            )

        verify_strafing_doorway(worker, a, b, Kernel(kernel.resolve()))
        verify_pistol_release(worker, a, b, Kernel(kernel.resolve()))
        verify_weapon_draw(worker, a, b, Kernel(kernel.resolve()))
        verify_bolt_cover(worker, a, b, Kernel(kernel.resolve()))
        verify_airborne_defeat(worker, a, b, Kernel(kernel.resolve()))
        verify_bolt_graze(worker, a, b, Kernel(kernel.resolve()))
        verify_backhand_finish(worker, a, b, Kernel(kernel.resolve()))
        verify_backhand_finish(worker, a, b, Kernel(kernel.resolve()), final_enemy=True)
        verify_pitched_return(worker, a, b, Kernel(kernel.resolve()))
        verify_strafe_pivot(worker, a, b, Kernel(kernel.resolve()))
        verify_moving_sweep(worker, a, b, Kernel(kernel.resolve()))
        verify_guard_exit(worker, a, b, Kernel(kernel.resolve()))
        verify_closing_redirect(worker, a, b, Kernel(kernel.resolve()))
        verify_melee_pressure(worker, a, b, Kernel(kernel.resolve()))
        verify_melee_pressure(worker, a, b, Kernel(kernel.resolve()), heavy=True)
        verify_pincer_publication(worker, a, b, Kernel(kernel.resolve()))
        verify_crossfire_publication(worker, a, b, Kernel(kernel.resolve()))
        verify_staff_publication(worker, a, b, Kernel(kernel.resolve()))
        verify_contact_publication(worker, a, b, Kernel(kernel.resolve()))
        staged_revision = json.loads(worker.rows("simulation_work")[0]["snapshot"])["revision"]
        proc = launch()
        try:
            # The contact checks already published a Wave caption. Wait for
            # the live worker to advance the realm before timing the jump.
            ready = time.monotonic() + 8
            while json.loads(worker.rows("simulation_work")[0]["snapshot"])["revision"] == staged_revision:
                assert proc.poll() is None and time.monotonic() < ready, (
                    "worker startup"
                )
                a.send()
                b.send()
                time.sleep(0.05)
            b.send("jump", pitch=500)
            aim_time = time.monotonic() + 2
            while time.monotonic() < aim_time:
                peer = next((r for r in a.rows() if r["slot"] == 2), None)
                if peer and peer["y"] > 0.05 and peer["pitch"] < -0.05:
                    break
                time.sleep(0.025)
            assert peer and peer["y"] > 0.05 and peer["pitch"] < -0.05
            assert peer["lower_clip"] == "jump"
            takeoff = peer["lower_serial"]
            b.send("attack", pitch=-500)
            deadline = time.monotonic() + 1
            while time.monotonic() < deadline:
                peer = next(r for r in a.rows() if r["slot"] == 2)
                if peer["clip"] in CUTS:
                    break
                time.sleep(0.025)
            assert peer["clip"] in CUTS and peer["lower_serial"] == takeoff
            assert peer["lower_clip"] == "jump" and 0 < peer["lower_elapsed_ms"] < peer["lower_duration_ms"]
            print("PASS peer-visible pitch and independent jump phase during a saber cut", flush=True)
            from engine.navigation import Navigation

            entrances = Navigation(ROOT / ".local/navigation.json").entrances
            seen = set()
            deadline = time.monotonic() + 5
            while len(seen) < 3 and time.monotonic() < deadline:
                for foe in a.rows():
                    slot = foe["slot"]
                    if slot in (3, 4, 5) and slot not in seen:
                        entrance = entrances[(slot - 3) % 2]
                        assert (
                            math.hypot(
                                foe["x"] - entrance["x"], foe["z"] - entrance["z"]
                            )
                            < 0.8
                        )
                        seen.add(slot)
                a.send()
                b.send()
                time.sleep(0.04)
            assert seen == {3, 4, 5}
            print(
                "PASS both doorway origins and staggered reinforcement replicated",
                flush=True,
            )
            deadline = time.monotonic() + 4
            while time.monotonic() < deadline:
                b.send(forward=1)
                a.send()
                peer = next(r for r in a.rows() if r["slot"] == 2)
                if peer["z"] > 4.0:
                    break
                time.sleep(0.05)
            assert peer["z"] > 4.0
            while time.monotonic() < deadline:
                b.send(forward=-1)
                a.send()
                if next(r for r in a.rows() if r["slot"] == 2)["z"] < 1.0:
                    break
                time.sleep(0.05)
            b.send()
            print(
                "PASS second identity observed traversing the main-room doorway",
                flush=True,
            )
            start = time.monotonic()
            switched = False
            reached = False
            resumed = False
            seen_hit = False
            seen_trail = False
            while time.monotonic() - start < 100:
                rows = a.rows()
                me = next(r for r in rows if r["mine"])
                peer = next((r for r in rows if r["slot"] == 2), None)
                if peer:
                    assert not peer["mine"] and peer["epoch"] == 0
                foes = [r for r in rows if r["slot"] >= 3 and r["health"]]
                if "Wave 2 " in me["caption"]:
                    assert "Score 300" in me["caption"]
                    assert "Wave 2 " in next(
                        r["caption"] for r in b.rows() if r["mine"]
                    )
                    reached = True
                    break
                button = ""
                turn = 0
                if not switched:
                    button = "switch"
                    switched = True
                elif foes:
                    target = min(
                        foes,
                        key=lambda e: math.hypot(e["x"] - me["x"], e["z"] - me["z"]),
                    )
                    angle = math.atan2(target["x"] - me["x"], target["z"] - me["z"])
                    delta = math.remainder(me["yaw"] - angle, math.tau)
                    turn = round(max(-1800, min(1800, math.degrees(delta) * 100)))
                    if abs(delta) < 0.2:
                        button = "attack"
                    seen_hit |= any(e["health"] < 25 for e in foes)
                a.send(button, look=turn)
                b.send("attack" if foes else "")
                seen_trail |= bool(me["trails"])
                if foes and seen_hit and not resumed:
                    proc.terminate()
                    proc.wait(timeout=4)
                    before = json.loads(worker.rows("simulation_work")[0]["snapshot"])
                    assert json.loads(before["state"])["wave"] == 1
                    proc = launch()
                    resumed = True
                time.sleep(0.045)
            assert reached and resumed and seen_hit and seen_trail, (
                reached,
                resumed,
                seen_hit,
                seen_trail,
                me,
            )
            print(
                "PASS two identities, access limits, stale input rejection, live blaster hits, shared wave and score, worker restart",
                flush=True,
            )
            # Let both seats fall, then request a clean match using only player controls.
            end = time.monotonic() + 140
            while time.monotonic() < end:
                a.send()
                b.send()
                own = next(r for r in a.rows() if r["mine"])
                if "Party defeated" in own["caption"]:
                    break
                time.sleep(0.12)
            assert "Party defeated" in own["caption"]
            a.send("restart")
            time.sleep(0.2)
            own = next(r for r in b.rows() if r["mine"])
            assert own["health"] == 100 and "Score 0" in own["caption"]
            a.send("attack", side=1)
            end = time.monotonic() + 1.5
            opener = None
            while time.monotonic() < end:
                peer = next(r for r in b.rows() if r["slot"] == 1)
                if (
                    peer["clip"] == "cut-right"
                    and peer["elapsed_ms"] >= 250
                    and opener is None
                ):
                    opener = peer["serial"]
                    a.send("attack", side=-1)
                if (
                    opener is not None
                    and peer["serial"] > opener
                    and peer["clip"] == "cut-left"
                ):
                    break
                time.sleep(0.012)
            else:
                raise AssertionError(
                    "Peer did not observe the strafe cut and buffered return"
                )
            print(
                "PASS second player observed right strafe cut into left return",
                flush=True,
            )
            # Issue a fresh click for the repeat. A held press requires ongoing
            # input samples and expires after five idle realm ticks.
            a.send(side=-1)
            previous = peer["serial"]
            ordered = False
            saw_ready = False
            end = time.monotonic() + 1.2
            while time.monotonic() < end:
                peer = next(r for r in b.rows() if r["slot"] == 1)
                if (
                    peer["serial"] == previous
                    and peer["elapsed_ms"] >= 150
                    and not ordered
                ):
                    a.send("attack", side=-1)
                    ordered = True
                saw_ready |= peer["clip"] == "ready-cut-left"
                if (
                    saw_ready
                    and peer["clip"] == "cut-left"
                    and peer["serial"] > previous
                ):
                    break
                time.sleep(0.012)
            else:
                raise AssertionError(
                    "Peer did not see the blade recover before the repeated cut"
                )
            print("PASS peer-visible blade recovery and repeated left cut", flush=True)
            a.send(side=-1)
            previous = peer["serial"]
            ordered = redirected = False
            end = time.monotonic() + 1.4
            while time.monotonic() < end:
                peer = next(r for r in b.rows() if r["slot"] == 1)
                if (
                    not ordered
                    and peer["serial"] == previous
                    and peer["elapsed_ms"] >= 150
                ):
                    a.send("attack", side=-1)
                    ordered = True
                elif not redirected and peer["clip"] == "ready-cut-left":
                    a.send(side=1)
                    redirected = True
                elif redirected and peer["clip"] == "cut-right":
                    break
                time.sleep(0.008)
            else:
                raise AssertionError("Peer did not observe the movement-only redirect")
            print("PASS peer-visible mid-combo strafe reversal", flush=True)
            opening = peer["serial"]
            ordered = False
            end = time.monotonic() + 1.5
            while time.monotonic() < end:
                peer = next(r for r in b.rows() if r["slot"] == 1)
                if peer["serial"] == opening and peer["elapsed_ms"] >= 150 and not ordered:
                    a.send("attack", side=1)
                    a.send("attack")
                    ordered = True
                if peer["serial"] != opening:
                    assert ordered and peer["clip"] == "cut-left", peer["clip"]
                    assert next(r for r in a.rows() if r["mine"])["clip"] == "cut-left"
                    break
                time.sleep(0.008)
            else:
                raise AssertionError("Both seats must see the natural return after strafe release")
            print("PASS both seats see neutral held attack return directly from the lateral cut", flush=True)
            b.leave()
            assert b.rows() == []
            assert not any(r["slot"] == 2 for r in a.rows())
            proc.terminate()
            proc.wait(timeout=4)
            time.sleep(5.6)
            assert a.rows() == [] and worker.rows("simulation_work") == []
            print(
                "PASS party wipe, peer-visible restart, leave and database-enforced expiry with worker stopped",
                flush=True,
            )
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(timeout=4)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--kernel", type=Path, required=True)
    ap.add_argument("--wasm", type=Path)
    ap.add_argument("--endpoint", default="http://127.0.0.1:38431")
    args = ap.parse_args()
    rules(args.kernel)
    if args.wasm:
        for level in ("starport", "infirmary"):
            verify_venue(args.endpoint, args.wasm, args.kernel, level)
        versus_matches(args.endpoint, args.wasm, args.kernel)
        four_player_party(args.endpoint, args.wasm, args.kernel)
        live(args.endpoint, args.wasm, args.kernel)
