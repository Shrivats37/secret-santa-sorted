"""Fair Secret Santa draw.

Rules:
- Nobody draws themselves.
- Pairs marked as "can't draw each other" (roommates, couples, siblings)
  never give to each other, in either direction.
- We first try to make one big gift circle (A -> B -> C -> ... -> A).
  A single circle means no two people simply swap gifts, which keeps
  the surprise alive. If the exclusions make that impossible, we fall
  back to any valid assignment.
"""

import random

MAX_STEPS = 200_000


class DrawError(Exception):
    pass


def _blocked(exclusions):
    blocked = set()
    for a, b in exclusions:
        blocked.add((a, b))
        blocked.add((b, a))
    return blocked


def _single_circle(people, blocked, rng):
    order = people[:]
    rng.shuffle(order)
    start = order[0]
    path = [start]
    used = {start}
    steps = 0

    def extend():
        nonlocal steps
        steps += 1
        if steps > MAX_STEPS:
            return False
        if len(path) == len(order):
            return (path[-1], start) not in blocked
        current = path[-1]
        options = [p for p in order if p not in used and (current, p) not in blocked]
        rng.shuffle(options)
        for nxt in options:
            path.append(nxt)
            used.add(nxt)
            if extend():
                return True
            path.pop()
            used.discard(nxt)
        return False

    if extend():
        return {path[i]: path[(i + 1) % len(path)] for i in range(len(path))}
    return None


def _any_assignment(people, blocked, rng):
    givers = people[:]
    rng.shuffle(givers)
    taken = set()
    result = {}
    steps = 0

    def assign(i):
        nonlocal steps
        steps += 1
        if steps > MAX_STEPS:
            return False
        if i == len(givers):
            return True
        giver = givers[i]
        options = [p for p in people if p != giver and p not in taken and (giver, p) not in blocked]
        rng.shuffle(options)
        for receiver in options:
            result[giver] = receiver
            taken.add(receiver)
            if assign(i + 1):
                return True
            taken.discard(receiver)
            del result[giver]
        return False

    if assign(0):
        return dict(result)
    return None


def make_draw(people, exclusions=(), rng=None):
    """Return {giver_id: receiver_id}. Raises DrawError if impossible."""
    people = list(dict.fromkeys(people))
    if len(people) < 3:
        raise DrawError("You need at least 3 people for a Secret Santa draw.")
    rng = rng or random.SystemRandom()
    blocked = _blocked(exclusions)
    for _ in range(3):
        result = _single_circle(people, blocked, rng)
        if result:
            return result
    result = _any_assignment(people, blocked, rng)
    if result:
        return result
    raise DrawError(
        "These 'can't draw each other' rules leave no fair way to draw. "
        "Remove one or two of them and try again."
    )


def is_valid(assignment, people, exclusions=()):
    blocked = _blocked(exclusions)
    if sorted(assignment.keys()) != sorted(people):
        return False
    if sorted(assignment.values()) != sorted(people):
        return False
    return all(g != r and (g, r) not in blocked for g, r in assignment.items())
