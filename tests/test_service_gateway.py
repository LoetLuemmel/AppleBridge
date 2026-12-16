"""The service gateway without a guest: contracts, the scene language, the job machine, the adapters' Apple Event
sequences (against a fake bridge) and the HTTP surface.

Run: /usr/bin/python3 tests/test_service_gateway.py   (or via pytest)
"""

import base64
import json
import os
import shutil
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request

_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(_ROOT, "host"))
sys.path.insert(0, os.path.join(_ROOT, "mac", "legacy_poc", "service_gateway"))
import macbinary  # noqa: E402
import service_bus as B  # noqa: E402
import service_gateway as G  # noqa: E402

SCENE = {"size": [200, 100], "background": "#ffffff", "objects": [
    {"type": "rect", "x": 10, "y": 10, "w": 50, "h": 30, "fill": [255, 0, 0], "stroke": "#000000", "width": 2},
    {"type": "oval", "x": 80, "y": 10, "w": 40, "h": 40, "fill": "#00ff00"},
    {"type": "line", "points": [[0, 0], [200, 100]]},
    {"type": "polygon", "points": [[150, 90], [190, 90], [170, 60]], "stroke": [0, 0, 255]},
    {"type": "text", "x": 100, "y": 95, "text": "Hi (1993)", "size": 14, "align": "center"}]}


# --- the scene language -----------------------------------------------------------------------------------------

def test_a_scene_becomes_the_same_eps_every_time():
    a, b = B.scene_to_eps(SCENE), B.scene_to_eps(json.loads(json.dumps(SCENE)))
    assert a == b
    assert a.startswith("%!PS-Adobe-3.0 EPSF-3.0\n%%BoundingBox: 0 0 200 100\n")
    assert "newpath 10 60 moveto 50 0 rlineto 0 30 rlineto -50 0 rlineto closepath gsave 1 0 0 setrgbcolor " \
           "fill grestore 0 0 0 setrgbcolor 2 setlinewidth stroke" in a     # top-left y=10,h=30 -> PS y=60
    assert "80 50 40 40 ov 0 1 0 setrgbcolor fill" in a
    assert "(Hi \\(1993\\)) stringwidth pop 2 div neg 0 rmoveto (Hi \\(1993\\)) show" in a
    assert a.rstrip().endswith("showpage\n%%EOF")


def test_a_scene_outside_the_contract_is_refused_with_the_field_named():
    bad = [({"size": [0, 10]}, "size.width"), ({"size": [10, 10], "objects": [{"type": "star"}]}, "type"),
           ({"size": [10, 10], "objects": [{"type": "rect", "x": 0, "y": 0, "w": 1, "h": 1}]}, "neither fill"),
           ({"size": [10, 10], "objects": [{"type": "text", "x": 0, "y": 0, "text": "München"}]}, "ASCII"),
           ({"size": [10, 10], "objects": [{"type": "rect", "x": 0, "y": 0, "w": 1, "h": 1,
                                            "fill": [300, 0, 0]}]}, "0..255")]
    for scene, word in bad:
        try:
            B.scene_to_eps(scene)
        except B.SceneError as e:
            assert word in str(e), (word, str(e))
        else:
            raise AssertionError(f"accepted {scene}")


def test_caller_eps_must_be_bounded_ascii_with_a_bounding_box():
    B.check_eps("%!PS\n%%BoundingBox: 0 0 1 1\nshowpage\n")
    for text, word in (("showpage", "%!"), ("%!PS\nshowpage", "BoundingBox"), ("%!PS\n%%BoundingBox: 0 0 1 1 é",
                                                                                   "ASCII")):
        try:
            B.check_eps(text)
        except B.SceneError as e:
            assert word in str(e)
        else:
            raise AssertionError(text)


# --- documents --------------------------------------------------------------------------------------------------

