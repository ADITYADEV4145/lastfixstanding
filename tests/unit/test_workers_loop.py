"""The built-in agent against a scripted endpoint. No model is asked."""

from __future__ import annotations

import json
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

import httpx
import pytest
from forkcast.contracts.interfaces import AgentTask
from forkcast.contracts.models import AgentRun, SandboxRef
from forkcast.lifecycle import LocalLifecycle
from forkcast.workers.loop import ADAPTER, LoopCodingAgent
from test_workers import a_task
from test_workers_chat import Endpoint, openai_calls, openai_text

TESTS = "import pathlib, sys\nsys.exit('atomic' not in pathlib.Path('app/main.py').read_text())\n"
SHOP = "def buy():\n    return 'racy'\n"


async def a_shop(tmp_path: Path) -> tuple[LocalLifecycle, SandboxRef, Path]:
    lifecycle = LocalLifecycle(tmp_path / "boxes")
    ref = await lifecycle.create(name="box", experiment_id="exp_1", labels=[])
    home = Path(ref.workdir) / "demo/lastdrop"
    for name, text in {
        "app/main.py": SHOP,
        "app/authoriser_client.py": "URL = 'x'\n",
        "check.py": TESTS,
        ".venv/lib/thing.py": "hidden\n",
    }.items():
        (home / name).parent.mkdir(parents=True, exist_ok=True)
        (home / name).write_text(text)
    return lifecycle, ref, home


async def work(
    tmp_path: Path,
    end: Endpoint,
    *,
    requests: int = 8,
    task: AgentTask | None = None,
    **options: Any,
) -> tuple[AgentRun, Path, list[str]]:
    lifecycle, ref, home = await a_shop(tmp_path)
    lines: list[str] = []

    async def on_log(line: str) -> None:
        lines.append(line)

    agent = LoopCodingAgent(
        end.model(**options),
        lifecycle,
        requests=requests,
        test_command=(sys.executable, "check.py"),
    )
    run = await agent.implement(ref, task or await a_task(tmp_path), on_log)
    return run, home, lines


def told(end: Endpoint, turn: int) -> str:
    return json.dumps(end.bodies[turn]["messages"])


async def test_a_change_is_made_tested_and_reported(tmp_path: Path) -> None:
    end = Endpoint(
        openai_calls(
            ("edit_file", {"path": "app/main.py", "old": "'racy'", "new": "'atomic'"}),
            ("write_file", {"path": "app/locks.py", "content": "LOCK = 1\n"}),
        ),
        openai_calls(("finish", {"summary": "Took the stock in one step."})),
    )
    run, home, lines = await work(tmp_path, end)
    assert (run.adapter, run.exit_code, run.timed_out) == (ADAPTER, 0, False)
    assert run.model == "served/model" and "one step" in run.notes
    assert (run.usage.input_tokens, run.usage.output_tokens) == (200, 20)
    assert (home / "app/main.py").read_text() == SHOP.replace("racy", "atomic")
    assert (home / "app/locks.py").read_text() == "LOCK = 1\n"
    first = told(end, 0)
    assert "return 'racy'" in first and "hidden" not in first
    assert "app/authoriser_client.py" in first
    assert "The tests passed." in told(end, 1) and "answers left" in told(end, 1)
    assert any("edit_file app/main.py" in line for line in lines)


@pytest.mark.parametrize(
    ("name", "given", "why"),
    [
        ("write_file", {"path": "app/authoriser_client.py", "content": ""}, "may not be changed"),
        ("write_file", {"path": "app/Authoriser_Client.py", "content": ""}, "may not be changed"),
        ("write_file", {"path": "check.py", "content": ""}, "may not be changed"),
        ("write_file", {"path": "../../outside.py", "content": ""}, "unsafe path"),
        ("write_file", {"path": "/etc/passwd", "content": ""}, "unsafe path"),
        ("read_file", {"path": ".venv/lib/thing.py"}, "not part of"),
        ("read_file", {"path": "app/none.py"}, "does not exist"),
        ("edit_file", {"path": "app/main.py", "old": "", "new": "x"}, "appears 0 times"),
        ("edit_file", {"path": "app/main.py", "old": "absent", "new": ""}, "appears 0 times"),
        ("edit_file", {"path": "app/main.py"}, "old, new is missing"),
        ("run_shell", {"command": "id"}, "no tool called"),
        ("finish", {"summary": "nothing to do"}, "Not finished"),
    ],
)
async def test_what_the_tools_refuse(
    tmp_path: Path, name: str, given: dict[str, str], why: str
) -> None:
    end = Endpoint(openai_calls((name, given)))
    run, home, _ = await work(tmp_path, end, requests=2)
    assert why in told(end, 1)
    assert run.exit_code == 1 and "All 2 requests" in run.notes
    assert (home / "app/main.py").read_text() == SHOP
    assert (home / "check.py").read_text() == TESTS


async def test_a_working_change_survives_the_end_of_the_requests(tmp_path: Path) -> None:
    good = {"path": "app/main.py", "content": "atomic = True\n"}
    end = Endpoint(openai_calls(("write_file", good)), openai_calls(("list_files", {})))
    run, _, _ = await work(tmp_path, end, requests=3)
    assert run.exit_code == 0 and "3 of 3 requests used" in run.notes
    bad = {"path": "app/main.py", "content": "broken = True\n"}
    end = Endpoint(openai_calls(("write_file", bad)))
    run, _, _ = await work(tmp_path / "second", end, requests=3)
    assert run.exit_code == 1 and "tests did not pass" in run.notes


async def test_text_alone_is_nudged_and_then_given_up(tmp_path: Path) -> None:
    end = Endpoint(openai_text("I would use a lock."))
    run, _, _ = await work(tmp_path, end)
    assert run.exit_code == 1 and len(end.requests) == 3
    assert "without using a tool" in run.notes


async def test_the_time_limit_ends_with_a_report(tmp_path: Path) -> None:
    task = replace(await a_task(tmp_path), timeout_s=1)
    run, _, _ = await work(tmp_path, Endpoint(openai_text()), task=task)
    assert run.timed_out and run.exit_code is None and run.log_tail


async def test_a_refused_model_is_a_failed_run_with_a_reason(tmp_path: Path) -> None:
    end = Endpoint(httpx.Response(402, json={"error": {"message": "sk-" + "a" * 30}}))
    run, _, lines = await work(tmp_path, end)
    assert run.exit_code == 1 and "no credit left" in run.notes
    assert "sk-aaa" not in run.model_dump_json() + "".join(lines)
