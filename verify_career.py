"""Exercise the Jedi campaign against a fresh realm on a running loopback host."""
import argparse
import json
import math
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError

from engine.arena import CUTS, Kernel, step, projectiles, MISSIONS, FACTION_CHAPTERS, encounter_for, career_force, RIPOSTE_DAMAGE, actor, attack, shoot, hurt, pursue, staff_attack, start
from engine.navigation import Navigation
from levels import LEVELS, manifest, pack_name, presentation_files
from server import Client, provision, tick


def require_denial(client, reducer, args, reason):
    try:
        client.call(reducer, args)
    except HTTPError as error:
        if reason in error.read().decode(errors="replace"):
            return
        raise
    raise AssertionError(f"{reducer} unexpectedly succeeded")


def duel_command(fighter, enemy, guarded):
    if enemy is None:
        return 0, 0, "attack"
    dx, dz = enemy["x"] - fighter["x"], enemy["z"] - fighter["z"]
    turn = math.remainder(math.atan2(dx, dz) - fighter["yaw"], math.tau)
    look = round(max(-1800, min(1800, -math.degrees(turn) * 100)))
    forward = int(math.hypot(dx, dz) > 1.)
    clip, duration = enemy["clip"], enemy["duration_ms"]
    impact = None
    if clip in ("staff-strike", "axe-strike-low", "staff-sweep"):
        sweep = clip == "staff-sweep"
        if enemy["style"] == 3:
            impact = round(duration / 50 * (13 if sweep else 12) / 24)
        else:
            impact = round(duration / 50 * (9/19 if sweep else 7/18))
    elif enemy["style"] == 0 and clip in CUTS:
        impact = round(duration / 50 * .4)
    elif clip == "aim":
        impact = duration // 50 + 1
    if impact is not None:
        if enemy["elapsed_ms"] // 50 >= impact - 3 and enemy["serial"] not in guarded:
            guarded.add(enemy["serial"])
            return forward, look, "guard"
        return forward, look, ""
    return forward, look, "" if clip.startswith("guard") else "attack"


def fight(player, worker, kernels, *, rush_to_defeat=False):
    guarded = set()
    for frame in range(1000):
        actors = player.rows("action_scene")
        fighter = next(actor for actor in actors if actor["mine"])
        if any(result in fighter["caption"] for result in ("Victory", "Defeat")):
            assert ("Defeat" in fighter["caption"]) == rush_to_defeat, fighter["caption"]
            return fighter["epoch"]
        enemy = next((a for a in actors if a["slot"] == 3 and a["health"]), None)
        forward, look, button = duel_command(fighter, enemy, guarded)
        player.call("input", [fighter["epoch"], frame + 1, forward, 0, 0, look, 0, "attack" if rush_to_defeat else button])
        time.sleep(.043)
        tick(worker, kernels[pack_name("cantina")], kernels)
    raise AssertionError("Duel timed out")


def verify_duel_difficulty(kernels):
    # The old acceptance fighter could clear every boss by closing to one metre
    # and holding attack. Check the losing and winning lines on the actual floors.
    rush_wins = []
    for role in ("jedi", "sith", "rebel", "imperial"):
        for chapter in range(1, 13):
            for read_attacks in (False, True):
                state = {"campaign": chapter, "career_seat": 1, "discipline": role, "training": [0, 0]}
                kernel = kernels[MISSIONS[chapter - 1]["venue"]]
                guarded, rows = set(), []
                for tick_no in range(500):
                    forward = look = 0
                    button = "attack"
                    if rows:
                        foe = next((r for r in rows if r["slot"] == 3), None)
                        forward, look, button = duel_command(rows[0], foe, guarded)
                        if not read_attacks:
                            button = "attack"
                    command = dict(forward=forward, side=0, turn=0, look=look, pitch=0, button=button)
                    state, frame = step(state, [dict(slot=1, epoch=1, inputs=[command])], kernel)
                    rows = frame["actors"]
                    if tick_no == 27:
                        state = json.loads(json.dumps(state))
                    if state["phase"] in ("defeat", "finished"):
                        break
                assert state["phase"] in ("finished", "defeat")
                if read_attacks or chapter == 1:
                    assert state["phase"] == "finished", (role, chapter, read_attacks)
                if not read_attacks and state["phase"] == "finished":
                    rush_wins.append((role, chapter))
    assert len(rush_wins) <= 8 and all(n < 9 for _, n in rush_wins), rush_wins
    print(f"PASS frontal rush wins {len(rush_wins)}/48; timed defenses clear all 48")


