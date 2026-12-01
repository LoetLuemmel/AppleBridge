"""The update notice (daemon 0.8d61): which release is newer, how often GitHub is asked, and who is told once.

No network: the GitHub fetch is a stand-in, and the cache and the "told" file live in a temporary folder.
"""

import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "host"))
import update_check as U      # noqa: E402


class Fetch:
    """A GitHub stand-in that counts its calls."""
    def __init__(self, tag="v0.8d62-kit1", fail=False):
        self.tag, self.fail, self.calls = tag, fail, 0

    def __call__(self):
        self.calls += 1
        if self.fail:
            raise OSError("no network")
        return {"tag_name": self.tag, "html_url": "https://example.invalid/r"}


def _paths():
    d = tempfile.mkdtemp()
    return os.path.join(d, "cache.json"), os.path.join(d, "told.json")


def test_builds_order_like_the_vers_resource():
    assert U.newer("0.8d61", "0.8d60")
    assert U.newer("0.8d10", "0.8d9"), "revisions compare as numbers, not text"
    assert U.newer("0.9d1", "0.8d99")
    assert U.newer("0.8a1", "0.8d99"), "alpha follows development"
    assert U.newer("0.8", "0.8b9"), "a final release follows its betas"
    assert not U.newer("0.8d60", "0.8d60")
    assert not U.newer("0.8d59", "0.8d60")


def test_an_unreadable_build_is_never_announced():
    assert not U.newer("garbage", "0.8d60")
    assert not U.newer("0.8d61", "")
    assert U.parse_build("0.8x1") is None


def test_the_build_comes_out_of_the_release_tag():
    assert U.build_from_tag("v0.8d61-kit1") == "0.8d61"
    assert U.build_from_tag("0.9") == "0.9"
    assert U.build_from_tag("nightly") == ""


def test_github_is_asked_once_a_day_and_the_answer_is_shared():
    cache, _ = _paths()
    f = Fetch()
    assert U.latest_release(now=1000, fetch=f, cache=cache)["build"] == "0.8d62"
    assert U.latest_release(now=1000 + 3600, fetch=f, cache=cache)["build"] == "0.8d62"
    assert f.calls == 1, "a second instance within the day reads the cache"
    U.latest_release(now=1000 + U.TTL_OK + 1, fetch=f, cache=cache)
    assert f.calls == 2


def test_no_network_is_remembered_for_an_hour_not_retried_on_every_reconnect():
    cache, _ = _paths()
    f = Fetch(fail=True)
    assert U.latest_release(now=0, fetch=f, cache=cache) is None
    assert U.latest_release(now=600, fetch=f, cache=cache) is None
    assert f.calls == 1
    U.latest_release(now=U.TTL_FAIL + 1, fetch=f, cache=cache)
    assert f.calls == 2


def test_a_guest_on_an_older_build_is_told_once():
    cache, told = _paths()
    f = Fetch("v0.8d62-kit1")
    got = U.pending_notice("mbp2013", "0.8d61", now=0, fetch=f, cache=cache, notified=told)
    assert got and got[1] == "0.8d62" and "0.8d62" in got[0]
    U.mark_notified("mbp2013", "0.8d62", notified=told)
    assert U.pending_notice("mbp2013", "0.8d61", now=10, fetch=f, cache=cache, notified=told) is None
    assert U.pending_notice("claudia", "0.8d61", now=10, fetch=f, cache=cache, notified=told), \
        "being told is per guest"


def test_a_later_release_is_told_again():
    cache, told = _paths()
    U.mark_notified("mbp2013", "0.8d62", notified=told)
    f = Fetch("v0.8d63-kit1")
    got = U.pending_notice("mbp2013", "0.8d61", now=0, fetch=f, cache=cache, notified=told)
    assert got and got[1] == "0.8d63"


def test_a_current_guest_and_an_old_daemon_hear_nothing():
    cache, told = _paths()
    f = Fetch("v0.8d61-kit1")
    assert U.pending_notice("g", "0.8d61", now=0, fetch=f, cache=cache, notified=told) is None
    assert U.pending_notice("g", "", now=0, fetch=f, cache=cache, notified=told) is None, \
        "a daemon before 0.8d61 reports no build and does not know NOTIFY"


def test_the_notice_fits_the_alert_and_macroman():
    t = U.notice_text("0.8d62")
    assert len(t) < 250
    t.encode("ascii")


def test_the_check_can_be_switched_off():
    assert U.enabled({})
    for off in ("0", "off", "no", "false", "OFF"):
        assert not U.enabled({"APPLEBRIDGE_UPDATE_CHECK": off})


def test_the_host_switch_reads_the_environment_before_local_env():
    import host_server as H
    saved = os.environ.get("APPLEBRIDGE_UPDATE_CHECK")
    orig = H.host_config.read_local_env
    try:
        H.host_config.read_local_env = lambda *a, **k: {"APPLEBRIDGE_UPDATE_CHECK": "0"}
        os.environ.pop("APPLEBRIDGE_UPDATE_CHECK", None)
        assert not H.update_check_enabled(), "local.env can switch it off"
        os.environ["APPLEBRIDGE_UPDATE_CHECK"] = "1"
        assert H.update_check_enabled(), "the environment wins over local.env"
        H.host_config.read_local_env = lambda *a, **k: {}
        os.environ.pop("APPLEBRIDGE_UPDATE_CHECK", None)
        assert H.update_check_enabled(), "on by default"
    finally:
        H.host_config.read_local_env = orig
        if saved is None:
            os.environ.pop("APPLEBRIDGE_UPDATE_CHECK", None)
        else:
            os.environ["APPLEBRIDGE_UPDATE_CHECK"] = saved


def test_the_host_reads_the_build_from_hello():
    import host_server as H
    assert H.parse_hello_build("STATUS:0\rSTDOUT:60\rABVERSION:2;FEAT=;NONCE=;PROOF=;NAME=mbp2013;BUILD=0.8d61\r") \
        == "0.8d61"
    assert H.parse_hello_build("ABVERSION:2;FEAT=;NONCE=;PROOF=;NAME=x") == ""
    assert "NOTIFY:" in H.ROUTED_VERBS, "an unrouted verb falls through to ToolServer and 'succeeds'"


if __name__ == "__main__":
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    failed = 0
    for t in tests:
        try:
            t()
            print(f"ok   {t.__name__}")
        except AssertionError as e:
            failed += 1
            print(f"FAIL {t.__name__}: {e}")
    print(f"\n{len(tests) - failed}/{len(tests)} passed")
    sys.exit(1 if failed else 0)