def test_a_macbinary_document_keeps_its_type_and_a_bare_one_takes_mac_type():
    mb = macbinary.encode(b"hello", b"RSRC", name="Brief", type_="MACA", creator="MACA")
    p = B.check_document({"file": base64.b64encode(mb).decode()})
    assert (p["type"], p["creator"], p["filename"]) == ("MACA", "MACA", "Brief")
    assert base64.b64decode(p["rsrc"]) == b"RSRC"
    q = B.check_document({"file": base64.b64encode(b"\xd0\xcf\x11\xe0xx").decode(), "mac_type": "WDBN"})
    assert (q["type"], q["creator"]) == ("WDBN", "????")
    for inp, word in (({}, "base64"), ({"file": "!!"}, "base64"), ({"file": ""}, "base64 or empty"),
                      ({"file": "aGk=", "mac_type": "TOOLONG"}, "4 characters")):
        try:
            B.check_document(inp)
        except B.SceneError as e:
            assert any(w in str(e) for w in word.split(" or ")), (inp, e)
        else:
            raise AssertionError(inp)


# --- contracts --------------------------------------------------------------------------------------------------

def test_the_openapi_document_names_every_service_and_route():
    doc = B.openapi()
    assert doc["openapi"].startswith("3.")
    names = {s["properties"]["service"]["enum"][0] for s in doc["components"]["schemas"]["Submit"]["oneOf"]}
    assert names == set(B.SERVICES) == {"document.convert", "vector.render", "postscript.render",
                                        "orders.query", "orders.place", "orders.reset"}
    for route in ("/v1/jobs", "/v1/jobs/{id}", "/v1/jobs/{id}/result", "/v1/services", "/v1/health",
                  "/v1/orders", "/v1/orders/customers", "/v1/orders/invoices/{ino}", "/v1/orders/sales"):
        assert route in doc["paths"]
    json.dumps(doc)                                        # serialisable as it stands


def test_output_defaults_and_limits():
    assert B.check_output("vector.render", None) == {"format": "png", "dpi": 72, "quality": 85}
    assert B.check_output("document.convert", {}) == {"format": "rtf"}
    for svc, out in (("vector.render", {"format": "rtf"}), ("vector.render", {"dpi": 1000}),
                     ("document.convert", {"format": "png"})):
        try:
            B.check_output(svc, out)
        except B.SceneError:
            continue
        raise AssertionError((svc, out))


# --- adapters against a fake bridge -----------------------------------------------------------------------------

class FakeGuest:
    """Records every tool call; answers like the guest did on 2026-12-16; writes the 'result' file on fetch."""

    def __init__(self, result=b"{\\rtf1 ok}", replies=None, running=True):
        self.calls, self.raws, self.result, self.replies, self.is_running = [], [], result, replies or {}, running

    def call(self, name, args):
        self.calls.append((name, args))
        key = (name, args.get("event"))
        if key in self.replies:
            r = self.replies[key]
            return r.pop(0) if isinstance(r, list) else r
        if name == "mac_get_file":
            with open(args["host_path"], "wb") as fh:
                fh.write(self.result)
        if name == "mac_ae_call" and args.get("event") == "exec":
            return {"success": True, "status": 0, "reply_value": 0}
        return {"success": True, "status": 0, "running": True}

    def raw(self, cmd):
        self.raws.append(cmd)
        if cmd == "PROCLIST":
            row = "ClarisWorks\tAPPL\tBOBO\t1\t2\t3\t4\t5\t1" if self.is_running else ""
            return 0, row, ""
        return 0, "", ""


def _tmp():
    d = tempfile.mkdtemp(prefix="svc_test_")
    return d


def test_the_claris_adapter_opens_saves_through_the_named_translator_and_closes():
    g, d = FakeGuest(), _tmp()
    try:
        a = B.ClarisAdapter(g.call, g.raw, guest="odroid-c2")
        p = B.check_document({"file": base64.b64encode(b"MacWrite bytes").decode(), "mac_type": "MACA"})
        path, tm = a.run("ab" * 16, p, {"format": "rtf"}, d)
        seq = [(n, a_.get("event")) for n, a_ in g.calls]
        assert seq == [("mac_put_file", None), ("mac_ae_call", "open"), ("mac_ae_call", "save"),
                       ("mac_ae_call", "close"), ("mac_get_file", None)], seq
        save = g.calls[2][1]["args"]
        assert save["using"] == "RTF Rich Text Format[MacLink®]"
        assert "as" not in save                             # `as` "TEXT" lets ClarisWorks pick the last one used
        assert g.calls[3][1]["args"]["saving"] == "no"
        assert all(c[1]["guest"] == "odroid-c2" for c in g.calls)
        assert any(r.startswith("DELETE:MeinMac:Service:work:cabababab.in") for r in g.raws)
        assert open(path, "rb").read().startswith(b"{\\rtf") and set(tm) >= {"upload_s", "convert_s"}
    finally:
        shutil.rmtree(d)


