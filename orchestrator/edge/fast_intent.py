"""Fast Intent：端侧快意图分类器（PoC 规则版）。

只判定"是否高频确定指令(车控/媒体)"并抽槽位，给置信度。命中则本地秒回，否则上云。
新增 classify_structured() 输出公版 data 格式 {domain, intent, data}，覆盖座椅/天窗/后备箱等。
保持 classify() 向后兼容——现有调用者不受影响。
"""
from __future__ import annotations
import re

from runtime.clause_split import SEQUENCE_ZAI_RE, SPLIT_MARKERS, SPLIT_MARKERS_CAPTURING
from runtime.polarity import is_negated_directive, is_withdrawn_directive
from runtime.positions import SEAT_IDS, ids_of, position_spans, scan_positions
from runtime.reported_speech import is_reported_speech
from runtime.anaphora import has_anaphoric_subject
from runtime.deferred_condition import defers_to_later
from runtime.question_shape import OPERATION_VERBS as _OPERATION_VERBS
from runtime.question_shape import asks_for_explanation, asks_switch_state, is_non_directive_question

LOCAL_INTENTS = {
    # ⚠ `hvac.inc/dec` 2026-08-04 补入：温度增减此前**只以别名 `aircon.inc/dec` 登记**
    # （见下方风速那一段的注释），于是「一个动作只能有一个名字」这条治本改完之后，
    # 端侧反而认不出自己产出的规范名了。别名清理会照出这类漏网点，这是第二处。
    "hvac.set", "hvac.on", "hvac.off", "hvac.inc", "hvac.dec",
    "window.open", "window.close", "window.set", "window.inc", "window.dec",
    # ⚠ `media.stop` 2026-08-27 补入（QA N2）。`commands.yaml` 的 media 对象一直
    # 声明着 `stop/close` operates，缺的只是**规则出口**：所有「关/停」形态都被
    # `_to_legacy_name` 的 media_map 折成 `pause`，于是 VAL 初始态 `media=stopped`
    # **靠语音永远回不去**——探针的车态恢复轮因此每次都留一条不可能达成的差异。
    # 修的是出口不是尺子：「把 paused 也算作已停止」是把尺子改宽（卡 C2-B）。
    "media.play", "media.pause", "media.stop", "media.next", "media.prev",
    # 座椅。⚠ 2026-08-16（Q13）删掉 `.open/.close` 那半：`commands.yaml` 的
    # `edge_intents` 声明的是 on/off，命名收敛成唯一实现后 `.open/.close` **不可达**
    # （700 组合穷举证明，含大量不可能的 object×mode 过近似）。
    # **「两个名字都收着」不是兼容，是让分歧不显形**——单句路径产 `.open`、分段路径
    # 产 `.on`，两个都在表里，于是三个月没人看出这两条路根本不是同一条。
    "seat.heating.on", "seat.heating.off",
    "seat.ventilation.on", "seat.ventilation.off",
    "seat.massage.on", "seat.massage.off",
    "seat.lumbar_support.on", "seat.lumbar_support.off",
    "seat.lumbar_support.inc", "seat.lumbar_support.dec",
    "sunroof.open", "sunroof.close", "sunroof.set",
    "sunshade.open", "sunshade.close", "sunshade.set",
    "trunk.open", "trunk.close",
    # 前备箱（2026-10-12 开放语音，核心旅程 K05）：此前不在这里，「打开前备箱」整句上云、规划器拿 `trunk.open` 顶替。
    # 与后备箱同一条路：需确认，不在端侧秒回，带着确定性解析的章上云（`_edge_confirm`）。
    "frunk.open", "frunk.close",
    "door_lock.open", "door_lock.close",
    # 氛围灯/大灯/雨刷/香氛（同上，2026-08-16 删 `.open/.close` 死条目）
    "ambient_light.on", "ambient_light.off", "ambient_light.set",
    "headlight.on", "headlight.off",
    "wiper.on", "wiper.off", "wiper.speed.set", "wiper.speed.inc", "wiper.speed.dec",
    "rear_view_mirror.fold", "rear_view_mirror.unfold",
    # 后视镜加热（评审四轮待办 2026-09-25）：`commands.yaml` 早就在 modes 里声明了 heating，缺的是意图、规则、VAL 与话术
    "rear_view_mirror.heating.open", "rear_view_mirror.heating.close",
    "fragrance.on", "fragrance.off", "fragrance.set",
    # 香氛开关现状查询（2026-10-11，核心旅程 P3 C02「香氛现在开着吗」修前落到闲聊答「看不了当前状态」）
    "fragrance.query",
    "volume.set", "volume.inc", "volume.dec",
    # 油箱盖 / 充电口盖
    "fuel_tank_cover.open", "fuel_tank_cover.close",
    # 充电口盖开关现状查询（2026-10-16，核心旅程 K12「充电口现在开着吗」修前没有能力可派、诚实答看不了）
    "charging_port.query",
    "charging_port.open", "charging_port.close",
    # 除雾（前/后挡各一个物理开关；除霜同一组能力，差异只在词表层）
    "front_defogger.open", "front_defogger.close",
    "rear_defogger.open", "rear_defogger.close",
    # 电量查询 / 胎压 / 行车记录仪
    "battery.query",
    "tire_pressure.query",
    "dashcam.open", "dashcam.close",
    # ── R4.1b P0：端侧对象化（空气净化 / 导航播报 / 按键音；open/close 命名，与 classify() 快路径口径一致）──
    "air_purifier.open", "air_purifier.close",
    "navi_broadcast.open", "navi_broadcast.close", "navi_broadcast.set",
    "key_tone.open", "key_tone.close",
    # 驾驶模式 / 电源模式
    "driving_mode.set",
    "power_mode.set",
    # 注意：scene_mode.set（露营/小憩/观影/浪漫/冥想 等命名场景）刻意不入 LOCAL_INTENTS——
    # 这些命名场景由云端 scene-orchestrator 编排（展开为多动作 + 危险确认 + 低电量门控），
    # 端侧 scene_mode 仅设状态位、无编排能力。classify_structured 仍识别 scene_mode（保留
    # VAL 知识与语料），但 is_local=False 使其路由上云交 scene.activate。
    # 动能回收
    "energy_recovery.set", "energy_recovery.inc", "energy_recovery.dec",
    # 车道辅助
    "lane_departure_assistance.open", "lane_departure_assistance.close",
    "lane_assistance.open", "lane_assistance.close",
    # 方向盘（加热/高度）
    "steering_wheel.heating.open", "steering_wheel.heating.close",
    "steering_wheel.height.set", "steering_wheel.height.inc", "steering_wheel.height.dec",
    # 屏幕亮度
    "screen.brightness.set", "screen.brightness.inc", "screen.brightness.dec",
    # 注意：page/app/weather 为 online_only，不进 LOCAL_INTENTS，统一上云
    # 空调风速 / 温度增减
    "aircon.wind_speed.set", "aircon.wind_speed.inc", "aircon.wind_speed.dec",
    # ⚠ 2026-08-04 删 `aircon.inc/dec`，规范名 `hvac.inc/dec` 已补进本表开头。
    # **我第一版把删除理由写成「这两项没有任何产出方」，那句是没核就写的**：
    # `_to_legacy_name`（体感冷热复合意图那条路）当时仍在产 `aircon.inc`，删掉它
    # 直接让「感觉冷，把空调温度和风速都调一下」整句上云。两处已一起改到 `hvac.*`。
    # 判据：**清理死条目之前先证明它真的死了**——`grep` 一个名字要 grep 全部拼接点，
    # `f"aircon.{operate}"` 这种拼出来的名字，搜字面量是搜不到的。
    # ── 新增：蓝牙 ──
    "bluetooth.on", "bluetooth.off", "bluetooth.open", "bluetooth.close",
    "bluetooth.connect", "bluetooth.disconnect",
    # ── 新增：WiFi ──
    "wifi.on", "wifi.off", "wifi.open", "wifi.close",
    "wifi.connect", "wifi.disconnect",
    # ── 新增：个人热点 ──
    "hotspot.on", "hotspot.off", "hotspot.open", "hotspot.close",
    # ── 新增：自动驻车/制动 ──
    "auto_hold.on", "auto_hold.off", "auto_hold.open", "auto_hold.close",
    # ── 新增：主菜单/桌面 ──
    "launcher.return",
    # ── 新增：均衡器/音效 ──
    "equalizer.on", "equalizer.off", "equalizer.open", "equalizer.close", "equalizer.set",
    "sound_effect.set", "sound_effect.open", "sound_effect.close",
    # ── 新增：语音助手 ──
    "voice_assistant.on", "voice_assistant.off", "voice_assistant.open", "voice_assistant.close",
    "voice_assistant.set", "voice_assistant.wakeup", "voice_assistant.stop",
    # ── 新增：系统设置 ──
    "system.restore", "system.update", "system.clean",
    "factory_settings.restore",
    # ── 新增：360环视/倒车影像 ──
    "surround_view.on", "surround_view.off", "surround_view.open", "surround_view.close",
    # ── 新增：仪表设置 ──
    "dashboard.open", "dashboard.close",
    # ── 新增：电话 ──
    "phone.call", "phone.answer", "phone.hangup",
    # ── 新增：通讯录 ──
    "contacts.open", "contacts.close",
    # ── 新增：通话记录 ──
    "call_log.open", "call_log.close",
    # ── 新增：近光灯 ──
    "low_beam.on", "low_beam.off", "low_beam.open", "low_beam.close",
    # ── 静音（2026-08-19 QA 卡 Q8 / I-049）──
    "volume.mute", "volume.unmute",
    # ── 双闪（危险报警灯，2026-08-19 QA 卡 Q8 / I-050）──
    # 规则侧一直认得出 `warning_light`，只是名字不在本表 ⇒ 整句上云 ⇒ 云侧没有这个
    # 工具 ⇒ 就近误执行（真栈实测落到 hvac.off）。**「识别得了」和「能执行」是两件事。**
    "warning_light.open", "warning_light.close",
}


#: 通用媒体停止兜底认的媒体线索（2026-10-10）：没有这些词、也不是只说「停止 / 关闭」的句子，不在端侧判成停止媒体。
_MEDIA_STOP_CUES = ("播放", "音乐", "歌", "电台", "广播", "节目", "有声", "声音", "视频", "媒体", "听书",
                    "故事", "相声", "评书", "小说", "播客")

def _i(name: str, slots: dict, conf: float) -> dict:
    return {"name": name, "slots": slots, "confidence": conf}


# ── 场景管理句判定（端云分工，见 classify_structured 顶部）────────────────────
# 造/改/删「X模式」是云端 scene-orchestrator 的活；句中的车控词是场景内容不是当下指令。
_SCENE_CREATE_RE = re.compile(
    r"(创建|新建|自定义|帮我建|建立|建一个|建个|做一个|做个|存成|存为|设一个|设个)[^。]{0,8}模式")
_SCENE_EDIT_RE = re.compile(
    r"(删掉|删除|去掉|不要)\s*[一-龥]{1,6}模式"
    r"|[一-龥]{1,6}模式(的)?[^。]{0,10}(改成|改为|改到|加上|加一个|再加|去掉|删掉)")
# D8：驾驶/动力类模式词归端侧 driving_mode/power_mode（毫秒级秒回），不让场景编排抢走
_EDGE_MODE_RE = re.compile(
    r"(驾驶|运动|舒适|经济|节能|标准|雪地|越野|性能|省电|电量|动能回收)模式")

# 后挡除雾的量词形态。**长形在前**：`挡` 与 `挡风玻璃` 并列时，只列单字会让
# 「后挡风玻璃除雾」整句匹配不上（可选组吃掉「挡」之后紧跟的是「风」不是「除雾」，
# 空组也接不上）——2026-08-26 QA 的 N1 就是这么发生的：词表里原本写的是
# 「**档**风玻璃」（木字旁错字），于是**用户口误的那个写法能用、正确写法反而不行**，
# 恢复轮「关闭后挡风玻璃除雾」被执行成 `front_defogger.close`，**关错了物理开关**。
# 错字形保留并列（用户口误 / ASR 变体照收），它本来就没伤害；删掉它只会让另一半人踩坑。
# ⚠ 这一族的教训写进 §4.3：**恢复/清理链路的词表要与业务链路同源**——
# 探针的恢复命令撞上这个错字才把它照出来，恢复链是一次免费的对抗测试。
_REAR_DEFOG_RE = re.compile(
    r"后\s*(?:挡风玻璃|档风玻璃|风挡玻璃|挡风|风挡|玻璃|挡|窗)?\s*(?:除雾|除霜)")

# 胎压**推荐值**问法（QA N3）。判据是「问的是规格还是读数」：带这些词的是手册域
# 知识问句，端侧没有这份知识，抢答只会得到「暂不支持哦」或双话术拼接。
# ⚠ 「正常吗」不在表里——那是拿读数对照规格，仍是状态查询。
_TIRE_PRESSURE_SPEC_ASKS = ("应该", "该补", "该打", "标准", "多少合适", "合适的",
                            "建议", "推荐", "正常值", "正常范围", "多少正常",
                            "规定", "打到多少", "充到多少")
# 胎压**报警处置**同样属于手册知识，不是当前四轮读数。裸“报警了吗”仍保留本地查询；
# 只有明确问处置/能否继续驾驶时才让路，避免把 L1 状态查询一刀切掉。
_TIRE_PRESSURE_ADVICE_ASKS = (
    "怎么办", "怎么处理", "如何处理", "怎么处置", "如何处置",
    "还能开", "继续开", "还能不能开", "要停车", "需要停车",
)

# “电池多少”曾作为当前 SOC 的宽入口，但它也吞掉容量/充电目标等车型规格问句。
# 当前态要有现在/剩余/状态等锚；充到几成、容量多大由云端手册回答。
_BATTERY_GUIDANCE_ASKS = (
    "充到", "充至", "充电上限", "充电限值", "容量", "建议", "推荐", "合适",
)
_BATTERY_STATE_ASKS = (
    "现在", "当前", "目前", "还有", "剩", "几成", "百分", "状态", "健康",
    "够不够", "够用", "满电",
)


# 场景激活/退出句（带动词的「X模式」）——句中的车控词是场景参数，不是当下指令
_SCENE_ACT_RE = re.compile(
    r"(开启|打开|进入|切换到|来个|来一个|启动|退出|关闭|取消|结束)\s*[一-龥]{1,6}模式")

_FACTORY_SCENE_MODES = (
    ("小憩", "nap"), ("小睡", "nap"), ("露营", "camping"),
    ("观影", "movie"), ("看电影", "movie"), ("浪漫", "romantic"), ("冥想", "meditation"),
)


def _factory_scene_mode(t: str) -> str | None:
    """出厂场景词 → VAL scene_mode 值（与 entities.yaml scene_modes 同源）。"""
    for kw, mode in _FACTORY_SCENE_MODES:
        if kw in t:
            return mode
    return None


def _is_scene_management(t: str) -> bool:
    if _SCENE_CREATE_RE.search(t):
        # 「创建X模式」恒判场景管理——哪怕 X 撞了端侧模式名：云端会诚实告诉用户"这名字被占了"，
        # 好过端侧把句子里的车控动作当场执行掉。
        return True
    return bool(_SCENE_EDIT_RE.search(t)) and not _EDGE_MODE_RE.search(t)


def _is_scene_utterance(t: str) -> bool:
    """整句归云端场景编排的话：造/改/删场景 **+ 开启/退出场景**。

    激活句也要算进来：「开启午休模式，温度26」里的「温度26」是**场景参数**，一旦被拆句，
    后半句就成了独立的本地车控意图、被混合意图路径当场执行——空调开了、场景没激活
    （真机实测命中，与造场景句同一个坑）。D8 的端侧模式词不在此列。
    """
    return _is_scene_management(t) or bool(
        _SCENE_ACT_RE.search(t) and not _EDGE_MODE_RE.search(t))


# 提醒类话术（→云端 reminder Agent）：代词/时点锚定的「提醒」词形 + 闹钟/待办。
# 刻意不含裸「提醒」——「打开限速提醒/超速提醒/疲劳提醒」是 ADAS 功能开关（端侧设置域）；
# 「记得/叫我」单独出现歧义大，只收「记得提醒/到时候叫我」等组合形。R7 拨号分支的
# 同类让路（提醒我给张姐打电话）由本守卫统一承接。
_REMINDER_UTTER_RE = re.compile(
    r"提醒(我|一下|咱|大家)|别忘了|别忘记|勿忘"
    r"|(记得|一定要)(提醒|叫|喊)|到时候?(叫|喊)我"
    r"|[设定加建创][个一两三]?[个条]?(闹钟|提醒|待办)|闹钟|待办")


def _is_reminder_utterance(t: str) -> bool:
    return bool(_REMINDER_UTTER_RE.search(t))


