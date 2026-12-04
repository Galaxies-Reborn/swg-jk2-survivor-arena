"""Provision the arena or run its trusted 20 Hz simulation process. GPL-2.0-only."""

import argparse
import hashlib
import io
from http.client import HTTPConnection, HTTPException
import ipaddress
import json
import sys
import tempfile
import time
import uuid
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler
from engine.arena import Kernel, MISSIONS, step
from levels import LEVELS


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def endpoint(url):
    v = urlsplit(url)
    if (
        v.scheme != "http"
        or v.username
        or v.password
        or v.path
        or v.query
        or v.fragment
        or not ipaddress.ip_address(v.hostname).is_loopback
    ):
        raise ValueError("Expected HTTP loopback IP and port")
    return url


def http(url, body=b"", token=None, media="application/json", method="POST"):
    headers = {"Content-Type": media}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = Request(url, data=body, headers=headers, method=method)
    with build_opener(ProxyHandler({}), NoRedirect()).open(req, timeout=4) as r:
        data = r.read(512 * 1024)
    return json.loads(data) if data else None


class Client:
    def __init__(self, profile):
        db = profile["database"]
        if not db or not all(c in "abcdefghijklmnopqrstuvwxyz0123456789-" for c in db):
            raise ValueError("Invalid database name")
        self.base = endpoint(profile["endpoint"]) + "/v1/database/" + db
        self.token = profile["token"]
        address = urlsplit(self.base)
        self.connection = HTTPConnection(address.hostname, address.port, timeout=4)
        self.path = address.path

    def request(self, suffix, body, media):
        # Reuse the worker's loopback connection across simulation ticks. A
        # failed write may already have committed. Recover on the next tick.
        try:
            self.connection.request(
                "POST",
                self.path + suffix,
                body,
                {"Authorization": "Bearer " + self.token, "Content-Type": media},
            )
            response = self.connection.getresponse()
            payload = response.read(512 * 1024 + 1)
            if len(payload) > 512 * 1024:
                self.connection.close()
                raise ValueError("Arena response exceeds budget")
        except (OSError, HTTPException) as error:
            self.connection.close()
            raise URLError(error) from error
        if not 200 <= response.status < 300:
            raise HTTPError(
                self.base + suffix,
                response.status,
                response.reason,
                response.headers,
                io.BytesIO(payload),
            )
        return json.loads(payload) if payload else None

    def call(self, name, args):
        return self.request(
            "/call/" + name, json.dumps(args).encode(), "application/json"
        )

    def rows(self, name):
        (table,) = self.request(
            "/sql?confirmed=true",
            ("SELECT * FROM " + name).encode(),
            "text/plain",
        )
        fields = [c["name"]["some"] for c in table["schema"]["elements"]]
        return [dict(zip(fields, r, strict=True)) for r in table["rows"]]


def provision(url, wasm, directory, level="cantina"):
    from levels import manifest
    pack = manifest(level)
    endpoint(url)
    data = wasm.read_bytes()
    if directory.exists():
        raise FileExistsError(f"Reuse the profiles in {directory}")
    directory.parent.mkdir(parents=True, exist_ok=True)
    pending = Path(tempfile.mkdtemp(dir=directory.parent, prefix=".pending-survivor-"))
    db = "survivor-" + uuid.uuid4().hex[:16]
    accounts = {}
    try:
        for role in ("operator", "worker", "player-1", "player-2", "player-3", "player-4"):
            account = http(url + "/v1/identity")
            accounts[role] = account
            with (pending / (role + ".json")).open("x", encoding="utf-8") as f:
                json.dump(dict(endpoint=url, database=db, token=account["token"]), f)
        op = Client(json.loads((pending / "operator.json").read_bytes()))
        receipt = http(
            op.base + "?clear=false", data, op.token, "application/wasm", "PUT"
        )
        if "Success" not in receipt:
            raise ValueError("Publication rejected")
        if level != "cantina":
            op.call("set_venue", [pack["ruleset"]])
        (pending / "level").write_text(level, encoding="ascii")
        op.call(
            "admit",
            [
                ["0x" + accounts[n]["identity"]]
                for n in ("player-1", "player-2", "worker")
            ],
        )
        op.call("admit_companions", [["0x"+accounts[n]["identity"]] for n in ("player-3", "player-4")])
        (pending / "module.sha256").write_text(
            hashlib.sha256(data).hexdigest(), encoding="ascii"
        )
        # Windows can briefly hold a newly written profile open. Retry only
        # the directory rename after publication and admission have succeeded.
        deadline = time.monotonic() + 2.0
        while True:
            try:
                pending.rename(directory)
                break
            except PermissionError as error:
                if (getattr(error, "winerror", None) not in (5, 32)
                        or directory.exists() or time.monotonic() >= deadline):
                    raise
                time.sleep(0.05)
    except Exception as e:
        raise RuntimeError(
            f"Provisioning {db} stopped. Recovery credentials are in {pending}"
        ) from e
    print(f"Provisioned {db} with WASM {hashlib.sha256(data).hexdigest()}")
    return db