def test_a_result_in_the_wrong_format_fails_the_job():
    # An unknown translator name is ignored by ClarisWorks, which then uses the last one: MIF instead of RTF.
    g, d = FakeGuest(result=b"<MIFFile 2.00>"), _tmp()
    try:
        a = B.ClarisAdapter(g.call, g.raw)
        p = B.check_document({"file": base64.b64encode(b"x").decode(), "mac_type": "MACA"})
        try:
            a.run("cd" * 16, p, {"format": "rtf"}, d)
        except B.JobFailed as e:
            assert "not what was asked" in str(e)
        else:
            raise AssertionError("MIF accepted as RTF")
    finally:
        shutil.rmtree(d)


def test_claris_cold_start_cancels_the_new_document_dialog():
    g, d = FakeGuest(running=False), _tmp()
    try:
        a = B.ClarisAdapter(g.call, g.raw)
        p = B.check_document({"file": base64.b64encode(b"x").decode(), "mac_type": "MACA"})
        a.run("ef" * 16, p, {"format": "rtf"}, d)
        names = [n for n, _ in g.calls]
        assert names[:2] == ["launch_app", "mac_key"] and g.calls[1][1]["key"] == "escape"
    finally:
        shutil.rmtree(d)


def test_ghostscript_ends_with_quit_and_restarts_a_busy_interpreter():
    busy = {"success": False, "status": -1708, "error": "target refused the event: -1708 - Gs is busy"}
    g, d = FakeGuest(result=b"\x89PNG....", replies={("mac_ae_call", "exec"): [
        busy, {"success": True, "status": 0, "reply_value": 0}]}), _tmp()
    try:
        a = B.GhostscriptAdapter(g.call, g.raw)
        path, tm = a.run("12" * 16, {"eps": B.scene_to_eps(SCENE)}, {"format": "png", "dpi": 72, "quality": 85}, d)
        execs = [c for c in g.calls if c[1].get("event") == "exec"]
        assert execs[-1][1]["args"]["direct"].endswith("-sOutputFile=j12121212.png j12121212.eps -c quit")
        assert "-sDEVICE=png16m" in execs[-1][1]["args"]["direct"] and "-r72" in execs[-1][1]["args"]["direct"]
        assert [c[0] for c in g.calls].count("launch_app") == 1 and tm["restarts"] == 1
    finally:
        shutil.rmtree(d)


def test_a_ghostscript_timeout_is_judged_by_the_file_then_the_app_restarted():
    g, d = FakeGuest(result=b"%PDF-1.3", replies={("mac_ae_call", "exec"): [
        {"success": False, "status": -1712, "error": "AESend timed out"}]}), _tmp()
    try:
        a = B.GhostscriptAdapter(g.call, g.raw)
        _path, tm = a.run("34" * 16, {"eps": B.scene_to_eps(SCENE)}, {"format": "pdf", "dpi": 72, "quality": 85}, d)
        assert "timed out" in tm["reply"] and [c[0] for c in g.calls][-1] == "launch_app"
    finally:
        shutil.rmtree(d)


# --- the job machine --------------------------------------------------------------------------------------------

class InstantAdapter:
    def __init__(self, fail=False):
        self.fail, self.runs = fail, []

    def run(self, jid, payload, out, host_dir):
        self.runs.append(jid)
        if self.fail:
            raise B.JobFailed("no")
        p = os.path.join(host_dir, jid + ".png")
        with open(p, "wb") as fh:
            fh.write(b"\x89PNG")
        return p, {"render_s": 0.0}


def _wait(bus, jid, s=5):
    end = time.time() + s
    while time.time() < end:
        j = bus.store.get(jid)
        if j["state"] in ("done", "failed"):
            return j
        time.sleep(0.02)
    raise AssertionError(f"job {jid} still {bus.store.get(jid)['state']}")


