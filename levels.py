"""Build a location-specific presentation from the shared arena pack."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEVELS = {
    "cantina": {},
    "infirmary": {
        "title": "Survivor Arena Â· Infirmary Lockdown",
        "room": "object/building/tatooine/shared_hospital_tatooine_s02.iff",
        "origin": [0.0, 0.184, 0.0],
        "ruleset": "jk2-survivor-infirmary",
        "motion_source": "jk2-survivor-v1",
    },
    "starport": {
        "title": "Survivor Arena Â· Starport Siege",
        "room": "object/building/tatooine/shared_starport_tatooine.iff",
        "origin": [0.0, 0.625, 58.0],
        "ruleset": "jk2-survivor-starport",
        "motion_source": "jk2-survivor-v1",
    },
}


def pack_name(level):
    return "swg-jk2-survivor-arena" if level == "cantina" else f"swg-jk2-survivor-{level}"


def presentation_files(level):
    yield "action-pack.json", (json.dumps(manifest(level), indent=2) + "\n").encode("utf-8")
    for name in ("ui/interface.json", "ui/Orbitron-Bold.ttf", "ui/OFL.txt", "ui/InterVariable.ttf", "ui/Inter-OFL.txt", "NOTICE.md", "COPYING", "realm/LICENSE"):
        yield name, (ROOT / name).read_bytes()


def manifest(level):
    return json.loads((ROOT / "action-pack.json").read_bytes()) | LEVELS[level]


def write_manifest(level, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest(level), indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("level", choices=LEVELS)
    parser.add_argument("target", type=Path)
    args = parser.parse_args()
    write_manifest(args.level, args.target)
