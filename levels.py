"""Build a location-specific presentation from the shared arena pack."""
import argparse
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
LEVELS = {
    "cantina": {},
    "infirmary": {
        "title": "Survivor Arena · Infirmary Lockdown",
        "room": "object/building/tatooine/shared_hospital_tatooine_s02.iff",
        "origin": [0.0, 0.184, 0.0],
        "ruleset": "jk2-survivor-infirmary",
        "motion_source": "jk2-survivor-v1",
    },
    "starport": {
        "title": "Survivor Arena · Starport Siege",
        "room": "object/building/tatooine/shared_starport_tatooine.iff",
        "origin": [0.0, 0.625, 58.0],
        "ruleset": "jk2-survivor-starport",
        "motion_source": "jk2-survivor-v1",
    },
}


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
