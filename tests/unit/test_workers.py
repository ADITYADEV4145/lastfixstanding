from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

import pytest
from forkcast.contracts import models as m
from forkcast.contracts.interfaces import AgentTask
from forkcast.workers.adapters import ADAPTERS, CliOptions, Invocation
from forkcast.workers.agent import CliCodingAgent, coding_prompt
from forkcast.workers.process import run_process
from test_orchestrator_support import APP, FakeLifecycle, FakePlanModel, Lab, plan_json

CODING = Invocation(
    options=CliOptions(model="some-model", base_url="http://gateway.test"),
    editable=("app/**",),
    test_command=("python", "-m", "pytest", "-q"),
    max_usd=0.5,
)

FAKE_AGENT = f"""#!{sys.executable}
# A stand-in for a coding CLI. It calls no model.
import json, os, pathlib, sys, time
prompt = sys.stdin.read()
mode = os.environ.get("FAKE_CLI_MODE")
pathlib.Path("prompt.txt").write_text(prompt)
pathlib.Path("argv.json").write_text(json.dumps(sys.argv[1:]))
if mode == "hang":
    time.sleep(60)
if mode == "garbage":
    print("no json here")
    sys.exit(0)
if mode == "huge":
    print("x" * 5_000_000)
    sys.exit(0)
pathlib.Path("app/main.py").write_text("# atomic\\n")
print("Authorization: Bearer hunter2", file=sys.stderr)
print(json.dumps({{
    "type": "result", "subtype": "success", "is_error": False,
    "result": "All tests pass, trust me. sk-" + "b" * 30,
    "total_cost_usd": 0.01,
    "modelUsage": {{"fake-model": {{"inputTokens": 5, "cacheReadInputTokens": 7,
                                  "outputTokens": 3}}}},
}}))
"""


def executable(tmp_path: Path) -> str:
    path = tmp_path / "fake-agent"
    path.write_text(FAKE_AGENT)
    path.chmod(0o755)
    return str(path)


async def a_task(tmp_path: Path, **budget: Any) -> AgentTask:
    lab = Lab(tmp_path / "plan", plan_model=FakePlanModel(plan_json()))
    spec = (await lab.planned(**budget)).spec
    return AgentTask(spec, spec.hypotheses[0], timeout_s=10)


async def a_box(tmp_path: Path) -> tuple[FakeLifecycle, m.SandboxRef]:
    lifecycle = FakeLifecycle(tmp_path / "boxes")
    ref = await lifecycle.create(name="box", experiment_id="exp_1", labels=[])
    (Path(ref.workdir) / APP).mkdir(parents=True)
    return lifecycle, ref


async def test_the_cli_runs_in_the_sandbox_and_is_reported_plainly(tmp_path: Path) -> None:
    lifecycle, ref = await a_box(tmp_path)
    task = await a_task(tmp_path, max_model_usd=0.9)
    lines: list[str] = []

    async def on_log(line: str) -> None:
        lines.append(line)

    agent = CliCodingAgent("claude-code", lifecycle, CliOptions(executable=executable(tmp_path)))
    run = await agent.implement(ref, task, on_log)
    assert (run.exit_code, run.timed_out, run.model) == (0, False, "fake-model")
    assert run.usage == m.AgentUsage(input_tokens=12, output_tokens=3, cost_usd=0.01)
    assert "trust me" in run.notes
    dumped = run.model_dump_json()
    assert "hunter2" not in dumped and "sk-b" not in dumped
    assert len(lines) == 2

    home = Path(ref.workdir) / "demo/lastdrop"
    assert (home / "app/main.py").read_text() == "# atomic\n"
    argv = json.loads((home / "argv.json").read_text())
    assert argv[argv.index("--max-budget-usd") + 1] == "0.3000", "an equal share of the budget"
    assert "--dangerously-skip-permissions" not in argv
    prompt = (home / "prompt.txt").read_text()
    assert not any(task.hypothesis.title in a for a in argv), "the task travels on stdin only"
    assert task.hypothesis.approach in prompt


