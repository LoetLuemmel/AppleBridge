#!/usr/bin/env python3
"""guest_boot.py — shepherd a guest from emulator launch to a clean, connected desktop, LOOKING before acting
(2026-10-01, operator: "nicht nur das Passwort tippen, sondern auch den Screenshot auswerten" — a blind Return had
dismissed a network warning instead of the AppleShare login).

Loop: read the guest's framebuffer (fb_export; over SSH for a guest on another Mac, APPLEBRIDGE_GUEST_SSH) and compare
it with pixel references of the dialogs a boot can show (host/refs/*.json — cut from real frames, machine-specific,
untracked):
  appleshare_login       -> bring the emulator to the front, type the password (APPLEBRIDGE_AFP_PASSWORD, local.env),
                            Return, then CHECK the dialog is gone (still there = password rejected -> stop, report)
  appletalk_interrupted  -> Return (a transient drop while the network helper takes the NIC)
  ip_conflict            -> do NOT dismiss: two machines use the guest's address; say it aloud, stop with an error
When the daemon answers on the control port (APPLEBRIDGE_CTRL_PORT) and no known dialog is up: check the expected volumes
(APPLEBRIDGE_EXPECT_VOLUMES, default "AppleShare"), then tidy the desktop for screen reading — hide the daemon console
(MONITOR:0), click the empty desktop (Finder front), Cmd-Option-W (close every Finder window).
Exit 0 ready, 1 a dialog needs a person, 2 timeout. stdlib only (the host's /usr/bin/python3)."""
import fcntl, json, os, socket, subprocess, sys, time
HERE = os.path.dirname(os.path.abspath(__file__)); sys.path.insert(0, HERE)
import fb_export, guest_remote

REFS = os.path.join(HERE, "refs")
PORT = int(os.environ.get("APPLEBRIDGE_CTRL_PORT", "9001"))
def local_env(key):
    v = os.environ.get(key)
    if v: return v
    try:
        for l in open(os.path.join(HERE, "local.env")):
            if l.strip().startswith(key + "="): return l.split("=", 1)[1].strip().strip('"')
    except OSError: pass
    return ""


# A guest without AppleShare (e.g. one in an isolated network) expects no volume, never types the password and cancels
# the login dialog (Cmd-.) if it still comes up. Site setting, not a default: APPLEBRIDGE_NO_APPLESHARE=1 for this run,
# or the guest's control port listed in APPLEBRIDGE_NO_APPLESHARE_PORTS (local.env, comma-separated).
NO_APPLESHARE = (local_env("APPLEBRIDGE_NO_APPLESHARE") == "1"
                 or str(PORT) in [x.strip() for x in local_env("APPLEBRIDGE_NO_APPLESHARE_PORTS").split(",") if x.strip()])
EXPECT = [v.strip() for v in os.environ.get("APPLEBRIDGE_EXPECT_VOLUMES", "" if NO_APPLESHARE else "AppleShare").split(",") if v.strip()]


def ctrl(cmd, timeout=15):
    try:
        with socket.create_connection(("127.0.0.1", PORT), timeout=5) as s:
            s.settimeout(timeout); s.sendall((cmd + "\n\n").encode()); b = b""
            while True:
                d = s.recv(65536)
                if not d: break
                b += d
        return b.decode("utf-8", "replace")
    except OSError as e:
        return f"STATUS:-1 {e}"


def frame():
    pid, _ = fb_export.check(); return fb_export.parse_dump(fb_export.request_dump(pid))