# ── 疑问/假设框架否决（对抗测试 ei.noise.question-about-control / .hypothetical）────
# ⚠ 2026-08-27 判据整体下沉到 `runtime/question_shape.py`——**云侧要用同一条**
# （QA P0-01：同一句「红色机油灯亮了怎么办」在端侧被这道闸挡住、上云之后被 planner
# 规划成 `warning_light.close` 并真的执行了）。云侧镜像够不着 `orchestrator/edge`，
# 所以搬到 runtime 而不是在云侧抄第二份。这里只留一个本地别名，行为逐字不变。
_is_non_directive_question = is_non_directive_question


def _is_write_action(result: dict | None) -> bool:
    """结构化结果是否是一次**写操作**（会改车辆/媒体状态）。查询类不算。"""
    return bool(result) and result.get("intent") == "control"


def _is_memory_statement(t: str) -> bool:
    """偏好陈述/记忆写入话术——参数在用户画像里，须由云端记忆召回，端侧不当场执行。"""
    return (any(w in t for w in ("记住", "记一下", "帮我记", "别忘了我"))
            or ("喜欢" in t and ("温度" in t or "空调" in t))
            or any(w in t for w in ("常用的温度", "习惯的温度", "老样子")))


def cloud_domain_of(text: str) -> str | None:
    """端侧**认得、但不归自己管**的云侧域；认不出返回 None。

    这是「不知道这是什么」与「知道这是什么、只是不归我管」的分界线。混合意图分组要靠它：
    前者是续接片段（「周杰伦的」贴着「播一首歌」才有意义），后者是独立请求（「提醒我八点
    开会」自成一句）。旧实现把两者一律当续接片段贴到前一组，于是「音量调小一点，提醒我
    八点开会」整句上云——本地那半条秒回没了，断网时它也跟着失效。
    """
    t = (text or "").strip()
    if not t:
        return None
    if _is_reminder_utterance(t):
        return "reminder"
    if _is_scene_utterance(t):
        return "scene"
    if _is_memory_statement(t):
        return "memory"
    return None


# 显式体感调节词形（空调分支入口白名单）：与分支内 inc/dec 处理一一对应的相对调节说法。
# 刻意只收旧共现规则的**合理子集**——「有点冷/好热」这类裸体感陈述历史上就走云端
# 隐式车控（planner 规则），不在此扩大端侧接管面。
_FEELING_FORMS = ("热一点", "冷一点", "再热", "再冷")

# 生活指数种类（云侧 `info.indices`）。**逐条来自语料实证**，不按语感拍：
# `test/eval_corpus/feishu_intents_full.jsonl` 里 `object=指数` 的 179 条全是 weather 域，
# 上面这些词覆盖它的全部形态。`着衫`＝粤语的穿衣、`带遮`＝遮阳，语料里都真实出现。
# 「空气污染扩散条件」放在 `扩散条件` 上而不是整串，是因为语料里有「空气污染扩散条件
# 指数」也有「扩散条件指数」；它与 `air_quality`（AQI/PM2.5）是两件事，那条规则匹配的是
# 「空气质量/空气指数」，不含「空气污染」，两边不打架。
_LIFE_INDEX_KINDS = (
    "洗车", "紫外线", "紫外光", "穿衣", "着衫", "化妆", "扮靓", "感冒", "过敏",
    "旅游", "旅行", "路况", "交通", "钓鱼", "运动", "戴口罩", "带遮", "遮阳",
    "扩散条件", "舒适度", "晾晒", "防晒", "空调开机",
)

# 股票词分两档，判据是**这个词单独出现时还有没有歧义**：
# - `_STOCK_TERMS` 自身足够（「深圳成指」「标普500的信息」都不含「指数」二字，
#   语料里这两条此前一直漏接，2026-08-10 一并补上）；
# - `_STOCK_INDEX_QUALIFIED` 必须与「指数」共现——`科创`（科创中心）、`日经`
#   （日经新闻）、`富时`/`中证` 单独出现时不一定在说证券。
_STOCK_TERMS = (
    "股票", "股价", "大盘", "股指", "股市", "成指",
    "上证", "深证", "恒生", "纳斯达克", "道琼斯", "道指", "标普",
)
_STOCK_INDEX_QUALIFIED = ("创业板", "科创", "沪深", "日经", "富时", "中证", "北证")


_NEWS_REQUEST_PREFIX = r"(?:(?:请|麻烦|帮我|给我|我想要|我想|我要|现在|再)\s*)*"
_NEWS_NOUN = r"(?:新闻(?:联播)?|头条)(?:频道|节目|广播|播报)?"
_NEWS_OBJECT = r"[^，,。！？!?；;\n]{0,24}?" + _NEWS_NOUN
# 单字「关/停/听/放」也会是名词的开头（关税、停电、听证会、放假）。只有一眼可辨的节目或指代才就地执行。
_NEWS_SHORT_OBJECT = (
    r"(?:(?:一下|一?段|一?条|点|些|这条|那条|今天|今日|最新|早间|晚间|本地|国内|国际|"
    r"体育|财经|科技|娱乐|时政|社会|汽车|热点|的)\s*){0,4}" + _NEWS_NOUN)
_NEWS_END = r"(?:吧|一下|了)?[。！!]?"
_NEWS_PLAY = re.compile(
    _NEWS_REQUEST_PREFIX + r"(?:(?:播放(?!量|记录|历史)|播报(?!员)|收听|听听|打开|来一?段)(?!过|了)"
    + _NEWS_OBJECT + r"|(?:听|放|播)" + _NEWS_SHORT_OBJECT
    + r"|(?:我想|我要)听(?!说|过|了)" + _NEWS_OBJECT + r")" + _NEWS_END)
_NEWS_STOP_VERB = r"(?:停止(?:播放|收听|播报)?|暂停(?:播放|收听|播报)?|关闭|关掉|停掉|关|停)"
_NEWS_STOP = re.compile(
    _NEWS_REQUEST_PREFIX + r"(?:(?:停止|暂停)(?:播放|收听|播报)" + _NEWS_OBJECT
    + r"|" + _NEWS_STOP_VERB + _NEWS_SHORT_OBJECT + r"|(?:把)?" + _NEWS_OBJECT + _NEWS_STOP_VERB + r")" + _NEWS_END)


def classify(text: str) -> dict | None:
    """旧接口：返回 {name, slots, confidence}。向后兼容。

    Q13（2026-08-16）：**名字由 `_to_legacy_name` 一处产出**。这里原本有第二张
    60+ 分支的对象表，与分段路径那张 15/38 处不一致、7 处 `is_local` 相反——
    同一句话在单句形态与复合句形态下走不同的路。收敛后本函数只负责 slots。
    """
    result = classify_structured(text)
    if result is None:
        return None

    data = result.get("data", {})
    obj = data.get("object", "")
    mode = data.get("mode", "")
    name = _to_legacy_name(result)
    if name is None:
        return None

    # 构造旧 slots
    slots = {}
    if obj == "aircon":
        if mode == "wind_speed" and data.get("value"):
            slots["value"] = data["value"]
        elif data.get("value"):
            slots["temp"] = data["value"]
    elif data.get("value"):
        slots["value"] = data["value"]
    if data.get("mode") and obj in ("scene_mode", "power_mode"):
        slots["mode"] = data["mode"]
    if data.get("tag"):
        slots["tag"] = data["tag"]

    return _i(name, slots, result.get("confidence", 0.9))


def classify_structured(text: str) -> dict | None:
    """新接口：返回公版 {domain, intent, data: {operate, object, ...}} 格式。

    这层做两件同形态的事：**问句不许被执行成写操作**、**「别做 X」不许被执行成 X**。
    分类本身在 `_classify_structured`。收口放在出口而不是散在 30 个 return 上
    ——判据是「结果是不是写操作」，那只有出口知道。
    """
    result = _classify_structured(text)
    if _is_write_action(result) and _is_non_directive_question(text.strip()):
        return None                       # 整句上云：是提问，交云端如实作答
    # Q7 极性维度（I-039）：分类器是「对象 × 动作」的**正向**匹配，「车窗别开」
    # 命中对象词+动作词就成了 `window.open`——「别」不是任何判据的输入。
    # **不产出**而不是产出反向意图：「别开」的反面不是「关」，是什么都不做；
    # 映射成「关」只是换了一个**有副作用**的错误动作（判据全在 polarity.py）。
    if _is_write_action(result) and is_negated_directive(text):
        return None                       # 整句上云：宁可慢一点，不要按反
    # 撤回（评审二轮批 A 顺手）：「取消刚才打开空调」命中「空调」+「打开」⇒ `aircon.open`——用户在撤回，
    # 端侧却把它做了一遍。撤回的对象只有云侧知道（挂起表 / 上一轮动作），这里只保证**不执行**。
    if _is_write_action(result) and is_withdrawn_directive(text):
        return None                       # 整句上云：撤回不是执行
    # 受话边界的第三维（2026-09-11 语音采纳真栈探针）：「欢迎收听今天的节目，本台记者为您报道新闻。」
    # 命中 `新闻` + `听` → media.play，0.97s 内把媒体置成 playing——说话的是收音机 / 乘客，不是用户。
    # 判据是**语域**（说话人在对听众播报 / 转述），零领域词；同样只盖写操作（判据全在 reported_speech.py）
    if _is_write_action(result) and is_reported_speech(text):
        return None                       # 整句上云：由云侧受话判定决定要不要回应
    # 要做的事往后推了（2026-10-19，200×5 后续批 §23）：「八点打开空调」「等会儿再把车窗打开」「下班的时候打开空调」当场执行
    # 就是做早了。分段时逐段判——「音量调小一点，提醒我八点开会」的音量那段照常秒回；省略回填（`_backfill_object`）也经过这里
    # （判据全在 runtime/deferred_condition.py）
    if _is_write_action(result) and defers_to_later(text):
        return None                       # 上云：由规划器安排到时候再做（提醒 / 场景），当场不动车
    # 第四维（批 7 ④，W19-c 视窗实验三臂恒定的 3 组）：主语是会话里的**另一个东西**（「它续航多久」
    # 「那它的纯电续航呢」——刚在云端聊完问界 M9），端侧命中「续航」就秒回本车电量。指代物只活在
    # 云端历史里，这里看不见。这一维只盖**查询**：写操作带对象词时「它」是冗余的，不带对象词
    # 本来就出不了本地意图（判据全在 runtime/anaphora.py）。
    if result is not None and result.get("intent") == "query" and has_anaphoric_subject(text):
        return None                       # 整句上云：指代物在云端历史里，由 planner 解
    # 第五维（评审三轮追加批 E，2026-09-23）：问的是**为什么**，不是**是多少**。端侧手里只有读数——真栈
    # 「给我讲讲新能源车冬天续航为什么会下降」命中「续航」秒回「电量72%」，「胎压为什么报警」读四轮胎压。
    # 同样只盖查询：写操作的问句闸在最上面，「续航还有多少」「胎压多少」要的正是秒回（判据在 question_shape.py）。
    # 定义问同族（评审四轮待办，2026-09-26）：「胎压报警灯亮了是什么意思」命中「胎压」秒回「胎压正常」——问的是那盏灯的意思。
    if result is not None and result.get("intent") == "query" and asks_for_explanation(text):
        return None                       # 整句上云：解释在云端
    # 整句只解出一条，原话里还有它没覆盖的另一条（2026-10-29，第十七轮）：分支按子串认对象与方向，「先关窗再开空调」「先打开空调再关窗」
    # 「关上车窗打开空调」修前全解成关空调（方向取自另一个分句），「打开天窗再关闭车窗」「把温度调到26度再开风扇」只做一半。
    # 逗号 / 连词分得开的在拆句那层已经各解各的；走到这里的是分不开的：不带逗号的「再」、两个动宾直接挨着（判据见 `_leaves_another_command`）
    if _is_write_action(result) and _leaves_another_command(text, result):
        return None                       # 整句上云：云端对这类句子排得对（只规划取证 6 / 6），端侧拿不准就不做
    if result is not None:
        # Q13：原话随意图走。**不是为了让下游再分类一次**——是因为结构化意图里
        # 有信息拿不回来：`下一首` 与 `上一首` 解出的 data 逐字相同（都是
        # `operate=switch, object=media`），方向只在原话里。命名唯一实现据此取回。
        # 走「意图自带」而不是「给命名函数加个形参」：形参会被某个调用方忘了传
        # （§4.3 记过——`replan()` 加了形参、测试替身没跟着传，两臂逐字相同还差点
        # 据此否掉守卫）。`split_and_classify_any` 早就在盖同一个键，这里只是提前。
        result.setdefault("_raw_text", text)
    return result


def is_negated_write_directive(text: str) -> bool:
    """整句是否是带明确车控/媒体对象的负极性写指令。

    只看「含否定词」会把“别开玩笑，认真回答股票问题”误当本地 no-op；这里先
    用未做极性裁剪的结构化分类确认它确实命中一个写操作，再判否定。
    """
    result = _classify_structured(text)
    return _is_write_action(result) and is_negated_directive(text)


#: 「开关」是名词（「语音唤醒开关」「香氛开关」），不是开 / 关的方向。下面的分支按「"关" in t」判方向，修前「打开语音唤醒开关」
#: 「请把语音唤醒开关打开」被执行成关闭（2026-10-29 语料普查：飞书意图语料里「…语音唤醒开关」12 句不论开关全解成 close）。
#: 分类前去掉它，方向只看真正的动词；没有一个分支拿「开关」认对象。
_SWITCH_NOUN = "开关"


def _without_switch_noun(text: str) -> str:
    return text.replace(_SWITCH_NOUN, "")


