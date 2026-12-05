"""Exercise the Jedi campaign against a fresh realm on a running loopback host."""
import argparse
import json
import math
from pathlib import Path
import tempfile
import time
from urllib.error import HTTPError

from engine.arena import Kernel, MISSIONS
from engine.navigation import Navigation
from levels import LEVELS, manifest, pack_name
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


def verify(args, profiles):
    provision(args.endpoint, args.wasm, profiles)
    player, observer, worker = (Client(json.loads((profiles / f"{role}.json").read_bytes()))
                                for role in ("player-1", "player-2", "worker"))
    kernels = {pack_name(level): Kernel(args.kernel, Navigation(getattr(args, level))) for level in LEVELS}
    rules = {pack_name(level): manifest(level)["ruleset"] for level in LEVELS}
    for chapter in [*range(1, len(MISSIONS) + 1), len(MISSIONS)]:
        mission = MISSIONS[chapter - 1]
        if chapter < len(MISSIONS):
            require_denial(player, "enter_campaign", [rules[MISSIONS[chapter]["venue"]], chapter + 1], "Duel is locked")
        player.call("enter_campaign", [rules[mission["venue"]], chapter])
        require_denial(observer, "enter", [rules[pack_name("cantina")]], "different match")
        require_denial(observer, "enter_campaign", [rules[pack_name("cantina")], 1], "different match")
        epoch = fight(player, worker, kernels)
        assert player.rows("career_progress") == [
            {"completed": chapter, "earned_xp": sum(100 + 20*i for i in range(chapter))}
        ]
        assert observer.rows("career_progress") == [{"completed": 0, "earned_xp": 0}]
        player.call("leave", [epoch])
        print(f"PASS chapter {chapter}: {mission['opponent']}", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--endpoint", required=True)
    for name in ("kernel", "wasm", *LEVELS):
        parser.add_argument(f"--{name}", type=Path, required=True)
    with tempfile.TemporaryDirectory() as directory:
        verify(parser.parse_args(), Path(directory) / "profiles")
