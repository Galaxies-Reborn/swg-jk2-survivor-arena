"""Install optional original campaign illustrations into a local mod content pack."""
import argparse
import json
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent


def install(plates, pack):
    atlas = json.loads((ROOT / "atlas.json").read_bytes())
    folder = pack / "ui" / "campaign"
    folder.mkdir(parents=True, exist_ok=True)
    port = Image.open(plates / "port.webp").convert("RGB")
    ink = ImageDraw.Draw(port)
    def pixel(p):
        return (p[0] * port.width / 100, p[1] * port.height / 100)
    for start, end in zip(atlas["missions"], atlas["missions"][1:]):
        a, b, c = map(pixel, (start["point"], end["bend"], end["point"]))
        route = []
        for step in range(101):
            t = step / 100
            route.append(tuple((1-t)**2*x + 2*(1-t)*t*y + t*t*z for x,y,z in zip(a,b,c)))
        ink.line(route, fill="#34302b", width=10)
        for i in range(0,100,5):
            ink.line(route[i:i+3], fill="#e9bd7c", width=4)
    port.save(folder / "world.jpg", quality=90)
    rooms = Image.open(plates / "rooms.webp").convert("RGB")
    for i in range(len(atlas["missions"])):
        x,y = i%4,i//4
        room = rooms.crop((rooms.width*x//4, rooms.height*y//3,
                           rooms.width*(x+1)//4, rooms.height*(y+1)//3))
        guide = ImageDraw.Draw(room)
        route = [(round(u*room.width/100), round(v*room.height/100))
                 for u,v in atlas["missions"][i]["approach"]]
        guide.line(route, fill="#24312b", width=7)
        guide.line(route, fill="#9de2c9", width=2)
        u,v = route[-1]
        guide.polygon([(u,v-6),(u+6,v),(u,v+6),(u-6,v)], fill="#ffdc8f", outline="#393128")
        room.save(folder / f"room-{i+1}.jpg", quality=92)
    (folder / "atlas.json").write_bytes((ROOT / "atlas.json").read_bytes())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plates", type=Path)
    parser.add_argument("pack", type=Path)
    args = parser.parse_args()
    install(args.plates,args.pack)