def test_a_job_runs_once_and_its_input_is_dropped_after():
    d = _tmp()
    try:
        ad = InstantAdapter()
        bus = B.Bus(B.JobStore(d), lambda s, g: ad)
        job = bus.submit("vector.render", {"scene": SCENE})
        assert job["state"] == "queued"
        done = _wait(bus, job["id"])
        assert done["state"] == "done" and done["result"]["content_type"] == "image/png"
        assert ad.runs == [job["id"]]
        assert not os.listdir(bus.store.inputs_dir)
        assert "result_path" not in B.public(done) and B.public(done)["result"]["url"].endswith("/result")
    finally:
        shutil.rmtree(d)


def test_after_a_crash_a_running_job_runs_again_once_then_fails():
    d = _tmp()
    try:
        store = B.JobStore(d)
        jid = "a" * 32
        store.save_input(jid, {"eps": "%!"})
        store.save({"id": jid, "service": "vector.render", "state": "running", "attempts": 1, "created": 1,
                    "output": {"format": "png", "dpi": 72, "quality": 85}})
        ad = InstantAdapter()
        bus = B.Bus(store, lambda s, g: ad)
        assert bus.recover() == 1
        assert _wait(bus, jid)["state"] == "done" and _wait(bus, jid)["recovered"]
        store.save({"id": "b" * 32, "service": "vector.render", "state": "running", "attempts": 2, "created": 2,
                    "output": {"format": "png", "dpi": 72, "quality": 85}})
        B.Bus(store, lambda s, g: ad).recover()
        assert store.get("b" * 32)["state"] == "failed"
    finally:
        shutil.rmtree(d)


def test_a_failed_job_says_why_and_the_callback_gets_it():
    d, got = _tmp(), []
    try:
        bus = B.Bus(B.JobStore(d), lambda s, g: InstantAdapter(fail=True), notify=lambda u, b: got.append((u, b)))
        job = bus.submit("vector.render", {"scene": SCENE}, callback="http://127.0.0.1:1/hook")
        done = _wait(bus, job["id"])
        assert done["state"] == "failed" and done["error"] == "no"
        time.sleep(0.05)
        assert got and got[0][0] == "http://127.0.0.1:1/hook" and got[0][1]["state"] == "failed"
        try:
            bus.submit("vector.render", {"scene": SCENE}, callback="file:///etc/passwd")
        except B.SceneError:
            pass
        else:
            raise AssertionError("a file: callback accepted")
    finally:
        shutil.rmtree(d)


# --- HTTP -------------------------------------------------------------------------------------------------------

def _http(method, url, body=None, token=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers={"Content-Type": "application/json"})
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.headers.get("Content-Type"), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type"), e.read()


def test_the_http_surface_end_to_end_with_a_token():
    d = _tmp()
    try:
        ad = InstantAdapter()
        bus = B.Bus(B.JobStore(d), lambda s, g: ad)
        httpd = G.serve(0, "127.0.0.1", "s3cret", bus, lambda: {"gateway": "ok"}, "http://x")
        port = httpd.server_address[1]
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{port}"
        try:
            assert _http("GET", base + "/v1/services")[0] == 401
            assert json.loads(_http("GET", base + "/v1/health", token="s3cret")[2]) == {"gateway": "ok"}
            assert _http("GET", base + "/v1/services", token="wrong")[0] == 401
            st, _ct, body = _http("GET", base + "/v1/services", token="s3cret")
            assert st == 200 and len(json.loads(body)["services"]) == len(B.SERVICES) == 6
            assert json.loads(_http("GET", base + "/openapi.json", token="s3cret")[2])["openapi"].startswith("3.")
            st, _ct, body = _http("POST", base + "/v1/jobs", {"service": "vector.render", "input": {"scene": {}}},
                                  token="s3cret")
            assert st == 400 and "size" in json.loads(body)["error"]
            st, _ct, body = _http("POST", base + "/v1/jobs", {"service": "vector.render", "input": {"scene": SCENE}},
                                  token="s3cret")
            assert st == 202
            jid = json.loads(body)["id"]
            _wait(bus, jid)
            st, _ct, body = _http("GET", f"{base}/v1/jobs/{jid}", token="s3cret")
            assert st == 200 and json.loads(body)["state"] == "done"
            st, ct, body = _http("GET", f"{base}/v1/jobs/{jid}/result", token="s3cret")
            assert st == 200 and ct == "image/png" and body == b"\x89PNG"
            assert _http("GET", f"{base}/v1/jobs/{'f' * 32}", token="s3cret")[0] == 404
        finally:
            httpd.shutdown()
            httpd.server_close()
    finally:
        shutil.rmtree(d)