def tick(client, kernel, career_kernels=None):
    rows = client.rows("simulation_work")
    if not rows:
        return False
    job = json.loads(rows[0]["snapshot"])
    previous = json.loads(job["state"])
    if career_kernels and (chapter := previous.get("campaign")):
        kernel = career_kernels[MISSIONS[chapter-1]["venue"]]
    state, scene = step(previous, job["seats"], kernel)
    acks = [0] * (4 if any(s["slot"] in (31, 32) for s in job["seats"]) else 2)
    for seat in job["seats"]:
        acks[(1, 2, 31, 32).index(seat["slot"])] = seat["seq"]
    client.call(
        "commit_frame", [job["revision"], acks, json.dumps(state), json.dumps(scene)]
    )
    return True


def serve(profile, library, navigation, campaign_navigation=()):
    from engine.navigation import Navigation

    client = Client(json.loads(profile.read_bytes()))
    kernel = Kernel(library, Navigation(navigation))
    career_kernels = {"swg-jk2-survivor-arena": kernel}
    for level, path in campaign_navigation:
        career_kernels["swg-jk2-survivor-" + level] = Kernel(library, Navigation(Path(path)))
    deadline = time.monotonic()
    failures = 0
    while True:
        try:
            active = tick(client, kernel, career_kernels)
            failures = 0
        except (HTTPError, URLError, TimeoutError) as e:
            detail = (
                e.read(1024).decode(errors="replace")
                if isinstance(e, HTTPError)
                else ""
            )
            if isinstance(e, HTTPError) and "stale or early frame" in detail:
                # Keep the rejected inputs pending. Read the new revision and
                # retry promptly instead of dropping a whole simulation tick.
                time.sleep(0.005)
                # Time the next interval from the retry. An old deadline can
                # otherwise submit early on every tick after one late commit.
                deadline = time.monotonic()
                continue
            if isinstance(e, HTTPError) and (
                e.code < 500 or "simulation identity required" in detail
            ):
                raise
            failures += 1
            if failures == 1:
                print("Waiting for a fresh committed frame", file=sys.stderr)
            active = True
        deadline = max(time.monotonic(), deadline + (0.05 if active else 0.20))
        time.sleep(max(0, deadline - time.monotonic()))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    setup = commands.add_parser("provision")
    setup.add_argument("wasm", type=Path)
    setup.add_argument("--level", choices=LEVELS, default="cantina")
    setup.add_argument("--profiles", required=True, type=Path)
    setup.add_argument("--endpoint", default="http://127.0.0.1:38431")
    worker = commands.add_parser("serve")
    worker.add_argument("--profile", required=True, type=Path)
    worker.add_argument("--kernel", required=True, type=Path)
    worker.add_argument("--campaign-navigation", action="append", nargs=2, default=[], metavar=("LEVEL", "FILE"))
    worker.add_argument(
        "--navigation",
        type=Path,
        default=Path(__file__).resolve().parent / ".local/navigation.json",
    )
    args = parser.parse_args()
    if args.command == "provision":
        provision(args.endpoint, args.wasm, args.profiles, args.level)
    else:
        serve(args.profile, args.kernel, args.navigation, args.campaign_navigation)
