"""Compare unchanged default-profile behavior against the initial public snapshot."""
from pathlib import Path
import json
import subprocess
import sys

CODE = r"""
from cocktail.model import Config
from cocktail.engine import Engine
from cocktail.normalized import Normalized
from cocktail.mobile import Mobile
from cocktail.connected import Reserved
import json
results=[]
for profile,cls in (("bl",Engine),("b0",Engine),("bl",Normalized),("b0",Normalized),("b0",Mobile),("b0",Reserved)):
    cfg=Config(profile=profile,guests=8,robots=2,steps=80,dt=.5,drink_time=10,capacity=2,observation="global",kitchen_width=2,kitchen_height=3)
    e=cls(cfg) if cls is Engine else cls(cfg,"gric")
    try:
        for _ in range(cfg.steps):e.step()
        m=e.metrics()
        for k in ("kitchen_count","kitchen_layout"):m.pop(k,None)
        s=e.state()
        results.append({"metrics":m,"events":e.events,"robots":s["robots"],"sites":s["sites"],"kitchen":s["kitchen"]})
    finally:e.close()
print(json.dumps(results,sort_keys=True))
"""
def run(path):
    return json.loads(subprocess.check_output([sys.executable,"-c",CODE],cwd=path,text=True))
if __name__=="__main__":
    assert run(Path(sys.argv[1]))==run(Path(__file__).resolve().parents[1]),"reference behavior changed"
    print("Reference behavior matches all six cases.")