def test_the_gateway_refuses_a_lan_bind_without_a_token():
    env = dict(os.environ)
    os.environ.pop("APPLEBRIDGE_SERVICE_TOKEN", None)
    try:
        G.main(["--bind", "0.0.0.0", "--port", "0"])
    except SystemExit as e:
        assert "token" in str(e).lower()
    else:
        raise AssertionError("listened on 0.0.0.0 without a token")
    finally:
        os.environ.clear()
        os.environ.update(env)


def test_result_format_and_the_default_store_location():
    assert B.result_format("document.convert", {"format": "rtf"}) == ("rtf", "application/rtf", (b"{\\rtf",))
    assert B.result_format("vector.render", {"format": "pdf"})[:2] == ("pdf", "application/pdf")
    assert B.default_home().endswith(os.path.join(".applebridge", "service"))


def test_a_bare_file_from_another_system_gets_its_mac_type_from_its_bytes_or_name():
    word5 = b"\xfe\x37\x00\x23" + b"\x00" * 60                      # MacCheck User Guide, Word 5 (1993)
    mw2 = b"\x00\x2e\x00\x2e\x00\x03" + b"\x00" * 60                # the same guide, MacWrite II
    cw = b"\x04\x00\xe3\x00BOBO" + b"\x00" * 60
    enc = lambda b: base64.b64encode(b).decode()                         # noqa: E731
    assert B.check_document({"file": enc(word5)})["type"] == "WDBN"
    assert B.check_document({"file": enc(mw2)})["type"] == "MW2D"
    assert B.check_document({"file": enc(cw)})["type"] == "CWWP"
    assert B.check_document({"file": enc(b"\xffWPC" + b"x" * 20)})["type"] == "TEXT"
    by_name = B.check_document({"file": enc(b"????????"), "filename": "brief.mcw"})
    assert (by_name["type"], by_name["type_from"]) == ("WDBN", "extension .mcw")
    given = B.check_document({"file": enc(word5), "mac_type": "MACA"})
    assert (given["type"], given["type_from"]) == ("MACA", "given")         # the caller's word wins


def test_the_demo_page_loads_without_a_token_and_the_data_does_not():
    d = _tmp()
    try:
        sd = os.path.join(d, "samples")
        os.makedirs(sd)
        with open(os.path.join(sd, "Guide - Word 5"), "wb") as fh:
            fh.write(b"\xfe\x37\x00\x23")
        bus = B.Bus(B.JobStore(os.path.join(d, "store")), lambda s, g: InstantAdapter())
        httpd = G.serve(0, "127.0.0.1", "tok", bus, lambda: {}, "http://x", samples_dir=sd)
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        try:
            st, ct, body = _http("GET", base + "/")
            assert st == 200 and ct.startswith("text/html") and b"document.convert" in body
            assert _http("GET", base + "/demo/samples")[0] == 401
            assert json.loads(_http("GET", base + "/demo/samples", token="tok")[2]) == {"samples": ["Guide - Word 5"]}
            assert _http("GET", base + "/demo/samples/Guide%20-%20Word%205", token="tok")[2] == b"\xfe\x37\x00\x23"
            assert _http("GET", base + "/demo/samples/..%2Fstore", token="tok")[0] == 404
        finally:
            httpd.shutdown()
            httpd.server_close()
    finally:
        shutil.rmtree(d)


# --- orders.*: FoxPro ---------------------------------------------------------------------------------------------

FOX_OUT = ("@invoice\r" "ino:N0\tcno:C\tcompany:C\tidate:D\titotal:N2\r"
           "1260\tA6294\tAward Ammonia Greenhouses\t20261216\t648.48\r"
           "@lines\r" "line:N0\tpno:C\tqty:N0\tprice:N2\r" "1\tC7280\t2\t281.37\r" "2\tM6844\t1\t85.74\r" "#OK\r")


