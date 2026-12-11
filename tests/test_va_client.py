"""mac/legacy_poc/va_abrg/va_client.py without a guest (2026-12-11).

Pinned here:
  - parse_nams turns nams' flat reply (8 values per pane, numbers already ints) into dicts, selected as a bool;
  - VA.crea with a title closes VA's title editor by Enter until nams answers, sets the title with 'text' and lets
    VA fit the pane (select, Enter, Enter); an edit text (tool 3) opens no editor and is not fitted;
  - cmnd passes 'forc' only when asked, and VAError keeps the status (-1708 = the editor is the gopher).

Run: python3 tests/test_va_client.py
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "mac", "legacy_poc", "va_abrg"))
import va_client as V  # noqa: E402

NAMS = ["Stat16", -24692, 28, 20, 47, 31, 0, "Name:", "Butn19", -41550, 28, 104, 59, 20, 1, "OK"]


def test_parse_nams():
    p = V.parse_nams(NAMS)
    assert [x["name"] for x in p] == ["Stat16", "Butn19"]
    assert p[0] == {"name": "Stat16", "class": -24692, "h": 28, "v": 20, "width": 47, "height": 31,
                    "selected": False, "text": "Name:"}
    assert p[1]["selected"] is True
    assert V.parse_nams([]) == []


class FakeGuest:
    """Stands in for mcp.tools: VA's title editor is open after crea of a titled tool and after the first of two
    Enters on a selected pane; while it is open, nams answers -1708."""
    def __init__(self):
        self.editor, self.log = False, []

    def mac_send_apple_event(self, target_creator, event_class, event_id, parameters, wait_seconds):
        self.log.append((event_id, parameters))
        if event_id == "nams":
            if self.editor:
                return {"success": False, "status": -1708, "error": "editor"}
            return {"success": True, "reply_value": NAMS}
        if event_id == "crea":
            tool = int(parameters.split("long(")[1].split(")")[0])
            self.editor = tool in (2, 4, 5, 6)
            return {"success": True, "reply_value": "Stat16"}
        if event_id == "cmnd":
            return {"success": True, "reply_value": 1}
        return {"success": True, "reply_value": None}

    def mac_key(self, key):
        assert key == "enter"
        self.log.append(("enter", None))
        self.editor = not self.editor


def run(tool):
    g = FakeGuest()
    V.T, V.time.sleep = g, (lambda s: None)
    name = V.VA(1234).crea(tool, 10, 20, "Name:")
    return name, [e for e, _ in g.log], g


def test_crea_titled_static():
    name, events, g = run(2)
    assert name == "Stat16"
    assert events == ["crea", "nams", "enter", "nams", "text", "selc", "enter", "nams", "enter", "nams"]
    assert not g.editor


def test_crea_edit_text_is_not_fitted():
    _, events, _ = run(3)
    assert events == ["crea", "nams", "text"]


def test_cmnd_force_and_error():
    g = FakeGuest()
    V.T = g
    assert V.VA(1).cmnd(16, force=True) == 1
    assert g.log[-1][1] == "'----':long(16), forc:long(1)"
    g.editor = True
    try:
        V.VA(1).panes()
    except V.VAError as e:
        assert e.status == -1708
    else:
        raise AssertionError("nams with the editor open must raise")


if __name__ == "__main__":
    n = 0
    for k, v in list(globals().items()):
        if k.startswith("test_") and callable(v):
            v(); n += 1
    print("ok: %d tests" % n)
