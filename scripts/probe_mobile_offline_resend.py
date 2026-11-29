"""OPPO 真机断网入队与补达（E-02）。默认只读，实际断网使用 --exercise-network。

从仓库根以 python -m scripts.probe_mobile_offline_resend 运行。完整协议见 mobile/e2e/README.md。
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import secrets
import subprocess
import time
import urllib.parse
import xml.etree.ElementTree as ET
from contextlib import contextmanager
from pathlib import Path

from scripts.dev_stack_lib import read_root_env
from scripts.e2e_target import endpoint_environment, resolve_e2e_target
from scripts.probe_history_window import _http_json
from scripts.probe_qa_long_sessions import cloud_release_snapshot
from scripts.probe_ui_perf import PKG, adb_path

ROOT = Path(__file__).resolve().parents[1]
VPN = "com.tailscale.ipn"
EMPTY_COMPOSER = {"", "输入文字，或按住说话…", "和小舟说点什么…"}
QUESTION_PREFIX = "Please repeat this reference in your reply. "
UNCONFIRMED_QUEUE = "已完成传输与回复核对，离线界面的明确队列项仍待核实"


def require(ok: bool, message: str) -> None:
    if not ok:
        raise RuntimeError(message)


def wait_for(read, accept, timeout, description):
    deadline = time.monotonic() + timeout
    while True:
        value = read()
        if accept(value):
            return value
        if time.monotonic() >= deadline:
            raise TimeoutError(description)
        time.sleep(1)


def nodes(screen, test_id=None):
    return [node for node in screen.iter("node") if node.get("package") == PKG
            and (test_id is None or node.get("resource-id", "").split("/")[-1] == test_id)]


def content(node):
    return (node.get("text") or node.get("content-desc") or "").strip()


def one(screen, test_id):
    found = nodes(screen, test_id)
    require(len(found) == 1, f"找不到唯一的 {test_id}")
    return found[0]


def transport(screen):
    for node in nodes(screen, "health-dot"):
        label = node.get("content-desc", "")
        for word, state in (("连接正常", "online"), ("连接重连中", "reconnecting"), ("连接已断开", "offline")):
            if word in label:
                return state
    return "unknown"


def queue_facts(screen, question):
    # 记录明确的队列项。键盘可能使问句和等待气泡离开可见区，各自记录，不要求三者同帧。
    normalized = ["".join(content(n).split()) for n in nodes(screen)]
    return {
        "explicit_queue": bool(nodes(screen, "dock-queue")) or any(
            re.search(r"(?<!\d)1条消息排队中", text) for text in normalized),
        "pending_visible": bool(nodes(screen, "msg-pending")),
        "question_visible": any(content(n) == question for n in nodes(screen)
                                if n.get("class") != "android.widget.EditText"),
        "app_nodes": len(normalized),
    }


def ready_to_send(screen, question):
    inputs, buttons = nodes(screen, "composer-input"), nodes(screen, "composer-send")
    return (len(inputs) == len(buttons) == 1 and inputs[0].get("text") == question
            and buttons[0].get("content-desc") == "发送" and buttons[0].get("enabled") == "true")


def explicit_pixel_queue(facts):
    # ColorOS 这张卡的时钟图标可能被识别成前导 0。仍要求队列数是十进制 1，且有补发说明。
    return (facts.get("resend_instruction") is True
            and re.fullmatch(r"0*1", facts.get("queue_count_digits", "")) is not None)


def read_queue_pixels(image, crop, composer_top):
    require(image.startswith(b"\x89PNG\r\n\x1a\n"), "队列截图格式无效")
    require(not crop.exists(), "队列取证裁图已存在")
    command = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
               str(ROOT / "mobile/e2e/tools/read_queue_card.ps1"), "-CropPath", str(crop),
               "-ComposerTop", str(composer_top)]
    result = subprocess.run(command, input=base64.b64encode(image), capture_output=True, timeout=20)
    require(result.returncode == 0, "本机中文 OCR 不可用")
    facts = json.loads(result.stdout)
    facts["explicit_single_queue"] = explicit_pixel_queue(facts)
    facts["crop"] = crop.name
    facts["crop_sha256"] = hashlib.sha256(crop.read_bytes()).hexdigest()
    return facts


def question_for_run(previous, apk, release):
    if previous is None:
        return QUESTION_PREFIX + f"Q{secrets.token_hex(5).upper()}.", int(time.time() * 1000) - 2000
    question = previous.get("question", "")
    require(previous.get("status") == "failed" and not previous.get("send_tap_intent")
            and previous.get("apk_sha256") == apk and previous.get("release_sha") == release
            and bool(re.fullmatch(re.escape(QUESTION_PREFIX) + r"Q[0-9A-F]{10}\.", question)),
            "只能接续同包、同 release 且还没有点发送的测试草稿")
    return question, int(previous["started_ms"]) - 2000


def bounds(node):
    points = list(map(int, re.findall(r"-?\d+", node.get("bounds", ""))))
    require(len(points) == 4 and points[2] > points[0] and points[3] > points[1], "控件不在可点击范围")
    return points


def displayed_reply(screen, question, speech):
    """避免历史同文气泡误过。回复须属于本次 nonce，或位于本次新问句下方。"""
    target = "".join(speech.split())
    if not target or transport(screen) != "online" or nodes(screen, "dock-queue"):
        return False
    question_rows = [n for n in nodes(screen) if content(n) == question and n.get("class") == "android.widget.TextView"]
    nonce = question.split()[-1].rstrip(".")
    for answer in nodes(screen, "bubble-text"):
        if "".join(content(answer).split()) != target:
            continue
        if nonce.lower() in speech.lower():
            return True
        if any(bounds(q)[3] <= bounds(answer)[1] for q in question_rows):
            return True
    return False


class Phone:
    def __init__(self):
        self.adb = adb_path()
        self.serial = subprocess.check_output(
            ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File",
             str(ROOT / "scripts/mobile_device.ps1"), "-Role", "test"], text=True,
        ).strip()
        # 断网后仍须能从主机恢复。Windows 有些 USB 驱动的 get-devpath 只回 unknown。
        direct = subprocess.run([self.adb, "-d", "get-serialno"], capture_output=True, text=True)
        physical = self.command("get-devpath").startswith("usb:")
        require(physical or (direct.returncode == 0 and direct.stdout.strip() == self.serial), "需要可确认的 OPPO USB 连接")
        require(self.shell("getprop ro.product.manufacturer").upper() == "OPPO", "目标不是 OPPO")

    def command(self, *args, timeout=15):
        result = subprocess.run([self.adb, "-s", self.serial, *args], capture_output=True,
                                encoding="utf-8", errors="replace", timeout=timeout)
        require(result.returncode == 0, "OPPO ADB 操作失败")
        return result.stdout.strip()

    def shell(self, command):
        return self.command("shell", command)

    def screen(self):
        try:
            raw = self.command("exec-out", "uiautomator", "dump", "--compressed", "/dev/tty")
        except subprocess.TimeoutExpired:
            return ET.Element("hierarchy")
        start, end = raw.find("<?xml"), raw.rfind("</hierarchy>")
        if start < 0 or end < start:
            return ET.Element("hierarchy")
        try:
            return ET.fromstring(raw[start:end + len("</hierarchy>")])
        except ET.ParseError:
            return ET.Element("hierarchy")

    def tap(self, node):
        x1, y1, x2, y2 = bounds(node)
        self.shell(f"input tap {(x1 + x2) // 2} {(y1 + y2) // 2}")

    def radios(self):
        wifi = self.shell("cmd wifi status").partition("\n")[0].strip()
        return {"airplane": self.shell("settings get global airplane_mode_on"),
                "wifi": {"Wifi is enabled": True, "Wifi is disabled": False}.get(wifi),
                "mobile_data": self.shell("settings get global mobile_data")}

    def restore(self, before):
        if self.shell("settings get global airplane_mode_on") != before["airplane"]:
            self.shell("cmd connectivity airplane-mode disable")
        wait_for(lambda: self.shell("settings get global airplane_mode_on"), lambda v: v == "0", 12, "飞行模式未恢复")
        if self.radios()["wifi"] != before["wifi"]:
            self.shell("svc wifi " + ("enable" if before["wifi"] else "disable"))
        return wait_for(self.radios, lambda v: v == before, 20, "手机网络开关与试前不一致")

    def package_hash(self):
        path = self.shell(f"pm path {PKG}")
        require(bool(re.fullmatch(r"package:/[A-Za-z0-9/+=~@_,.:-]+\.apk", path)), "无法定位唯一安装包")
        return self.shell("sha256sum " + path.removeprefix("package:")).split()[0]

    def vpn_running(self):
        return bool(self.shell(f"pidof {VPN} || true"))

    def keyboard_visible(self):
        flags = self.shell("dumpsys input_method | grep -m 3 -E 'mInputShown=|mIsInputViewShown=' || true")
        return "mInputShown=true" in flags and "mIsInputViewShown=true" in flags

    def edge_reachable(self, host, port):
        # 主机和端口来自 cloud_endpoints 已校验的项目配置，只建立到该入口的 TCP 连接。
        result = subprocess.run([self.adb, "-s", self.serial, "shell", f"toybox nc -w 2 -W 2 {host} {port} </dev/null"],
                                capture_output=True, timeout=7)
        return result.returncode == 0

    def queue_pixels(self, crop, composer_top):
        resumed = self.shell("dumpsys activity activities | grep topResumedActivity || true")
        require(any(f" {PKG}/" in line for line in resumed.splitlines()), "截图时聊天 App 不在前台")
        displays = self.shell("dumpsys display").split("DisplayDeviceInfo{")[1:]
        active = [m[1] for block in displays if re.search(r"\bstate ON\b", block[:1400])
                  and (m := re.search(r'uniqueId="local:(\d+)"', block[:450]))]
        require(len(active) == 1, "无法确认唯一点亮的物理屏")
        image = subprocess.run([self.adb, "-s", self.serial, "exec-out", "screencap", "-p", "-d", active[0]],
                               capture_output=True, timeout=12, check=True).stdout
        return read_queue_pixels(image, crop, composer_top)

    def restore_vpn(self, host, port, event):
        activity = self.shell(f"cmd package resolve-activity --brief -a android.intent.action.MAIN "
                              f"-c android.intent.category.LAUNCHER {VPN}").splitlines()[-1]
        require(bool(re.fullmatch(r"com\.tailscale\.ipn/[.\w]+", activity)), "找不到原 VPN 的启动入口")
        try:
            self.shell(f"am start -W -n {activity}")
            event("vpn_foreground_recovery", True)
            try:
                wait_for(lambda: self.edge_reachable(host, port), bool, 20, "原 VPN 会话仍未连回")
            except TimeoutError:
                event("vpn_restart_used", True)
                self.shell(f"am force-stop {VPN}")
                self.shell(f"am start -W -n {activity}")
                wait_for(lambda: self.edge_reachable(host, port), bool, 60, "原 VPN 重启后仍未连回")
        finally:
            self.shell(f"am start -W -a android.intent.action.MAIN -c android.intent.category.LAUNCHER -n {PKG}/.MainActivity")


@contextmanager
def offline_window(phone, before, event, recover_link):
    event("airplane_enable_intent", True)
    try:
        phone.shell("cmd connectivity airplane-mode enable")
        offline = wait_for(phone.radios, lambda v: v["airplane"] == "1" and isinstance(v["wifi"], bool),
                           12, "飞行模式没有开启")
        if offline["wifi"]:
            phone.shell("svc wifi disable")
            event("wifi_temporarily_disabled", True)
        wait_for(phone.radios, lambda v: v["airplane"] == "1" and v["wifi"] is False, 15, "未确认无线网络关闭")
        yield
    except (RuntimeError, OSError) as exc:
        event("offline_failure", str(exc) if isinstance(exc, (RuntimeError, TimeoutError)) else type(exc).__name__)
        raise
    finally:
        restored = phone.restore(before)
        event("restored_radios", restored)
        recover_link()


def exact_matches(collector, question, since):
    query = urllib.parse.urlencode({"q": question, "since": since, "limit": 20})
    result = _http_json(f"{collector}/api/search?{query}", timeout=8)
    rows = result if isinstance(result, list) else result.get("items", result.get("rows", []))
    return [row for row in rows if row.get("user_text") == question]


def one_trace(rows):
    if not rows:
        return None
    require(len(rows) == 1, "同一条离线消息有多个云端记录")
    trace = rows[0].get("trace_id", "")
    require(bool(re.fullmatch(r"[0-9a-fA-F]{16,32}", trace)), "云端 trace 标识无效")
    return trace


def check_release(sha):
    status = cloud_release_snapshot(sha)
    require(not status["failures"], "云端版本或健康状态与预期不一致")


def exercise(phone, initial, host, port, collector, question, since, allow_vpn_recovery, event, output):
    event("question", question)
    reference = question.split()[-1].rstrip(".")
    event("reference", reference)
    require(not exact_matches(collector, question, since), "提问标记已存在")
    def recover_link():
        try:
            wait_for(lambda: phone.edge_reachable(host, port), bool, 40, "原云端链路未自行恢复")
        except TimeoutError:
            if not allow_vpn_recovery or not initial["vpn_was_running"]:
                raise
            phone.restore_vpn(host, port, event)
            wait_for(lambda: phone.edge_reachable(host, port), bool, 25, "返回聊天页后云端链路不可达")
        event("edge_reachable_after", True)

    with offline_window(phone, initial["radios"], event, recover_link):
        require(not phone.edge_reachable(host, port), "手机仍可连接云端入口")
        screen = wait_for(phone.screen, lambda s: transport(s) in ("offline", "reconnecting"), 65, "App 未确认断连")
        event("offline_transport", transport(screen))
        box = one(screen, "composer-input")
        if box.get("text") == question:
            event("draft_source", "verified_unsent_fixture")
        else:
            require(box.get("text", "") in EMPTY_COMPOSER, "输入框已有其他草稿")
            phone.tap(box)
            wait_for(phone.screen, lambda s: any(n.get("focused") == "true" for n in nodes(s, "composer-input")),
                     25, "聊天输入框未获得焦点")
            phone.shell("input text '" + question.replace(" ", "%s") + "'")
            screen = wait_for(phone.screen, lambda s: any(n.get("text") == question for n in nodes(s, "composer-input")),
                              25, "离线输入回读失败")
            event("draft_source", "typed_offline")
        # OPPO 的键盘上方有真实发送键。直接使用这一帧的位置，避免 BACK 误退页面或在布局变化时取旧坐标。
        if not ready_to_send(screen, question):
            screen = wait_for(phone.screen, lambda s: ready_to_send(s, question), 30, "发送键未就绪")
        require(transport(screen) in ("offline", "reconnecting"), "发送前断连事实失效")
        composer_top = bounds(one(screen, "composer-input"))[1]
        event("send_tap_intent", True)
        phone.tap(one(screen, "composer-send"))
        event("sent_offline_ms", int(time.time() * 1000))
        offline_count = len(exact_matches(collector, question, since))
        event("matching_turns_offline", offline_count)
        require(offline_count == 0, "恢复网络前消息已到服务端")
        witnesses = []
        queue_seen = False
        for attempt in range(2):
            time.sleep(1)
            crop = output.with_name(f"{output.stem}-queue-{attempt+1}.png")
            witness = {}
            try:
                witness["pixels"] = phone.queue_pixels(crop, composer_top)
            except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
                witness["pixel_error"] = type(exc).__name__
            try:
                witness["ui"] = queue_facts(phone.screen(), question)
            except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                witness["ui_error"] = type(exc).__name__
            witnesses.append(witness)
            event("offline_witnesses", witnesses)
            queue_seen = (witness.get("ui", {}).get("explicit_queue", False)
                          or witness.get("pixels", {}).get("explicit_single_queue", False))
            if queue_seen:
                break
            if attempt == 0 and phone.keyboard_visible():
                phone.shell("input keyevent KEYCODE_BACK")
                event("keyboard_hidden_after_send", True)
        event("queue_seen", queue_seen)
        require(not phone.edge_reachable(host, port) and not exact_matches(collector, question, since),
                "离线观测结束时链路或云端零匹配不成立")
        event("offline_zero_verified_ms", int(time.time() * 1000))

    trace = wait_for(lambda: one_trace(exact_matches(collector, question, since)), bool, 95, "队列未补达到云端")
    event("trace_id", trace)
    def finished_turn():
        turn = _http_json(f"{collector}/api/turns/{trace}", timeout=8)["turn"]
        require(turn.get("status") not in ("cancelled", "error", "failed"), "本条请求以失败或取消终结")
        return turn if turn.get("status") == "ok" and turn.get("speech") else None
    turn = wait_for(finished_turn, bool, 75, "云端尚无终态回复")
    require(turn.get("user_text") == question and turn["status"] == "ok" and int(turn.get("actions") or 0) == 0,
            "匹配轮业务状态或动作数不符合只读测试")
    speech = turn["speech"]
    wait_for(phone.screen, lambda s: displayed_reply(s, question, speech), 80, "手机未显示本轮完整回复")
    event("reply", {"status": turn["status"], "actions": 0, "characters": len(speech),
                    "sha256": hashlib.sha256(speech.encode()).hexdigest(), "matched_on_screen": True,
                    "reference_echoed": reference.lower() in speech.lower()})
    time.sleep(15)
    require(one_trace(exact_matches(collector, question, since)) == trace, "稳定期后重复或丢失")
    require(phone.shell(f"pidof {PKG}") == initial["pid"], "补达过程中 App 进程被替换")
    require(phone.radios() == initial["radios"], "回读时手机网络开关与试前不同")
    event("stable_matching_turns", 1)
    return queue_seen


def replay_queue(source, output, apk, release):
    """只重算已存在的队列裁图，原报告中的在线、离线和恢复事实原样校验。"""
    live = json.loads(source.read_text(encoding="utf-8"))
    reply = live.get("reply", {})
    require(live.get("mode") == "exercise" and live.get("apk_sha256") == apk and live.get("release_sha") == release,
            "原始记录的车道或版本不符")
    require(live.get("status") == "passed" or (live.get("status") == "failed" and live.get("failure") == UNCONFIRMED_QUEUE),
            "队列裁图回放不能覆盖其他现场故障")
    require(live.get("send_tap_intent") and live.get("matching_turns_offline") == 0
            and 0 < live.get("sent_offline_ms", 0) <= live.get("offline_zero_verified_ms", 0),
            "缺少断网提交和恢复前的零匹配事实")
    require(live.get("stable_matching_turns") == 1 and live.get("trace_id") and reply.get("matched_on_screen")
            and reply.get("status") == "ok" and reply.get("actions") == 0
            and live.get("edge_reachable_after") and live.get("restored_radios") == live.get("radios"),
            "缺少唯一送达、回复或恢复证据")
    require(not output.exists(), "回放输出文件已存在")
    output.parent.mkdir(parents=True, exist_ok=True)
    for i, witness in enumerate(live.get("offline_witnesses", [])):
        pixels = witness.get("pixels", {})
        name = pixels.get("crop", "")
        if not name:
            continue
        require(Path(name).name == name and name.endswith(".png"), "裁图不在原报告目录")
        path = (source.parent / name).resolve()
        require(path.is_relative_to(source.parent.resolve()), "裁图不在原报告目录")
        image = path.read_bytes()
        digest = hashlib.sha256(image).hexdigest()
        require(digest == pixels.get("crop_sha256"), "裁图指纹与原始采样不一致")
        crop = output.with_name(f"{output.stem}-row-{i+1}.png")
        facts = read_queue_pixels(image, crop, composer_top=60)
        if facts["explicit_single_queue"]:
            receipt = {"mode": "replay", "status": "passed", "source": source.name,
                       "source_sha256": hashlib.sha256(source.read_bytes()).hexdigest(), "original_status": live["status"],
                       "apk_sha256": apk, "release_sha": release, "trace_id": live["trace_id"],
                       "original_crop_sha256": digest, "pixels": facts}
            with output.open("x", encoding="utf-8") as stream:
                json.dump(receipt, stream, ensure_ascii=False, indent=2)
            return
    raise RuntimeError("原始裁图不能证实一条消息排队中")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--expected-release", required=True)
    parser.add_argument("--apk-sha256", required=True)
    parser.add_argument("--out", type=Path, required=True, help="本次新建的 JSON 证据文件")
    parser.add_argument("--exercise-network", action="store_true", help="经授权后执行一次临时断网")
    parser.add_argument("--recover-vpn", action="store_true", help="原 VPN 链路未恢复时允许重启已有进程")
    parser.add_argument("--resume-unsent", type=Path, help="接续失败报告中已核实从未点发送的本工具草稿")
    parser.add_argument("--replay-queue", type=Path, help="仅反查原始裁图和既有传输证据，离线重算队列判据")
    args = parser.parse_args()
    require(bool(re.fullmatch(r"[0-9a-f]{40}", args.expected_release)), "需要完整 release SHA")
    require(bool(re.fullmatch(r"[0-9a-f]{64}", args.apk_sha256)), "需要 APK SHA-256")
    if args.replay_queue:
        require(not (args.exercise_network or args.recover_vpn or args.resume_unsent), "回放与真机操作互斥")
        replay_queue(args.replay_queue, args.out, args.apk_sha256, args.expected_release)
        print(f"replay passed，证据 {args.out}")
        return
    env = dict(os.environ)
    env.update(read_root_env(ROOT, {"TAILNET_FQDN"}))
    target = resolve_e2e_target(ROOT, explicit=None, environ=env)
    require(target.name == "cloud", "此设备验收使用云端目标")
    urls = endpoint_environment(target)
    edge = urllib.parse.urlsplit(urls["WS_URL"])
    check_release(args.expected_release)
    phone = Phone()
    calls = re.findall(r"mCallState=(\d+)", phone.shell("dumpsys telephony.registry"))
    require(calls and set(calls) == {"0"}, "通话状态不允许断网")
    radios = phone.radios()
    require(radios["airplane"] == "0" and isinstance(radios["wifi"], bool)
            and phone.package_hash() == args.apk_sha256, "初始网络状态或包身份不符")
    require(phone.edge_reachable(edge.hostname, edge.port), "OPPO 无法连接配置的云端入口")
    screen = wait_for(phone.screen, lambda s: transport(s) == "online" and len(nodes(s, "composer-input")) == 1,
                      40, "请先在 OPPO 正常聊天页建立连接")
    previous = json.loads(args.resume_unsent.read_text(encoding="utf-8")) if args.resume_unsent else None
    question, since = question_for_run(previous, args.apk_sha256, args.expected_release)
    draft = one(screen, "composer-input").get("text", "")
    require(draft in EMPTY_COMPOSER or (previous is not None and draft == question), "输入框已有其他草稿")
    require(not queue_facts(screen, question)["explicit_queue"] and not nodes(screen, "msg-pending"),
            "已有其他请求在排队或等待回复")
    collector = urls["COLLECTOR_URL"].rstrip("/")
    exact_matches(collector, f"preflight-{secrets.token_hex(5)}", int(time.time() * 1000))
    initial = {"radios": radios, "pid": phone.shell(f"pidof {PKG}"), "vpn_was_running": phone.vpn_running()}
    report = {"schema_version": 1, "mode": "exercise" if args.exercise_network else "preflight",
              "started_ms": int(time.time() * 1000), "device_role": "OPPO test", "model": phone.shell("getprop ro.product.model"),
              "apk_sha256": args.apk_sha256, "release_sha": args.expected_release, **initial, "vpn_restart_used": False,
              "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "runner_commit": subprocess.check_output(["git", "-C", str(ROOT), "rev-parse", "HEAD"], text=True).strip()}
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with args.out.open("x", encoding="utf-8") as output:
        json.dump(report, output, ensure_ascii=False)

    def record(field, value):
        report[field] = value
        tmp = args.out.with_suffix(args.out.suffix + ".tmp")
        tmp.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(args.out)

    try:
        if args.exercise_network:
            queue_seen = exercise(phone, initial, edge.hostname, edge.port, collector, question, since,
                                  args.recover_vpn, record, args.out)
            check_release(args.expected_release)
            require(phone.package_hash() == args.apk_sha256, "验收前后安装包不同")
            record("end_identities_verified", True)
            require(queue_seen, UNCONFIRMED_QUEUE)
        record("status", "passed")
    except (OSError, RuntimeError, ValueError, KeyboardInterrupt) as exc:
        record("status", "failed")
        record("failure", str(exc) if isinstance(exc, (RuntimeError, TimeoutError)) else type(exc).__name__)
        raise
    print(f"{report['mode']} passed，证据 {args.out}")


if __name__ == "__main__":
    main()