class FakeFox(FakeGuest):
    """FoxPro as it answered on dev2019, 2026-12-16: PROCLIST rows, Do Script, the answer file by READFILE."""

    def __init__(self, out=FOX_OUT, front="1", names=("svcX.prg",), others=(), busy=0, have_out=False):
        super().__init__()
        self.out, self.front, self.names, self.others, self.busy, self.have_out = out, front, names, others, busy, \
            have_out

    def call(self, name, args):
        self.calls.append((name, args))
        if name == "mac_list_files":
            if args["path"].endswith("work:"):
                return {"success": True, "files": [{"name": n} for n in ([self.job + ".out"] if self.have_out
                                                                         else [])]}
            return {"success": True, "files": [{"name": n} for n in self.names]}
        if name == "mac_ae_call":
            if self.busy:
                self.busy -= 1
                return {"success": False, "status": -1708, "error": "target refused the event: -1708"}
            return {"success": True, "status": 0}
        if name == "mac_read_file":
            return {"success": True, "content": self.out.replace("\r", "\n")}
        return {"success": True, "status": 0}

    job = "j" + "ab" * 4

    def raw(self, cmd):
        self.raws.append(cmd)
        if cmd == "PROCLIST":
            rows = ["Finder\tFNDR\tMACS\t0\t1\t2\t3\t4\t0",
                    f"Microsoft FoxPro\tAPPL\tFOXX\t0\t1\t2\t3\t4\t{self.front}"]
            rows += [f"{o}\tAPPL\tFOXX\t0\t1\t2\t3\t4\t0" for o in self.others]
            return 0, "\n".join(rows), ""
        return 0, "", ""


def test_an_order_is_checked_on_the_host_before_foxpro_sees_it():
    ok = B.check_orders("orders.place", {"cno": "a6294", "items": [{"pno": "c7280", "qty": 2}], "salesman": "175"})
    assert ok == {"op": "order", "params": [["cno", "A6294"], ["salesman", "175"]], "items": [["C7280", 2]]}
    assert B.request_text(ok) == "cno=A6294\nsalesman=175\nitem=C7280,2\n"
    for bad in ({"cno": "A6294", "items": []}, {"cno": "A6294", "items": [{"pno": "C7280", "qty": 0}]},
                {"cno": "A6294", "items": [{"pno": "C72;80", "qty": 1}]}, {"cno": "", "items": [{"pno": "X", "qty": 1}]},
                {"cno": "A6294", "items": [{"pno": "C7280", "qty": 1}] * 21}):
        try:
            B.check_orders("orders.place", bad)
            raise AssertionError(f"accepted {bad}")
        except B.OrderError:
            pass
    q = B.check_orders("orders.query", {"query": "customers", "city": "Bos"})
    assert q == {"op": "customers", "params": [["city", "Bos"], ["limit", "100"]], "items": []}
    assert B.check_orders("orders.query", {"query": "invoice", "ino": "1054"})["params"] == [["ino", "1054"]]
    for bad in ({"query": "drop"}, {"query": "customers", "name": "x\ny"}, {"query": "invoice"}):
        try:
            B.check_orders("orders.query", bad)
            raise AssertionError(f"accepted {bad}")
        except B.OrderError:
            pass


def test_foxpros_answer_becomes_typed_json_and_an_incomplete_one_is_an_error():
    sections, err = B.parse_foxpro(FOX_OUT)
    assert err is None
    assert sections["invoice"] == [{"ino": 1260, "cno": "A6294", "company": "Award Ammonia Greenhouses",
                                    "idate": "2026-12-16", "itotal": 648.48}]
    assert sections["lines"][1] == {"line": 2, "pno": "M6844", "qty": 1, "price": 85.74}
    assert B.parse_foxpro("#ERR STOCK B8223 on hand 0, ordered 1\r") == (None, ("STOCK", "B8223 on hand 0, ordered 1"))
    for partial in ("", "@x\rc:C\ra\r", FOX_OUT[:-4]):
        try:
            B.parse_foxpro(partial)
            raise AssertionError("an answer without its last line was accepted")
        except B.JobFailed:
            pass


