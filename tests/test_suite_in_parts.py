"""CI runs the suite in parts side by side: together they hold every test exactly once."""

import re
from pathlib import Path

import pytest
from conftest import in_part

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "ci.yml"


def _parts() -> list[str]:
    found = re.search(r"^ +part: \[(.+)\]$", WORKFLOW.read_text(), re.M)
    assert found
    return re.findall(r'"([^"]+)"', found[1])


def test_ci_names_every_part_once():
    parts = _parts()
    count = len(parts)
    assert count > 1
    assert parts == [f"{number}/{count}" for number in range(1, count + 1)]


def test_every_test_is_in_exactly_one_part():
    parts = _parts()
    names = [f"tests/test_{n % 40}.py::test_{n}[é-{n}]" for n in range(3000)]
    assert all(sum(in_part(name, part) for part in parts) == 1 for name in names)
    sizes = [sum(in_part(name, part) for name in names) for part in parts]
    assert min(sizes) > 0.8 * max(sizes)


@pytest.mark.parametrize("part", ["0/3", "4/3"])
def test_a_part_that_does_not_exist_is_refused(part: str):
    with pytest.raises(ValueError, match="VIBESYNERGY_TEST_PART"):
        in_part("tests/test_a.py::test_a", part)
