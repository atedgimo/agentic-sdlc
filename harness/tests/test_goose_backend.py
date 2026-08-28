"""Step 15: arm B — recovering Goose's real tool calls from `--output-format stream-json`.

The NDJSON shapes below are the ones goose 1.48.0 actually emits (captured from a live run against a stub MCP server),
including the `<extension>__<tool>` namespacing and the trailing `complete` line with token counts.
"""

from __future__ import annotations

import subprocess
from types import SimpleNamespace

import pytest
from asdlc_orchestrator import gates
from asdlc_orchestrator.a2a import history_to_events, summarize

from backends import goose
from events import build_task


def line(*parts: str) -> str:
    return "\n".join(parts)


REQ = ('{"type":"message","message":{"id":"c1","role":"assistant","content":[{"type":"toolRequest","id":"call_1",'
       '"toolCall":{"status":"success","value":{"name":"toolserver__write_file","arguments":{"path":"tasks/t1/calc.py",'
       '"content":"def multiply(a, b):\\n    return a * b\\n"}}}}]}}')
RESP = ('{"type":"message","message":{"id":"m1","role":"user","content":[{"type":"toolResponse","id":"call_1",'
        '"toolResult":{"status":"success","value":{"content":[{"type":"text","text":"{\\"path\\": \\"tasks/t1/calc.py\\", '
        '\\"created\\": false, \\"lines_added\\": 3, \\"lines_removed\\": 0}"}],"isError":false}}}]}}')
PYTEST_REQ = ('{"type":"message","message":{"id":"c2","role":"assistant","content":[{"type":"toolRequest","id":"call_2",'
              '"toolCall":{"status":"success","value":{"name":"toolserver__run_pytest","arguments":{"path":"tasks/t1"}}}}]}}')
PYTEST_RESP = ('{"type":"message","message":{"id":"m2","role":"user","content":[{"type":"toolResponse","id":"call_2",'
               '"toolResult":{"status":"success","value":{"content":[{"type":"text","text":"{\\"passed\\": true, '
               '\\"summary\\": \\"5 passed in 0.02s\\", \\"output_tail\\": \\"\\"}"}],"isError":false}}}]}}')
COMMIT_REQ = ('{"type":"message","message":{"id":"c3","role":"assistant","content":[{"type":"toolRequest","id":"call_3",'
              '"toolCall":{"status":"success","value":{"name":"toolserver__git_commit","arguments":{"message":"feat: multiply",'
              '"path":"tasks/t1"}}}}]}}')
COMMIT_RESP = ('{"type":"message","message":{"id":"m3","role":"user","content":[{"type":"toolResponse","id":"call_3",'
               '"toolResult":{"status":"success","value":{"content":[{"type":"text","text":"{\\"commit\\": \\"abc1234\\", '
               '\\"files\\": [\\"calc.py\\"]}"}],"isError":false}}}]}}')
FINAL = '{"type":"message","message":{"id":"c4","role":"assistant","content":[{"type":"text","text":"Added multiply and committed."}]}}'
COMPLETE = '{"type":"complete","total_tokens":2580,"input_tokens":2468,"output_tokens":112}'
FULL = line(REQ, RESP, PYTEST_REQ, PYTEST_RESP, COMMIT_REQ, COMMIT_RESP, FINAL, COMPLETE)


def test_stream_json_yields_the_real_tool_calls_without_the_extension_prefix() -> None:
    parsed = goose.parse_stream(FULL)
    assert [c[0] for c in parsed["tool_calls"]] == ["write_file", "run_pytest", "git_commit"]
    assert parsed["tool_calls"][0][1]["path"] == "tasks/t1/calc.py"
    assert parsed["usage"] == {"input": 2468, "output": 112, "total": 2580}
    assert parsed["final_text"] == "Added multiply and committed."


def test_recovered_calls_read_back_through_the_orchestrators_gate() -> None:
    parsed = goose.parse_stream(FULL)
    events = history_to_events(build_task(parsed["tool_calls"], parsed["final_text"], usage=parsed["usage"]))
    summary = summarize(events)
    assert summary["writes"] == ["tasks/t1/calc.py"] and summary["commits"] == ["abc1234"]
    assert gates.last_pytest(events)["response"]["passed"] is True     # MCP content unwrapped by the orchestrator
    assert gates.coder_evidence(events, "done").passed
    assert gates.coder_scope(events, "done", {"project": "tasks/t1", "files_allowed": ["calc.py"]}).passed


def test_noise_lines_and_partial_streams_do_not_break_parsing() -> None:
    parsed = goose.parse_stream(line("starting goose...", REQ, "not json", RESP, COMPLETE))
    assert [c[0] for c in parsed["tool_calls"]] == ["write_file"]
    assert goose.parse_stream("")["tool_calls"] == []


def test_config_allowlists_our_five_tools_and_silences_gooses_own(tmp_path, monkeypatch) -> None:
    monkeypatch.setenv("VERTEXAI_PROJECT", "asdlc-test-project")
    cfg = goose.config("http://toolserver:3000/mcp")
    ext = cfg["extensions"]["toolserver"]
    assert ext["type"] == "streamable_http" and ext["available_tools"] == goose.TOOLS
    assert cfg["GOOSE_MODE"] == "auto"                                   # the gate is the check, not a tool prompt
    assert cfg["GCP_PROJECT_ID"] and cfg["GCP_LOCATION"]                 # goose's Vertex keys, not litellm's VERTEXAI_*
    assert all(cfg["extensions"][name]["enabled"] is False for name in goose.PLATFORM_EXTENSIONS)
    path = goose.write_config(str(tmp_path), "http://toolserver:3000/mcp")
    assert path.exists() and "streamable_http" in path.read_text()


def test_a_toolless_run_is_an_error_not_a_zero_score(monkeypatch) -> None:
    """Goose exits 0 when its MCP server is missing. Reporting that as 'the harness did nothing' would be a lie."""
    monkeypatch.setattr(goose, "probe_mcp", lambda *a, **k: None)
    monkeypatch.setenv("GOOSE_HOME", "/tmp/goose-test-home")
    with pytest.raises(RuntimeError, match="no tool call"):
        goose.run("Project directory: tasks/t1\nDo it.", "/tmp", "tasks/t1",
                  runner=lambda: SimpleNamespace(stdout='{"type":"complete","total_tokens":10}', returncode=0, stderr=""))


def test_run_returns_calls_ready_for_the_task_builder(monkeypatch) -> None:
    monkeypatch.setattr(goose, "probe_mcp", lambda *a, **k: None)
    monkeypatch.setenv("GOOSE_HOME", "/tmp/goose-test-home")
    out = goose.run("Project directory: tasks/t1\nDo it.", "/tmp", "tasks/t1",
                    runner=lambda: SimpleNamespace(stdout=FULL, returncode=0, stderr=""))
    assert out["steps"] == 3 and out["exit_status"] == "completed"
    assert gates.coder_evidence(history_to_events(build_task(out["tool_calls"], out["final_text"], usage=out["usage"])), "x").passed


def test_a_timeout_still_reports_whatever_the_stream_showed(monkeypatch) -> None:
    monkeypatch.setattr(goose, "probe_mcp", lambda *a, **k: None)
    monkeypatch.setenv("GOOSE_HOME", "/tmp/goose-test-home")

    def timeout():
        raise subprocess.TimeoutExpired(cmd="goose", timeout=1, output=FULL)

    out = goose.run("Project directory: tasks/t1\nDo it.", "/tmp", "tasks/t1", runner=timeout)
    assert out["exit_status"] == "exit 124" and out["steps"] == 3