def _classify_structured(text: str) -> dict | None:
    t = _without_switch_noun(text.strip())

    # 元话语纠错不是业务执行请求。「不要把生活指数当成股票指数」同时含两域词，
    # 旧规则按先后顺序必然挑一个执行；正确行为是整句上云解释，不发任何动作。
    # 只认封闭的“把 A 识别成 B”句法，不拦「不要把空调开太冷」等真实否定指令。
    if re.search(r"(?:不要|别)(?:再)?把.{1,24}(?:当成|算作|识别成|归到)", t):
        return None

    # ── 提醒类话术一律上云（badcase c9bcf8c2：「再帮我加一个明晚10点提醒我冷萃咖啡过滤」
    # 中「冷」（冷萃）+「再」（再帮我）撞上体感共现规则，被端侧当 hvac.on 秒回并真开了空调）。
    # 「提醒我/别忘了/设个闹钟」是建提醒诉求，归云端 reminder Agent；须早于一切车控分支。
    # 刻意不用裸「提醒」——「打开限速提醒/疲劳提醒」是 ADAS 设置（下方分支），仍走端侧。
    if _is_reminder_utterance(t):
        return None

    # ── 场景句一律上云（与本文件头部「命名场景归云端 scene-orchestrator 编排」同一分工）──
    # ① 场景**管理**句：「创建钓鱼模式：氛围灯调到10%，空调22度」里的车控词是**场景内容**，
    #    不是**当下的指令**——端侧若照单执行，用户会发现灯真被调暗了、场景却没建成。
    #    「把钓鱼模式的温度改成24」同理：改的是场景定义，不是现在开空调。
    # ② 场景**激活/退出**句：「开启午休模式，温度26」里的「温度26」是**场景参数**（激活时
    #    覆盖场景里的空调设定），不是当下要开空调。**这一条必须早于空调分支**——否则
    #    「温度26」会让整句落到 aircon，端侧把空调开了、场景根本没激活（真机实测命中）。
    #    出厂场景词（露营/小憩…）仍返回结构化 scene_mode（保留 VAL 知识与语料），但它不在
    #    LOCAL_INTENTS 里，照样上云；用户自建场景端侧无知识 → None → 整句上云。
    #    D8：驾驶/动力类模式词（运动/省电/雪地…）不在此列，继续走端侧毫秒级秒回。
    if _is_scene_management(t):
        return None
    if _SCENE_ACT_RE.search(t) and not _EDGE_MODE_RE.search(t):
        mode = _factory_scene_mode(t)
        if mode:
            return _s("setting", "control", "set", "scene_mode", mode=mode, conf=0.9)
        return None

    # ── R4.1b P0：端侧对象化（空气净化 / 导航播报 / 按键音；短语明确、早置防被后续泛化截获）──
    if "空气净化" in t:
        return _s("setting", "control", "close" if "关" in t else "open", "air_purifier", conf=0.92)
    if "导航" in t and "播报" in t:            # 导航播报开关/模式（导航+播报共现，不误吸「导航去X」）
        if "关" in t:
            return _s("setting", "control", "close", "navi_broadcast", conf=0.9)
        _bc_modes = {"简洁": "concise", "简捷": "concise", "详细": "detailed",
                     "周详": "detailed", "详尽": "detailed", "AI": "ai", "标准": "standard"}
        for kw, m in _bc_modes.items():
            if kw in t:
                return _s("setting", "control", "set", "navi_broadcast", mode=m, conf=0.9)
        if "切换" in t or "换" in t:
            return _s("setting", "control", "set", "navi_broadcast", conf=0.88)
        return _s("setting", "control", "open", "navi_broadcast", conf=0.9)
    if "按键音" in t:
        return _s("setting", "control", "close" if "关" in t else "open", "key_tone", conf=0.9)

    # ── 除雾 / 除霜（2026-08-10 补；**必须早于空调分支**）───────────────
    # 补之前这一族有两种错法，根因是同一个——除雾在系统里不是可寻址的能力：
    #   ① 裸「打开前除雾 / 关闭强力前除雾 / 开除雾 / 除霜」→ 规则返回 None 整句上云，
    #      而云侧能力面也没有除雾意图，planner 只能在别的工具里挑（P3a 影子实录：
    #      `关闭强力前除雾` → `accompany_home.close`，VAL 照单执行）；
    #   ② 「空调开除雾 / 把空调调到除雾」→ 走进空调分支，`classify()` 把无 value 的
    #      aircon.set 一律映射成 `hvac.on`，**mode 在映射里被丢掉**——用户看到空调开了、
    #      风挡还是雾。②比①更糟：①至少还上云，②是端侧静默执行了错的动作。
    # 早于空调分支有两个必须：`关闭…除雾` 会被空调分支第一句 `if "关" in t` 抢成关空调；
    # `空调开除雾` 会被 `"空调" in t` 抢走。场景管理句（「新建一个下雨模式，关窗加除雾」）
    # 的让路在更上面的 `_is_scene_management` 已经生效，不必在这里重复。
    if "除雾" in t or "除霜" in t:
        # 查询式让路：「帮我查一下车的说明书里怎么除雾」问的是方法不是要现在除雾。
        # 与体感入口收窄同一纪律——宁可漏接上云，也不要端侧替用户按下按钮。
        if not ("说明书" in t or "怎么" in t or "如何" in t or "为什么" in t
                or "什么是" in t or "怎样" in t):
            if "后视镜" in t:
                # 后视镜的除雾 / 除霜就是后视镜加热（同一个物理开关）。修前落到前挡除雾——开错了开关（评审四轮待办，2026-09-25）
                return _s("setting", "control", "close" if "关" in t else "open", "rear_view_mirror",
                          mode="heating", positions=_extract_position(t), conf=0.9)
            obj = ("rear_defogger" if _REAR_DEFOG_RE.search(t)
                   else "front_defogger")
            return _s("setting", "control",
                      "close" if "关" in t else "open", obj, conf=0.92)

    # ── 空调 ──────────────────────────────────────────────
    # R5 让路（旅程 B3-3）：①「记住，我最喜欢的空调温度是26度」是**偏好陈述**要进云端
    # 记忆（原被温度分支当场执行成开空调 26 度）；②「把空调调到我喜欢的温度」参数在
    # 用户画像里，须由云端记忆召回填值（原端侧当「开空调」秒回「开了」）。整句上云。
    # 体感入口收窄（badcase c9bcf8c2）：旧共现规则 (热|冷)×(度|一点|再) 宽到「再帮我…
    # 冷萃咖啡」「这歌太热了再来一遍」都命中——收成显式体感词形白名单，兜底不再误开空调。
    if _is_memory_statement(t):
        pass                                   # 不进空调分支，落到云端兜底
    elif ("空调" in t and "界面" not in t and "页面" not in t) or \
            ("温度" in t and not _is_env_temp_query(t)) or \
            "风速" in t or "风量" in t or \
            any(w in t for w in _FEELING_FORMS) or \
            (("热" in t or "冷" in t) and _extract_temperature(t) is not None):
        if "关" in t:
            return _s("setting", "control", "close", "aircon", conf=0.93)
        # 风速/风量
        if "风速" in t or "风量" in t:
            if "大" in t or "高" in t:
                return _s("setting", "control", "inc", "aircon", mode="wind_speed", conf=0.9)
            if "小" in t or "低" in t:
                return _s("setting", "control", "dec", "aircon", mode="wind_speed", conf=0.9)
            m = re.search(r"(\d+)\s*[挡档级]", t)
            if m:
                return _s("setting", "control", "set", "aircon", mode="wind_speed",
                          value=m.group(1), unit="level", conf=0.9)
            return _s("setting", "control", "set", "aircon", mode="wind_speed", conf=0.85)
        temperature = _extract_temperature(t)
        # 温度增减（相对，无具体度数）
        if ("调高" in t or "高一点" in t or "热一点" in t or "再热" in t) \
                and temperature is None:
            return _s("setting", "control", "inc", "aircon", conf=0.88)
        if ("调低" in t or "低一点" in t or "冷一点" in t or "再冷" in t) \
                and temperature is None:
            return _s("setting", "control", "dec", "aircon", conf=0.88)
        # 温度设定（绝对）
        if temperature is not None:
            return _s("setting", "control", "set", "aircon",
                      value=str(temperature), unit="degree", conf=0.95)
        if "热" in t or "高" in t:
            return _s("setting", "control", "set", "aircon",
                      value="26", unit="degree", conf=0.88)
        # 内/外循环
        if "内循环" in t:
            return _s("setting", "control", "set", "aircon", mode="internal", conf=0.9)
        if "外循环" in t:
            return _s("setting", "control", "set", "aircon", mode="external", conf=0.9)
        if "除雾" in t:
            return _s("setting", "control", "set", "aircon", mode="除雾", conf=0.9)
        if "除霜" in t:
            return _s("setting", "control", "set", "aircon", mode="除霜", conf=0.9)
        return _s("setting", "control", "open", "aircon", conf=0.9)

    # ── 车窗 ──────────────────────────────────────────────
    if "车窗" in t or "窗户" in t:
        pos = _extract_position(t)
        # 相对调节（先于绝对开/关）：开大点/多开点 → inc；开小点/关小点 → dec
        if ("大" in t or "多开" in t) and "关" not in t and "小" not in t:
            return _s("setting", "control", "inc", "window",
                      positions=pos, conf=0.9)
        if "小" in t:
            return _s("setting", "control", "dec", "window",
                      positions=pos, conf=0.9)
        # 模糊小开度：开条缝/开个缝/开一点 → 15%
        if "缝" in t or ("开" in t and ("一点" in t or "一些" in t)):
            return _s("setting", "control", "set", "window",
                      value="15", unit="percent", positions=pos, conf=0.9)
        if "关" in t:
            return _s("setting", "control", "close", "window",
                      positions=pos, conf=0.92)
        # 开度（百分比或"一半"）
        pct = _extract_percentage(t)
        if pct is not None:
            return _s("setting", "control", "set", "window",
                      value=str(pct), unit="percent", positions=pos, conf=0.92)
        if "开" in t:
            return _s("setting", "control", "open", "window",
                      positions=pos, conf=0.92)

    # ── 天窗 ──────────────────────────────────────────────
    if "天窗" in t:
        if "关" in t:
            return _s("setting", "control", "close", "sunroof", conf=0.92)
        pct = _extract_percentage(t)
        if pct is not None:
            return _s("setting", "control", "set", "sunroof",
                      value=str(pct), unit="percent", conf=0.92)
        return _s("setting", "control", "open", "sunroof", conf=0.92)

    # ── 遮阳帘 ────────────────────────────────────────────
    if "遮阳帘" in t or "遮阳" in t:
        pos = _extract_position(t)
        if "关" in t:
            return _s("setting", "control", "close", "sunshade",
                      positions=pos, conf=0.9)
        pct = _extract_percentage(t)
        if pct is not None:
            return _s("setting", "control", "set", "sunshade",
                      value=str(pct), unit="percent", positions=pos, conf=0.9)
        return _s("setting", "control", "open", "sunshade",
                  positions=pos, conf=0.9)

    # ── 位置+功能简写（后排通风/前排加热/后排灯 等，省略"座椅"/"灯"）──
    _pos_func = _shorthand_positions(t)
    if _pos_func:
        # 位置 + 加热/通风/按摩 → 座椅
        for func_word, mode in [("加热", "heating"), ("通风", "ventilation"), ("按摩", "massage")]:
            if func_word in t:
                m = _LEVEL_RE.search(t)
                if m:
                    return _s("setting", "control", "set", "seat",
                              mode=mode, value=m.group(1), unit="level", positions=_pos_func, conf=0.88)
                operate = "close" if "关" in t else "open"
                return _s("setting", "control", operate, "seat",
                          mode=mode, positions=_pos_func, conf=0.88)
        # 位置 + 灯 → 车内灯/氛围灯
        if "灯" in t:
            operate = "close" if "关" in t else "open"
            if "氛围" in t or "彩色" in t:
                return _s("setting", "control", operate, "ambient_light", positions=_pos_func, conf=0.85)
            return _s("setting", "control", operate, "ambient_light", positions=_pos_func, conf=0.85)

    # ── 座椅 ──────────────────────────────────────────────
    if "座椅" in t or "座位" in t or "腰托" in t or "腰部支撑" in t:
        pos = _extract_position(t)
        # 模式识别
        mode = None
        if "加热" in t:
            mode = "heating"
        elif "通风" in t:
            mode = "ventilation"
        elif "按摩" in t:
            mode = "massage"
        elif "腰" in t:
            mode = "lumbar_support"

        if "关" in t:
            return _s("setting", "control", "close", "seat",
                      mode=mode, positions=pos, conf=0.9)
        # 增减
        if ("调高" in t or "升高" in t) and mode:
            return _s("setting", "control", "inc", "seat",
                      mode=mode, positions=pos, conf=0.9)
        if ("调低" in t or "降低" in t) and mode:
            return _s("setting", "control", "dec", "seat",
                      mode=mode, positions=pos, conf=0.9)
        # 挡位
        m = _LEVEL_RE.search(t)
        if m and mode:
            return _s("setting", "control", "set", "seat",
                      mode=mode, value=m.group(1), unit="level",
                      positions=pos, conf=0.9)
        if mode:
            return _s("setting", "control", "open", "seat",
                      mode=mode, positions=pos, conf=0.9)
        return _s("setting", "control", "open", "seat",
                  positions=pos, conf=0.85)

    # ── 后备箱 ────────────────────────────────────────────
    if "后备箱" in t or "尾箱" in t or "尾门" in t:
        # 「合上 / 盖上」也是关（2026-10-12，同前备箱）：修前只认「关」，「把后备箱合上」解成 trunk.open 并盖章上云
        if _lid_close(t):
            return _s("setting", "control", "close", "trunk", conf=0.9)
        return _s("setting", "control", "open", "trunk", conf=0.9)

    # ── 车门锁 ────────────────────────────────────────────
    if "车门" in t or "门锁" in t or "解锁" in t or "上锁" in t or _LOCK_CAR_RE.match(t):
        pos = _extract_position(t)
        if "锁" in t and "解" not in t:
            return _s("setting", "control", "close", "door_lock",
                      positions=pos, conf=0.9)
        return _s("setting", "control", "open", "door_lock",
                  positions=pos, conf=0.9)

    # ── 氛围灯 ────────────────────────────────────────────
    if "氛围灯" in t or "氛围" in t:
        # 亮度调节（优先于开/关）。方向词在剥掉「亮度」之后再看、调暗一侧先看：修前「亮度」里的「亮」恒判调亮——
        # 「氛围灯亮度调低 / 调到最暗」执行成**调高**（评审四轮待办顺带，2026-09-25）
        if "亮度" in t or "亮" in t or "暗" in t:
            rest = t.replace("亮度", "")
            if any(w in rest for w in ("低", "暗", "小", "降")):
                return _s("setting", "control", "dec", "ambient_light",
                          mode="brightness", conf=0.9)
            if any(w in rest for w in ("高", "亮", "大", "升")):
                return _s("setting", "control", "inc", "ambient_light",
                          mode="brightness", conf=0.9)
            m = _LEVEL_RE.search(t)
            if m:
                return _s("setting", "control", "set", "ambient_light",
                          mode="brightness", value=m.group(1), unit="level", conf=0.9)
            if "亮度" in t:
                return None          # 「亮度调到 50 / 中挡」：端侧解不出目标值，交云端（修前一律当调高）
        if "关" in t:
            return _s("setting", "control", "close", "ambient_light", conf=0.9)
        # 颜色
        color = _extract_color(t)
        if color:
            return _s("setting", "control", "set", "ambient_light",
                      tag=color, conf=0.9)
        return _s("setting", "control", "open", "ambient_light", conf=0.9)

    # ── 大灯 / 远光灯 ────────────────────────────────────
    if "大灯" in t or "远光" in t:
        # 远光灯高度调节（优先于开/关）
        if ("远光" in t or "大灯" in t) and ("高度" in t or "调高" in t or "调低" in t):
            if "高" in t or "升" in t:
                return _s("setting", "control", "inc", "high_beam",
                          mode="height", conf=0.9)
            if "低" in t or "降" in t:
                return _s("setting", "control", "dec", "high_beam",
                          mode="height", conf=0.9)
            m = _LEVEL_RE.search(t)
            if m:
                return _s("setting", "control", "set", "high_beam",
                          mode="height", value=m.group(1), unit="level", conf=0.9)
        if "关" in t:
            return _s("setting", "control", "close", "headlight", conf=0.9)
        return _s("setting", "control", "open", "headlight", conf=0.9)

    # ── 近光灯 ────────────────────────────────────────────
    if "近光灯" in t or "近光" in t:
        if "关" in t:
            return _s("setting", "control", "close", "low_beam", conf=0.9)
        return _s("setting", "control", "open", "low_beam", conf=0.9)

    # ── 雨刷 / 雨刮 ─────────────────────────────────────
    if "雨刷" in t or "雨刮" in t:
        if "关" in t:
            return _s("setting", "control", "close", "wiper", conf=0.9)
        # 灵敏度调节（优先于速度）
        if "灵敏" in t:
            if "高" in t or "大" in t:
                return _s("setting", "control", "inc", "wiper",
                          mode="sensitivity", conf=0.9)
            if "低" in t or "小" in t:
                return _s("setting", "control", "dec", "wiper",
                          mode="sensitivity", conf=0.9)
            lv = _extract_level(t)
            if lv:
                return _s("setting", "control", "set", "wiper",
                          mode="sensitivity", value=lv, unit="level", conf=0.9)
        # 速度挡位
        if "快" in t or "大" in t:
            return _s("setting", "control", "inc", "wiper", mode="speed", conf=0.9)
        if "慢" in t or "小" in t:
            return _s("setting", "control", "dec", "wiper", mode="speed", conf=0.9)
        lv = _extract_level(t)
        if lv:
            return _s("setting", "control", "set", "wiper", mode="speed",
                      value=lv, unit="level", conf=0.9)
        return _s("setting", "control", "open", "wiper", conf=0.9)

    # ── 后视镜 ────────────────────────────────────────────
    if "后视镜" in t:
        pos = _extract_position(t)
        # 加热先判：修前这一支只认 折叠 / 收 / 展开 / 打开，「右侧后视镜加热打开」里的「打开」被接成**展开**（评审四轮待办，2026-09-25）
        if "加热" in t:
            return _s("setting", "control", "close" if "关" in t else "open", "rear_view_mirror",
                      mode="heating", positions=pos, conf=0.9)
        if "折叠" in t or "收" in t:
            return _s("setting", "control", "set", "rear_view_mirror",
                      mode="fold", positions=pos, conf=0.9)
        if "展开" in t or "打开" in t:
            return _s("setting", "control", "set", "rear_view_mirror",
                      mode="unfold", positions=pos, conf=0.9)

    # ── 香氛 ──────────────────────────────────────────────
    if "香氛" in t or "香薰" in t:
        # 问开关现状（「香氛现在开着吗 / 开了没 / 什么状态」）是只读查询：读车态作答，排在开 / 关之前——
        # 修前这句被认成 `open`（再被出口的问句闸拦下上云），落到闲聊答「我看不了当前状态」（核心旅程 P3 C02）。
        # 判据在 runtime/question_shape.py（零对象词，别的开关对象要支持时复用同一条）
        if asks_switch_state(t):
            return _s("query", "query", "query", "fragrance", conf=0.9)
        if "关" in t:
            return _s("setting", "control", "close", "fragrance", conf=0.9)
        m = _LEVEL_RE.search(t)
        if m:
            return _s("setting", "control", "set", "fragrance",
                      value=m.group(1), unit="level", conf=0.9)
        return _s("setting", "control", "open", "fragrance", conf=0.9)

    # ── 静音 / 取消静音 ───────────────────────────────────
    # ⚠ 必须排在「音量」之前：「取消静音」不含「音量」，但「静音」两字要先被认领，
    # 否则它落到云侧被就近映射成 `volume.dec`（QA I-049 真栈实测 2/3 如此，
    # 另 1/3 是 `volume.set`）。
    # ⚠ 「静音模式」是**场景**（scene_orchestrator 的命名场景），不是本条——
    # 场景句在本函数顶部已被 `_is_scene_utterance` 整句拦走，这里再显式排除一次，
    # 因为「静音模式」也可能以「打开静音模式」之外的形态出现。
    if "静音" in t and "模式" not in t:
        if ("取消" in t or "解除" in t or "关闭" in t or "关掉" in t
                or "退出" in t or "打开声音" in t):
            return _s("setting", "control", "unmute", "volume", conf=0.9)
        return _s("setting", "control", "mute", "volume", conf=0.9)

    # ── 音量 ──────────────────────────────────────────────
    if "音量" in t:
        m = re.search(r"(\d+)", t)
        if "大" in t or "高" in t:
            return _s("setting", "control", "inc", "volume", conf=0.9)
        if "小" in t or "低" in t:
            return _s("setting", "control", "dec", "volume", conf=0.9)
        if m:
            return _s("setting", "control", "set", "volume",
                      value=m.group(1), unit="level", conf=0.9)

    # ── 驾驶模式 ──────────────────────────────────────────
    if "驾驶模式" in t or "运动模式" in t or "节能模式" in t or "舒适模式" in t:
        mode = None
        if "运动" in t:
            mode = "sport"
        elif "节能" in t or "经济" in t:
            mode = "eco"
        elif "舒适" in t:
            mode = "comfort"
        elif "雪地" in t:
            mode = "snow"
        elif "越野" in t:
            mode = "offroad"
        if mode:
            return _s("setting", "control", "set", "driving_mode",
                      mode=mode, conf=0.9)

    # ── 油箱盖 ────────────────────────────────────────────
    if "油箱盖" in t or "加油口" in t or "油箱口" in t:
        if "关" in t:
            return _s("setting", "control", "close", "fuel_tank_cover", conf=0.93)
        return _s("setting", "control", "open", "fuel_tank_cover", conf=0.93)

    # ── 充电口盖 ──────────────────────────────────────────
    if "充电口" in t or "充电盖" in t:
        # 问开关现状是只读查询，排在开 / 关之前（同香氛那条；判据在 runtime/question_shape.py）。只读不挂确认：
        # `VAL._need_confirm` 对 query 不要求确认（核心旅程 K12）
        if asks_switch_state(t):
            return _s("query", "query", "query", "charging_port", conf=0.9)
        if "关" in t:
            return _s("setting", "control", "close", "charging_port", conf=0.93)
        return _s("setting", "control", "open", "charging_port", conf=0.93)

    # ── 胎压监测 ──────────────────────────────────────────
    # ⚠ 两处 2026-08-27 修（QA N3 + 取证时扫出的 N8），它们是**两个不同的病**：
    #
    # ① **知识问句让路**：「胎压应该补到多少 / 标准胎压是多少」问的是**推荐值**
    #    （手册域），不是读当前四个轮胎的读数。原规则按对象词一把抓，于是 adv T30
    #    秒回「暂不支持哦」、info T23 端侧先答一句再由云端补答（**双话术拼接**）。
    #    同上方除雾那条「查询式让路」先例：宁可漏接上云，也不要端侧替用户抢答。
    #
    # ② **对象名对不上知识库**（N8，findings 未记）：规则产的是 `tire_pressure`，
    #    而 `commands.yaml` 声明的对象叫 `tire_pressure_monitoring` ⇒
    #    `_validate_command` 一律不认，**「胎压是多少」这类真状态查询也一直是
    #    「暂不支持哦」**。这正是 §9.29 五段链在 query 型上的复发（方向盘加热是
    #    operate 对不上，这条是 object 对不上）——声明齐全、名字也对得上 intent，
    #    唯独产出方吐的对象名知识库不认。云侧下发那条路（`decode_intent`）产的是
    #    正确对象名，所以门禁一直是绿的：**同一个 intent 有两个产出方，门禁只走了一条。**
    if "胎压" in t or "轮胎气压" in t:
        if (any(w in t for w in _TIRE_PRESSURE_SPEC_ASKS)
                or any(w in t for w in _TIRE_PRESSURE_ADVICE_ASKS)):
            return None                       # 推荐值/报警处置 → 云端 manual-rag
        return _s("query", "query", "query", "tire_pressure_monitoring", conf=0.92)

    # ── 行车记录仪 ────────────────────────────────────────
    if "行车记录仪" in t or "记录仪" in t:
        if "关" in t:
            return _s("setting", "control", "close", "dashcam", conf=0.9)
        return _s("setting", "control", "open", "dashcam", conf=0.9)

    # ── 场景模式（裸「露营模式」这类无动词形态；带动词的已在顶部护栏处理）──
    mode = _factory_scene_mode(t)
    if mode:
        return _s("setting", "control", "set", "scene_mode", mode=mode, conf=0.9)

    # ── 电源模式 ──────────────────────────────────────────
    if "电源模式" in t or "动力模式" in t:
        mode = None
        if "运动" in t:
            mode = "sport"
        elif "节能" in t or "经济" in t:
            mode = "eco"
        elif "标准" in t:
            mode = "normal"
        if mode:
            return _s("setting", "control", "set", "power_mode",
                      mode=mode, conf=0.9)

    # ── 动能回收 ──────────────────────────────────────────
    if "动能回收" in t or "能量回收" in t or "回收等级" in t:
        if "高" in t or "大" in t:
            return _s("setting", "control", "inc", "energy_recovery", conf=0.9)
        if "低" in t or "小" in t:
            return _s("setting", "control", "dec", "energy_recovery", conf=0.9)
        m = _LEVEL_RE.search(t)
        if m:
            return _s("setting", "control", "set", "energy_recovery",
                      value=m.group(1), unit="level", conf=0.9)
        return _s("setting", "control", "set", "energy_recovery", conf=0.85)

    # ── 车道偏离预警 ──────────────────────────────────────
    if "车道偏离" in t or "偏离预警" in t:
        if "关" in t:
            return _s("setting", "control", "close", "lane_departure_assistance", conf=0.9)
        return _s("setting", "control", "open", "lane_departure_assistance", conf=0.9)

    # ── 车道保持/车道辅助 ─────────────────────────────────
    if "车道保持" in t or "车道辅助" in t:
        if "关" in t:
            return _s("setting", "control", "close", "lane_assistance", conf=0.9)
        return _s("setting", "control", "open", "lane_assistance", conf=0.9)

    # ── 方向盘（加热/高度）────────────────────────────────
    if "方向盘" in t:
        if "加热" in t:
            # ⚠ **operate 必须是 `set` + `enabled`，不是 open/close**（QA 卡 Q8，
            # 2026-08-19 真栈实测 0/3 「暂不支持哦」）。`commands.yaml` 里方向盘的
            # `operates` 是 `[set, inc, dec]`——它没有「打开方向盘」这种动作，加热
            # 开关表达成「把加热这一档设成开/关」。云侧计划那条路
            # （`edge_call.decode_intent`）一直是这么产的，**端侧快路径产了另一种形状**，
            # 于是 `_validate_command` 一律判 unsupported_command，能力声明齐全却不可达。
            # 名字仍是 `edge_intents` 声明的 `.open/.close`——**名字是路由面、operate
            # 是执行面，两者本来就不必逐字相同**（`_to_legacy_name` 负责翻回去）。
            return _s("setting", "control", "set", "steering_wheel",
                      mode="heating", enabled=("关" not in t), conf=0.9)
        # 高度是 `attr` 不是 `mode`——`commands.yaml` 里方向盘 `attrs: [height]`、
        # `modes: [heating]`。写成 mode 时 VAL 的 `attr == "height"` 分支够不着，
        # 落通用兜底键；与上面加热那处是同一族错（QA 卡 Q8，2026-08-19）。
        if "调高" in t or "升高" in t or "高" in t:
            return _s("setting", "control", "inc", "steering_wheel",
                      attr="height", conf=0.9)
        if "调低" in t or "降低" in t or "低" in t:
            return _s("setting", "control", "dec", "steering_wheel",
                      attr="height", conf=0.9)
        m = _LEVEL_RE.search(t)
        if m:
            return _s("setting", "control", "set", "steering_wheel",
                      attr="height", value=m.group(1), unit="level", conf=0.9)

    # ── 屏幕亮度 ──────────────────────────────────────────
    if "屏幕" in t:
        if "关" in t or "息屏" in t:
            return _s("setting", "control", "close", "screen", conf=0.9)
        # 具体数值设定（优先于相对增减，因为 "亮度调到50" 含 "亮" 但意图是 set）
        m = re.search(r"(\d+)", t)
        if m and ("调到" in t or "设为" in t or "设到" in t):
            return _s("setting", "control", "set", "screen",
                      mode="brightness", value=m.group(1), unit="percent", conf=0.9)
        # 调低/低 必须在 亮 之前检查，因为 "亮度调低" 同时含 "亮" 和 "低"
        if "调低" in t or "低" in t or "暗" in t or "调暗" in t:
            return _s("setting", "control", "dec", "screen",
                      mode="brightness", conf=0.9)
        if "调高" in t or "高" in t or "亮" in t or "调亮" in t:
            return _s("setting", "control", "inc", "screen",
                      mode="brightness", conf=0.9)
        if m:
            return _s("setting", "control", "set", "screen",
                      mode="brightness", value=m.group(1), unit="percent", conf=0.9)
        return _s("setting", "control", "open", "screen", conf=0.85)

    # ══════════════════════════════════════════════════════════
    # 飞书意图表新增对象（2026-06 扩展）
    # 注意：这些必须在页面/应用泛化匹配之前，避免被 catch-all 截获
    # ══════════════════════════════════════════════════════════

    # ── 蓝牙 ──────────────────────────────────────────────
    if "蓝牙" in t:
        if "断" in t or "断开" in t:
            return _s("setting", "control", "disconnect", "bluetooth", conf=0.9)
        if "连" in t and "断" not in t:
            return _s("setting", "control", "connect", "bluetooth", conf=0.9)
        if "关" in t:
            return _s("setting", "control", "close", "bluetooth", conf=0.9)
        if "打开" in t or "开" in t or "开启" in t:
            return _s("setting", "control", "open", "bluetooth", conf=0.9)
        return _s("setting", "control", "open", "bluetooth", conf=0.85)

    # ── WiFi ─────────────────────────────────────────────
    if "wifi" in t.lower() or "wi-fi" in t.lower() or "无线网" in t:
        if "断" in t or "断开" in t:
            return _s("setting", "control", "disconnect", "wifi", conf=0.9)
        if "连" in t and "断" not in t:
            return _s("setting", "control", "connect", "wifi", conf=0.9)
        if "关" in t:
            return _s("setting", "control", "close", "wifi", conf=0.9)
        if "打开" in t or "开" in t or "开启" in t:
            return _s("setting", "control", "open", "wifi", conf=0.9)
        return _s("setting", "control", "open", "wifi", conf=0.85)

    # ── 个人热点 ──────────────────────────────────────────
    # "热点"在新闻上下文中（新闻/资讯/头条/今日/今天/播报/发生）不判为车载热点
    _news_ctx = any(w in t for w in ("新闻", "资讯", "头条", "今日", "今天", "播报", "发生"))
    if "热点" in t and "列表" not in t and not _news_ctx:
        if "关" in t:
            return _s("setting", "control", "close", "hotspot", conf=0.9)
        return _s("setting", "control", "open", "hotspot", conf=0.9)

    # ── 自动驻车 / 制动 ──────────────────────────────────
    if "自动驻车" in t or "AHV" in t.upper():
        if "关" in t:
            return _s("setting", "control", "close", "auto_hold", conf=0.9)
        return _s("setting", "control", "open", "auto_hold", conf=0.9)

    # ── 电子手刹 ──────────────────────────────────────────
    if "电子手刹" in t or "手刹" in t:
        if "关" in t or "松" in t or "解" in t:
            return _s("setting", "control", "close", "epb", conf=0.9)
        return _s("setting", "control", "open", "epb", conf=0.9)

    # ── 主菜单 / 桌面 ─────────────────────────────────────
    if "桌面" in t or "主菜单" in t or "回主页" in t:
        if "返回" in t or "回" in t:
            return _s("setting", "control", "return", "launcher", conf=0.9)
        return _s("hmi", "navigate", "open", "page", tag="home", conf=0.88)

    # ── 均衡器 / 音效 ────────────────────────────────────
    if "音效" in t or "均衡器" in t or "EQ" in t.upper() or "DTS" in t.upper():
        if "关" in t:
            return _s("setting", "control", "close", "equalizer", conf=0.9)
        _eq_modes = {
            "摇滚": "rock", "流行": "pop", "古典": "classical",
            "爵士": "jazz", "乡村": "country", "自定义": "custom",
            "标准": "standard", "原声": "original",
        }
        for kw, mode in _eq_modes.items():
            if kw in t:
                return _s("setting", "control", "set", "sound_effect",
                          mode=mode, conf=0.9)
        if "切换" in t or "模式" in t:
            return _s("setting", "control", "switch", "sound_effect", conf=0.85)
        return _s("setting", "control", "open", "equalizer", conf=0.88)

    # ── 语音助手 ──────────────────────────────────────────
    if "语音助手" in t or "语音设置" in t or "语音唤醒" in t \
            or "一语直达" in t or "全时对话" in t or "连续对话" in t:
        if "关" in t:
            return _s("setting", "control", "close", "voice_assistant", conf=0.9)
        if "开" in t or "打开" in t:
            return _s("setting", "control", "open", "voice_assistant", conf=0.9)
        return _s("setting", "control", "open", "voice_assistant", conf=0.85)
    if "停止播报" in t or "停语音播报" in t or "停播报" in t:
        return _s("setting", "control", "stop", "voice_assistant", conf=0.9)

    # ── 系统 ─────────────────────────────────────────────
    if "恢复出厂" in t or "出厂设置" in t or "复出厂" in t:
        return _s("setting", "control", "restore", "factory_settings", conf=0.92)
    if "系统更新" in t or "系统升级" in t:
        return _s("setting", "control", "update", "system", conf=0.9)
    if "内存清理" in t or "清理内存" in t:
        return _s("setting", "control", "clean", "memory", conf=0.9)
    if "剩余流量" in t or "可用流量" in t or "查流量" in t:
        return _s("query", "query", "query", "remaining_network_data", conf=0.9)
    if "买流量" in t or "购买流量" in t:
        return _s("setting", "control", "buy", "network_data", conf=0.9)
    if "系统语言" in t or "语言切换" in t:
        return _s("setting", "control", "set", "language", conf=0.9)
    if "时间格式" in t or "时间设置" in t:
        return _s("setting", "control", "set", "time_format", conf=0.9)

    # ── 360环视 / 倒车影像 ────────────────────────────────
    if "360" in t or "全景影像" in t or "环视" in t or "倒车影像" in t:
        if "关" in t:
            return _s("app", "control", "close", "surround_view", conf=0.9)
        return _s("app", "control", "open", "surround_view", conf=0.9)

    # ── 仪表设置 ──────────────────────────────────────────
    if "仪表" in t:
        if "关" in t:
            return _s("setting", "control", "close", "dashboard", conf=0.9)
        return _s("setting", "control", "open", "dashboard", conf=0.9)

    # ── 电话 ─────────────────────────────────────────────
    if "接听" in t or "接电话" in t:
        return _s("phone", "control", "answer", "phone", conf=0.95)
    if "挂断" in t or "挂电话" in t or "挂一挂" in t:
        return _s("phone", "control", "hangup", "phone", conf=0.95)
    if "回拨" in t or "重拨" in t:
        return _s("phone", "control", "callback", "phone", conf=0.9)
    # R7 让路（旅程 A2-4）：「到之前一刻钟**提醒我**给张姐打电话」是设提醒不是当场拨号——
    # 含提醒/别忘了词形的整句上云归 reminder（否则端侧秒回「暂不支持哦」把提醒吞了）。
    if ("打电话" in t or "拨打" in t or "拨电话" in t or "拨给" in t) \
            and not any(w in t for w in ("提醒", "别忘了", "记得", "叫我")):
        return _s("phone", "control", "call", "phone", conf=0.9)

    # ── 通讯录 ────────────────────────────────────────────
    if "通讯录" in t or "联系人" in t:
        if "关" in t or "退" in t:
            return _s("phone", "control", "close", "contacts", conf=0.9)
        if "查" in t or "找" in t or "搜" in t:
            return _s("query", "query", "query", "contacts", conf=0.9)
        return _s("phone", "control", "open", "contacts", conf=0.9)

    # ── 通话记录 ──────────────────────────────────────────
    if "通话记录" in t or "未接来电" in t or "已接电话" in t or "已拨电话" in t:
        if "关" in t:
            return _s("phone", "control", "close", "call_log", conf=0.9)
        return _s("phone", "control", "open", "call_log", conf=0.9)

    # ── 广播 / 收音机 / 电台 ─────────────────────────────
    if "广播" in t or "收音机" in t or ("电台" in t and "网络" not in t):
        if "关" in t:
            return _s("media", "control", "close", "radio", conf=0.9)
        if "打开" in t or "开" in t:
            return _s("media", "control", "open", "radio", conf=0.9)
        m = re.search(r"(\d+\.?\d*)\s*(?:MHz|兆赫|mhz)", t, re.IGNORECASE)
        if m:
            return _s("media", "control", "play", "radio",
                      tag=f"FM{m.group(1)}", conf=0.92)
        m = re.search(r"(\d+\.?\d*)\s*(?:KHz|千赫|khz)", t, re.IGNORECASE)
        if m:
            return _s("media", "control", "play", "radio",
                      tag=f"AM{m.group(1)}", conf=0.92)
        if "播" in t or "放" in t or "听" in t:
            return _s("media", "control", "play", "radio", conf=0.88)
        return _s("media", "control", "open", "radio", conf=0.85)

    # ── 网络电台 ──────────────────────────────────────────
    if "网络电台" in t:
        if "关" in t:
            return _s("media", "control", "close", "online_radio", conf=0.9)
        if "播" in t or "放" in t or "听" in t:
            return _s("media", "control", "play", "online_radio", conf=0.88)
        return _s("media", "control", "open", "online_radio", conf=0.85)

    # ── 音乐 ─────────────────────────────────────────────
    if "音乐" in t or "歌曲" in t or ("歌" in t and "鸽" not in t) \
            or "放首" in t or "来首" in t:
        if "关" in t:
            return _s("app", "control", "close", "music", conf=0.9)
        # 「停止/停下」是**停止**，「暂停/停一下」是暂停，裸「停」按口语归暂停
        # ——三者顺序即判据，改顺序等于改语义（QA N2）。
        if "停止" in t or "停下" in t:
            return _s("app", "control", "stop", "music", conf=0.9)
        if "暂停" in t or "停" in t:
            return _s("app", "control", "pause", "music", conf=0.9)
        if "下一首" in t or "下一曲" in t or "切歌" in t:
            return _s("app", "control", "switch", "music", conf=0.9)
        if "上一首" in t or "上一曲" in t:
            return _s("app", "control", "switch", "music", conf=0.9)
        if "继续" in t:
            return _s("app", "control", "resume", "music", conf=0.9)
        if "播" in t or "放" in t or "听" in t or "推荐" in t:
            return _s("app", "control", "play", "music", conf=0.88)
        return _s("app", "control", "open", "music", conf=0.85)

    # ── 有声书 ────────────────────────────────────────────
    if "有声书" in t or "听书" in t:
        if "关" in t or "停" in t:
            return _s("media", "control", "stop", "audiobook", conf=0.9)
        if "上一章" in t or "上一集" in t:
            return _s("media", "control", "prev", "audiobook", conf=0.9)
        if "下一章" in t or "下一集" in t:
            return _s("media", "control", "next", "audiobook", conf=0.9)
        if "暂停" in t:
            return _s("media", "control", "pause", "audiobook", conf=0.9)
        if "播" in t or "放" in t or "听" in t or "打开" in t or "开" in t:
            return _s("media", "control", "play", "audiobook", conf=0.88)
        return _s("media", "control", "open", "audiobook", conf=0.85)

    # ── 曲艺（戏曲/相声/评书）────────────────────────────
    if "戏曲" in t or "相声" in t or "评书" in t or "曲艺" in t:
        if "关" in t or "停" in t:
            return _s("media", "control", "stop", "opera", conf=0.9)
        if "上一个" in t:
            return _s("media", "control", "prev", "opera", conf=0.9)
        if "下一个" in t:
            return _s("media", "control", "next", "opera", conf=0.9)
        if "播" in t or "放" in t or "听" in t:
            return _s("media", "control", "play", "opera", conf=0.88)
        return _s("media", "control", "open", "opera", conf=0.85)

    # ── 新闻（消歧：播/听→媒体播放；看/摘要/头条→信息摘要）──
    if "新闻" in t or "头条" in t:
        if _NEWS_STOP.fullmatch(t):
            return _s("media", "control", "stop", "news", conf=0.9)
        if _NEWS_PLAY.fullmatch(t):
            return _s("media", "control", "play", "news", conf=0.88)
        # "看/摘要/今天发生了什么/有什么新闻" → info.news（文本摘要，online_only）
        if any(word in t for word in (
                "看", "查", "搜", "摘要", "发生", "有什么", "要闻",
                "重要", "行业", "来源", "发布")):
            return _s("info", "query", "query", "news", conf=0.88)
        # 新闻也可能是调研、解释或追问的对象。没有播放请求就交云端处理整句。
        return None

    # ── 视频 ─────────────────────────────────────────────
    if "视频" in t or "电影" in t or "电视剧" in t or "脱口秀" in t:
        # 推荐请求要的是片单，不是播放（评审三轮追加批 E）：真栈「推荐三部适合全家看的电影」命中「看」⇒ play，
        # 答一句「好的」就把视频放起来了。端侧没有片单，整句交云端。音乐分支「推荐一首歌」⇒ 播放是既有裁决，不跟着改。
        if "推荐" in t:
            return None
        if "退出全屏" in t:
            return _s("app", "control", "close", "video", mode="full_screen", conf=0.9)
        if "全屏" in t:
            return _s("app", "control", "open", "video", mode="full_screen", conf=0.9)
        if "倍速" in t:
            return _s("app", "control", "set", "video", attr="playback_speed", conf=0.9)
        if "快进" in t:
            return _s("app", "control", "forward", "video", conf=0.9)
        if "快退" in t or "后退" in t:
            return _s("app", "control", "backward", "video", conf=0.9)
        if "关" in t:
            return _s("app", "control", "close", "video", conf=0.9)
        if "暂停" in t or "停" in t:
            return _s("app", "control", "pause", "video", conf=0.9)
        if "继续" in t:
            return _s("app", "control", "resume", "video", conf=0.9)
        if "播" in t or "放" in t or "看" in t:
            return _s("app", "control", "play", "video", conf=0.88)
        return _s("app", "control", "open", "video", conf=0.85)

    # ── 电视 ─────────────────────────────────────────────
    if "电视" in t:
        if "关" in t:
            return _s("app", "control", "close", "TV", conf=0.9)
        return _s("app", "control", "open", "TV", conf=0.9)

    # ── 前备箱 ────────────────────────────────────────────
    if "前备箱" in t or "前行李箱" in t or "前行李舱" in t:
        if _lid_close(t):
            return _s("setting", "control", "close", "frunk", conf=0.9)
        return _s("setting", "control", "open", "frunk", conf=0.9)

    # ── 导航（导航到/去/怎么走 等意图短语）────────────────
    if ("导航" in t or "去" in t or "到" in t) and \
            ("怎么走" in t or "多远" in t or "多久" in t or "路线" in t):
        if "多远" in t or "距离" in t:
            return _s("navi", "query", "query", "remaining_distance", conf=0.85)
        if "多久" in t or "时间" in t:
            return _s("navi", "query", "query", "remaining_time", conf=0.85)
        if "路线" in t:
            return _s("navi", "query", "query", "navigation_route", conf=0.85)
        return _s("navi", "plan", "plan", "navi", conf=0.8)
    if "导航" in t and ("到" in t or "去" in t or "目的地" in t):
        return _s("navi", "plan", "plan", "navi", conf=0.85)
    if "取消导航" in t or "退出导航" in t or "结束导航" in t:
        return _s("navi", "control", "cancel", "navi", conf=0.9)
    if "开始导航" in t or "发起导航" in t:
        return _s("navi", "control", "start", "navi", conf=0.9)
    if "继续导航" in t or "恢复导航" in t:
        return _s("navi", "control", "resume", "navi", conf=0.9)
    if "当前位置" in t or "我在哪" in t:
        return _s("navi", "query", "locate", "current_position", conf=0.9)
    if "实时路况" in t or "前方路况" in t:
        if "关" in t:
            return _s("navi", "control", "close", "road_condition", conf=0.9)
        return _s("navi", "query", "query", "road_condition", conf=0.9)

    # ── 地图（放大/缩小/视图切换）────────────────────────
    if "地图" in t:
        if "放大" in t or "大一点" in t:
            return _s("app", "control", "zoom_in", "map", conf=0.9)
        if "缩小" in t or "小一点" in t:
            return _s("app", "control", "zoom_out", "map", conf=0.9)
        if "最大" in t:
            return _s("app", "control", "zoom_in", "map", limit="max", conf=0.9)
        if "最小" in t:
            return _s("app", "control", "zoom_out", "map", limit="min", conf=0.9)
        if "3D" in t.upper() or "三维" in t:
            return _s("app", "control", "set", "map", mode="3d", conf=0.9)
        if "关" in t:
            return _s("app", "control", "close", "map", conf=0.9)
        if "收藏" in t:
            return _s("app", "control", "open", "map", tag="favorites", conf=0.88)
        return _s("app", "control", "open", "map", conf=0.85)

    # ── 天气 / 气象 / 温度 / 湿度 / 风况 / 空气质量 ─────────────
    # R4.1 P3 B1：「气象」与「天气」语义等价（气象 5.0%→并入天气类，纯命名遗漏），但排除
    #   气象局=地点（走导航）/ 含「预警」=云端 info.alerts（非端侧天气查询），防劫持。
    if "天气" in t or ("气象" in t and "气象局" not in t and "预警" not in t):
        return _s("query", "query", "query", "weather", conf=0.9)
    # 体感/气温=纯天气语义（info.weather 的 speech 自带体感温度），疑问式一并接住
    # （badcase 361f6e72：「今天体感温度怎么样」原两头不沾，被空调分支劫持）。
    if ("体感" in t or "气温" in t) and \
            ("查" in t or "多少" in t or "几度" in t or "怎么样" in t or "怎样" in t or "如何" in t):
        return _s("query", "query", "query", "weather", conf=0.9)
    if "温度" in t and ("查" in t or "多少" in t or "几度" in t
                       or "怎么样" in t or "怎样" in t or "如何" in t):
        return _s("query", "query", "query", "temperature", conf=0.9)
    if "湿度" in t and ("查" in t or "多少" in t):
        return _s("query", "query", "query", "humidity", conf=0.9)
    if "风力" in t or "风况" in t or "几级风" in t:
        return _s("query", "query", "query", "wind_force", conf=0.9)
    if "空气质量" in t or "PM2.5" in t or "空气指数" in t:
        return _s("query", "query", "query", "air_quality", conf=0.9)
    # 生活指数（2026-08-10 补，**必须早于下方股票分支**）：股票那条用的是裸
    # `"指数" in t`，于是把「查深圳的穿衣指数」判成了股指——语料里 `指数` 标签
    # **179 条 100% 是 weather 域**（洗车/感冒/紫外线/穿衣/化妆/旅游/路况/钓鱼/
    # 运动/戴口罩/扩散条件），另有 4 条标普500 才是真股指。这条错配此前只被
    # 记在 `nlu_objects.yaml` 里当作「不许洗成 agree」的反例，缺陷本身一直没修。
    # 词表从语料实证提取，不按语感拍：`着衫`＝粤语穿衣、`带遮`＝遮阳，都在册。
    # ⚠ **必须与「指数」共现**，裸词匹配一律不收。这不是保守，是本文件反复付过学费的
    # 那一课（体感入口收窄 badcase c9bcf8c2）：`洗车`/`运动`/`旅游`/`路况` 全是高频
    # 日常词，裸匹配会把「附近哪里可以洗车」抢成生活指数、把「放点运动音乐」抢成天气。
    # 语料里 179 条 `指数` 全部含「指数」二字，共现条件零召回损失。
    if "指数" in t:
        for _idx_kind in _LIFE_INDEX_KINDS:
            if _idx_kind in t:
                return _s("info", "query", "query", "life_index",
                          tag=_idx_kind, conf=0.88)

    # ── 天气预报（online_only→info.forecast）──────────────────
    if ("预报" in t or "未来几天" in t or "明天天气" in t
            or "后天天气" in t or "这周天气" in t):
        return _s("info", "query", "query", "forecast", conf=0.88)

    # ── 联网搜索（online_only→info.search）────────────────────
    if "搜一下" in t or "搜一搜" in t or "帮我搜" in t or "帮我查一下" in t:
        return _s("info", "query", "query", "search", conf=0.85)

    # ── 美食 ─────────────────────────────────────────────
    if "美食" in t or "餐厅" in t or "找吃的" in t or "有什么吃的" in t:
        return _s("navi", "query", "query", "food", conf=0.85)
    _cuisines = ["川菜", "湘菜", "粤菜", "火锅", "烧烤", "日料",
                 "西餐", "意大利菜", "韩餐", "自助餐", "外卖", "奶茶"]
    for cuisine in _cuisines:
        if cuisine in t and ("附近" in t or "找" in t or "查" in t
                             or "哪有" in t or "店" in t):
            return _s("navi", "query", "query", "food", tag=cuisine, conf=0.85)

    # ── 酒店 ─────────────────────────────────────────────
    if "酒店" in t or "住宿" in t or "度假村" in t or "民宿" in t:
        if "查" in t or "找" in t or "附近" in t or "订" in t:
            return _s("navi", "query", "query", "hotel", conf=0.85)
        return _s("navi", "query", "query", "hotel", conf=0.8)

    # ── 航班 ─────────────────────────────────────────────
    if "航班" in t or "机票" in t or "飞机" in t:
        return _s("information", "query", "query", "flight", conf=0.88)

    # ── 火车票 ───────────────────────────────────────────
    if "火车票" in t or "火车" in t or "高铁" in t or "动车" in t:
        return _s("information", "query", "query", "train", conf=0.88)

    # ── 股票（收敛到 info.stock，消除 information/stock 孤儿意图）──
    # ⚠ 裸 `"指数" in t` 已于 2026-08-10 收窄成显式股指词形。原因见上方生活指数分支：
    # 裸「指数」在真实语料里 **97.8%（179/183）指的是天气生活指数**，只有 4 条标普500
    # 是股指——把这个词整体判给股票是把多数派判错去接住少数派。
    # 不认识的「X指数」现在**不再猜**，落到后面整句上云：落错域会给 planner 一个错
    # 提示，漏接只是慢一点。同「宁可漏接上云，不要端侧替用户按按钮」那条纪律。
    if any(w in t for w in _STOCK_TERMS) or \
            ("指数" in t and any(w in t for w in _STOCK_INDEX_QUALIFIED)):
        return _s("info", "query", "query", "stock", conf=0.88)

    # ── 车内灯（阅读灯/化妆灯/脚窝灯/动态氛围灯等）──────
    if "阅读灯" in t or "化妆灯" in t or "脚窝灯" in t or "门灯" in t:
        if "关" in t:
            return _s("setting", "control", "close", "ambient_light", conf=0.9)
        return _s("setting", "control", "open", "ambient_light", conf=0.9)
    if "动态氛围灯" in t or "律动" in t:
        if "关" in t:
            return _s("setting", "control", "close", "ambient_light",
                      mode="dynamic", conf=0.9)
        return _s("setting", "control", "open", "ambient_light",
                  mode="dynamic", conf=0.9)

    # ── 车外灯（雾灯、双闪等）────────────────────────────
    if "雾灯" in t:
        if "关" in t:
            return _s("setting", "control", "close", "fog_light", conf=0.9)
        return _s("setting", "control", "open", "fog_light", conf=0.9)
    if ("双闪" in t or "双跳灯" in t or "警示灯" in t or "危险灯" in t
            or "危险报警灯" in t):
        if "关" in t:
            return _s("setting", "control", "close", "warning_light", conf=0.9)
        return _s("setting", "control", "open", "warning_light", conf=0.9)

    # ── 轮胎（胎温监测等扩展）────────────────────────────
    if "胎温" in t:
        if "关" in t:
            return _s("setting", "control", "close", "tire_temperature", conf=0.9)
        return _s("setting", "control", "open", "tire_temperature", conf=0.9)

    # ── 辅助驾驶（扩展：ACC/盲区/车身稳定等）─────────────
    if "自适应巡航" in t or "ACC" in t.upper():
        if "关" in t:
            return _s("setting", "control", "close", "cruise_following", conf=0.9)
        return _s("setting", "control", "open", "cruise_following", conf=0.9)
    if "盲区" in t:
        if "关" in t:
            return _s("setting", "control", "close", "blind_spot_warning", conf=0.9)
        return _s("setting", "control", "open", "blind_spot_warning", conf=0.9)
    if "车身稳定" in t or "ESP" in t.upper() or "ESC" in t.upper():
        if "关" in t:
            return _s("setting", "control", "close", "body_stability", conf=0.9)
        return _s("setting", "control", "open", "body_stability", conf=0.9)
    if "陡坡缓降" in t:
        if "关" in t:
            return _s("setting", "control", "close", "hill_descent", conf=0.9)
        return _s("setting", "control", "open", "hill_descent", conf=0.9)
    if "蠕行模式" in t or "蠕行" in t:
        if "关" in t:
            return _s("setting", "control", "close", "creep_mode", conf=0.9)
        return _s("setting", "control", "open", "creep_mode", conf=0.9)
    if "前碰撞预警" in t or "前向碰撞" in t:
        if "关" in t:
            return _s("setting", "control", "close", "forward_collision_warning", conf=0.9)
        return _s("setting", "control", "open", "forward_collision_warning", conf=0.9)
    if "疲劳驾驶" in t or "疲劳检测" in t:
        if "关" in t:
            return _s("setting", "control", "close", "fatigue_detection", conf=0.9)
        return _s("setting", "control", "open", "fatigue_detection", conf=0.9)
    if "限速" in t and ("辅助" in t or "提醒" in t or "控制" in t):
        if "关" in t:
            return _s("setting", "control", "close", "speed_limit_assistance", conf=0.9)
        return _s("setting", "control", "open", "speed_limit_assistance", conf=0.9)

    # ── 能源（扩展：V2V充电/电池预热/定时充电）──────────
    if "车对车充电" in t or "V2V" in t.upper():
        if "关" in t:
            return _s("setting", "control", "close", "v2v_charging", conf=0.9)
        return _s("setting", "control", "open", "v2v_charging", conf=0.9)
    if "电池预热" in t:
        if "关" in t:
            return _s("setting", "control", "close", "battery_preheat", conf=0.9)
        return _s("setting", "control", "open", "battery_preheat", conf=0.9)
    if "定时充电" in t:
        if "关" in t:
            return _s("setting", "control", "close", "scheduled_charging", conf=0.9)
        return _s("setting", "control", "open", "scheduled_charging", conf=0.9)
    # 电量/剩余续航查询：归 battery.query（在 LOCAL_INTENTS、端侧确定性应答）。
    # "还能跑/能跑多/还能开多/跑多少公里/续航"等剩余里程问法也归此，否则漏到云端被弱 LLM
    # 误判成闲聊（energy_consumption.query 不在 LOCAL_INTENTS，会继续上云）。
    # 注意"开车去X多远"是距离非续航，不含"还能跑/能跑多"等前缀，不会误命中。
    # "电池"单独出现太宽（"固态电池/电池技术/电池行业"是话题，"深入调研固态电池"曾被劫持成
    # 电量查询）→ 必须与电量级/状态词（多少/还有/剩/几成/百分/状态/健康/够不够/满电）同现才判电量查询。
    if "电池" in t and any(w in t for w in _BATTERY_GUIDANCE_ASKS):
        return None                           # 容量/充电建议 → 云端 manual-rag
    if ("电量" in t or "续航" in t or "还能跑" in t or "能跑多" in t
            or "还能开多" in t or "跑多少公里" in t or "开多少公里" in t
            or ("剩" in t and "电" in t)
            or ("电池" in t and any(w in t for w in _BATTERY_STATE_ASKS))):
        return _s("query", "query", "query", "battery", conf=0.9)
    if "能耗" in t:
        return _s("query", "query", "query", "energy_consumption", conf=0.88)
    if "熄火" in t or "关电源" in t or "断电" in t:
        return _s("setting", "control", "power_off", "vehicle", conf=0.85)

    # ── 风扇 ─────────────────────────────────────────────
    if "风扇" in t and "空调" not in t:
        pos = _extract_position(t)
        if "关" in t:
            return _s("setting", "control", "close", "fan",
                      positions=pos, conf=0.9)
        return _s("setting", "control", "open", "fan",
                  positions=pos, conf=0.9)

    # ── 采暖（踏步取暖等）────────────────────────────────
    if "踏步取暖" in t or "踏步加热" in t:
        if "关" in t:
            return _s("setting", "control", "close", "step_heating", conf=0.9)
        return _s("setting", "control", "open", "step_heating", conf=0.9)

    # ── 摄像头 ───────────────────────────────────────────
    if "摄像头" in t:
        if "关" in t:
            return _s("setting", "control", "close", "camera", conf=0.9)
        return _s("setting", "control", "open", "camera", conf=0.9)

    # ── 车机互联 ──────────────────────────────────────────
    if "车机互联" in t or "CarPlay" in t or "CarLife" in t:
        if "关" in t:
            return _s("app", "control", "close", "car_link", conf=0.9)
        return _s("app", "control", "open", "car_link", conf=0.9)

    # ── 队列 ─────────────────────────────────────────────
    if "队列" in t:
        if "创建" in t or "建" in t:
            return _s("setting", "control", "create", "team", conf=0.9)
        if "加入" in t or "进" in t:
            return _s("setting", "control", "join", "team", conf=0.9)
        if "离开" in t or "退出" in t:
            return _s("setting", "control", "leave", "team", conf=0.9)
        if "删除" in t or "解散" in t:
            return _s("setting", "control", "delete", "team", conf=0.9)

    # ══════════════════════════════════════════════════════════
    # 泛化匹配（页面引导 / 通用应用 / 通用媒体）
    # 仅处理上面专项规则未覆盖的残余关键词
    # ══════════════════════════════════════════════════════════

    # ── 页面引导（设置页面等专项未覆盖的）────────────────
    # R4.1 P3 B2：设置页/界面开合族——补「关闭」方向 + 「界面/页面」通用兜底（负一屏/语音技能
    # 界面/发音人列表等无「设置」字的 UI 页）。排除「给我读/念一下」= 读内容请求（云端，非开页面），
    # 修既有「打开设置里的隐私协议给我读一下」被误接成 page/settings 的劫持。
    _page_names = {
        "设置": "settings",
        "空调界面": "aircon", "空调页面": "aircon",
        "主页": "home", "首页": "home",
    }
    _page_open = "打开" in t or "进入" in t or "切换到" in t
    _page_close = "关闭" in t or "关掉" in t
    _read_content = any(w in t for w in ("给我读", "读一下", "念一下", "读给", "念给"))
    if (_page_open or _page_close) and not _read_content:
        _op = "close" if (_page_close and not _page_open) else "open"
        for kw, pn in _page_names.items():
            if kw in t:
                return _s("hmi", "navigate", _op, "page", tag=pn, conf=0.88)
        # 「XX界面/页面」通用兜底：上面专项与 _page_names 都没接住的 UI 页开合
        if "界面" in t or "页面" in t:
            return _s("hmi", "navigate", _op, "page", conf=0.85)

    # ── 应用（专项未覆盖的通用 app 开关）──────────────────
    _app_names = {
        # 注意：蓝牙/电话/音乐/导航/电台 已由上面专项处理，不再列于此
    }
    if "打开" in t or "关闭" in t or "退出" in t:
        for kw, an in _app_names.items():
            if kw in t:
                operate = "close" if ("关" in t or "退出" in t) else "open"
                return _s("app", "control", operate, "app", tag=an, conf=0.88)

    # ── 通用媒体播放（旧保留，兜底）──────────────────────
    # ⚠ 「停止播放」必须早于下面的 `"播放" in t`：它含「播放」二字，
    # 旧序下被判成 `start`——**说「停止播放」把音乐放起来了**（2026-08-27 实测，
    # 与 QA N2 同一次取证扫出）。这一条比 N2 更恶性：N2 是回不到某个终态，
    # 这一条是**反向执行**。
    # ⚠ 2026-10-10（核心旅程 P3 车控批离线扫出）：前面的专项都没接住时，这里曾把任何带「停止 / 停下 / 关闭」的句子
    # 判成停止媒体（0.93）在端侧执行——「关闭导航」「停止导航」「停止充电」「关闭定位」「关闭儿童锁」都把音乐停了，
    # 导航、充电照走，用户的话也没上云。兜底只认带媒体线索的说法，或整句只有这个动词（旧行为：音乐放着时说「停止」）。
    _bare = t.strip(" 吧了啊呀。！!，,")
    if (("停止" in t or "停下" in t or "关闭" in t)
            and (any(cue in t for cue in _MEDIA_STOP_CUES) or _bare in ("停止", "停下", "停下来", "关闭"))):
        return _s("app", "control", "stop", "media", conf=0.93)
    if "暂停" in t or "停一下" in t:
        return _s("app", "control", "pause", "media", conf=0.93)
    if "下一首" in t or "换一首" in t or "切歌" in t:
        return _s("app", "control", "switch", "media", conf=0.92)
    if "上一首" in t:
        return _s("app", "control", "switch", "media", conf=0.92)
    if "播放" in t or "放首歌" in t or "放音乐" in t or "来点音乐" in t:
        return _s("app", "control", "start", "media", conf=0.9)

    return None


