"""The plan site's engine in a process that may do almost nothing: no home, no settings, no data
folder, no network, and one temporary folder that it leaves empty."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from vibesynergy.query import kb_seeds

TESTS = Path(__file__).parent
SCRIPT = """
import json, sys

seen = []

def watch(event, args):
    if event == "open":
        path, mode, flags = args
        writes = (isinstance(mode, str) and set(mode) & set("wax+")) or (flags or 0) & 3
        seen.append(["write" if writes else "read", str(path)])
    elif event in ("sqlite3.connect", "os.mkdir"):
        seen.append(["write", str(args[0])])
    elif event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        seen.append(["network", event])

sys.addaudithook(watch)
from plan_site_cases import known, maker, plan
from vibesynergy.plan_site import view

maker()
opened = len(seen)
found = view.of(plan(known("run", "10k")), "en")
print(json.dumps({"weeks": len(found.weeks), "open": seen[:opened], "make": seen[opened:]}))
"""


def test_it_opens_and_makes_a_plan_with_only_a_temporary_folder(tmp_path) -> None:
    trap, temp = tmp_path / "trap", tmp_path / "temp"
    trap.mkdir()
    temp.mkdir()
    (trap / "config.toml").write_text("this is no TOML: it may not be read")
    env = {
        "PATH": os.environ["PATH"],
        "PYTHONPATH": str(TESTS),
        "PYTHONDONTWRITEBYTECODE": "1",
        "HOME": "/dev/null/home",
        "TMPDIR": str(temp),
        "VIBESYNERGY_CONFIG": str(trap / "config.toml"),
        "VIBESYNERGY_DATA_DIR": str(trap / "data"),
    }
    done = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        env=env,
        cwd=temp,
        capture_output=True,
        text=True,
        timeout=180,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    found = json.loads(done.stdout.splitlines()[-1])
    assert found["weeks"] >= 8
    every = [*found["open"], *found["make"]]
    assert not [path for how, path in every if how == "network" or str(trap) in path]
    written = {path for how, path in found["open"] if how == "write"}
    assert written and all(path.startswith((str(temp), ":memory:")) for path in written)
    assert {path for how, path in found["make"] if how == "write"} == {":memory:"}
    assert not list(temp.iterdir())
    # The knowledge base comes from where the package has it, and no other document is read.
    docs = {path for _how, path in every if path.endswith(".md")}
    assert docs and all(Path(path).is_relative_to(str(kb_seeds.seed_root())) for path in docs)
