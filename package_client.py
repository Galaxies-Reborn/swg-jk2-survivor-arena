"""Package the client-side venues from public mod data and licensed typography."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from levels import LEVELS, pack_name, presentation_files


def build(destination):
    with ZipFile(destination, "x") as archive:
        for level in LEVELS:
            for filename, content in presentation_files(level):
                entry = ZipInfo(f"mods/{pack_name(level)}/{filename}")
                entry.compress_type = ZIP_DEFLATED
                archive.writestr(entry, content)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    build(parser.parse_args().destination)