def _s(domain: str, intent: str, operate: str, obj: str, **kwargs) -> dict:
    """构造结构化结果 {domain, intent, data: {...}}。"""
    data = {"operate": operate, "object": obj}
    data.update(kwargs)
    return {"domain": domain, "intent": intent, "data": data, "confidence": kwargs.pop("conf", 0.9)}


#: 「锁车 / 锁门 / 帮我锁车 / 把车锁上」这类整句就是锁车的短指令（2026-10-10 核心旅程 P3 K02：「锁车」端侧认不出、上云后
#: 落到闲聊，闲聊回「已上锁」，车门其实开着）。只认整句：「关闭锁车鸣笛」「锁车后自动升窗」是在说功能设置，不是锁车。
_LOCK_CAR_RE = re.compile(
    r"^(?:请|帮我|麻烦|给我|替我)?(?:把|将)?"
    r"(?:(?:车门|车|门)(?:给)?锁(?:上|好|起来)?|锁(?:一下|上|好)?(?:车门|车|门))"
    r"(?:吧|了|啊|呀|一下)?[。！!]?$")

#: 箱盖类对象的「关」：除了「关」字，口语还说「合上 / 盖上」（2026-10-12 前备箱开放语音时补）。只认「关」时
#: 「把前备箱合上」解成打开——而需确认的命令带着这份确定性解析的章上云（`_edge_confirm`），云端规划对了也会被改回「打开」。
#: 不收「放下」：「打开前备箱，我放下行李」里放下的是行李，收了就把开解成关。
_LID_CLOSE_WORDS = ("关", "合上", "合起", "合好", "盖上", "盖好")


