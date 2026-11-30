import json
import os
import sys
import threading
import uuid

import pytest

from r6playbook.app import single


@pytest.mark.skipif(sys.platform != "win32", reason="a Windows mutex")
def test_second_copy_is_refused_until_the_first_ends(tmp_path):
    name = r"Local\R6PlaybookTest-" + uuid.uuid4().hex
    a = single.Instance(name, tmp_path / "instance.json")
    b = single.Instance(name, tmp_path / "instance.json")
    assert a.acquire()
    assert not b.acquire()
    a.release()
    assert b.acquire()
    b.release()


def test_second_copy_asks_the_first_to_show_its_window(tmp_path):
    from r6playbook.app.server import make_server
    from r6playbook.app.service import Service
    s = Service(settings_path=tmp_path / "s.json", db=tmp_path / "h.db", replay_store=tmp_path,
                playbook_dir=tmp_path, profile_path=tmp_path / "p.json", phone_devices=tmp_path / "d.json")
    shown = threading.Event()
    s.open_window = shown.set
    srv = make_server(s, 0)
    try:
        first = single.Instance("unused", tmp_path / "instance.json")
        first.publish(srv.server_address[1], srv.token)
        assert json.loads((tmp_path / "instance.json").read_text())["pid"] == os.getpid()
        assert single.Instance("unused", tmp_path / "instance.json").show_running()
        assert shown.wait(5)
        bad = tmp_path / "bad.json"                                   # a stale file: no copy answers
        bad.write_text(json.dumps({"pid": 1, "port": 1, "token": "x"}))
        assert not single.Instance("unused", bad).show_running(timeout=1)
        first.release()
        assert not (tmp_path / "instance.json").exists()
    finally:
        srv.shutdown()