@pytest.mark.parametrize("mode", ["garbage", "huge"])
async def test_malformed_output_is_a_failed_run(tmp_path: Path, mode: str) -> None:
    lifecycle, ref = await a_box(tmp_path)
    options = CliOptions(executable=executable(tmp_path), env={"FAKE_CLI_MODE": mode})

    async def on_log(_: str) -> None:
        pass

    agent = CliCodingAgent("claude-code", lifecycle, options)
    run = await agent.implement(ref, await a_task(tmp_path), on_log)
    assert run.exit_code == 1
    assert run.model is None and run.usage == m.AgentUsage()
    assert len(run.log_tail) <= 20_000


async def test_cli_timeout(tmp_path: Path) -> None:
    lifecycle, ref = await a_box(tmp_path)
    task = await a_task(tmp_path)
    options = CliOptions(executable=executable(tmp_path), env={"FAKE_CLI_MODE": "hang"})

    async def on_log(_: str) -> None:
        pass

    agent = CliCodingAgent("claude-code", lifecycle, options)
    short = AgentTask(task.spec, task.hypothesis, timeout_s=0)
    run = await agent.implement(ref, short, on_log)
    assert run.timed_out and run.exit_code is None


async def test_the_prompt_holds_one_design_and_nothing_about_the_evaluator(tmp_path: Path) -> None:
    task = await a_task(tmp_path)
    prompt = coding_prompt(task, app_dir="demo/lastdrop", test_command=("pytest", "-q"))
    assert task.hypothesis.approach in prompt
    rival = task.spec.hypotheses[1]
    assert rival.title not in prompt and rival.approach not in prompt
    for hidden in ("held", task.spec.heldout_suite_digest, "flash-sale", "retry"):
        assert hidden not in prompt
    assert "only: app/**" in prompt and "not change: app/authoriser_client.py" in prompt
    assert "run: pytest -q" in prompt


async def test_unedited_paths_outside_the_app_are_refused(tmp_path: Path) -> None:
    lifecycle, ref = await a_box(tmp_path)
    task = await a_task(tmp_path)
    spec = task.spec.model_copy(update={"allowed_paths": ["evaluation/**"]})
    agent = CliCodingAgent("codex", lifecycle)

    async def on_log(_: str) -> None:
        pass

    with pytest.raises(ValueError, match="allowed path"):
        await agent.implement(ref, AgentTask(spec, task.hypothesis, 5), on_log)


def test_claude_command() -> None:
    spec = ADAPTERS["claude-code"]
    argv = spec.command(CODING)
    assert argv[:3] == ["claude", "--print", "--bare"]
    assert argv[argv.index("--permission-mode") + 1] == "dontAsk"
    assert argv[argv.index("--tools") + 1] == "Bash,Read,Edit,Write"
    start = argv.index("--allowedTools") + 1
    assert argv[start : start + 4] == [
        "Read",
        "Edit(app/**)",
        "Bash(python -m pytest -q)",
        "Bash(python -m pytest -q *)",
    ]
    assert spec.environment(CODING.options)["ANTHROPIC_BASE_URL"] == "http://gateway.test"


def test_codex_command() -> None:
    argv = ADAPTERS["codex"].command(CODING)
    assert argv[:3] == ["codex", "exec", "--json"] and argv[-1] == "-"
    assert argv[argv.index("--sandbox") + 1] == "workspace-write"
    assert 'openai_base_url="http://gateway.test"' in argv
    open_host = CliOptions(sandbox="danger-full-access")
    argv = ADAPTERS["codex"].command(Invocation(options=open_host, editable=("app/**",)))
    assert argv[argv.index("--sandbox") + 1] == "danger-full-access"
    planning = ADAPTERS["codex"].command(Invocation(options=open_host))
    assert planning[planning.index("--sandbox") + 1] == "read-only"


def test_gemini_command() -> None:
    spec = ADAPTERS["gemini-cli"]
    argv = spec.command(CODING)
    assert argv[argv.index("--approval-mode") + 1] == "yolo"
    planning = spec.command(Invocation(options=CliOptions()))
    assert planning[planning.index("--approval-mode") + 1] == "default"
    assert spec.environment(CODING.options)["GOOGLE_GEMINI_BASE_URL"] == "http://gateway.test"