def _lid_close(t: str) -> bool:
    """箱盖类（前备箱 / 后备箱）这句话说的是不是「关」。"""
    return any(word in t for word in _LID_CLOSE_WORDS)


def _extract_position(t: str) -> list[str] | None:
    """从文本中提取位置词（词表与算法都是 `runtime.positions` 那一份：正向最大匹配、互不重叠、按出现顺序全取）。

    修前按词表顺序返回第一个命中：「副驾驶位」先撞上排在前面的「驾驶位」⇒ 归一化成主驾那一侧；
    「主驾和副驾车窗」只留「主驾」（评审四轮顺带发现，2026-09-25）。词表修前是本模块自己的 12 个词，
    「后排左 / 前排右 / 后排中间」只认出「后排 / 前排」⇒ 两个座位一起执行（评审四轮待办，2026-09-25）。
    """
    return scan_positions(t) or None


#: 「N 挡」：多位数整取。修前各分支写的是 `(\d)\s*挡`，只抓挡字前面那一位——「调到20挡」⇒ `0`
#: （评审四轮待办顺带，2026-09-25；VAL 不校验挡位范围，这个 0 会原样执行）。
_LEVEL_RE = re.compile(r"(?<!\d)(\d+)\s*挡")

#: 「位置 + 功能」简写里的功能词：省略了「座椅」/「XX灯」的那半。
_SHORTHAND_FUNCTIONS = ("加热", "通风", "按摩", "灯")


