#!/usr/bin/python3
"""service_gateway.py - the REST/OpenAPI face of service_bus.py (a PoC: D-040, README.md here).

    /usr/bin/python3 mac/legacy_poc/service_gateway/service_gateway.py [--port 8095] [--bind 127.0.0.1] [--guest odroid-c2]

  GET  /                       the demo page (service_demo.html); /demo/samples: APPLEBRIDGE_SERVICE_SAMPLES
  GET  /openapi.json            the OpenAPI 3.0 document (generated from the service contracts)
  GET  /v1/services             the catalog: contracts, and which historic program carries each today
  GET  /v1/health               the gateway, and each guest's bridge (mac_status)
  POST /v1/jobs                 {service, input, output?, callback?} -> 202 + the job
  GET  /v1/jobs                 recent jobs
  GET  /v1/jobs/{id}            one job's state and timings
  GET  /v1/jobs/{id}/result     the finished job's file

Asynchronous by design: the guest is an emulated 68030 that runs one job at a time, so a request never waits for
the Mac. Binds to localhost by default; any other address needs a token (APPLEBRIDGE_SERVICE_TOKEN), sent as
`Authorization: Bearer <token>`. Settings: APPLEBRIDGE_SERVICE_PORT / _BIND / _TOKEN / _GUEST / _HOME, and per
program _CLARIS_PATH / _GS_PATH. Stdlib only, /usr/bin/python3 (D-007).
"""

import argparse
import hmac
import json
import os
import re
import sys
import threading
import time
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", "..", ".."))     # the repository: mcp/, host/
sys.path.insert(0, HERE)
import service_bus as bus  # noqa: E402

MAX_BODY = 8 * 1024 * 1024          # a 4 MB document, base64-encoded, plus the envelope


def bridge(guest):
    """(call, raw) for one guest, through mcp/tools.py - its guest routing, transfer and Apple Event layers."""
    sys.path.insert(0, ROOT)
    from mcp import tools                                   # noqa: WPS433  (heavy; only when a job runs)
    from mcp.mac_connection import get_connection, using_port

    port = None
    if guest:
        row, err = tools.resolve_guest(guest)
        if err:
            raise RuntimeError(err)
        port = row.ctrl_port

    def raw(cmd):
        with using_port(port):
            return get_connection().send_command(cmd, timeout=60)

    return tools.call_tool, raw


def make_bus(home=None, guest=None, claris_path=None, gs_path=None, bridge_for=bridge):
    adapters = {}

    def adapter_for(service, g):
        kind = bus.SERVICES[service]["adapter"]
        key = (kind, g)
        if key not in adapters:
            call, raw = bridge_for(g)
            if kind == "claris":
                adapters[key] = bus.ClarisAdapter(call, raw, guest=g, **({"program": claris_path}
                                                                          if claris_path else {}))
            else:
                adapters[key] = bus.GhostscriptAdapter(call, raw, guest=g, **({"program": gs_path}
                                                                               if gs_path else {}))
        return adapters[key]

    return bus.Bus(bus.JobStore(home), adapter_for, guest_of=lambda service: guest)


