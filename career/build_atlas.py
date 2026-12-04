"""Build the offline illustrated atlas from the campaign and two local art plates."""
import argparse
import base64
import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def build(art, destination):
    missions = []
    for line in (ROOT / "quiet-manifest.md").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^\| (\d+)\. ([^,]+), ([^|]+) \| (.+?) \| (.+?) \| (.+?) \|$", line)
        if match:
            number, opponent, place, dialogue, tactic, outcome = match.groups()
            if int(number) != len(missions) + 1:
                raise ValueError("Campaign chapters must follow encounter order")
            missions.append(dict(opponent=opponent, place=place, dialogue=dialogue,
                                 tactic=tactic, outcome=outcome))
    if len(missions) != 12:
        raise ValueError("The illustrated atlas requires twelve rooms")
    page = (ROOT / "atlas.html").read_text(encoding="utf-8")
    for plate in ("rooms", "port"):
        data = (art / f"{plate}.webp").read_bytes()
        if data[:4] != b"RIFF" or data[8:12] != b"WEBP":
            raise ValueError(f"Invalid WebP plate: {plate}")
        page = page.replace(f"__{plate.upper()}__", "data:image/webp;base64," + base64.b64encode(data).decode())
    page = page.replace("__MISSIONS__", json.dumps(missions).replace("<", "\\u003c"))
    destination.write_text(page, encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("art", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    build(args.art, args.destination)