def _shorthand_positions(t: str) -> list[str] | None:
    """「后排通风 / 前排加热 / 主驾的按摩 / 后排灯」：**座位词紧挨着功能词**（中间至多一个「的」）才算简写，返回全句位置。

    修前只看「句子里有没有位置词」，而这条分支排在座椅 / 氛围灯 / 大灯 / 雾灯 / 后视镜各分支之前：「前排座椅按摩调高一些」
    被接成「打开按摩」（调高丢了），「后排氛围灯调成蓝色」丢了颜色；位置词表补全之后（评审四轮待办，2026-09-25）
    「打开左侧大灯 / 右侧雾灯」会被接成氛围灯，「右侧后视镜加热」被接成**座椅**加热。点名了对象的句子交给那个对象的分支。
    只认座位词：「左侧 / 右侧 / 全车」不是座位，「左侧加热」说不出是哪个座椅。
    """
    for start, word in position_spans(t):
        if not ids_of(word) or not set(ids_of(word)) <= SEAT_IDS:
            continue
        rest = t[start + len(word):]
        if rest.startswith("的"):
            rest = rest[1:]
        if rest.startswith(_SHORTHAND_FUNCTIONS):
            return _extract_position(t)
    return None


def _extract_color(t: str) -> str | None:
    """从文本中提取氛围灯颜色。"""
    colors = ["红色", "蓝色", "绿色", "白色", "紫色", "黄色", "橙色", "粉色",
              "暖白", "冷白", "冰蓝", "星空",
              "红", "蓝", "绿", "白", "紫", "黄", "橙", "粉"]
    for c in colors:
        if c in t:
            return c
    return None


def _extract_level(t: str) -> str | None:
    """从文本中提取挡位数字，支持阿拉伯数字和中文数字。"""
    _cn_digit_map = {"一": "1", "二": "2", "三": "3", "四": "4", "五": "5",
                     "六": "6", "七": "7", "八": "8", "九": "9", "零": "0"}
    m = re.search(r"([一二三四五六七八九零\d])\s*挡", t)
    if m:
        d = m.group(1)
        return _cn_digit_map.get(d, d)
    return None


# 「温度」出现但语义是问天气/环境温度（badcase 361f6e72：「今天体感温度怎么样」
# 被裸「温度」子条件劫持成开空调——问天气误触车控执行）。
_ENV_TEMP_CTX = ("体感", "天气", "气温", "外面", "室外", "户外")
_TEMP_INTERROGATIVES = ("怎么样", "怎样", "如何", "冷不冷", "热不热")
# 操作动词集：`_is_env_temp_query` 与 `_is_non_directive_question` 共用同一条判据
# ——「疑问词 + 操作动词」仍算指令。


def _is_env_temp_query(t: str) -> bool:
    """裸「温度」该不该让给天气/环境查询。三层：
    ① 查/几度/多少 —— 原空调分支的既有排除，无条件保留（不动 eval 基线）；
    ② 天气语境词（体感/气温/室外…）—— 无条件让路；
    ③ 疑问式（怎么样/如何…）—— 仅在没有空调操作动词时让路
      （「温度如何调高」仍归空调，「温度怎么样」归查询）。"""
    if "查" in t or "几度" in t or "多少" in t:
        return True
    if any(k in t for k in _ENV_TEMP_CTX):
        return True
    if any(v in t for v in _OPERATION_VERBS):
        return False
    return any(k in t for k in _TEMP_INTERROGATIVES)


def _extract_temperature(t: str) -> int | None:
    """Extract a realistic cabin temperature from Arabic or Chinese numerals."""
    match = re.search(r"(\d{1,2})\s*度", t)
    if match:
        value = int(match.group(1))
        return value if 16 <= value <= 32 else None

    match = re.search(r"([零〇一二两三四五六七八九十]{1,3})\s*度", t)
    if not match:
        return None

    numeral = match.group(1)
    digits = {
        "零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3,
        "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9,
    }
    if "十" in numeral:
        tens, ones = numeral.split("十", 1)
        value = (digits.get(tens, 1) * 10) + (digits.get(ones, 0) if ones else 0)
    else:
        value = 0
        for char in numeral:
            value = value * 10 + digits[char]

    return value if 16 <= value <= 32 else None


def _extract_percentage(t: str) -> int | None:
    """从文本中提取百分比值。支持 '一半'、'50%' 等。"""
    if "一半" in t:
        return 50
    m = re.search(r"(\d+)\s*%", t)
    if m:
        return int(m.group(1))
    return None


def is_local(name: str) -> bool:
    return name in LOCAL_INTENTS


# ── Multi-intent splitting ─────────────────────────────────────

# Conjunctions/connectors that signal multiple intents in one sentence.
# "并且" must come before standalone "并" so the regex prefers the longer match.
# "并" uses a lookbehind/lookahead to avoid splitting inside "合并" or "并且".
# "再" is short and ambiguous, so it requires a preceding comma.
# Plain comma is the final fallback (tried last, only when no keyword follows).
# "还有"作连接词才拆；"还有多少/几/没"是问量短语（如"电量还有多少"），不拆。
# 分隔符表 2026-08-28 迁进 `runtime/clause_split.py`（C5-A）：云侧编排也要按同一张表
# 拆句做覆盖度观测，而云侧镜像够不着 `orchestrator/edge`。**表共用、语义不共用**
# ——下面的「和」二次拆分、并列对象展开、场景句拦截仍是端侧特有的。
_SPLIT_MARKERS = SPLIT_MARKERS
_SPLIT_MARKERS_CAPTURING = SPLIT_MARKERS_CAPTURING

# 顺承连词：引出的是**新的一件事**。补语（「周杰伦的」「走最快的那条路」）跟在**裸逗号**后面
# ——这是中文口语里稳定的分工，也是把「新请求」从「上一句的补语」里分出来的免费信号。
_SEQUENCE_CONNECTORS = ("并且", "同时", "然后", "接着", "顺便", "顺带",
                        "还有", "另外", "并", "再")


def is_sequence_connector(sep: str) -> bool:
    return any(w in (sep or "") for w in _SEQUENCE_CONNECTORS)


