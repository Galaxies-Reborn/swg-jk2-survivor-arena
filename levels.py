"""Build a location-specific presentation from the shared arena pack."""
import argparse
import json
import math
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEVELS = {
    "cantina": {},
    "infirmary": {
        "title": "Infirmary Lockdown",
        "room": "object/building/tatooine/shared_hospital_tatooine_s02.iff",
        "origin": [0.0, 0.184, 0.0],
        "ruleset": "jk2-survivor-infirmary",
        "motion_source": "jk2-survivor-v1",
    },
    "starport": {
        "title": "Starport Siege",
        "room": "object/building/tatooine/shared_starport_tatooine.iff",
        "origin": [0.0, 0.625, 58.0],
        "ruleset": "jk2-survivor-starport",
        "motion_source": "jk2-survivor-v1",
    },
}


def pack_name(level):
    return "swg-jk2-survivor-arena" if level == "cantina" else f"swg-jk2-survivor-{level}"


def moving_backhand_bearings():
    from engine.arena import DT, LINK_TICKS, STRIDE_SWEEPS, blade

    actor = dict(slot=1, duration=LINK_TICKS, linked_cut=True, clip="cut-left", stride_swing="return",
                 x=0., y=0., z=0., yaw=0., pitch=0.)
    start, end, *_ = STRIDE_SWEEPS["return"][actor["clip"]]
    angles = []
    for i in range(9):
        tick = (start + (end - start) * i / 8) * actor["duration"]
        actor["age"] = int(tick) + 1
        hilt, tip = blade(actor, tick % 1)
        angles.append(round(math.degrees(math.atan2(tip[0] - hilt[0], tip[2] - hilt[2])), 4))
    duration_ms = round(actor["duration"] * DT * 1000)
    # Give the filtered first-person wrist more lead as the strike accelerates.
    guide = {"duration_ms": duration_ms, "start_phase": start - 0.1375,
             "end_phase": end - 0.2375, "degrees": angles}
    return {preset: {actor["clip"]: guide} for preset in ("jedi-male", "jedi-female")}


def presentation_files(level):
    yield "career/opponents.json", (ROOT / "career/opponents.json").read_bytes()
    yield "career/faction-opponents.json", (ROOT / "career/faction-opponents.json").read_bytes()
    if level == "cantina":
        yield "ui/campaign/atlas.json", (ROOT / "career/atlas.json").read_bytes()
        for light in ("fx/interior-key-light.json", "fx/interior-fill-light.json"):
            yield light, (ROOT / light).read_bytes()
    yield "camera/character-eye-height-m.json", (ROOT / "camera/character-eye-height-m.json").read_bytes()
    yield "camera/character-pistol-grip-m.json", (ROOT / "camera/character-pistol-grip-m.json").read_bytes()
    yield "motion/character-clip-ranges.json", (ROOT / "motion/character-clip-ranges.json").read_bytes()
    yield "motion/character-saber-stance-legs.json", (ROOT / "motion/character-saber-stance-legs.json").read_bytes()
    yield "motion/switch-lift.json", (ROOT / "motion/switch-lift.json").read_bytes()
    yield "motion/character-return-elevation-deg.json", (ROOT / "motion/character-return-elevation-deg.json").read_bytes()
    yield "motion/character-return-reach-m.json", (ROOT / "motion/character-return-reach-m.json").read_bytes()
    yield "motion/character-return-bearing.json", json.dumps(moving_backhand_bearings()).encode("utf-8")
    yield "motion/character-return-bearing-accel.json", (ROOT / "motion/character-return-bearing-accel.json").read_bytes()
    yield "motion/character-return-phase-ms.json", (ROOT / "motion/character-return-phase-ms.json").read_bytes()
    yield "motion/character-moving-return-phase-ms.json", (ROOT / "motion/character-moving-return-phase-ms.json").read_bytes()
    yield "motion/cut-recovery-blend-ms.json", (ROOT / "motion/cut-recovery-blend-ms.json").read_bytes()
    yield "motion/character-return-framing.json", (ROOT / "motion/character-return-framing.json").read_bytes()
    yield "motion/character-return-native-pose.json", (ROOT / "motion/character-return-native-pose.json").read_bytes()
    yield "motion/character-opening-native-pose.json", (ROOT / "motion/character-opening-native-pose.json").read_bytes()
    yield "motion/return-native-pose.json", (ROOT / "motion/return-native-pose.json").read_bytes()
    yield "action-pack.json", (json.dumps(manifest(level), indent=2) + "\n").encode("utf-8")
    interface = json.loads((ROOT / "ui/interface.json").read_bytes())
    if level != "cantina":
        interface.update(json.loads((ROOT / "ui" / f"{level}.json").read_bytes()))
    yield "ui/interface.json", (json.dumps(interface, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    style = json.loads((ROOT / "ui/roster-style.json").read_bytes())
    if level != "cantina":
        style.update(json.loads((ROOT / "ui" / f"{level}-roster.json").read_bytes()))
    yield "ui/roster-style.json", (json.dumps(style, indent=2) + "\n").encode("utf-8")
    banner = "lobby-banner.jpg" if level == "cantina" else f"{level}-banner.jpg"
    yield "ui/lobby-banner.jpg", (ROOT / "ui" / banner).read_bytes()
    for fighter_id in [fighter[0] for fighter in interface["fighters"]] + ["default"]:
        portrait = f"ui/portraits/{fighter_id}.jpg"
        yield portrait, (ROOT / portrait).read_bytes()
    for name in ("camera/first-person-fov.json", "camera/fallen-eye-floor-m.json", "camera/saber-chase-boom.json", "camera/saber-chase-spacing.json", "motion/view-grip-curl-deg.json", "motion/standing-jump-source-rigs.json", "motion/footstep-steered-clips.json", "motion/reversed-cut-strides.json", "motion/lateral-view-arc.json", "motion/lateral-grip-setback-m.json", "motion/return-acceleration.json", "motion/return-phase-ms.json", "motion/return-grip-m.json", "motion/character-return-grip-m.json", "motion/character-return-grip-lead-ms.json", "motion/preparation-reach-scale.json", "motion/preparation-turn-rad-s.json", "motion/additional-preparation-turn-rad-s.json", "fx/match-beam-colors.json", "fx/beam-light.json", "fx/beam-light-range-m.json", "fx/beam-core-light-fraction.json", "fx/saber-hit-lumens.json", "fx/saber-hit-light-ms.json", "fx/saber-hit-spark-speed-spread.json", "fx/bolt-hit-lumens.json", "ui/damage-color.json", "ui/deployment.json", "ui/local-coop.json", "ui/dossier.json", "ui/masthead.json", "ui/lobby.json", "ui/insignia.json", "ui/insignia.ttf", "ui/fighter-cards.json", "ui/bindings.json", "ui/Orbitron-Bold.ttf", "ui/OFL.txt", "ui/InterVariable.ttf", "ui/Inter-OFL.txt", "NOTICE.md", "COPYING", "realm/LICENSE"):
        yield name, (ROOT / name).read_bytes()


def manifest(level):
    return json.loads((ROOT / "action-pack.json").read_bytes()) | LEVELS[level]


def write_manifest(level, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest(level), indent=2) + "\n", encoding="utf-8")


def install_presentation(level, target):
    for name, content in presentation_files(level):
        path = target / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("level", choices=LEVELS)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    write_manifest(args.level, args.target)
