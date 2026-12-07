"""Record the G4's screen over the bridge: full frames as fast as the daemon answers, until the stop file exists."""
import base64, os, sys, time
sys.path.insert(0, '/Users/pitforster/Documents/Dev/AppleBridge_Working')
from mcp import tools
out = sys.argv[1]; os.makedirs(out, exist_ok=True)
stop = os.path.join(out, "STOP")
n = 0
while not os.path.exists(stop):
    r = tools.mac_screenshot()
    k = [k for k, v in r.items() if isinstance(v, str) and len(v) > 1000]
    if r.get("success") and k:
        open(os.path.join(out, f"f{n:05d}_{time.time():.2f}.png"), "wb").write(base64.b64decode(r[k[0]]))
        n += 1
    else:
        time.sleep(0.5)
print("frames", n)