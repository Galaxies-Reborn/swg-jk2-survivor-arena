"""Install the data-only pack and a private seat profile into a compatible Bevy client."""

import argparse
import json
from pathlib import Path
from levels import LEVELS, pack_name, install_presentation


def install(client, profile, level=None, campaign_art=None):
    if not client.is_dir():
        raise ValueError("Client root must exist")
    if profile.name not in tuple(f"player-{n}.json" for n in range(1,5)):
        raise ValueError("Select a player-N.json profile")
    credential = json.loads(profile.read_bytes())
    if set(credential) != {"token", "database", "endpoint"}:
        raise ValueError("Malformed player profile")
    level_file = profile.parent / "level"
    saved_level = level_file.read_text().strip() if level_file.is_file() else (level or "cantina")
    if saved_level not in LEVELS or level not in (None, saved_level):
        raise ValueError("Level does not match the provisioned realm")
    level = saved_level
    pack = client / "mods" / pack_name(level)
    private = client / ".local" / "action-realms" / pack.name
    pack.mkdir(exist_ok=True, parents=True)
    private.mkdir(mode=0o700, exist_ok=True, parents=True)
    target = private / profile.name
    if target.exists() and target.read_bytes() != profile.read_bytes():
        raise FileExistsError(f"A different seat is already installed at {target}")
    if Path(__file__).resolve().parent != pack.resolve():
        install_presentation(level, pack)
    elif level == "cantina":
        atlas = pack / "ui/campaign/atlas.json"
        atlas.parent.mkdir(parents=True, exist_ok=True)
        atlas.write_bytes((pack / "career/atlas.json").read_bytes())
    if level == "cantina":
        for venue in ("infirmary", "starport"):
            install_presentation(venue, client / "mods" / pack_name(venue))
    if level == "cantina" and campaign_art is not None:
        from career.install_atlas import install as install_atlas
        install_atlas(campaign_art, pack)
    if not target.exists():
        with target.open("xb") as f:
            f.write(profile.read_bytes())
    print(f"Installed Survivor Arena for {profile.stem}. Choose it under Custom.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("client", type=Path)
    ap.add_argument("profile", type=Path)
    ap.add_argument("--level", choices=LEVELS)
    ap.add_argument("--campaign-art", type=Path, help="Local directory with the port and room art plates")
    args = ap.parse_args()
    install(args.client, args.profile, args.level, args.campaign_art)