def verify_fire_patterns():
    for kit, style, count, spread in (("bowcaster",4,3,3), ("suppressor",4,3,1),
                                       ("carbine",4,2,1), ("quickdraw",1,2,1), ("skirmisher",1,1,1)):
        boss = actor(3, 0., 0., style)
        boss.update(technique=kit, duel_rank=6)
        player = actor(1, 0., 5., 0)
        player["vx"] = 2.
        state = dict(wave=6, enemies=[boss], bolts=[])
        for now in range(1, 55):
            state["clock"] = now
            pursue(state, boss, [player])
            if now == 1:
                assert (boss["aim"][0] > 0.) == (kit == "carbine")
                player["vx"] = -2.
            if "reload_until" in boss:
                break
        directions = [tuple(b["dir"]) for b in state["bolts"]]
        assert len(directions) == count and len(set(directions)) == spread, (kit, directions)
        assert all(b["hostile"] for b in state["bolts"])


def verify_polearms():
    for kit in ("staff", "pike", "shock"):
        boss = actor(3, 0., 0., 2)
        boss.update(technique=kit, clip="overhead", age=7, staff_stride=0.)
        fighter = actor(1, 0., 1.85, 0)
        staff_attack(dict(clock=20, wave=3), boss, [fighter], None)
        assert (fighter["health"] < 100) == (kit != "staff")
        if kit != "staff":
            assert fighter["duration"] == (7 if kit == "shock" else 3)
    for guard_age in (2, 6):
        boss = actor(3, 0., 0., 3)
        boss.update(technique="breaker", clip="staff-sweep", age=12, staff_impact_age=13)
        fighter = actor(1, 0., 1.1, 0)
        fighter.update(clip="guard", age=guard_age, yaw=math.pi)
        staff_attack(dict(clock=20, wave=3), boss, [fighter], None)
        assert (fighter["clip"] == "stagger") == (guard_age == 6)
        assert (boss["clip"] == "stagger") == (guard_age == 2)


def verify_duel_footwork(kernel_path):
    kernel = Kernel(kernel_path)
    boss = actor(3, 0., 1.5, 2)
    for preset in (None, "jawa", "ewok"):
        player = dict(actor(1, 0., 0., 0), short_preset=preset)
        for _ in range(12):
            kernel.move(player, 1, 0, boss)
        assert 0.50 <= player["z"] < 0.8 and abs(player["vz"]) < .001
        for _ in range(12):
            kernel.move(player, 1, 1, boss)
        assert player["x"] < -1. and player["z"] > boss["z"]
    above = dict(actor(1, 0., 0., 0), ground=2.)
    for _ in range(12):
        kernel.move(above, 1, 0, boss)
    assert above["z"] > boss["z"]


def verify_duel_guard(kernel):
    boss = actor(3, 0., 0., 0)
    boss.update(duel_rank=12)
    shooter = actor(1, 0., 5., 1)
    shooter["yaw"] = math.pi
    state = dict(campaign=12, clock=1, enemies=[boss], wave=12, bolts=[])
    shoot(state, shooter, kernel, 5)
    pursue(state, boss, [shooter])
    assert boss["clip"] == "guard"
    for _ in range(8):
        projectiles(state, players=[shooter])
    assert boss["health"] == 100 and shooter["health"] == 0
    # A shot outside the boss's field of view cannot draw the same guard.
    boss = actor(3, 0., 0., 0)
    boss.update(duel_rank=12, clip="guard", duration=7)
    shooter = actor(1, 0., -3., 1)
    state.update(enemies=[boss], bolts=[])
    shoot(state, shooter, kernel, 0)
    for _ in range(3):
        projectiles(state, players=[shooter])
    assert boss["health"] == 86 and shooter["health"] == 100