def _resplit_on_he(part: str) -> list[str]:
    """对含“和”的片段做安全二次拆分：仅当按“和”拆开后每段都是 local 车控时才拆，
    否则原样返回。解决“座椅加热和座椅通风”“空调和氛围灯”这类并列；同时避免误拆
    人名/词组（如“周华健”“天气和路况”——任一段非 local 即不拆，整段交后续/上云）。"""
    if "和" not in part:
        return [part]
    subs = [s.strip() for s in part.split("和") if s.strip()]
    if len(subs) < 2:
        return [part]
    for s in subs:
        r = classify_structured(s)
        if r is None:
            return [part]
        name = _to_legacy_name(r)
        if name is None or not is_local(name):
            return [part]
    return _inherit_direction(subs)


#: 方向字：一段话里有它们之一，才算自己说了开 / 关的方向（只用于「和」并列里补方向，不是动作词表）。
_DIRECTION_MARKS = ("开", "关", "启", "闭")
_DIRECTION_VERB = {"open": "打开", "close": "关闭"}


def _direction_of(result: dict | None) -> str:
    """结构化意图的开关方向：open / close；调温、调量这类没有方向的返回空串。"""
    data = (result or {}).get("data") or {}
    op = data.get("operate")
    if op in ("open", "on") or (op == "set" and data.get("enabled") is True):
        return "open"
    if op in ("close", "off") or (op == "set" and data.get("enabled") is False):
        return "close"
    return ""


def _inherit_direction(subs: list[str]) -> list[str]:
    """「和」并列里的方向继承（2026-10-10 核心旅程 P3 C17）。

    「关闭座椅加热和方向盘加热」「关闭车窗和天窗」「座椅加热和方向盘加热都关掉」——动词只说了一次，拆开后没带方向的
    那一段被分类器按裸对象默认成「开」：用户要关两样，另一样被打开（真栈收尾实测执行了 `steering_wheel.heating.open`，
    车态复位核对抓到）。组里自己带方向字的那几段方向一致时，把方向补给没带方向的段，补完对象不变、方向对上才采用；
    方向不一致（「打开空调和关闭车窗」）或没有一段带方向（「空调和氛围灯」），一律照旧。
    """
    explicit = {_direction_of(classify_structured(s)) for s in subs if any(m in s for m in _DIRECTION_MARKS)}
    explicit.discard("")
    if len(explicit) != 1:
        return subs
    direction = explicit.pop()
    out = []
    for s in subs:
        own = classify_structured(s)
        if any(m in s for m in _DIRECTION_MARKS) or own is None or _direction_of(own) in ("", direction):
            out.append(s)
            continue
        rewritten = _DIRECTION_VERB[direction] + s
        r = classify_structured(rewritten)
        same_object = bool(r) and (r.get("data") or {}).get("object") == (own.get("data") or {}).get("object")
        out.append(rewritten if same_object and _direction_of(r) == direction else s)
    return out


def _split_parts(text: str) -> list[str]:
    """按 _SPLIT_MARKERS 拆分，再对每段做“和”的安全二次拆分；返回 strip 后的非空段。

    场景句**不拆**（返回空）：「创建钓鱼模式：氛围灯调到10%，空调22度」一拆，后半句
    「空调22度」就成了独立的本地车控意图，被混合意图路径（split_and_classify_any）当场执行
    ——用户看到空调真开了、场景却没建成。「开启午休模式，温度26」同理（「温度26」是场景参数）。
    整句必须完整交云端 scene-orchestrator。
    这里是两个 split 函数的唯一收口，堵在这里即可（2026-07-14 真栈实测两次命中）。
    """
    return [part for _sep, part in _split_parts_with_sep(text)]


def _split_parts_with_sep(text: str) -> list[tuple[str, str]]:
    """同 `_split_parts`，但每段附带**分隔它与上一段的那个连词**（首段为空串）。"""
    if _is_scene_utterance(text):
        return []
    out: list[tuple[str, str]] = []
    sep = ""
    for index, token in enumerate(_SPLIT_MARKERS_CAPTURING.split(text)):
        if index % 2 == 1:                       # 奇数位是分隔符本身
            sep += token or ""                   # 连着两个分隔符时累加，别丢掉前一个
            continue
        if token and token.strip():
            for sub in _resplit_on_he(token.strip()):
                for piece in _expand_paired_objects(sub):
                    out.append((sep, piece))
                    sep = ""
            sep = ""
    return out


def _expand_paired_objects(part: str) -> list[str]:
    """并列对象展开（QA 卡 Q7 / I-005）：「**前后**风挡除雾都打开」拆成前、后两段。

    实测原样：`_split_parts("前后风挡除雾都打开")` **压根没拆**（连词/逗号都没有），
    走单句路径命中 `rear_defogger.open`——**前风挡从头到尾没被表达过**。
    「不是拆了丢一项，是没拆 + 单句只认一个对象。」

    ⚠ 一道闸：拆出来的两半**必须各自解出意图、且是两个不同的对象**。
    「前后座椅加热都打开」两半都解成 `seat`（座椅是一个对象、前后是位置），
    拆开只会把一条指令变成两条重复指令——闸在这里拒绝。
    """
    if "前后" not in part:
        return [part]
    head, _, tail = part.partition("前后")
    if not tail.strip():
        return [part]
    first, second = f"{head}前{tail}", f"{head}后{tail}"
    a, b = classify_structured(first), classify_structured(second)
    if a is None or b is None:
        return [part]
    obj_a = str((a.get("data") or {}).get("object") or "")
    obj_b = str((b.get("data") or {}).get("object") or "")
    if not obj_a or obj_a == obj_b:
        return [part]                # 同一个对象 ⇒ 「前后」是位置不是两件东西
    return [first, second]


def climate_feeling_intents(text: str) -> list[dict] | None:
    """从"体感冷热"推断空调调节方向：用户说「感觉冷，把空调温度和风速都调一下」时，
    意图是【暖一点】= 温度调高 + 风速调小；说「热」则【凉一点】= 温度调低 + 风速调大。

    仅在同时点名了温度和风速（"都调"那种）且明确冷/热时触发，产出两条本地结构化指令
    供端侧多意图并行执行；其余空调表达交常规分类，零回归。
    """
    t = (text or "").strip()
    if "空调" not in t and "冷气" not in t and "暖风" not in t:
        return None
    if not (("温度" in t) and ("风速" in t or "风量" in t)):
        return None
    if _is_non_directive_question(t):     # 「温度和风速能自动调吗」是提问，不是指令
        return None
    cold = any(w in t for w in ("冷", "凉"))
    hot = any(w in t for w in ("热", "闷", "燥", "烫"))
    if cold == hot:  # 既无冷热、或冷热都提了 → 方向不明，不擅自处理
        return None
    if cold:  # 冷 → 暖一点：温度↑、风速↓
        return [
            _s("setting", "control", "inc", "aircon", conf=0.9),
            _s("setting", "control", "dec", "aircon", mode="wind_speed", conf=0.9),
        ]
    # 热 → 凉一点：温度↓、风速↑
    return [
        _s("setting", "control", "dec", "aircon", conf=0.9),
        _s("setting", "control", "inc", "aircon", mode="wind_speed", conf=0.9),
    ]


def _display_names() -> dict[str, str]:
    """对象 id → 中文名。**从 `commands.yaml` 派生**，不手抄第二份
    （B4：`display_name` 就是为「机械生成端侧描述」而存在的字段）。"""
    global _DISPLAY_NAMES
    if _DISPLAY_NAMES is None:
        try:
            from capability_meta import _load_objects
            _DISPLAY_NAMES = {
                str(k): str((v or {}).get("display_name") or "")
                for k, v in (_load_objects() or {}).items()}
        except Exception:            # 知识库读不到时退化成「不回填」，不阻塞主链路
            _DISPLAY_NAMES = {}
    return _DISPLAY_NAMES


_DISPLAY_NAMES: dict[str, str] | None = None


def _backfill_object(part: str, previous: dict | None, *, allow_target_parameter: bool = False) -> dict | None:
    """段内省略回填（QA 卡 Q7 / I-040）：这一段没有对象，用**上一段的对象**再判一次。

    「把空调打开**然后立刻关掉**」——第二段 `立刻关掉` 判不出对象，整段标
    `_needs_cloud` 上云，而云侧拿到的是一个无对象的碎片。**第一步执行了，第二步蒸发了。**

    回填只在段内（上一段的对象是最强候选），跨轮省略走焦点、不在这里做。

    ⚠ 三道安全闸，缺一条这个机制就会开始**发明用户没说的动作**：
      ① 只有本段判不出（`None`）才回填——判得出就不许改写；
      ② 回填后解出的对象**必须与上一段同一个**。拼上「空调」之后如果解出了别的对象，
         那说明这一段本来就在说别的事，宁可上云；
      ③ 回填结果**必须与「光念对象词」的结果不同**。首版只有 ①②，实测
         「关闭空调然后打开，**按顺序执行**」把第三段也回填成了 `aircon.open`
         ——因为「空调」这个裸词本身就默认解成 open，那一段其实什么都没说。
         判据刻意不用「动作词表」：**再加一份词表就是再加一处会漂的声明**（B4），
         而「这一段有没有贡献信息」用同一个分类器自己就能问出来。
    """
    if previous is None:
        return None
    prev_obj = str(((previous.get("data") or {}).get("object")) or "")
    if not prev_obj:
        return None
    name = _display_names().get(prev_obj) or ""
    if not name:
        return None
    retry = classify_structured(f"{name}{part}")
    if retry is None:
        return None
    if str(((retry.get("data") or {}).get("object")) or "") != prev_obj:
        return None                  # 拼出来的是别的对象 = 这一段说的是别的事
    if _is_filler_segment(part):
        if not allow_target_parameter:
            return None
        bare = _classify_structured(name)
        if bare is None or _same_command_parameters(retry, bare):
            return None
    retry["_backfilled_from"] = prev_obj
    return retry


_VERB_PROBE: str | None = None


def _verb_probe() -> str:
    """一个**裸词本身判不出意图**的对象名，用来问「这一段里有没有动作」。

    从 `commands.yaml` 的 `display_name` 里挑（不手写字面量：手抄的那份迟早与
    知识库漂移，B6「反例从被测系统自己的知识库派生」）。挑「裸词判不出」的那个是
    关键——像「空调」这种裸词默认解成 open 的对象当探针，会把真的「打开」
    和填充语判成同一类（首版就栽在这里）。
    """
    global _VERB_PROBE
    if _VERB_PROBE is None:
        _VERB_PROBE = ""
        for name in _display_names().values():
            if name and classify_structured(name) is None:
                _VERB_PROBE = name
                break
    return _VERB_PROBE


def _is_filler_segment(part: str, prev_obj: str = "") -> bool:
    """这一段是不是**整句的修饰语**而不是一条指令（「按顺序执行」「依次来」）。

    判据：把**探针对象**拼上去还是判不出任何意图 ⇒ 这一段里没有动作。
    「车窗打开」解得出、「车窗按顺序执行」解不出——差别正是「有没有指令内容」。

    **刻意不用「修饰语词表」**：再加一份词表就是再加一处会漂的声明（B4 判据），
    而「这一段有没有贡献信息」用同一个分类器自己就能问出来。

    ⚠ 首版拿「上一段的对象」当探针，实测**把真的「打开」也判成了填充语**——
    「空调」这个裸词本身就默认解成 open，于是「空调打开」与「空调」逐字相同。
    探针必须是**裸词判不出**的那类对象，这一条是被实测按出来的。
    """
    probe = _verb_probe()
    if not probe:
        return False                 # 找不到合格探针 ⇒ 不做填充判定（宁可不跳过）
    return classify_structured(f"{probe}{part}") is None


# ── 整句只解出一条时，原话里还有没有另一条（2026-10-29，第十七轮）──────────
# 拆句那层（`_split_parts_with_sep`）只认逗号与连词；分不开的句子整句进分类，分支按子串认对象与方向，整句只出一条：
# 「先关窗再开空调」「先打开空调再关窗」「关上车窗打开空调」「关闭空调再打开」修前全解成关空调，「打开天窗再关闭车窗」只关了车窗，
# 「把温度调到26度再开风扇」只调了温度。判据只问分类器自己：切开的每一截各自解出什么，整句那条有没有把它覆盖住。
# 零领域词：方向字沿用 `_DIRECTION_MARKS`，「再」的形态在 `runtime/clause_split.SEQUENCE_ZAI_RE`。

_OPEN_MARKS = ("开", "启")
_CLOSE_MARKS = ("关", "闭")


def _object_of(result: dict | None) -> str:
    return str(((result or {}).get("data") or {}).get("object") or "")


def _stated_direction(segment: str, result: dict | None) -> str:
    """这一截自己说出的开 / 关方向：分类结果的方向，且这一截里有同向的方向字。裸对象名默认的「开」不算说了（「后排车窗」解成开窗，
    但它没说开）；切在词中间的残片也不算（「关闭空调」里的「闭空调」解成开空调，可它只有「闭」字）。"""
    direction = _direction_of(result)
    marks = _OPEN_MARKS if direction == "open" else _CLOSE_MARKS if direction == "close" else ()
    return direction if any(m in segment for m in marks) else ""


def _same_command_parameters(part: dict, whole: dict) -> bool:
    """核对分段已经说出的操作和参数。省略的对象位置可来自另一段。"""
    data = whole["data"]
    return all(data.get(key) == value for key, value in part["data"].items()
               if key != "conf" and value is not None)


def _covered_by(segment: str, whole: dict, *, follows: bool) -> bool:
    """「再」切开的一侧有没有被整句那条覆盖住：这一截没有指令内容，或说的是同一个操作和参数。
    认不出又不是填充语的内容算没覆盖（「先关窗再开空调」的「先关窗」端侧认不出，但它是一件事）。
    `follows`：「再」后面那一侧可以省略对象（「关闭空调再打开」），按整句的对象回填再判（同 `_backfill_object`）。"""
    seg = segment.strip()
    if not seg:
        return True
    result = _classify_structured(seg)
    if result is None and follows:
        # 「调到26度」只在补上「空调」时才说清参数，通用动词探针识别不了它。
        result = _backfill_object(seg, whole, allow_target_parameter=True)
    if result is None:
        return _is_filler_segment(seg)
    if _object_of(result) != _object_of(whole):
        return False
    if _direction_of(result) and not _stated_direction(seg, result):
        return True                   # 裸对象名的默认开关方向不构成另一条指令
    return _same_command_parameters(result, whole)


def _verb_starts(t: str) -> list[int]:
    """没有连词时一个动作可能起头的位置：方向字（连着的只取第一个，「关闭」不在「闭」处切；「打开」从「打」切）与「把 / 将」。"""
    marks = _OPEN_MARKS + _CLOSE_MARKS
    starts = set()
    for i, ch in enumerate(t):
        if ch in marks and not (i > 0 and t[i - 1] in marks):
            starts.add(i - 1 if i > 0 and t[i - 1] == "打" else i)
        elif ch in ("把", "将"):
            starts.add(i)
    return sorted(i for i in starts if i > 0)


def _contradicts(segment: str, whole: dict) -> bool:
    """切出的一截自己说出了另一件开 / 关方向的写指令：另一个对象，或同一个对象说反了方向。
    没说方向的残片（「打开空调调到26度」的「调到26度」）不算：它多半是同一件事的补充，整句那条照旧本地做。"""
    result = _classify_structured(segment)
    if not _is_write_action(result):
        return False
    stated = _stated_direction(segment, result)
    if not stated:
        return False
    if _object_of(result) != _object_of(whole):
        return True
    return bool(_direction_of(whole)) and not _same_command_parameters(result, whole)


_CLAUSE_END_RE = re.compile(r"[，,。；;！!？?\n]+")


def _leaves_another_command(text: str, whole: dict) -> bool:
    """整句解成了 `whole` 这一条写指令，原话里却还有它没覆盖的另一条 ⇒ True（出口据此整句上云）。

    分句内两种切法——① 不带逗号的「再」（前面不是空的）：前后两截都要被覆盖，「空调温度再调高一点」「后排车窗再关闭10%」里前一截只是
    对象、后一截回填后还是同一件事，照旧本地做；② 没有「再」的切点（方向字 / 「把 / 将」起头）：切出的一截自己说出了另一件事才算——
    「关上车窗打开空调」「打开空调关窗」。切点不跨分句：「车窗开了几个，都关上」的「开了」是在说状态，分类器却会把它读成开窗。"""
    t = _without_switch_noun(text.strip())
    for clause in _CLAUSE_END_RE.split(t):
        parts = [part.strip() for part in SEQUENCE_ZAI_RE.split(clause) if part.strip()]
        if len(parts) > 1 and any(not _covered_by(part, whole, follows=i > 0)
                                  for i, part in enumerate(parts)):
            return True
        if any(_contradicts(clause[:i], whole) or _contradicts(clause[i:], whole) for i in _verb_starts(clause)):
            return True
    return False


