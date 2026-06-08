"""
一键测试：视频分析各模块 + main_agent 本地机制 + LLM 连通性。
运行: python test_all.py
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

PASS, FAIL = [], []


def check(name: str, fn):
    try:
        fn()
        PASS.append(name)
        print(f"  PASS  {name}")
    except Exception as e:
        FAIL.append((name, str(e)))
        print(f"  FAIL  {name}: {e}")
        traceback.print_exc()


# ── 视频分析模块 ──────────────────────────────────────────
def test_relevance():
    from relevance import check_relevance, split_items
    ok, _ = check_relevance("梵玢祛痘精华液", "梵玢祛痘精华液 #痘痘肌")
    assert ok
    bad, reason = check_relevance("梵玢祛痘精华液", "梵玢眉毛增长液")
    assert not bad and "其他产品线" in reason
    kept, removed = split_items("梵玢祛痘精华液", [
        {"title": "梵玢祛痘精华液好用"},
        {"title": "梵玢眉毛增长液"},
    ])
    assert len(kept) == 1 and len(removed) == 1


def test_filter():
    from module_filter import run_filter
    from config import job_dir, RAW_FILE
    work = job_dir("梵玢祛痘精华液")
    assert (work / RAW_FILE).exists(), "需先 seed 00_raw.json"
    r = run_filter("梵玢祛痘精华液", out_dir=work)
    assert r["kept_count"] == 22 and r["removed_count"] == 100


def test_report():
    from module_report import run_report
    r = run_report("梵玢祛痘精华液")
    assert Path(r["report_file"]).exists() and r["kept_count"] == 22


def test_compare_input():
    from module_compare_input import run_compare_input
    r = run_compare_input("梵玢祛痘精华液", "祛痘精华液")
    p = Path(r["compare_input_file"])
    data = json.loads(p.read_text(encoding="utf-8"))
    assert data["summary_a"]["stats"]["count"] == 22
    assert data["summary_b"]["stats"]["count"] == 247


def test_compare_agent():
    from module_compare_agent import run_compare_agent
    inp = ROOT / "output" / "梵玢祛痘精华液_vs_祛痘精华液" / "compare_input.json"
    if not inp.exists():
        inp = ROOT / "output" / "test_run" / "compare_input.json"
    r = run_compare_agent(inp)
    assert Path(r["compare_report_file"]).exists()


def test_run_pipeline():
    from run_pipeline import run
    r = run(["梵玢祛痘精华液", "祛痘精华液"], skip_search=True, job_id="auto_test")
    assert r["status"] == "ok" and len(r["reports"]) == 2
    assert Path(r["compare_report"]).exists()


def test_web_handlers():
    from web_handlers import handle_analyze_request, handle_status
    r = handle_analyze_request({
        "keywords": ["梵玢祛痘精华液", "祛痘精华液"],
        "skip_search": True,
        "job_id": "handler_test",
    })
    assert r["status"] == "ok"
    st = handle_status(r["job_dir"])
    assert "对比分析报告.xlsx" in st["files"]


# ── main_agent 本地机制 ───────────────────────────────────
def test_agent_base_tools():
    import main_agent as ag
    p = ag.safe_path("test_tmp.txt")
    assert p.name == "test_tmp.txt"
    try:
        ag.safe_path("/etc/passwd")
        raise AssertionError("应拒绝越界路径")
    except ValueError:
        pass
    out = ag.run_write("test_tmp.txt", "hello agent")
    assert "Wrote" in out
    assert ag.run_read("test_tmp.txt") == "hello agent"
    assert ag.run_edit("test_tmp.txt", "hello", "hi") == "Edited test_tmp.txt"
    assert ag.run_read("test_tmp.txt") == "hi agent"
    Path("test_tmp.txt").unlink(missing_ok=True)


def test_agent_todos():
    import main_agent as ag
    ag.TODO.items = []
    out = ag.TODO.update([
        {"content": "a", "status": "in_progress", "activeForm": "doing a"},
        {"content": "b", "status": "pending", "activeForm": "doing b"},
    ])
    assert "[>]" in out and ag.TODO.has_open_items()
    ag.TODO.update([
        {"content": "a", "status": "completed", "activeForm": "doing a"},
        {"content": "b", "status": "completed", "activeForm": "doing b"},
    ])
    assert not ag.TODO.has_open_items()


def test_agent_tasks():
    import main_agent as ag
    created = json.loads(ag.TASK_MGR.create("测试任务", "desc"))
    tid = created["id"]
    assert "测试任务" in ag.TASK_MGR.list_all()
    ag.TASK_MGR.claim(tid, "tester")
    ag.TASK_MGR.update(tid, status="completed")
    assert f"#{tid}" in ag.TASK_MGR.list_all()


def test_agent_messaging():
    import main_agent as ag
    ag.BUS.send("lead", "lead", "ping test")
    msgs = ag.BUS.read_inbox("lead")
    assert any("ping test" in m.get("content", "") for m in msgs)


def test_agent_background():
    import main_agent as ag
    import time
    tid = ag.BG.run("echo bg_ok", timeout=10).split()[-1]
    for _ in range(20):
        if ag.BG.tasks.get(tid, {}).get("status") == "completed":
            break
        time.sleep(0.3)
    assert "bg_ok" in ag.BG.check(tid)


def test_agent_compression():
    import main_agent as ag
    msgs = [
        {"role": "user", "content": [{"type": "tool_result", "content": "x" * 200}]},
        {"role": "user", "content": [{"type": "tool_result", "content": "y" * 200}]},
        {"role": "user", "content": [{"type": "tool_result", "content": "z" * 200}]},
        {"role": "user", "content": [{"type": "tool_result", "content": "keep" * 10}]},
    ]
    ag.microcompact(msgs)
    cleared = sum(1 for m in msgs for p in (m["content"] if isinstance(m["content"], list) else [])
                  if isinstance(p, dict) and p.get("content") == "[cleared]")
    assert cleared >= 1
    assert ag.estimate_tokens(msgs) > 0


def test_agent_tool_dispatch():
    import main_agent as ag
    assert "No todos" in ag.TOOL_HANDLERS["TodoWrite"](items=[])
    assert ag.TOOL_HANDLERS["task_list"]() == "No tasks." or "#" in ag.TOOL_HANDLERS["task_list"]()


def test_llm_connectivity():
    import main_agent as ag
    resp = ag.client.messages.create(
        model=ag.MODEL,
        messages=[{"role": "user", "content": "回复 OK 两个字母"}],
        max_tokens=20,
    )
    text = "".join(b.text for b in resp.content if hasattr(b, "text"))
    assert text.strip(), f"LLM 返回空: {resp}"


def main():
    print("=" * 50)
    print("视频数据分析工具 - 全量测试")
    print("=" * 50)

    tests = [
        ("relevance 过滤规则", test_relevance),
        ("module_filter", test_filter),
        ("module_report", test_report),
        ("module_compare_input", test_compare_input),
        ("module_compare_agent", test_compare_agent),
        ("run_pipeline", test_run_pipeline),
        ("web_handlers", test_web_handlers),
        ("main_agent 基础工具", test_agent_base_tools),
        ("main_agent TodoWrite", test_agent_todos),
        ("main_agent TaskManager", test_agent_tasks),
        ("main_agent MessageBus", test_agent_messaging),
        ("main_agent BackgroundManager", test_agent_background),
        ("main_agent 压缩机制", test_agent_compression),
        ("main_agent 工具分发", test_agent_tool_dispatch),
        ("main_agent LLM 连通性", test_llm_connectivity),
    ]

    for name, fn in tests:
        check(name, fn)

    print("=" * 50)
    print(f"通过: {len(PASS)}/{len(tests)}  失败: {len(FAIL)}")
    if FAIL:
        print("\n失败项:")
        for n, e in FAIL:
            print(f"  - {n}: {e}")
        sys.exit(1)
    print("全部通过!")
    sys.exit(0)


if __name__ == "__main__":
    main()