def verify_training_effects(kernel):
    for rank in range(5):
        for role in ("jedi", "sith", "rebel", "imperial"):
            player = actor(1, 0., 0., 0)
            player.update(discipline=role, training=[rank, rank])
            attack(player, "down-left", 6, 10, counter=True)
            assert player["strike_damage"] == RIPOSTE_DAMAGE + (rank if role == "jedi" else 0)
            attack(player, "overhead", 10, 20)
            assert player["strike_damage"] == 32 + (rank if role == "sith" else 0)
            for charge, side in ((0,0), (0,1), (3,0)):
                state = {"bolts": [], "clock": 30}
                player["side"] = side
                shoot(state, player, kernel, charge)
                applies = (role == "rebel" and side and not charge) or (role == "imperial" and charge)
                assert state["bolts"][0]["damage"] == kernel.lib.bryar_damage(14,charge) + (rank if applies else 0)
            for clip, style, side, reaction in (("idle",0,0,"stagger"), ("guard",0,0,"stagger"),
                    ("overhead",0,0,"stagger"), ("walk",0,1,"staff-impact"), ("idle",1,0,"staff-impact")):
                player.update(clip=clip, style=style, side=side, health=100)
                hurt(player, 12, 50, reaction)
                applies = ((role,clip) in (("jedi","guard"), ("sith","overhead"))
                           or (reaction == "staff-impact" and ((role == "rebel" and side) or (role == "imperial" and style))))
                assert player["health"] == 88 + (rank if applies else 0)


def verify_opponent_cast():
    for level in LEVELS:
        files = dict(presentation_files(level))
        cast = json.loads(files["career/opponents.json"])
        casts = {"jedi": cast, **json.loads(files["career/faction-opponents.json"])}
        templates = set()
        names = set()
        weapons = set()
        for role, opponents in casts.items():
            assert set(opponents) == {str(i) for i in range(1, len(MISSIONS) + 1)}
            for chapter in range(1, len(MISSIONS)+1):
                mission = encounter_for({"discipline":role, "campaign":chapter})
                opponent = opponents[str(chapter)]
                body = opponent["body"]
                assert opponent["slot"] == 3 and body["label"] == mission["opponent"]
                if mission["style"] in (2, 3, 4):
                    style, mesh = opponent["weapon_mesh"]
                    assert style == mission["style"] and mesh.startswith("appearance/mesh/wp_") and mesh.endswith("_l0.msh")
                    weapons.add(mesh)
                assert body["label"] not in names and body["template"] not in templates, body
                names.add(body["label"])
                templates.add(body["template"])
        assert len(names) == 48
        assert len(weapons) == 8



def verify_faction_stories():
    atlas = json.loads(dict(presentation_files("cantina"))["ui/campaign/atlas.json"])
    missions = atlas["missions"]
    factions = {f["discipline"]: f for f in atlas["factions"]}
    assert set(factions) == {"jedi", "sith", "rebel", "imperial"}
    titles = set()
    exchanges = set()
    appearances = set()
    for faction in factions.values():
        fighters = faction["fighters"]
        assert len({name for name, _ in fighters}) == len({recipe for _, recipe in fighters}) == 6
        sexes = []
        for _, recipe in fighters:
            if recipe.startswith("{"):
                fighter = json.loads(recipe)
                assert fighter["design"]["clothing"]
                sexes.append(fighter["sex"])
                appearance = json.dumps(fighter, sort_keys=True)
            else:
                assert recipe in ("jedi-male", "jedi-female")
                sexes.append(recipe.removeprefix("jedi-"))
                appearance = recipe
            assert appearance not in appearances, "Duplicate campaign fighter appearance"
            appearances.add(appearance)
        assert sorted(sexes) == ["female"] * 3 + ["male"] * 3
        story = faction.get("story", atlas)
        chapters = story.get("chapters", missions)
        assert story["title"] not in titles
        titles.add(story["title"])
        for mission, chapter in zip(missions, chapters, strict=True):
            assert chapter.get("objective", chapter.get("line")) and chapter["aftermath"].strip()
            dialogue = tuple(map(tuple, chapter["dialogue"]))
            assert dialogue not in exchanges and all(words.strip() for _, words in dialogue)
            speaker = dialogue[0][0]
            assert speaker in chapter["opponent"].split() and {who for who, _ in dialogue} == {"You", speaker}
            exchanges.add(dialogue)


