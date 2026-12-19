import random
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from draw import DrawError, is_valid, make_draw  # noqa: E402


def test_basic_draw_is_valid_many_times():
    people = [f"p{i}" for i in range(7)]
    for seed in range(300):
        result = make_draw(people, rng=random.Random(seed))
        assert is_valid(result, people)


def test_single_circle_when_possible():
    people = [f"p{i}" for i in range(6)]
    result = make_draw(people, rng=random.Random(1))
    # walk the circle from p0, it should visit everyone before returning
    seen, cur = set(), "p0"
    while cur not in seen:
        seen.add(cur)
        cur = result[cur]
    assert seen == set(people)


def test_exclusions_respected():
    people = ["a", "b", "c", "d", "e"]
    exclusions = [("a", "b"), ("c", "d")]
    for seed in range(300):
        result = make_draw(people, exclusions, rng=random.Random(seed))
        assert is_valid(result, people, exclusions)
        assert result["a"] != "b" and result["b"] != "a"


def test_too_few_people():
    with pytest.raises(DrawError):
        make_draw(["a", "b"])


def test_impossible_rules():
    people = ["a", "b", "c"]
    with pytest.raises(DrawError):
        make_draw(people, [("a", "b"), ("a", "c")])


def test_big_group_fast():
    people = [f"p{i}" for i in range(80)]
    exclusions = [(f"p{i}", f"p{i+1}") for i in range(0, 78, 2)]
    result = make_draw(people, exclusions)
    assert is_valid(result, people, exclusions)
