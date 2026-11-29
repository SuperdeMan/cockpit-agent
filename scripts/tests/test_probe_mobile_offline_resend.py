import hashlib
import json
import xml.etree.ElementTree as ET

import pytest

from scripts import probe_mobile_offline_resend as probe
from scripts.probe_mobile_offline_resend import (
    PKG, QUESTION_PREFIX, Phone, displayed_reply, offline_window, one_trace, question_for_run, queue_facts, ready_to_send,
)


def ui(*items):
    root = ET.Element("hierarchy")
    for test_id, text, label, y in items:
        ET.SubElement(root, "node", {
            "package": PKG, "resource-id": test_id, "text": text, "content-desc": label,
            "class": "android.widget.EditText" if test_id == "composer-input" else "android.widget.TextView",
            "enabled": "true",
            "bounds": f"[0,{y}][100,{y+20}]",
        })
    return root


def test_explicit_queue_is_distinct_from_draft_generic_offline_banner_and_pending():
    question = "Please repeat this reference. Q1234567890."
    pending = ("msg-pending", "正在思考", "", 80)
    dock = ("dock-queue", "", "", 120)
    generic = ("presence-capsule", "已断开 · 消息会排队", "", 110)
    observed = queue_facts(ui(("composer-input", question, "", 50), pending, generic), question)
    assert observed["pending_visible"] and not observed["question_visible"] and not observed["explicit_queue"]
    assert queue_facts(ui(("", question, "", 50), pending, dock), question)["explicit_queue"]
    # 明确的一个排队项本身是独立证据，即便键盘遮住了列表中的等待气泡。
    observed = queue_facts(ui(("", "1 条消息排队中，连上后自动补发", "", 100)), question)
    assert observed["explicit_queue"] and not observed["pending_visible"]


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


def test_only_the_matching_draft_and_actual_send_action_are_tapped():
    q = QUESTION_PREFIX + "Q1234567890."
    draft = ("composer-input", q, "", 50)
    assert ready_to_send(ui(draft, ("composer-send", "", "发送", 50)), q)
    assert not ready_to_send(ui(draft, ("composer-send", "", "停止播报", 50)), q)
    assert not ready_to_send(ui(("composer-input", "其他草稿", "", 50), ("composer-send", "", "发送", 50)), q)


@pytest.mark.parametrize("digits,expected", [("1", True), ("01", True), ("0", False), ("11", False), ("101", False), ("", False)])
def test_clock_icon_may_add_leading_zero_but_cannot_turn_another_count_into_one(digits, expected):
    assert probe.explicit_pixel_queue({"queue_count_digits": digits, "resend_instruction": True}) is expected
    assert not probe.explicit_pixel_queue({"queue_count_digits": digits, "resend_instruction": False})


def test_replay_requires_transport_receipt_original_crop_and_separate_result(tmp_path, monkeypatch):
    crop = tmp_path / "captured.png"
    crop.write_bytes(b"recorded crop")
    hashed = hashlib.sha256(crop.read_bytes()).hexdigest()
    source = tmp_path / "live.json"
    output = tmp_path / "replay.json"
    receipt = {"mode": "exercise", "status": "failed", "failure": probe.UNCONFIRMED_QUEUE, "apk_sha256": "a",
               "release_sha": "b", "send_tap_intent": True, "sent_offline_ms": 10, "offline_zero_verified_ms": 30,
               "matching_turns_offline": 0, "stable_matching_turns": 1, "trace_id": "1234567890123456",
               "radios": {"airplane": "0"}, "restored_radios": {"airplane": "0"}, "edge_reachable_after": True,
               "reply": {"status": "ok", "actions": 0, "matched_on_screen": True},
               "offline_witnesses": [{"pixels": {"crop": crop.name, "crop_sha256": hashed}}]}
    source.write_text(json.dumps(receipt), encoding="utf-8")
    monkeypatch.setattr(probe, "read_queue_pixels", lambda *a, **kw: {"explicit_single_queue": True})
    probe.replay_queue(source, output, "a", "b")
    assert json.loads(source.read_text(encoding="utf-8"))["status"] == "failed"
    assert json.loads(output.read_text(encoding="utf-8"))["mode"] == "replay"
    crop.write_bytes(b"changed")
    with pytest.raises(RuntimeError, match="指纹"):
        probe.replay_queue(source, tmp_path / "second.json", "a", "b")
    source.write_text(json.dumps({**receipt, "failure": "连接未恢复"}), encoding="utf-8")
    with pytest.raises(RuntimeError, match="其他现场故障"):
        probe.replay_queue(source, tmp_path / "third.json", "a", "b")


def test_retry_accepts_only_the_probes_provably_unsent_fixture():
    q = QUESTION_PREFIX + "Q1234567890."
    prev = {"status": "failed", "question": q, "started_ms": 5000, "apk_sha256": "apk", "release_sha": "sha"}
    assert question_for_run(prev, "apk", "sha") == (q, 3000)
    for change in ({"send_tap_intent": True}, {"question": "不是本工具的草稿"}, {"release_sha": "older"}):
        with pytest.raises(RuntimeError):
            question_for_run({**prev, **change}, "apk", "sha")


def test_vpn_stays_foreground_until_the_original_edge_is_reachable():
    commands = []
    class Fake:
        def shell(self, command):
            commands.append(command)
            if command.startswith("cmd package resolve-activity"):
                return "com.tailscale.ipn/.MainActivity"
            return ""

        def edge_reachable(self, host, port):
            commands.append("link-confirmed")
            return True

    events = {}
    Phone.restore_vpn(Fake(), "service.example", 8443, events.__setitem__)
    assert events == {"vpn_foreground_recovery": True}
    assert "am force-stop com.tailscale.ipn" not in commands
    assert commands.index("link-confirmed") < len(commands) - 1
    assert commands[-1].endswith(f"{PKG}/.MainActivity")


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