def verify_faction_tactics():
    for role, chapters in FACTION_CHAPTERS.items():
        for chapter, mission in enumerate(chapters, 1):
            boss = actor(3, 0., 0., mission["style"])
            player = actor(1, 0., 1.2, 0)
            state = dict(enemies=[boss], wave=chapter, campaign=chapter, discipline=role, clock=1, bolts=[])
            if "aim_ticks" in mission:
                pursue(state, boss, [player])
                assert (boss["clip"], boss["duration"]) == ("aim", mission["aim_ticks"])
            elif "saber_cuts" in mission:
                for index, cut in enumerate(mission["saber_cuts"]):
                    boss = actor(3, 0., 0., 0)
                    boss["cut_index"] = index
                    state["enemies"] = [boss]
                    pursue(state, boss, [player])
                    assert boss["clip"] == cut
            if chapter >= 10:
                state["clock"] = 100
                boss = actor(3, 0., 0., mission["style"])
                player["z"] = 3.
                assert career_force(state, boss, player, None) == (mission["style"] == 0)


def verify_staff_exchanges():
    for role, chapters in {"jedi": MISSIONS, **FACTION_CHAPTERS}.items():
        verify_staff_chain(role, chapters)


def verify_staff_chain(role, chapters):
    for chapter, mission in enumerate(chapters, 1):
        pattern = mission.get("staff_exchange")
        if not pattern:
            continue
        for block_step in (None, 0, len(pattern["cuts"]) - 1):
            boss = actor(3, 0., 0., mission["style"])
            player = actor(1, 0., 1.2, 0)
            player["yaw"] = math.pi
            player["health"] = 500  # Keep the test target standing through the longest exchange.
            state = dict(enemies=[boss], wave=chapter, campaign=chapter, discipline=role)
            openings, contacts = [], []
            block_tick = None if block_step is None else 2 + sum(ticks for _, ticks in pattern["cuts"][:block_step])
            expected = pattern["cuts"] if block_step is None else pattern["cuts"][:block_step + 1]
            for now in range(1, 150):
                state["clock"] = now
                if now == block_tick:
                    start(player, "guard", 20, now)
                before = player["health"]
                pursue(state, boss, [player])
                if before != player["health"]:
                    contacts.append(now)
                if boss["serial"] == now and boss["clip"] in ("overhead", "staff-sweep"):
                    openings.append((boss["clip"], boss["duration"], now, boss["staff_impact_age"]))
                if len(openings) == len(expected) + 1:
                    break
            assert [list(move[:2]) for move in openings[:-1]] == expected
            assert openings[-1][:2] == openings[0][:2]
            if block_step is not None:
                assert contacts == [at + impact for _, _, at, impact in openings[:-2]]
                assert player.get("contact_kind") == "guard" and "staff_ready" not in boss
            else:
                assert contacts == [at + impact for _, _, at, impact in openings[:-1]]
                _, duration, at, _ = openings[-2]
                assert boss["staff_ready"] == at + duration + pattern["recovery_ticks"]
                assert openings[-1][2] >= boss["staff_ready"]

        # Step across the committed lane immediately after seeing the opener.
        # Even the slower third cut must keep its original bearing.
        boss = actor(3, 0., 0., mission["style"])
        player = actor(1, 0., 1.2, 0)
        state = dict(enemies=[boss], wave=chapter, campaign=chapter, discipline=role, clock=1)
        pursue(state, boss, [player])
        player.update(x=1.5, z=0.2)
        for now in range(2, 1 + sum(ticks for _, ticks in pattern["cuts"])):
            state["clock"] = now
            pursue(state, boss, [player])
            assert boss["yaw"] == 0. and player["health"] == 100