def dark_bits(f, rect):
    pal = f["palette"]; lum = [(pal[3 * i] + pal[3 * i + 1] + pal[3 * i + 2]) // 3 for i in range(256)]
    x0, y0, x1, y1 = rect; px, rb = f["pixels"], f["row_bytes"]
    return "".join("1" if lum[px[y * rb + x]] < 128 else "0" for y in range(y0, y1) for x in range(x0, x1))


def which_dialog(f):
    """the reference whose region matches best, if the match is near-exact: at most 5 % of the reference's INK differs.
    (Measured against the ink, not the region: a region is mostly background, and a 3 %-of-region rule let three
    quarters of the login dialog's text be missing — caught by tests/test_guest_boot.py.)"""
    best = None
    for fn in sorted(os.listdir(REFS)) if os.path.isdir(REFS) else []:
        if not fn.endswith(".json"): continue
        ref = json.load(open(os.path.join(REFS, fn))); got = dark_bits(f, ref["rect"])
        ink = max(1, ref["bits"].count("1"))
        diff = sum(1 for a, b in zip(got, ref["bits"]) if a != b) / ink
        if diff <= 0.05 and (best is None or diff < best[1]): best = (fn[:-5], diff)
    return best[0] if best else None


def keys(script_lines):
    args = sum((["-e", s] for s in script_lines), [])
    if guest_remote.active(): return guest_remote.run(["osascript"] + args).returncode
    return subprocess.run(["osascript"] + args, capture_output=True).returncode


FRONT = 'tell application "System Events" to set frontmost of (first process whose name is "BasiliskII") to true'


def say(msg):
    print(msg, flush=True)
    # one voice at a time, logged (say_locked.sh, 2026-10-24): the installed copy, else the repo's; neither -> plain lockf + say,
    # so a machine without the script still speaks instead of crashing the watcher (2026-10-25)
    sl = next((q for q in (os.path.expanduser("~/Library/Application Support/AppleBridge/say_locked.sh"),
                           os.path.join(os.path.dirname(os.path.abspath(__file__)), "say_locked.sh")) if os.path.exists(q)), None)
    cmd = [sl, os.path.basename(sys.argv[0]) + ":" + os.environ.get("APPLEBRIDGE_CTRL_PORT", "9001"), msg] if sl else ["/usr/bin/lockf", "-k", "/tmp/applebridge_say.lock", "say", "-v", "Anna", msg]
    try: subprocess.run(cmd, capture_output=True)
    except OSError: pass


def main(timeout=420):
    """One shepherd per guest at a time: start_stack, hang_watch and dialog_watch can all start this one, and two of
    them typing the AppleShare password into one dialog would type it twice (2026-12-11). The second WAITS for the
    first and then looks for itself (normally: READY at once), so its caller gets a real verdict; 3 = still busy."""
    lk = open(f"/tmp/applebridge_guest_boot_{PORT}.lock", "w")
    t0 = time.time(); said = False
    while True:
        try: fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB); break
        except OSError:
            if not said: print("another guest_boot is shepherding this guest - waiting for it", flush=True); said = True
            if time.time() - t0 > timeout: lk.close(); return 3
            time.sleep(1)
    try: return _main(max(30, timeout - (time.time() - t0)))
    finally: fcntl.flock(lk, fcntl.LOCK_UN); lk.close()


def _main(timeout):
    t0 = time.time(); typed = 0; last = None
    while time.time() - t0 < timeout:
        try: f = frame()
        except Exception as e:
            if last != "noframe": print(f"no frame yet ({e})", flush=True); last = "noframe"
            time.sleep(3); continue
        d = which_dialog(f)
        if d != last: print(f"{time.time() - t0:5.1f}s screen: {d or 'no known dialog'}", flush=True); last = d
        if d == "appleshare_login" and NO_APPLESHARE:
            if typed >= 2: say("Der AppleShare-Anmeldedialog lässt sich nicht abbrechen. Bitte auf dem Gast prüfen."); return 1
            keys([FRONT, "delay 0.6", 'tell application "System Events" to keystroke "." using command down']); typed += 1
            print(f"{time.time() - t0:5.1f}s AppleShare login cancelled (this guest has no AppleShare)", flush=True)
            time.sleep(4); continue
        if d == "appleshare_login":
            pw = local_env("APPLEBRIDGE_AFP_PASSWORD")
            if not pw: say("Der AppleShare-Anmeldedialog wartet, aber in local.env steht kein APPLEBRIDGE_AFP_PASSWORD."); return 1
            if typed >= 2: say("Das AppleShare-Passwort wurde zweimal nicht angenommen. Bitte den Dialog prüfen."); return 1
            keys([FRONT, "delay 0.6", f'tell application "System Events" to keystroke "{pw}"', "delay 0.2",
                  'tell application "System Events" to key code 36']); typed += 1
            time.sleep(4); continue
        if d == "appletalk_interrupted":
            keys([FRONT, "delay 0.6", 'tell application "System Events" to key code 36']); time.sleep(3); continue
        if d == "ip_conflict":
            say("Achtung. Der Gast meldet einen IP-Adresskonflikt. Ein anderes Gerät benutzt seine Adresse. Bitte prüfen."); return 1
        r = ctrl("DISKINFO")
        if r.startswith("STATUS:0"):
            missing = [v for v in EXPECT if ("\n" + v + "\t") not in r.replace("\r", "\n")]
            if missing:
                if time.time() - t0 > 120: say(f"Die Brücke steht, aber es fehlt: {', '.join(missing)}."); return 1
                time.sleep(4); continue
            ctrl("MONITOR:0"); ctrl("CLICK:1000:720"); time.sleep(1.0)            # the empty desktop corner -> Finder front
            ctrl("KEY:119:13:2304"); time.sleep(1.5)                             # Cmd-Option-W: close every Finder window
            print(f"{time.time() - t0:5.1f}s READY: bridge up, volumes {', '.join(EXPECT) or '(none expected)'}, desktop tidied", flush=True)
            return 0
        time.sleep(3)
    say("Der Gast ist nach sieben Minuten nicht bereit."); return 2


if __name__ == "__main__":
    sys.exit(main(float(sys.argv[1]) if len(sys.argv) > 1 else 420))