def test_the_foxpro_adapter_writes_the_request_runs_svc_and_reads_the_answer():
    g, d = FakeFox(names=()), _tmp()
    try:
        a = B.FoxProAdapter(g.call, g.raw, guest="dev2019")
        p = B.check_orders("orders.place", {"cno": "A6294", "items": [{"pno": "C7280", "qty": 2}]})
        path, tm = a.run("ab" * 16, p, {"format": "json"}, d)
        seq = [(n, x.get("event") or x.get("path", "").rsplit(":", 1)[-1]) for n, x in g.calls]
        assert seq == [("mac_list_files", ""), ("mac_write_file", a.svc + ".prg"), ("mac_ae_call", "misc/dosc"),
                       ("mac_list_files", ""), ("mac_write_file", "jabababab.req"),
                       ("mac_ae_call", "misc/dosc"), ("mac_read_file", "jabababab.out")], seq
        assert g.calls[2][1]["args"]["direct"] == f'COMPILE "MeinMac:Service:foxpro:{a.svc}.prg"'
        assert g.calls[4][1]["content"] == "cno=A6294\nitem=C7280,2\n"
        assert g.calls[5][1]["args"]["direct"] == \
            f'DO "MeinMac:Service:foxpro:{a.svc}.prg" WITH "order", "jabababab"'
        assert all(c[1]["guest"] == "dev2019" for c in g.calls)
        assert "DELETE:MeinMac:Service:foxpro:work:jabababab.out" in g.raws
        assert json.load(open(path))["invoice"][0]["ino"] == 1260 and set(tm) == {"prepare_s", "foxpro_s", "read_s"}
        a.run("cd" * 16, p, {"format": "json"}, d)          # installed once: no second upload or COMPILE
        assert sum(1 for n, x in g.calls if n == "mac_write_file" and x["path"].endswith(".prg")) == 1
    finally:
        shutil.rmtree(d)


def test_foxpro_in_the_background_is_brought_front_and_a_second_fox_is_refused():
    g, d = FakeFox(front="0", names=("svcX.fxp",)), _tmp()
    try:
        a = B.FoxProAdapter(g.call, g.raw)
        a.svc = "svcX"
        a.run("ab" * 16, B.check_orders("orders.query", {"query": "sales"}), {}, d)
        assert ("launch_app", {"path": "MeinMac:Microsoft FoxPro:Microsoft FoxPro"}) in g.calls
        g2 = FakeFox(others=("FoxPro Beaker",))
        try:
            B.FoxProAdapter(g2.call, g2.raw).run("ab" * 16, {"op": "sales", "params": [], "items": []}, {}, d)
            raise AssertionError("ran beside the Beaker")
        except B.JobFailed as e:
            assert e.kind == "BUSY" and "FoxPro Beaker" in str(e)
    finally:
        shutil.rmtree(d)


def test_a_foxpro_refusal_is_retried_once_and_its_reason_becomes_the_failure_kind():
    d = _tmp()
    try:
        g = FakeFox(busy=1, names=("svcX.fxp",))
        a = B.FoxProAdapter(g.call, g.raw)
        a.svc = "svcX"
        a.run("ab" * 16, {"op": "sales", "params": [], "items": []}, {}, d)        # one -1708, then fine
        g = FakeFox(busy=2, names=("svcX.fxp",))
        a = B.FoxProAdapter(g.call, g.raw)
        a.svc = "svcX"
        try:
            a.run("ab" * 16, {"op": "sales", "params": [], "items": []}, {}, d)
            raise AssertionError("two refusals passed")
        except B.JobFailed as e:
            assert e.kind == "BUSY"
        g = FakeFox(out="#ERR STOCK B8223 on hand 0, ordered 1\r", names=("svcX.fxp",))
        a = B.FoxProAdapter(g.call, g.raw)
        a.svc = "svcX"
        try:
            a.run("ab" * 16, {"op": "order", "params": [], "items": []}, {}, d)
            raise AssertionError("an #ERR answer passed")
        except B.JobFailed as e:
            assert e.kind == "STOCK" and "B8223" in str(e)
        g = FakeFox(names=("svcX.fxp",), have_out=True)                         # retry after a crash
        a = B.FoxProAdapter(g.call, g.raw)
        a.svc = "svcX"
        a.run("ab" * 16, {"op": "order", "params": [], "items": []}, {}, d)
        assert not any(n == "mac_ae_call" for n, _ in g.calls), "booked twice"
    finally:
        shutil.rmtree(d)