def verify(args, profiles):
    verify_fire_patterns()
    verify_polearms()
    verify_faction_tactics()
    verify_opponent_cast()
    verify_faction_stories()
    verify_staff_exchanges()
    provision(args.endpoint, args.wasm, profiles)
    player, observer, worker = (Client(json.loads((profiles / f"{role}.json").read_bytes()))
                                for role in ("player-1", "player-2", "worker"))
    kernels = {pack_name(level): Kernel(args.kernel, Navigation(getattr(args, level))) for level in LEVELS}
    verify_training_effects(kernels[pack_name("cantina")])
    verify_duel_footwork(args.kernel)
    verify_duel_guard(kernels[pack_name("cantina")])
    verify_duel_difficulty(kernels)
    rules = {pack_name(level): manifest(level)["ruleset"] for level in LEVELS}
    atlas = json.loads(dict(presentation_files("cantina"))["ui/campaign/atlas.json"])
    first_venue = atlas["missions"][0]["venue"]
    for faction in atlas["factions"]:
        for name, recipe in faction["fighters"]:
            player.call("select_character", [recipe])
            player.call("enter_campaign_role", [rules[first_venue], 1, faction["discipline"]])
            seat = next(row for row in player.rows("action_scene") if row["mine"])
            assert seat["costume"] == recipe, name
            player.call("leave", [seat["epoch"]])
    roles = ["jedi","sith","rebel","imperial"]
    expected_ranks = [0]*8
    require_denial(player, "train_campaign_skill", ["jedi",0,1], "Insufficient career XP")
    require_denial(player, "train_campaign_skill", ["bogus",0,1], "Unknown campaign discipline")
    require_denial(player, "train_campaign_skill", ["jedi",0,3], "preceding box")
    wins = {role: 0 for role in roles}
    for role_index, role in enumerate(roles):
        for chapter in [*range(1, len(MISSIONS) + 1), len(MISSIONS)]:
            mission = encounter_for({"campaign":chapter, "discipline":role})
            venue = rules[MISSIONS[chapter - 1]["venue"]]
            if chapter < len(MISSIONS):
                require_denial(player, "enter_campaign_role", [rules[MISSIONS[chapter]["venue"]], chapter + 1, role], "Duel is locked")
            player.call("enter_campaign_role", [venue, chapter, role])
            require_denial(player, "train_campaign_skill", [role,0,1], "Leave the duel")
            require_denial(observer, "enter", [rules[first_venue]], "different match")
            require_denial(observer, "enter_campaign", [rules[first_venue], 1], "different match")
            if chapter == 1:
                require_denial(player, "enter_campaign_role", [venue, 1, roles[(role_index+1)%4]], "switching disciplines")
            first = role_index*2
            def checkpoint():
                return json.loads(json.loads(worker.rows("simulation_work")[0]["snapshot"])["state"])
            if chapter == 12 and wins[role] == 11:
                before = player.rows("faction_career_progress")
                lost_epoch = fight(player, worker, kernels, rush_to_defeat=True)
                assert player.rows("faction_career_progress") == before
                player.call("leave", [lost_epoch])
                player.call("enter_campaign_role", [venue, chapter, role])
            entered = checkpoint()
            assert entered["discipline"] == role and entered["training"] == expected_ranks[first:first+2]
            epoch = fight(player, worker, kernels)
            fighter = checkpoint()["players"][str(entered["career_seat"])]
            assert fighter["discipline"] == role and fighter["training"] == expected_ranks[first:first+2]
            seat = next(r for r in player.rows("action_scene") if r["mine"])
            assert mission["opponent"] in seat["caption"], seat["caption"]
            wins[role] = chapter
            rows = player.rows("faction_career_progress")
            assert {r["discipline"]:r["completed"] for r in rows} == wins
            for progress in rows:
                n = wins[progress["discipline"]]
                assert progress["earned_xp"] == n*(90+10*n) and progress["ranks"] == expected_ranks
                assert progress["costs"] == [100,240,480,800] and progress["disciplines"] == roles
            assert player.rows("career_progress")[0]["completed"] == wins["jedi"]
            assert all(r["completed"] == r["earned_xp"] == 0 and r["ranks"] == [0]*8 for r in observer.rows("faction_career_progress"))
            player.call("leave", [epoch])
            if chapter == 1:
                for other in roles[role_index+1:]:
                    require_denial(player, "train_campaign_skill", [other,0,1], "Insufficient career XP")
                    require_denial(player, "enter_campaign_role", [rules[MISSIONS[1]["venue"]],2,other], "Duel is locked")
                for _ in range(2): player.call("train_campaign_skill", [role,0,1])
                expected_ranks[first] = 1
                require_denial(player, "train_campaign_skill", [role,1,1], "Insufficient career XP")
            if chapter == 12:
                for branch, last in ((0,4),(1,3)):
                    for rank in range(1,last+1):
                        player.call("train_campaign_skill", [role,branch,rank])
                    expected_ranks[first+branch] = last
                require_denial(player, "train_campaign_skill", [role,1,4], "Insufficient career XP")
            print(f"PASS {role} chapter {chapter}: {mission['opponent']}", flush=True)



if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    for name in ("kernel", "wasm", *LEVELS):
        parser.add_argument(f"--{name}", type=Path, required=True)
    with tempfile.TemporaryDirectory() as directory:
        verify(parser.parse_args(), Path(directory) / "profiles")