class Handler(BaseHTTPRequestHandler):
    server_version = "AppleBridgeServiceGateway/1.0"
    protocol_version = "HTTP/1.1"

    # set on the class by serve()
    the_bus = None
    token = None
    health = None
    samples_dir = None
    url = "http://127.0.0.1:8095"

    def log_message(self, fmt, *args):                  # one line per request, to stderr (the launchd log)
        sys.stderr.write(f"{time.strftime('%H:%M:%S')} {self.address_string()} {fmt % args}\n")

    def _send(self, code, body, ctype="application/json", extra=None):
        data = body if isinstance(body, bytes) else (json.dumps(body, indent=1) + "\n").encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _err(self, code, msg):
        self._send(code, {"error": msg})

    def _samples(self):
        """Files offered on the demo page (APPLEBRIDGE_SERVICE_SAMPLES): plain names in one folder, nothing else."""
        if not self.samples_dir or not os.path.isdir(self.samples_dir):
            return []
        return sorted(n for n in os.listdir(self.samples_dir)
                      if not n.startswith(".") and os.path.isfile(os.path.join(self.samples_dir, n)))

    def _authorized(self):
        if not self.token:
            return True
        got = self.headers.get("Authorization", "")
        return got.startswith("Bearer ") and hmac.compare_digest(got[7:].strip(), self.token)

    def do_GET(self):                                   # noqa: N802
        path = self.path.split("?", 1)[0].rstrip("/") or "/"
        if path == "/":                                 # the page holds no data; it asks for the token itself
            with open(os.path.join(HERE, "service_demo.html"), "rb") as fh:
                return self._send(200, fh.read(), "text/html; charset=utf-8")
        if not self._authorized():
            return self._err(401, "missing or wrong bearer token")
        if path == "/demo/samples":
            return self._send(200, {"samples": self._samples()})
        if path.startswith("/demo/samples/"):
            name = urllib.parse.unquote(path[len("/demo/samples/"):])
            if name not in self._samples():
                return self._err(404, "no such sample")
            with open(os.path.join(self.samples_dir, name), "rb") as fh:
                return self._send(200, fh.read(), "application/octet-stream")
        if path == "/openapi.json":
            return self._send(200, bus.openapi(self.url))
        if path == "/v1/services":
            return self._send(200, {"services": bus.catalog()})
        if path == "/v1/health":
            return self._send(200, self.health())
        if path == "/v1/jobs":
            jobs = [bus.public(j) for j in self.the_bus.store.all()[-50:]]
            return self._send(200, {"jobs": jobs})
        m = re.fullmatch(r"/v1/jobs/([0-9a-f]{32})(/result)?", path)
        if not m:
            return self._err(404, f"no route {path}")
        try:
            job = self.the_bus.store.get(m.group(1))
        except KeyError:
            return self._err(404, "no such job")
        if not m.group(2):
            return self._send(200, bus.public(job))
        if job["state"] != "done":
            return self._err(409, f"the job is {job['state']}" + (f": {job.get('error')}"
                                                                  if job.get("error") else ""))
        ext, mime, _magic = bus.result_format(job["service"], job["output"])
        try:
            with open(job["result_path"], "rb") as fh:
                data = fh.read()
        except OSError:
            return self._err(404, "the result file is gone")
        return self._send(200, data, mime,
                          {"Content-Disposition": f'attachment; filename="{job["id"][:8]}.{ext}"'})

    def do_POST(self):                                  # noqa: N802
        if not self._authorized():
            return self._err(401, "missing or wrong bearer token")
        if self.path.rstrip("/") != "/v1/jobs":
            return self._err(404, f"no route {self.path}")
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > MAX_BODY:
            return self._err(413 if n > MAX_BODY else 400, f"a JSON body of at most {MAX_BODY} bytes")
        try:
            req = json.loads(self.rfile.read(n))
        except ValueError:
            return self._err(400, "the body is not JSON")
        if not isinstance(req, dict):
            return self._err(400, "the body is a JSON object")
        try:
            job = self.the_bus.submit(req.get("service"), req.get("input"), req.get("output"),
                                      req.get("callback"))
        except bus.SceneError as e:
            return self._err(400, str(e))
        self._send(202, bus.public(job), extra={"Location": f"/v1/jobs/{job['id']}"})


def guest_health(guest):
    def health():
        out = {"gateway": "ok", "time": time.time(), "guest": guest or "(this hub's own)"}
        try:
            call, _raw = bridge(guest)
            st = call("mac_status", {"guest": guest} if guest else {})
            out["bridge"] = {k: st.get(k) for k in ("daemon_connected", "daemon_responding", "toolserver_running",
                                                    "daemon_busy", "link_id", "err_count")}
        except Exception as e:                          # noqa: BLE001
            out["bridge"] = {"error": str(e)}
        return out
    return health


def serve(port, bind, token, the_bus, health, url, samples_dir=None):
    Handler.the_bus, Handler.token, Handler.url, Handler.samples_dir = the_bus, token, url, samples_dir
    Handler.health = staticmethod(health)          # a plain function on the class would be bound as a method
    httpd = ThreadingHTTPServer((bind, port), Handler)
    httpd.daemon_threads = True
    return httpd


def main(argv=None):
    env = os.environ.get
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, default=int(env("APPLEBRIDGE_SERVICE_PORT", "8095")))
    ap.add_argument("--bind", default=env("APPLEBRIDGE_SERVICE_BIND", "127.0.0.1"))
    ap.add_argument("--guest", default=env("APPLEBRIDGE_SERVICE_GUEST") or None,
                    help="guest name from host/guests.conf (default: this hub's own guest)")
    ap.add_argument("--home", default=env("APPLEBRIDGE_SERVICE_HOME") or None)
    a = ap.parse_args(argv)
    token = env("APPLEBRIDGE_SERVICE_TOKEN") or None
    if a.bind not in ("127.0.0.1", "localhost", "::1") and not token:
        sys.exit("refusing to listen on a non-loopback address without APPLEBRIDGE_SERVICE_TOKEN")
    the_bus = make_bus(a.home, a.guest, env("APPLEBRIDGE_SERVICE_CLARIS_PATH"), env("APPLEBRIDGE_SERVICE_GS_PATH"))
    n = the_bus.recover()
    url = f"http://{'127.0.0.1' if a.bind in ('0.0.0.0', '::') else a.bind}:{a.port}"
    httpd = serve(a.port, a.bind, token, the_bus, guest_health(a.guest), url, env("APPLEBRIDGE_SERVICE_SAMPLES"))
    sys.stderr.write(f"service gateway on {url} (guest {a.guest or 'own'}, {n} job(s) resumed, "
                     f"token {'on' if token else 'off'})\n")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    threading.current_thread().name = "gateway"
    main()
