import xml.etree.ElementTree as ET

import pytest

from scripts.probe_mobile_offline_resend import PKG, displayed_reply, offline_window, one_trace, queued


def ui(*items):
    root = ET.Element("hierarchy")
    for test_id, text, label, y in items:
        ET.SubElement(root, "node", {
            "package": PKG, "resource-id": test_id, "text": text, "content-desc": label,
            "class": "android.widget.EditText" if test_id == "composer-input" else "android.widget.TextView",
            "bounds": f"[0,{y}][100,{y+20}]",
        })
    return root


def test_offline_draft_and_ordinary_pending_do_not_prove_queue_admission():
    question = "Please repeat this reference. Q1234567890."
    pending = ("msg-pending", "正在思考", "", 80)
    dock = ("dock-queue", "", "", 120)
    assert not queued(ui(("composer-input", question, "", 50), pending, dock), question)
    assert not queued(ui(("", question, "", 50), pending), question)
    assert queued(ui(("", question, "", 50), pending, dock), question)


def test_old_matching_reply_or_still_queued_turn_cannot_pass():
    question = "Please repeat this reference. Q1234567890."
    online = ("health-dot", "", "连接正常；打开隐私栏", 0)
    user = ("", question, "", 60)
    old = ("bubble-text", "相同的答复", "", 20)
    fresh = ("bubble-text", "相同的\n答复", "", 100)
    assert not displayed_reply(ui(online, old, user), question, "相同的答复")
    assert not displayed_reply(ui(online, user, fresh, ("dock-queue", "", "", 150)), question, "相同的答复")
    assert displayed_reply(ui(online, user, fresh), question, "相同的答复")


def test_duplicate_server_rows_are_not_one_delivery():
    row = {"trace_id": "1234567890abcdef"}
    assert one_trace([]) is None
    assert one_trace([row]) == row["trace_id"]
    with pytest.raises(RuntimeError, match="多个"):
        one_trace([row, {"trace_id": "fedcba0987654321"}])


@pytest.mark.parametrize("wifi_in_airplane", [False, True])
def test_failure_while_offline_restores_radios_and_checks_the_link(wifi_in_airplane):
    before = {"airplane": "0", "wifi": True, "mobile_data": "1"}
    state = before.copy()
    changes = []

    class Phone:
        def radios(self):
            return state.copy()

        def shell(self, command):
            if command == "cmd connectivity airplane-mode enable":
                state.update(airplane="1", wifi=wifi_in_airplane)
            elif command == "svc wifi disable":
                state["wifi"] = False
            else:
                pytest.fail(command)
            changes.append(command)

        def restore(self, original):
            state.update(original)
            changes.append("restore")
            return self.radios()

    observed = {}
    with pytest.raises(RuntimeError, match="UI missing"):
        with offline_window(Phone(), before, observed.__setitem__, lambda: changes.append("check link")):
            assert state == {"airplane": "1", "wifi": False, "mobile_data": "1"}
            raise RuntimeError("UI missing")
    assert state == observed["restored_radios"] == before
    assert changes[-2:] == ["restore", "check link"]
    assert ("svc wifi disable" in changes) == wifi_in_airplane
