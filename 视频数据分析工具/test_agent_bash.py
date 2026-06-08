"""验证 main_agent 通过 bash 驱动视频分析流水线。"""
import json
from pathlib import Path

import main_agent as ag

runner = Path("_agent_run_once.py")
runner.write_text(
    'import json\nfrom web_handlers import handle_analyze_request\n'
    'r = handle_analyze_request({"keywords":["梵玢祛痘精华液","祛痘精华液"],'
    '"skip_search":True,"job_id":"agent_bash_test"})\n'
    'print("JSON_RESULT:" + json.dumps(r, ensure_ascii=False))\n',
    encoding="utf-8",
)
out = ag.run_bash("python _agent_run_once.py")
line = next(l for l in out.splitlines() if l.startswith("JSON_RESULT:"))
r = json.loads(line.split("JSON_RESULT:", 1)[1])
runner.unlink(missing_ok=True)
assert r["status"] == "ok" and len(r["reports"]) == 2
print("agent bash 驱动流水线: PASS")
print("compare_report:", r["compare_report"])