def split_and_classify(text: str) -> list[dict] | None:
    """Multi-intent splitting. Returns list of structured intents if all local, None otherwise.

    Returns:
        list[dict]: Multiple structured intents (each in classify_structured format)
            when 2+ sub-clauses are detected AND all are local.
        None: Single intent (no split needed) OR any sub-intent needs cloud.
    """
    t = text.strip()
    # （播报语域不在这里单独判：本函数全有全无，带语域标记的那一段本身就过不了
    #  classify_structured 出口 ⇒ 整句必然回落 None。混合拆分那条才需要整句判，见 split_and_classify_any）

    # 按连词/逗号拆分 + “和”的安全二次拆分
    parts = _split_parts(t)

    if len(parts) < 2:
        return None  # Single intent, no split needed

    # Classify each part
    intents = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        result = classify_structured(part)
        if result is None:
            # Q7：段内省略回填（「把空调打开然后**立刻关掉**」）
            result = _backfill_object(part, intents[-1] if intents else None)
        if result is None:
            # ⚠ 这里**刻意不跳过**「没有指令内容」的段。首版加过一条
            # 「整句修饰语（按顺序执行）跳过，别把整句拖上云」的优化，
            # 实测当场把「打开空调，帮我播一首歌，**周杰伦的**」里的补语也丢了
            # ——端侧随机放一首歌，用户点的歌没放成（既有回归探针
            # `test_trailing_qualifier_still_travels_with_its_head` 抓到）。
            # **「这一段没有指令内容」不等于「这一段可以丢」**：补语没有动作，
            # 但它带着用户说的东西。整段上云只是慢一点，静默丢内容是答错。
            return None  # Can't classify one part -> needs cloud
        intents.append(result)

    if len(intents) < 2:
        return None

    # Check all are local
    for intent in intents:
        legacy_name = _to_legacy_name(intent)
        if legacy_name is None or not is_local(legacy_name):
            return None  # Non-local or unknown -> whole sentence to cloud

    return intents


def split_and_classify_any(text: str) -> list[dict] | None:
    """Split multi-intent and classify ALL sub-intents regardless of locality.

    Unlike split_and_classify (all-or-nothing), this returns all classified
    intents even when some are non-local or unclassifiable.  Unclassifiable
    sub-clauses are marked with `_needs_cloud=True` so callers can route
    them to the cloud planner.

    Each returned dict has an extra `_raw_text` field with the original
    sub-clause text, so callers can extract non-local sub-clauses for cloud.
    `_sep` 是与上一段之间的连词、`_cloud_domain` 是端侧认出的云侧域（认不出为空串）
    ——分组要靠这两个信号把「独立请求」与「上一句的补语」分开。

    Returns:
        list[dict]: 2+ structured intents (may be mixed local/non-local/unclassified).
        None: single intent only.
    """
    t = text.strip()
    # 语域是**整句**的属性：「本台记者提醒您，请打开车窗」拆成两段后第二段就是一条干净的本地指令，
    # 混合拆分会当场执行它。分段前先判整句：命中则回落 None ⇒ 服务层走 classify(整句) ⇒ 出口否决 ⇒ 整句上云
    # （判据与 classify_structured 出口同一份，见 runtime/reported_speech.py）
    if is_reported_speech(t):
        return None
    parts = _split_parts_with_sep(t)
    if len(parts) < 2:
        return None

    intents = []
    for sep, part in parts:
        part = part.strip()
        if not part:
            continue
        result = classify_structured(part)
        if result is None:
            # Q7：先试段内省略回填，再判上云（同 split_and_classify）
            result = _backfill_object(
                part, next((i for i in reversed(intents)
                            if not i.get("_needs_cloud")), None))
        if result is None:
            if is_negated_write_directive(part):
                # 负极性写操作的正确结果是**不动作**。给服务层留一枚结构化标记，
                # 避免它把这段重新拼回云端、再让模型猜一次极性（NG4 真栈曾因此
                # 把「车窗别开」执行成 window.close，并拖丢同句的 hvac.off）。
                result = {
                    "_raw_text": part,
                    "_needs_cloud": True,
                    "_negated_directive": True,
                    "data": {"object": "unknown", "operate": "noop"},
                }
            else:
                # Can't classify locally → mark for cloud dispatch
                result = {"_raw_text": part, "_needs_cloud": True,
                          "data": {"object": "unknown", "operate": "unknown"}}
            result["_cloud_domain"] = cloud_domain_of(part) or ""
        else:
            result["_raw_text"] = part
            result["_needs_cloud"] = False
            result["_cloud_domain"] = ""
        result["_sep"] = sep
        intents.append(result)

    return intents if len(intents) >= 2 else None


def _to_legacy_name(intent: dict) -> str | None:
    """结构化意图 → 意图名。**全端侧唯一的一处**（QA 卡 Q13，2026-08-16 收敛）。

    在这之前有两处：单句路径 `classify()` 里一张 60+ 分支的对象表、分段路径这一张。
    实测 **15/38 处产出不同，7 处 `is_local` 相反**——同一句话在单句形态与复合句形态下
    走不同的路。最贵的一例：`classify("暂停音乐")` 产 `music.pause`（不在
    `LOCAL_INTENTS`）⇒ **媒体域的端侧快路径在最常见的单句形态下从来没生效过**，
    而架构文档写的是「端侧快系统处理高频/确定/安全敏感指令（车控、**媒体**）」。

    分歧能藏这么久，是因为 `LOCAL_INTENTS` 把两个名字都收着（`ambient_light.on`
    与 `.open` 并列）——**「两个名字都收着」不是兼容，是让分歧不显形**。
    收敛同批把这些死条目删了，守卫在
    `tests/test_classifier_exit_parity.py::test_touched_objects_have_no_dead_alias`。

    命名口径的权威是 `commands.yaml` 各对象的 `edge_intents`（B4「端侧意图名单的唯一
    声明处」）：on/off 还是 open/close 由它定，不由这里的手感定。

    ⚠ 认不出的对象返回 `f"{obj}.{operate}"` 而不是 `None`：调用方一律用
    `is_local()` 把关（不在 `LOCAL_INTENTS` 即上云），路由结果不变；而给出名字之后，
    端云分歧观测（`_edge_nlu`）与 obs 里不再是一片空白。
    """
    data = intent.get("data", {})
    obj = data.get("object", "")
    operate = data.get("operate", "")
    mode = data.get("mode", "")
    raw_text = str(intent.get("_raw_text") or "")

    # Per-object operate normalisation: structured intents use "open"/"close",
    # but LOCAL_INTENTS uses "on"/"off" for some objects and "open"/"close"
    # for others.
    _on_off_map = {"open": "on", "close": "off"}

    if obj == "aircon":
        if mode == "wind_speed":
            return f"aircon.wind_speed.{operate}"     # 风速是独立能力，不是同义词
        # ⚠ 2026-08-04 第二处：`5d95ceb` 把 `_structured_to_legacy` 的温度增减改成了
        # `hvac.inc/dec`，**这里漏了**——同一个「aircon 对象 + inc/dec」在两个命名点
        # 各产一个名字。它长期不显形的原因是 `LOCAL_INTENTS` 两个名字都收着；
        # 把死条目清掉的那一刻，走这条路的「体感冷热」复合意图当场 `is_local=False`
        # 整句上云（`test_climate_feeling_*` 红）。
        # 判据（第二次适用）：**发现根因时要问「同一形态还有几处」**——
        # 「改遍了」和「发现了」是两件事，而清理死条目正是那个会把漏网处照出来的动作。
        return f"hvac.{_on_off_map.get(operate, operate)}"
    if obj == "window":
        return f"window.{operate}"
    # ``news`` 同时是媒体播放对象与联网资讯对象，不能只按 object 命名；
    # 结构化分类已用 domain 明确区分，查询域必须落到真实 info capability。
    if obj == "news" and intent.get("domain") == "info":
        return "info.news"
    # 媒体子类统一落 `media.*`——`LOCAL_INTENTS` 只登记 media.*，而 commands.yaml 的
    # media/music 是同一组物理能力的两个说法。收敛前 `classify()` 产 `music.pause`，
    # 于是**单句形态的媒体控制从来没走过端侧快路径**（Q13 最贵的一处）。
    if obj in ("media", "music", "radio", "online_radio", "audiobook",
               "opera", "news", "video", "TV"):
        if operate == "switch":
            # 方向只在原话里：结构化 data 对「上一首/下一首」逐字相同。
            # 缺原话时退回 next——`media.switch` 不在 LOCAL_INTENTS，
            # 退回它等于整句上云，**认不出方向不该连本地能力一起丢**。
            return "media.prev" if "上一" in raw_text else "media.next"
        # `stop`/`close` 不再折成 `pause`（QA N2）：**暂停与停止是两个终态**，
        # 折叠掉的那一个恰好是 VAL 的初始态，于是它变成一个「只能离开、回不来」的态。
        media_map = {"play": "play", "start": "play", "open": "play", "pause": "pause",
                     "stop": "stop", "close": "stop", "resume": "play",
                     "query": "query"}
        return f"media.{media_map.get(operate, operate)}"
    # online_only：**给名字但不给本地能力**。这些名字都不在 LOCAL_INTENTS，路由结果与
    # 从前返回 None 逐字相同；差别在端云分歧观测（`_edge_nlu`）里能看出端侧认出了哪个域。
    if obj == "weather":
        return "info.weather"
    if obj == "forecast":
        return "info.forecast"
    if obj == "stock":
        return "info.stock"
    if obj == "life_index":
        return "info.indices"        # 与 agents/info/manifest.yaml 的 capability 同名
    if obj == "search":
        return "info.search"
    if obj in ("navigation", "navi", "map"):
        return f"{obj}.{operate}"
    if obj in ("food", "hotel", "flight", "train",
               "temperature", "humidity", "wind_force", "air_quality"):
        return f"{obj}.query"
    if obj == "interaction":
        return f"interaction.{operate}"
    if obj == "frunk":
        return f"frunk.{operate}"
    if obj == "rear_view_mirror":
        # 名字取自 **mode** 而不是 operate：分类器与 VAL 一致地产出 operate=set + mode=fold|unfold
        # （val.py `operate == "set" and mode == "fold"`），而 LOCAL_INTENTS 里登记的是
        # rear_view_mirror.fold/unfold。旧实现按 operate 拼名得到 `rear_view_mirror.set`，
        # 不在 LOCAL_INTENTS → 「把后视镜收起来」整句上云（对抗测试 ei.local.mirror）。
        if mode == "heating" and operate in ("open", "close"):   # 与 VAL 同源：加热先于折叠 / 展开判
            return f"{obj}.heating.{operate}"
        if mode in ("fold", "unfold"):
            return f"{obj}.{mode}"
        if operate in ("open", "close"):   # 与 VAL 同源：open=展开、close=折叠
            return f"{obj}.{'unfold' if operate == 'open' else 'fold'}"
        return None
    if obj in ("seat", "ambient_light", "headlight", "fragrance"):
        # These use on/off in LOCAL_INTENTS
        op = _on_off_map.get(operate, operate)
        if mode:
            return f"{obj}.{mode}.{op}"
        return f"{obj}.{op}"
    if obj in ("air_purifier", "key_tone"):   # R4.1b P0：open/close（与 LOCAL_INTENTS/classify 快路径一致）
        return f"{obj}.{operate}"
    if obj == "navi_broadcast":               # R4.1b P0：open/close + set（播报模式，mode 不入 name）
        return "navi_broadcast.set" if operate == "set" else f"navi_broadcast.{operate}"
    if obj == "wiper":
        if mode == "speed":
            return f"wiper.speed.{operate}"
        return f"wiper.{_on_off_map.get(operate, operate)}"
    if obj in ("sunroof", "sunshade", "trunk", "door_lock"):
        # These use open/close in LOCAL_INTENTS
        if mode:
            return f"{obj}.{mode}.{operate}"
        return f"{obj}.{operate}"
    if obj == "volume":
        return f"{obj}.{operate}"
    if obj == "steering_wheel":
        if mode == "heating":
            # 执行面是 `set` + `enabled`（见 classify_structured 的方向盘分支），
            # 路由面仍用 `edge_intents` 声明的 open/close 两个名字。
            return ("steering_wheel.heating.open" if data.get("enabled", True)
                    else "steering_wheel.heating.close")
        seg = mode or data.get("attr", "")
        if seg:
            return f"steering_wheel.{seg}.{operate}"
        return f"steering_wheel.{operate}"
    if obj == "screen":
        if mode:
            return f"screen.{mode}.{operate}"
        return f"screen.{operate}"
    if obj == "energy_recovery":
        return f"energy_recovery.{operate}"
    if obj in ("lane_departure_assistance", "lane_assistance"):
        return f"{obj}.{operate}"
    if obj in ("fuel_tank_cover", "charging_port"):
        return f"{obj}.{operate}"
    if obj == "tire_pressure_monitoring":
        return "tire_pressure.query"
    if obj == "dashcam":
        # ⚠ 这里原来走 `_on_off_map` 产 `dashcam.on/off`，而 `commands.yaml` 的
        # `edge_intents` 与 `LOCAL_INTENTS` 都是 `dashcam.open/close`——**分段路径
        # 从来就路由不了行车记录仪**，只是单句路径走 `classify()` 的 `else` 兜底
        # 恰好拼对了，把它盖住了。收敛让唯一实现暴露这处（2026-08-16 L0 语料
        # `ei.local.dashcam` 当场抓到：期望 edge_local，实际 cloud）。
        # **抓到它的是语料不是单测**——语料测的是 ingress 路由，单测测的是名字。
        return f"dashcam.{operate}"
    if obj in ("scene_mode", "power_mode"):
        return f"{obj}.set"
    if obj == "page":
        return "page.open"
    if obj == "app":
        return f"app.{operate}"
    if obj == "weather":
        return "info.weather"
    # ── 新增对象映射 ──
    if obj == "bluetooth":
        return f"bluetooth.{operate}"
    if obj == "wifi":
        return f"wifi.{operate}"
    if obj == "hotspot":
        return f"hotspot.{_on_off_map.get(operate, operate)}"
    if obj == "auto_hold":
        return f"auto_hold.{_on_off_map.get(operate, operate)}"
    if obj == "epb":
        return f"epb.{_on_off_map.get(operate, operate)}"
    if obj == "launcher":
        return "launcher.return"
    if obj in ("equalizer", "sound_effect"):
        return f"{obj}.{operate}"
    if obj == "voice_assistant":
        return f"voice_assistant.{operate}"
    if obj == "factory_settings":
        return "factory_settings.restore"
    if obj == "memory":
        return "system.clean"
    if obj == "language":
        return "language.set"
    if obj == "time_format":
        return "time_format.set"
    if obj == "surround_view":
        return f"surround_view.{_on_off_map.get(operate, operate)}"
    if obj == "dashboard":
        return f"dashboard.{_on_off_map.get(operate, operate)}"
    if obj == "phone":
        return f"phone.{operate}"
    if obj == "contacts":
        return f"contacts.{operate}"
    if obj == "call_log":
        return f"call_log.{_on_off_map.get(operate, operate)}"
    if obj == "low_beam":
        return f"low_beam.{_on_off_map.get(operate, operate)}"
    # ── 收敛时从 `classify()` 搬过来的对象族（Q13）。它们此前只有单句路径认得，
    # 复合句里一律 None ⇒ 整组上云；除雾那两个更是 `LOCAL_INTENTS` 里有、
    # 分段路径却拼不出来。──
    if obj in ("front_defogger", "rear_defogger"):
        return f"{obj}.{operate}"        # edge_intents 声明的就是 open/close
    if obj in ("high_beam", "fog_light", "warning_light"):
        return f"{obj}.{operate}"
    if obj in ("cruise_following", "blind_spot_warning", "body_stability",
               "hill_descent", "creep_mode", "forward_collision_warning",
               "fatigue_detection", "speed_limit_assistance",
               "v2v_charging", "battery_preheat", "scheduled_charging",
               "fan", "step_heating", "camera", "car_link", "tire_temperature"):
        return f"{obj}.{_on_off_map.get(operate, operate)}"
    if obj == "energy_consumption":
        return "energy_consumption.query"
    if obj == "team":
        return f"team.{operate}"
    # 兜底：认不出的对象也给个名字。调用方一律过 `is_local()`（不在 LOCAL_INTENTS
    # 即上云），所以路由与从前返回 None 完全一致；而端云分歧观测不再是一片空白。
    if obj:
        return f"{obj}.{operate}" if operate else obj
    return None


def structured_to_legacy(intent: dict) -> dict | None:
    """Convert a structured intent {domain, intent, data, confidence} to legacy {name, slots, confidence}.

    Returns None if the intent cannot be mapped to a known local action.
    """
    name = _to_legacy_name(intent)
    if name is None:
        return None
    data = intent.get("data", {})
    obj = data.get("object", "")
    mode = data.get("mode", "")
    slots = {}
    if data.get("value"):
        if obj == "aircon" and mode != "wind_speed":
            slots["temp"] = data["value"]
        else:
            slots["value"] = data["value"]
    if data.get("mode") and obj in ("scene_mode", "power_mode"):
        slots["mode"] = data["mode"]
    if data.get("tag"):
        slots["tag"] = data["tag"]
    return {"name": name, "slots": slots, "confidence": intent.get("confidence", 0.9)}
