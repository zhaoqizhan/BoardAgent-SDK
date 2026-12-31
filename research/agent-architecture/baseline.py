"""Offline replay against a clean archive of BoardAgent 368f53f."""
import json
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

with tempfile.TemporaryDirectory() as tmp:
    archive = Path(tmp) / "baseline.zip"
    subprocess.run(["git", "archive", "--format=zip", "-o", str(archive),
                    "368f53fcb15e83bd4925f31c2bb949f4b39656ae21a091b2ca42d7e759dfbfad",
                    "boardagent"], check=True)
    with zipfile.ZipFile(archive) as z:
        z.extractall(tmp)
    sys.path.insert(0, tmp)
    from boardagent import orchestrator as o

    for scenario in ("discuss", "observe", "exhaust"):
        n = {"discuss": 0, "observe": 1, "exhaust": 4}[scenario]
        app = Mock(board="fixture")
        app.providers.selection.return_value = ("cloud", {"model": "scripted"})
        spy = Mock(return_value=("PASS", "fixture42"))
        tools = {str(i): o.Tool(str(i), spy) for i in range(6)}
        replies = [json.dumps(dict(tools=[str(i)])) for i in range(n)] + ['{"answer":"reply"}']
        with patch.object(o, "discover", return_value=tools), patch.object(o, "complete", side_effect=replies) as model:
            r = o.run(app, dict(goal="synthetic", revision="test"), Event(), Mock())
        if n:
            assert "fixture42" in str(model.call_args_list[1])
        assert spy.call_count == n
        assert r["verdict"] == ("BLOCKED" if n == 0 else "PASS")
        assert (r["metrics"].get("analysis") == "reply") == (n < 4)
        print(scenario, r["verdict"], "model", model.call_count, "tools", spy.call_count,
              "model_reply", r["metrics"].get("analysis") == "reply")
