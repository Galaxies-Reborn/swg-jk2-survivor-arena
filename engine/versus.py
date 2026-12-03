"""GPL-2.0-only. Local versus roster, team and round rules."""
import math

SLOTS = (1, 2, 31, 32)
TEAMS = {
    "1v1": (1, 2),
    "2v2": (1, 1, 2, 2),
    "1v3": (1, 2, 2, 2),
    "ffa3": (1, 2, 3),
    "ffa4": (1, 2, 3, 4),
}


def team(mode, slot):
    return TEAMS[mode][SLOTS.index(slot)]


def opponents(mode, slot, fighters):
    return [fighter for fighter in fighters if team(mode, fighter["slot"]) != team(mode, slot)]


def spawn(mode, slot, x, z):
    teams = TEAMS[mode]
    index = SLOTS.index(slot)
    if mode.startswith("ffa"):
        angle = math.tau * index / len(teams)
        return x + 1.5 * math.sin(angle), z + 1.5 * math.cos(angle), angle - math.pi
    side = teams[index]
    lane = teams[:index].count(side) - (teams.count(side) - 1) / 2
    return x + lane * 1.15, z + (1.5 if side == 2 else -1.5), math.pi if side == 2 else 0.


def resolve(state, active):
    mode = state["versus"]
    alive = {team(mode, p["slot"]) for p in active if p["health"]}
    if len(alive) <= 1:
        state.update(phase="finished", winner=next(iter(alive), 0), bolts=[])


def caption(state, active):
    mode = state["versus"]
    teams = TEAMS[mode]
    ffa = mode.startswith("ffa")
    players = lambda side: "+".join(f"P{i}" for i, t in enumerate(teams, 1) if t == side)
    roster = "Free for all" if ffa else f"Red {players(1)} / Blue {players(2)}"
    if state["phase"] == "waiting":
        status = f"Waiting for players {len(active)}/{len(teams)}"
    elif state["phase"] == "finished":
        winner = state["winner"]
        name = f"P{winner}" if ffa else "Red team" if winner == 1 else "Blue team"
        status = "Result " + (f"{name} wins" if winner else "Draw")
    else:
        status = "  ".join(f"P{SLOTS.index(p['slot']) + 1} {p['health']} HP" for p in active)
    label = f"{len(teams)}-player FFA" if ffa else mode
    return f"Versus {label} | {roster} | {status}"
