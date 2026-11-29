"""Install the data-only pack and a private seat profile into a compatible Bevy client."""

import argparse
import json
from pathlib import Path


def install(client, profile, level=None):
    from levels import write_manifest
    if not client.is_dir():
        raise ValueError("Client root must exist")
    if profile.name not in ("player-1.json", "player-2.json"):
        raise ValueError("Select a player-N.json profile")
    credential = json.loads(profile.read_bytes())
    if set(credential) != {"token", "database", "endpoint"}:
        raise ValueError("Malformed player profile")
    level_file = profile.parent / "level"
    saved_level = level_file.read_text().strip() if level_file.is_file() else (level or "cantina")
    if saved_level not in ("cantina", "starport") or level not in (None, saved_level):
        raise ValueError("Level does not match the provisioned realm")
    level = saved_level
    pack = client / "mods" / ("swg-jk2-survivor-arena" if level == "cantina" else "swg-jk2-survivor-starport")
    private = client / ".local" / "action-realms" / pack.name
    pack.mkdir(exist_ok=True, parents=True)
    private.mkdir(mode=0o700, exist_ok=True, parents=True)
    target = private / profile.name
    if target.exists() and target.read_bytes() != profile.read_bytes():
        raise FileExistsError(f"A different seat is already installed at {target}")
    if Path(__file__).resolve().parent != pack.resolve():
        write_manifest(level, pack / "action-pack.json")
    if not target.exists():
        with target.open("xb") as f:
            f.write(profile.read_bytes())
    print(f"Installed Survivor Arena for {profile.stem}. Choose it under Custom.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("client", type=Path)
    ap.add_argument("profile", type=Path)
    ap.add_argument("--level", choices=("cantina", "starport"))
    args = ap.parse_args()
    install(args.client, args.profile, args.level)