def test_a_service_family_runs_on_its_own_guest():
    assert G.parse_guest_for("orders=dev2019, document=odroid-c2;x=") == \
        {"orders": "dev2019", "document": "odroid-c2", "x": None}
    d = _tmp()
    try:
        b = G.make_bus(d, "odroid-c2", guest_for={"orders": "dev2019"}, bridge_for=lambda g: (None, None))
        assert b.guest_of("orders.place") == "dev2019" and b.guest_of("vector.render") == "odroid-c2"
    finally:
        shutil.rmtree(d)


class FoxResultAdapter:
    def __init__(self, data=None, fail=None, delay=0.0):
        self.data, self.fail, self.delay = data, fail, delay

    def run(self, jid, payload, out, host_dir):
        time.sleep(self.delay)
        if self.fail:
            raise B.JobFailed(self.fail[1], kind=self.fail[0])
        os.makedirs(host_dir, exist_ok=True)
        p = os.path.join(host_dir, jid + ".json")
        json.dump(self.data or B.parse_foxpro(FOX_OUT)[0], open(p, "w"))
        return p, {"foxpro_s": 0.3}


def _gateway(adapter):
    d = _tmp()
    bus = B.Bus(B.JobStore(d), lambda s, g: adapter)
    httpd = G.serve(0, "127.0.0.1", None, bus, lambda: {}, "http://x")
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return d, httpd, f"http://127.0.0.1:{httpd.server_address[1]}"


def _http_h(method, url, body=None, headers=None):
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None,
                                 headers=dict({"Content-Type": "application/json"}, **(headers or {})))
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, dict(r.headers), json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, dict(e.headers), json.loads(e.read())


def test_orders_as_resources_201_404_422_and_prefer_wait():
    d, httpd, base = _gateway(FoxResultAdapter())
    try:
        st, h, body = _http_h("POST", base + "/v1/orders", {"cno": "A6294", "items": [{"pno": "C7280", "qty": 2}]})
        assert st == 201 and h["Location"] == "/v1/orders/invoices/1260" and body["lines"][0]["pno"] == "C7280"
        assert body["job"]["state"] == "done"
        st, _h, body = _http_h("GET", base + "/v1/orders/invoices/1260")
        assert st == 200 and body["invoice"][0]["itotal"] == 648.48
        assert _http_h("POST", base + "/v1/orders", {"cno": "A6294", "items": []})[0] == 400
        st, _h, body = _http_h("POST", base + "/v1/jobs", {"service": "orders.query", "input": {"query": "sales"}},
                               headers={"Prefer": "wait=5"})
        assert st == 200 and body["state"] == "done"
    finally:
        httpd.shutdown(), httpd.server_close(), shutil.rmtree(d)
    for kind, code in (("NOTFOUND", 404), ("STOCK", 422), ("BUSY", 503), ("FOX12", 502)):
        d, httpd, base = _gateway(FoxResultAdapter(fail=(kind, "why")))
        try:
            st, _h, body = _http_h("GET", base + "/v1/orders/customers/ZZZZZ")
            assert st == code and body["kind"] == kind, (kind, st, body)
        finally:
            httpd.shutdown(), httpd.server_close(), shutil.rmtree(d)
    d, httpd, base = _gateway(FoxResultAdapter(delay=1.5))
    try:
        st, h, body = _http_h("GET", base + "/v1/orders/sales", headers={"Prefer": "wait=1"})
        assert st == 202 and h["Location"].startswith("/v1/jobs/") and body["state"] in ("queued", "running")
    finally:
        time.sleep(1)
        httpd.shutdown(), httpd.server_close(), shutil.rmtree(d)


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except Exception as e:                           # noqa: BLE001
            failed += 1
            print(f"FAIL {t.__name__}: {type(e).__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
