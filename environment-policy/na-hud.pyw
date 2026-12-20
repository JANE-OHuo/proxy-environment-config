import os
from pathlib import Path
import sys


root = Path(__file__).resolve().parent
os.environ["CLASH_ENV_AGENT"] = str(root)
sys.path.insert(0, str(root / "src"))
from agent.hud import launch
from agent.obs.store import MonitorReader

reader = MonitorReader()
launch(reader, reader, alpha=0.98, detailed=True)
