"""Exercise the Jedi campaign against a fresh realm on a running loopback host."""
import argparse
import json
import math
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError

from engine.arena import Kernel, MISSIONS, RIPOSTE_DAMAGE, actor, attack, shoot, hurt, pursue, start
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


def fight(player, worker, kernels):
    for frame in range(1000):
        actors = player.rows("action_scene")
        fighter = next(actor for actor in actors if actor["mine"])
        if "Victory" in fighter["caption"]:
            return fighter["epoch"]
        assert "Defeat" not in fighter["caption"], fighter["caption"]
        enemy = next((a for a in actors if a["slot"] == 3 and a["health"]), None)
        forward = look = 0
        if enemy:
            dx, dz = enemy["x"] - fighter["x"], enemy["z"] - fighter["z"]
            turn = math.remainder(math.atan2(dx, dz) - fighter["yaw"], math.tau)
            look = round(max(-1800, min(1800, -math.degrees(turn) * 100)))
            forward = int(math.hypot(dx, dz) > 1.0)
        player.call("input", [fighter["epoch"], frame + 1, forward, 0, 0, look, 0, "attack"])
        time.sleep(.043)
        tick(worker, kernels[pack_name("cantina")], kernels)
    raise AssertionError("Duel timed out")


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
        assert set(cast) == {str(i) for i in range(1, len(MISSIONS) + 1)}
        templates = set()
        for chapter, mission in enumerate(MISSIONS, 1):
            opponent = cast[str(chapter)]
            body = opponent["body"]
            assert opponent["slot"] == 3 and body["label"] == mission["opponent"]
            assert body["template"] not in templates, body["template"]
            templates.add(body["template"])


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
            assert {speaker for speaker, _ in dialogue} == {"You", mission["dialogue"][0][0]}
            exchanges.add(dialogue)


def verify_staff_exchanges():
    for chapter, mission in enumerate(MISSIONS, 1):
        pattern = mission.get("staff_exchange")
        if not pattern:
            continue
        for block_step in (None, 0, len(pattern["cuts"]) - 1):
            boss = actor(3, 0., 0., mission["style"])
            player = actor(1, 0., 1.2, 0)
            player["yaw"] = math.pi
            state = dict(enemies=[boss], wave=chapter, campaign=chapter)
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
        state = dict(enemies=[boss], wave=chapter, campaign=chapter, clock=1)
        pursue(state, boss, [player])
        player.update(x=1.5, z=0.2)
        for now in range(2, 1 + sum(ticks for _, ticks in pattern["cuts"])):
            state["clock"] = now
            pursue(state, boss, [player])
            assert boss["yaw"] == 0. and player["health"] == 100


def verify(args, profiles):
    verify_opponent_cast()
    verify_faction_stories()
    verify_staff_exchanges()
    provision(args.endpoint, args.wasm, profiles)
    player, observer, worker = (Client(json.loads((profiles / f"{role}.json").read_bytes()))
                                for role in ("player-1", "player-2", "worker"))
    kernels = {pack_name(level): Kernel(args.kernel, Navigation(getattr(args, level))) for level in LEVELS}
    verify_training_effects(kernels[pack_name("cantina")])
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
    for chapter in [*range(1, len(MISSIONS) + 1), len(MISSIONS)]:
        mission = MISSIONS[chapter - 1]
        if chapter < len(MISSIONS):
            require_denial(player, "enter_campaign", [rules[MISSIONS[chapter]["venue"]], chapter + 1], "Duel is locked")
        role = roles[(chapter-1)%4]
        player.call("enter_campaign_role", [rules[mission["venue"]], chapter, role])
        require_denial(player, "train_campaign_skill", [role,0,1], "Leave the duel")
        require_denial(observer, "enter", [rules[pack_name("cantina")]], "different match")
        require_denial(observer, "enter_campaign", [rules[pack_name("cantina")], 1], "different match")
        require_denial(player, "enter_campaign_role",
                       [rules[mission["venue"]], chapter, roles[(roles.index(role)+1)%4]], "switching disciplines")
        first = roles.index(role)*2
        def checkpoint():
            work = json.loads(worker.rows("simulation_work")[0]["snapshot"])
            return json.loads(work["state"])
        entered = checkpoint()
        assert entered["discipline"] == role and entered["training"] == expected_ranks[first:first+2]
        epoch = fight(player, worker, kernels)
        fighter = checkpoint()["players"][str(entered["career_seat"])]
        assert fighter["discipline"] == role and fighter["training"] == expected_ranks[first:first+2]
        xp = sum(100 + 20*i for i in range(chapter))
        progress = player.rows("career_progress")[0]
        assert (progress["completed"], progress["earned_xp"], progress["ranks"]) == (chapter, xp, expected_ranks)
        assert progress["costs"] == [100,240,480,800] and progress["disciplines"] == roles
        peer = observer.rows("career_progress")[0]
        assert peer["completed"] == peer["earned_xp"] == 0 and peer["ranks"] == [0]*8
        player.call("leave", [epoch])
        if chapter == 1:
            for i, role in enumerate(roles):
                for _ in range(2):
                    player.call("train_campaign_skill", [role,0,1])
                expected_ranks[i*2] = 1
                require_denial(player, "train_campaign_skill", [role,1,1], "Insufficient career XP")
        if chapter == 12:
            for rank in (2,3,4):
                player.call("train_campaign_skill", ["imperial",0,rank])
            expected_ranks[6] = 4
            for rank in (1,2,3):
                player.call("train_campaign_skill", ["imperial",1,rank])
            expected_ranks[7] = 3
            require_denial(player, "train_campaign_skill", ["imperial",1,4], "Insufficient career XP")
        print(f"PASS chapter {chapter}: {mission['opponent']}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    for name in ("kernel", "wasm", *LEVELS):
        parser.add_argument(f"--{name}", type=Path, required=True)
    with tempfile.TemporaryDirectory() as directory:
        verify(parser.parse_args(), Path(directory) / "profiles")