def lines(*events: dict[str, Any]) -> bytes:
    return "\n".join(json.dumps(e) for e in events).encode()


def test_codex_output() -> None:
    parse = ADAPTERS["codex"].parse
    done = parse(
        lines(
            {"type": "thread.started", "thread_id": "t"},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "first"}},
            {"type": "item.completed", "item": {"type": "agent_message", "text": "last"}},
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 10, "cached_input_tokens": 4, "output_tokens": 2},
            },
        )
    )
    assert (done.text, done.error, done.model) == ("last", None, None)
    assert done.usage == m.AgentUsage(input_tokens=10, output_tokens=2)
    failed = parse(lines({"type": "turn.failed", "error": {"message": "no credit"}}))
    assert failed.error == "no credit"
    assert parse(b"").error


def test_gemini_output() -> None:
    parse = ADAPTERS["gemini-cli"].parse
    tokens = {"prompt": 7, "candidates": 2, "thoughts": 3, "total": 12}
    done = parse(lines({"response": "ok", "stats": {"models": {"g": {"tokens": tokens}}}}))
    assert (done.text, done.error, done.model) == ("ok", None, "g")
    assert done.usage == m.AgentUsage(input_tokens=7, output_tokens=5)
    assert parse(lines({"error": {"message": "quota"}})).error == "quota"
    assert parse(b"[1, 2]").error


def test_claude_output_reports_only_what_is_there() -> None:
    parse = ADAPTERS["claude-code"].parse
    bare = parse(lines({"type": "result", "subtype": "success", "result": "ok"}))
    assert (bare.text, bare.error, bare.model) == ("ok", None, None)
    assert bare.usage == m.AgentUsage()
    assert parse(lines({"type": "result", "subtype": "error_max_turns"})).error == "error_max_turns"
    signed_out = {
        "type": "result",
        "subtype": "success",
        "is_error": True,
        "result": "Not signed in",
    }
    assert parse(lines(signed_out)).error == "Not signed in"
    odd = {"type": "result", "result": 3, "modelUsage": {"x": 3}, "total_cost_usd": True}
    assert parse(lines(odd)).usage == m.AgentUsage()


async def test_a_cancelled_process_takes_its_children_with_it(tmp_path: Path) -> None:
    marker = tmp_path / "pid"
    script = (
        "import subprocess, sys, time\n"
        "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
        f"open({str(marker)!r}, 'w').write(str(child.pid))\n"
        "time.sleep(60)\n"
    )
    running = asyncio.create_task(
        run_process([sys.executable, "-c", script], cwd=tmp_path, env={}, timeout_s=30)
    )
    async with asyncio.timeout(10):
        while not marker.exists() or not marker.read_text():  # noqa: ASYNC110
            await asyncio.sleep(0.01)
    running.cancel()
    with pytest.raises(asyncio.CancelledError):
        await running
    child = int(marker.read_text())
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline and _runs(child):  # noqa: ASYNC110
        await asyncio.sleep(0.01)
    assert not _runs(child)


def _runs(pid: int) -> bool:
    try:
        os.kill(pid, 0)
        return Path(f"/proc/{pid}/stat").read_text().split(")")[1].split()[0] != "Z"
    except (ProcessLookupError, FileNotFoundError):
        return False


async def test_output_is_capped_and_early_exit_is_tolerated(tmp_path: Path) -> None:
    flood = [sys.executable, "-c", "print('x' * 100_000)"]
    done = await run_process(flood, cwd=tmp_path, env={}, timeout_s=10, max_output_bytes=1_000)
    assert done.truncated and len(done.stdout) == 1_000
    deaf = [sys.executable, "-c", "pass"]
    done = await run_process(deaf, cwd=tmp_path, env={}, stdin=b"x" * 5_000_000, timeout_s=10)
    assert done.exit_code == 0
