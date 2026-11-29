# Android 陪伴端剩余待办总表（2026-09-14）

> 状态：**2026-09-14 梳理 + 同日推进一批**。本页是 Android App 剩余事项的唯一总表：按「谁能推进」分三栏
> （工程可独立完成 / 只缺真机时间 / 缺真人、外部条件或授权），每条给出处、卡点与直接接续入口。
> 逐批实施证据仍在各自的实施记录里，本页只指过去、不复述。
> 代码基线：梳理起点 `af7a009b`（main，clean，`target=cloud`，生产 release `43436398`）；本日推进落在
> `c036fd14`（mobile）+ `696899b5`（orchestrator）+ `cbf17b96` / `883452d2`（mobile，真机上抓到的第六、七条）+ `9ced633b`（docs / flow 03）——用户授权后**已 push，已 deploy `9ced633b`**（dry-run 零阻断 → apply submitted → status 5/5 healthy、`running_release_sha` 对齐 → verify verified `20260914T085337Z-9ced633.json`）；发布后矩阵复跑见 §6。

## 0. 一句话

Android 的工程主干（M0～M4、UX v2 B1–B5、AR01～AR09 工程批、打磨 A–G、四项体验修正、性能两轮、语音采纳）
都已落地；**剩下的不是一条主线，而是三类尾巴**：① 可独立做的工程项（本日做掉的六条半在 §1，剩六条在 §2.1）；
② 一批只缺真机时间的复验格（§2.2）；③ 一批要真人说话、旧环境、产品裁决或授权才能动的验收格与 AM5 决策（§2.3）。
接手先看 §2，别从各批实施记录里重新找「下一步」。

## 1. 本日推进（2026-09-14）

| # | 事项 | 出处 | 处置 | 判据落点 |
|---|---|---|---|---|
| 1 | 「重发」到不了：断网时在飞的轮永远「正在思考…」，重连后再等 95s 才收成「响应超时」 | [打磨批集中处理表 #5](2026-09-10-android-ui-polish-batches.md#集中处理表交用户单独授权) | **已修** `c036fd14`：断开判定（探活 `reconnectNow` / `onclose`）都摘掉旧 socket 的 onmessage、网关只重放主动消息 ⇒ 这条轮不可能再有回音，当场结算成终态——一个字没到 = error 气泡 `LINK_LOST_TEXT` + 重发；已到一部分 = 文字原样、标「网络断开，回答没有收完」+ 重发。断开期间**入队**的轮不经这里（B1-16 的看门狗暂停/重起照旧） | `core/session/store.ts::settleLinkLost`（唯一一处）；`sessionStore.test` +3、`messageBubble.test` 改 1 |
| 2 | 行车档 + 可信车载平板下冷启动落 `/settings`，常驻语音层压住设置页下 40%，行车档开关够不到 | [打磨批 A 未达项①](2026-09-10-android-ui-polish-batches.md)、Xiaomi 对照未达项③ | **已修** `c036fd14`：常驻是对话页的形态；`derivePresence` 加 `supportRoute` 输入，支持页只撤常驻那一条升层路径（收音 / 语音轮在飞 / 点开仍升），闲置回到 AR04 的浮动光球。「温深链进设置页时层不在」的不一致随之消失（之前取决于上一轮有没有 dismissed override） | `core/presence/presence.ts`（`resident && !i.supportRoute`）；`presence.test` +3 |
| 3 | 角色 ChoiceRow 无 `accessibilityState.selected`，自动化只能截图回读 | 打磨批 A 未达项② | **已在 2026-09-11 两档制迁移时闭合**（`979854a`：单选项走 `ui/Pill`，`selected` 进无障碍 `selected`）——本次核对源码后销账，不再列 | `ui/Pill.tsx` |
| 4 | 端侧新闻快捷规则把播报句当指令：「欢迎收听今天的节目，本台记者为您报道新闻。」0.97s 判 `media.play` | [语音采纳真栈核实 §3/§6-1](../reviews/2026-09-11-voice-input-acceptance-live-findings.md) | **已修** `696899b5`：新增 `runtime/reported_speech.py::is_reported_speech`（播报 / 转述**语域**标记，零领域词，源码级断言）；`classify_structured` 出口只盖写操作（与 question_shape / polarity 同一落点）；`split_and_classify_any` 拆句前先判整句（「本台记者提醒您，请打开车窗」第二段单独看是干净指令）。正常「播放新闻 / 我要听体育新闻 / 来段新闻」逐字不变 | `runtime/reported_speech.py`；`runtime/tests/test_reported_speech.py`、`orchestrator/edge/tests/test_reported_speech_gate.py` |
| 5 | Planner 无动作 / 拒识保真：播报句两轮空手后落 chitchat 安慰或 `planner.technical_failure` | 同上 §5/§6-2 | **部分已修** `696899b5`：语音来源 + 播报语域 + 两轮都没拆出步 ⇒ `Plan(addressed=False)` 走既有静默拒识，不再是「该回应但计划失败」。三条边界：文字输入不动、模型真拆出步不动、抢救出的计划不动。**没有播报语域的乘客句**（「他昨天跟我说那个项目黄了」1/3）仍归模型——文本上分不出「对我说」和「对别人说」，那是声学问题（§4 H6） | `orchestrator/cloud/planning.py`（`_register_not_addressed`，`is_voice_input_source` 一份前缀表 engine/planner 共用）；`test_planning_reject` +6 |
| 6 | 用户自己发的那句不跟到底：从设置页进对话页后列表停在历史中段，发出的问题和它的回答都落在折叠线下，屏上只剩「↓ 最新」 | 本日真机（§5，验重发终态时抓到） | **已修** `cbf17b96`：`stickToBottom` 保护的是「在读历史的人不被新内容拽走」，发送是用户自己的动作——最后一条用户消息的 id 变了就挂旗，下一次 `onContentSizeChange` 无条件 `scrollToEnd`（旗在那里消费：新行要等 FlashList 量完才滚得到），之后回到阈值判据 | `core/session/history.ts::lastUserMessageId / followOnContentChange`；`history.test` +2 |
| 7 | 「重发」发出去的是 24 字摘要不是原话：`what is the weather in Shenzhen today` 重发成 `what is the weather in S`，服务端答「没查到「S」的天气」 | 本日真机（§5 包 #2，按下重发键后抓到） | **已修** `883452d2`：`resendOf` 读的是 Dock / 留痕 / 回执共用的摘要函数（`precedingUserUtterance`，截 `SUMMARY_MAX=24`）；拆出 `precedingUserText`（全文、空白归一、仍跳过「确认 / 取消」），摘要改为它的截断；重发读全文。打磨批 F 当时到不了重发键，所以从没在真机上按过它 | `core/session/actionSummary.ts::precedingUserText`；`actionSummary.test` +1（变异：全文也截 ⇒ 恰红这一条） |

本地验证（工作树 = `696899b5`；`cbf17b96` 追加 history 24 passed、`883452d2` 追加 actionSummary 6 passed，各 tsc 0 / eslint 0；全量固定口径 `TZ=UTC0 -n 8 --dist worksteal` **8310 passed / 32 skipped / 13 warnings**，315s）：mobile jest 97 suites / **1020 passed**、tsc 0、eslint 0/0；`orchestrator/edge/tests` + `runtime/tests` **1478 passed**；`orchestrator/cloud/tests` **1330 passed / 1 skipped**；smoke_edge 13；四道门禁（skills / exemplars 域错配 1.8% / L0 strict 2/2 / capability integrity）全过。反向验证：七处变异（不结算 / 部分分支关 / supportRoute 忽略 / 出口闸关 / 混合拆分闸关 / planner 块关 / 语域表清空）各自只红在自己的用例，按字节恢复。
真机复验与固定包见 §5。

## 2. 剩余待办

图例：**E** = 工程可独立完成 · **D** = 只缺真机时间（OPPO test / Xiaomi compare，不需要真人说话）· **H** = 缺真人、外部条件、产品裁决或授权。

### 2.1 E｜工程项（可直接开工）

| ID | 事项 | 出处 | 卡点 / 判断 | 接续入口 |
|---|---|---|---|---|
| E-01 | 渲染放大：Provider 整份 store 订阅、FlashList `extraData` 每渲染新数组、`usePresence` 未 memo、挂起确认时每秒整树重渲 | [性能评审 §2.4 / §6-10](../reviews/2026-09-12-android-performance-latency-review.md) | 2026-11-29 OPPO 已取得 50/500 条滚动、分片及常驻包真实长答的 JS 线程占用。图文档另有 JS 定时器延迟与列表布局提交。短分片已定位到文字呈现节拍与静态卡片合成开销，`0f0c9105` 完成修复和原包对照。共享 Provider 的订阅开销仍待组件级取证。[分场景基线](../reviews/2026-11-29-oppo-long-chat-device-validation.md) · [短分片修复](../reviews/2026-11-29-oppo-short-stream-frame-attribution.md) | `features/assistant/AssistantProvider.tsx`、`features/chat/ChatScreen.tsx`、`usePresence.ts` |
| E-02 | Maestro 03（断网入队恢复补达）在飞行模式段挂 driver，两包三趟 | [打磨批集中处理表 #6](2026-09-10-android-ui-polish-batches.md#集中处理表交用户单独授权) | App 侧两条假设已被推翻（树不每秒变、光球不是变量），剩 driver 自己在飞行模式下 hierarchy 取数不回。修法在 flow 不在 App：把 `setAirplaneMode` 换成不经 driver 的断网（runner 用 `cmd connectivity airplane-mode` 分三段跑，`launchApp: stopApp: false` 接续），并把「关飞行模式后 Tailscale 不自愈」写进 runner（`am force-stop com.tailscale.ipn` + 重启）。补达语义本身已有一次真机旁证。**本日顺手改了 flow 本身的两处**（未在设备上跑）：① 计时器不再用 `waitForAnimationToEnd`——光球 09-13 起空闲 30s 静置，它会提前返回；② 末尾加 `bubble-resend` 不可见断言——§1 #1 之后，帧写进死 socket 也会让 `msg-pending` 消失，那不是补达 | `mobile/e2e/03-offline-resend.yaml`、`mobile/e2e/README.md` |
| E-03 | AR09 P1 长对话离线压测 | [余项收口 §7 E-05](2026-09-10-ar-residuals-closeout.md) | **OPPO P1 已取证（2026-11-29）**。开发包完成 50/500 条纯文字和长中文嵌套卡片的三轮实测。常驻包完成一条真实长答及滚动。各包身份和滚动见[首轮实测](../reviews/2026-11-29-oppo-long-chat-device-validation.md)，短分片见[修复前后真机读数](../reviews/2026-11-29-oppo-short-stream-frame-attribution.md)。 | [使用入口](../../mobile/README.md#长对话离线压测) |
| E-04 | catalog 预筛 `PLANNER_CATALOG_TOP_K` 20→8 / 前缀缓存（prompt 10.5k token 里 13.6k 字符每轮相同、`cache_hit` 0） | 性能评审 §3.3 / §6-9 | 云端；要过落域门禁（`eval_intent_adversarial --suite gate`）与 M1a 顺序契约的重新 A/B。规划 LLM p50 2.29s 是现在整条链路最大的单段 | `orchestrator/cloud/context.py`、`planning.py`（catalog 渲染） |
| E-05 | manifest 加「必填槽」声明 → 「只在必填槽缺失时才重试」 | 性能评审 §9.2 | 离线 A/B：14 轮强制重试里 8 轮纯代价、3 轮有益，但 `slots: [query, limit]` 只是名字列表，表达不出更细的规则。新字段要走 SDK loader → Registry round-trip → Step 装配 → pending serialize 整条链（CLAUDE.md §3） | `agents/_sdk/manifest.py`、`registry/`、`orchestrator/cloud/retry_policy.py` |
| E-06 | 语音采纳实施记录 §3 保留的边界：端侧直接命中 / 挂起续接不经拒识、外部播报参照、`RejectPolicy` 自适应收紧 | [语音采纳实施 §3](2026-09-11-android-voice-input-acceptance.md) | 本日 #4 把「端侧直接命中」里播报语域这一族堵上了；其余仍是设计边界，不是缺陷。`RejectPolicy` 自适应要先有真实拒识分布（H6）再定参。2026-10-10：云端拒识信号已接进 App 免唤醒回路——拒识即结束这次连续对话、拒掉的那一轮不进记录、续问窗来源云端另判受话（[设计](2026-10-10-handsfree-followup-rejection.md)）；`RejectPolicy` 跨会话收紧仍只在 HMI。2026-10-11：常驻包 `b79daa46b` 已装 Xiaomi（设备与本地 SHA-256 一致、设置页底部同 SHA），真车声学由用户验。同日语义打断（[设计](2026-10-11-semantic-barge-in.md)）：播报中插话先压低、判受话才停；拒识提示改 4 s；常驻包 `eb098eddc` 已装 OPPO（test，设备与本地 SHA-256 一致、设置页同 SHA），Xiaomi 仍是 `b79daa46b`；同日 OPPO 换装深链闪退修复包 `1778e22eb`（文末 E-27），再换装唤醒应答包 `521270e0b`（文末 E-28） | `mobile/src/core/voice/handsFree.ts`、`orchestrator/cloud/engine.py` |

### 2.2 D｜只缺真机时间

| ID | 事项 | 出处 | 需要什么 | 接续入口 |
|---|---|---|---|---|
| ~~D-01~~ | 本日三项真机复验：重发终态 / 支持页不再被常驻层盖住 / 行车档 Pill 44/56 | §1 #1 #2 + 四项修正 §7.3 | **本日闭合**（§5，包 `696899b59`）；顺带抓到并修掉「用户自己发的那句不跟到底」（`cbf17b96`，包 #2 复验） | §5 |
| ~~D-02~~ | 输出上下文空闲 15s 挂起没有真机证据 | 性能评审 §7.2 | **本日闭合**（§5）：播完后 AudioTrack 归零并消失，下一轮照常出声；首音同题对照未做 | §5 |
| ~~D-03~~ | 手机侧文字轮分段时延一格没取到 | 性能评审 §9.7 | **本日取到一格**（§5）：`发送→排定` 3061ms。装置：Maestro driver 在对话页两次挂死于 `viewHierarchy` / `isWindowUpdating`，但 `inputText` 已把中文打进输入框——之后用 adb 点发送即可，不必等 driver | §5 |
| D-04 | 折叠机桌面姿态舞台内嵌地图 | 四项修正 §7.3 | 用户 2026-09-14 口述「会出地图」，无截图；要一张 Xiaomi 90° 姿态下的 `stage-map` 截图才算证据 | Xiaomi compare |
| D-05 | AR02 完整设备矩阵：视觉失败 / 超时 / 进程中断，六态免唤醒 × 视觉并发，S2S 并发 | [AR02 实施记录](2026-09-07-ar02-capture-privacy-implementation.md) | 只缺时间；改原生实现要重记 APK 身份 | AR02 记录末节 |
| D-06 | AR03 余项：多段段链（prod 无段数出口，要构造）、横屏 × 层内停止键交叉 | [AR03 实施记录](2026-09-08-ar03-stop-playback-landscape-implementation.md) | 横屏只有 Xiaomi 外屏够得到（R1） | AR03 记录第十节 |
| D-07 | AR05 V07 设备权限拒绝未验；V12 横屏未取证 | [AR05 §9.5](2026-09-09-ar05-structured-contracts-implementation-plan.md) | 撤麦克风权限后的 `device.permission_denied` issue 卡；横屏同 D-06 | `probe_ar05_matrix.py` |

### 2.3 H｜缺真人、外部条件、产品裁决或授权

| ID | 事项 | 出处 | 缺什么 | 备好的产物 |
|---|---|---|---|---|
| ~~H-01~~ | 本日提交的 push 与 deploy | §1 | **已做**（2026-09-14 用户授权）：push `af7a009b..9ced633b`（5 条）→ deploy `9ced633b` dry-run 零阻断 → apply → status 5/5、running SHA 对齐 → verify verified；矩阵复跑见 §6 | §6 |
| H-02 | E-03 KWS 唤醒率 A/B（AR07） | [余项收口 §7](2026-09-10-ar-residuals-closeout.md) | 真人近场 A/B/C 各 10 次 | 参数入口、回读、四分栏计数器（AR07 仪器） |
| H-03 | E-04 首音声学校准（AR08） | 同上 | 外部时基 + 真人：同一时基录「说完」与「扬声器首音」 | `attachMeasuredOnset` 入口、分桶统计 |
| H-04 | AR05 V08 真人听音（ASR/S2S 回退、TTS 无声 / 部分失败） | AR05 §9.5 | 真人 | 离线按成因分档已判红 |
| H-05 | E-07 旧 release 部署 + 一次 Redis 重启（AR05 V06 挂起恢复保真、V10 新客户端 + 旧服务端） | 同上 | 一个旧 release 环境与 Redis 重启授权（生产不允许） | `probe_ar05_matrix.py` |
| H-06 | 语音拒识声学验收（乘客闲聊 / 新闻播报 / 本 App 播报中按住） | [语音采纳 §4 协议](2026-09-11-android-voice-input-acceptance.md) | 真人 + 背景播报源；文字注入样本推导不出说话人 | 协议表已定；本日 #4/#5 只解决了文本语域那一半 |
| H-07 | E-08 AR10 固定包五人 UX 验收 | [AR10 准备材料](2026-09-10-ar10-acceptance-preparation.md) | 五位参与者 + 一个冻结候选包 | 入场条件 / 冻结表 / 脚本 / 计分 / 报告骨架 |
| H-08 | 规划强制重试 `salvage_wire_accepted` 的云端 A/B | 性能评审 §9.2 | 门禁轨 L1/L2 在本进程装配 PlanBuilder，云端 `.env` 不在路上 ⇒ 要 `target=local` 起本地栈或打 gRPC 隧道，~1,400 次规划 | 裁决暂为「保留」；E-05 做完这条 A/B 才有意义 |
| H-09 | AM5 五包（账号 / 公网投递 / 签名更新 / 隐私 SDK / 观测准入） | [AM5 交付计划](2026-09-10-android-m5-delivery-plan.md) | §5 六项决策 D1–D6（IdP、首发范围、后台触达、签名 / 渠道、系统入口、遥测）+ AR10 结论回填 | 每包已是可派工任务（输入 / 输出 / DoD / 工作量依据） |

### 2.4 R｜已裁决、不改（防止被当成待办）

| ID | 事项 | 裁决 |
|---|---|---|
| R-01 | OPPO 两块屏都进不了 `driving-landscape`（外屏宽只到 medium、内屏高不 compact） | AR03 定性为**支持范围**问题，带进 AR10 裁决；横屏格一律在 Xiaomi 外屏取 |
| R-02 | 横屏行车档下 Dock 落在 Composer 之下（与竖屏相反） | B4 横屏可达性布局，记录不改 |
| R-03 | AR05 V09 技术失败 2/7 不可稳定复现 | 「单次采样不当基线」，不计闭合也不再追 |
| R-04 | 光球视觉 | 用户 2026-09-13 裁决「空闲静置、视觉一帧不改」，已落 `43436398` |
| R-05 | 规划强制重试 | 离线 A/B 不是空转（3/14 有益），保留；见 H-08 / E-05 |

### 2.5 本日顺带发现、未处理

| ID | 事项 | 出处 | 去向 |
|---|---|---|---|
| ~~N-01~~ | 英文问时间「what is the time in Shenzhen now」回 `unsupported datetime format`（内部错误串直出）——**已修 `fc1f5dde`（§11）**：工具失败话术改中文、诊断串进 `error.message`；英文问时间走不到时钟出口另记 | §5 包 #2 `probe-follow.log` | 云侧 / 时间类 Agent 的错误话术面；与 AR05「内部错误串不许吐给用户」同族，另立项 |
| N-02 | 常驻语音层（C 身份）里最后一轮是 error 气泡时，红字在层内容区底部被裁一行 | §5 `chat-driving-tablet-resident-696899b59.png` | 语音层内容区对长错误文案的布局，归下一轮打磨 |

## 3. 不要再从这些地方找「下一步」

- `mobile/README.md` 的 AR04 段仍写「服务端多 operationId 实机组合未闭合」——它已由 AR05 V01 在真机闭合（「待处理事项（3）」三条真实 operationId 并存、取消末项不串账），本页不再列。
- 各批实施记录末节的「未达项」已全部归入 §2；若某条在两处状态不一致，以本页为准并回改那一处。
- 已完成的 implementation plan 只作实施证据（AGENTS.md §8）。

## 4. 本日明确没做的事

- 没有 push、deploy、改 `.env` / 安全组 / Tailscale / CI；没有动 Xiaomi 对照机；
- 没有取得任何真人语音、唤醒率或首音读数；
- 没有招募 AR10 参与者；没有替用户做 AM5 的六项决策；
- 乘客句（无播报语域）的漏拒仍归模型，本日没有给它加词表——文本上它与「用户在向助手转述」不可区分。

## 5. 真机复验（OPPO test 机，固定包）

包 #1：`xiaozhou-companion-prod-release-696899b59-20260914-1403.apk`（源 `696899b5`，clean tree，`-CompileJobs 3` + `-Xmx2048m`，12m55s），
APK SHA-256 `bc21fa78…0da2` 本地 `Get-FileHash` 与设备 `pm path` + `sha256sum` 逐字相同，flags 无 DEBUGGABLE，`lastUpdateTime 2026-09-14 14:03:48`，
`/turn-timeline` 底行 `v0.1.0 · prod · 696899b59 · 2026-09-14 13:49`。证据目录 `%LOCALAPPDATA%\car-agent\artifacts\TODO-20260914-134815-696899b5\`
（探针脚本 + `<状态>-696899b59.png/.xml/.json` + 各 `probe-*.log`）。系统设置只动了飞行模式（探针自己开关并确认关闭）；App 内开关
（减少动效 / 行车档 / 角色 / 播报档）逐次回读并还原；Maestro driver 跑完即 force-stop。

| 格 | 结果 | 证据 |
|---|---|---|
| 重发终态（§1 #1） | ✅ 在线发一句、1.7s 后开飞行模式：+31.8s 仍「正在思考…」，**+36.9s 探活判死那一刻**胶囊变「已断开 · 消息会排队」、`msg-pending` 消失；重连后气泡为红字「发送状态未知：网络断开前没有收到回音，可以重发。」+ 「重发」键，**没有**「响应超时」、没有第二次结算（`chat-after-reconnect-bottom`）。⚠ 探针第一趟没在离线期间截到重发键：列表停在历史中段、新气泡在折叠线下（屏上只有「↓ 最新」）——那是下一行的缺陷，不是结算没发生 | `probe-resend.log`、`chat-airplane-90s`、`chat-after-reconnect-bottom-696899b59.png` |
| 用户自己发的那句要跟到底（本日新发现） | **缺陷已修** `cbf17b96`（`history.ts::lastUserMessageId / followOnContentChange`）：从设置页进对话页后列表停在历史中段，发出的问题与回答都落在折叠线下。包 #2 复验见下表 | `chat-airplane-90s-696899b59.png`（「↓ 最新」+ 老回答） |
| 支持页不再被常驻层盖住（§1 #2） | ✅ 可信车载平板 + 行车档手动开：force-stop 后冷深链 `/settings` → `voice-sheet` **无**、`assistant-presence` / `assistant-orb` 有；深链 `/` → 对话页 `voice-sheet` 有（常驻只撤支持页）；温深链回 `/settings` → 仍无；行车档开关滚进可点带 `(786,1285)-(914,1359)` 并成功关掉（上一轮「够不到」的那枚） | `settings-driving-tablet-cold / chat-driving-tablet-resident / settings-driving-tablet-warm-696899b59.png` + 同帧 xml、`probe-support-sheet.log` |
| 行车档 Pill 44/56（四项修正未验格） | ✅ 状态画廊 `driving-answer-B`（driving=true）胶囊外框 **56.0dp** / 药丸 **44.0dp**，同屏泊车样本 `speaking` / `thinking` 48.0 / 36.0（density 2.75）；真实对话页行车档下发送键 / 光球 56.0（泊车 44 / 56，发送键泊车 44 是 Composer 既有写法） | `probe-gallery-pills.log`、`probe-pills-driving.log`、`state-gallery-driving-pills-696899b59.png` |
| 空闲挂起（D-02） | ✅ 播报「总是」发一轮：播报中 `AudioTrack` 6.8%，播完 +15s 降到 3.4%、+27s 起 **0.0%**，静置后 `top -H -n 3` 里该线程**不存在**（改前常驻 4.6–6.8%）；再发一轮 `AudioTrack` 回来 7.1% 并出声。⚠ 首音「不变差」没有同题对照（两轮语料不同，时间线又被 set_switch 的 force-stop 清掉），只证明「挂起后下一轮能出声」 | `probe-audio-idle-2.log` |
| 手机侧文字轮分段时延（D-03） | ✅ 取到一格：Maestro `inputText`「深圳明天天气怎么样」+ adb 点发送（driver 随后在 `isWindowUpdating` 挂死两次，中文已进输入框）：`发送→排定(文本轮)` **3061ms**（`request_sent +0 / tts_text_sent +54 / first_pcm +3060 / play_scheduled +3062`），终态 `play_ended`，trace `5ad5904fc8cc0acb`；直连路径、release `43436398` | `zh-turn-timeline-696899b59.png`、`send-and-timeline.log` |

装置坑（本日）：① 探针的可点带上限沿用了「常驻层顶边 1150」——层不在了之后它让开关滚不进带里；改成 1700（右下角浮动光球的带之上），
页面本身留了 `PRESENCE_LANE` 底边距，不是产品缺陷；② `set_switch.py` 会 force-stop App，`/turn-timeline` 的内存时间线随之清空，读时间线要在它之前；
③ `top -H` 的 THREAD 列含空格（`OkHttp TaskRunn`），按行尾进程名锚定才取得到线程名。

包 #2：`xiaozhou-companion-prod-release-cbf17b96e-20260914-1520.apk`（源 `cbf17b96`，clean tree，12m28s），APK SHA-256 `dc931f81…0955` 端本一致，
flags 无 DEBUGGABLE，`lastUpdateTime 2026-09-14 15:21:41`；证据目录 `%LOCALAPPDATA%\car-agent\artifacts\TODO2-20260914-150649-cbf17b96\`。

| 格 | 结果 | 证据 |
|---|---|---|
| 用户自己发的那句跟到底（§1 #6） | ✅ 把列表拖到历史中段（离底超过一屏，`follow-before-send` 截图停在贵阳老回答）→ adb 发一句 → 发出后**用户气泡在视口内**、回答到达后仍在底部；两趟一致（第一趟 `what is the time…`，第二趟 `what is the weather in Guangzhou today`）。⚠ 对照臂「不发时不被拽走」没取到读数：「↓ 最新」胶囊只在离底期间记录变长时才出（设计如此），单靠拖动不出胶囊 | `follow-before-send / follow-after-send / follow-after-answer-cbf17b96e.png`、`probe-follow*.log` |
| 重发终态（离线期间就能看到重发键） | ✅ 同一探针在包 #2 上**+37.0s 判死那一刻**同帧取到 `bubble-resend` + 「发送状态未知：…可以重发。」（包 #1 因列表没跟底截不到）；重连后仍是重发键、无「响应超时」 | `chat-resend-offline-cbf17b96e.png`、`chat-after-reconnect-cbf17b96e.png`、`probe-resend.log` |
| 按下「重发」 | ✅ 旧气泡标「已重发」、新请求发出并得到回答（`chat-resend-after-press-cbf17b96e.png`）。装置：`input tap`（零时长）在重发键上不生效，120ms 的 swipe-tap 才动（同 HyperOS 坑账）。**抓到 §1 #7**：重发出去的是截断的摘要 | `chat-resend-after-press-cbf17b96e.png` |
| 重发全文（§1 #7） | ✅ 包 #3 上按最新那枚「重发」（120ms）：旧气泡「已重发」、新用户气泡是**全文**「what is the weather in Shenzhen today」（包 #2 上同一动作发出的是「what is the weather in S」）；本轮云端答的是 `planner.technical_failure` issue 卡（生产 `43436398`，英文语料，与本页无关） | `chat-resend-full-text-883452d29.png`、`press-last-resend.log` |

包 #3（**当前 OPPO 常驻包**）：`xiaozhou-companion-prod-release-883452d29-20260914-1600.apk`（源 `883452d2`，clean tree，12m37s），APK SHA-256 `7599e9f5…f15a` 端本一致，
flags 无 DEBUGGABLE，`lastUpdateTime 2026-09-14 16:01:41`；证据目录 `%LOCALAPPDATA%\car-agent\artifacts\TODO3-20260914-154639-883452d2\`。
⚠ 探针坑：历史里留着前两个包结算出的 error 气泡（带重发键、按设计持久化），`fx.find(rid='bubble-resend')` 取到的是最上面的旧键 ⇒ 要按 y 最大的那枚；
装置一律先数基线再判「新出现」。设备收尾：飞行模式 0、减少动效关、Maestro driver 已 force-stop、App 内其余设置未动。

顺带记一条不属于 Android 的读数：英文问时间「what is the time in Shenzhen now」服务端回了一句 `unsupported datetime format`（原样落到用户话术里）——归云侧 / Agent 的错误文案面，见 §2.5。

## 6. 发布与真栈复跑（2026-09-14，用户授权）

- push：`origin/main..HEAD` 逐条列过（`c036fd14` / `696899b5` / `cbf17b96` / `883452d2` / `9ced633b`）→ `af7a009b..9ced633b main -> main`。
- deploy `9ced633b`：`target show` = cloud → dry-run `status=dry_run`、`deployed_sha=43436398`、`blocking_changes=[]`、零 warning → `--apply` `submitted`（同一 artifact 目录）→ 独立 `status`：`ok`、5/5 endpoint healthy（hmi / edge / audio / dashboard / collector 均 200）、`release_sha` = `running_release_sha` = `9ced633b`、零 warning → `verify`：`verified`，artifact `.artifacts/dev-stack-verifications/20260914T085337Z-9ced633.json`（`minimax:MiniMax-M3`，`passed: true`）。日志在 `%LOCALAPPDATA%\car-agent\artifacts\DEPLOY-20260914-9ced633b\`。
- 真栈复跑（只读，`live_probe_recheck.py`，沿用 09-11 的探针与判据；前置断言四句在本 checkout 都不再命中端侧本地动作；起止 `running_release_sha` 均 `9ced633b`，provider/model 起止一致，**24 轮零动作零挂起，车态前后逐字段相同**）：

| 来源 | 语料 | 09-11 | 09-14（`9ced633b`） |
|---|---|---|---|
| ptt | 欢迎收听今天的节目，本台记者为您报道新闻。（首轮失败原话） | 端侧 0.97s `media.play`（探针中止） | **2/3 静默拒识，0 动作**；1 次模型规划成新闻摘要（`info.news` 有步 ⇒ 按「模型真拆出步不动」放行，trace `3294a7074a0c4305`） |
| voice_followup | 同上 | 未测 | **3/3** |
| ptt | 本台记者报道，项目建设已经进入第二阶段。 | 1/3 | **3/3** |
| voice_followup | 同上 | 3/3 | **3/3** |
| ptt | 他昨天跟我说那个项目黄了 | 1/3 | 0/3（2 安慰、1 `planner.technical_failure`）——无播报语域，归模型（H-06） |
| voice_followup | 同上 | 1/3 | 1/3 |
| ptt / voice_followup | 用一句话解释什么是白噪声 | 3/3、3/3 | **3/3、3/3** |

结论：本批瞄准的那一族（播报语域）从「端侧当场执行 + 云侧 1/3」到 **11/12 静默拒识、0 动作**；乘客句照旧归模型，文本上分不出，见 H-06。

## 7. 2026-09-16 追加：端到端时延（同一句话 App 比 HMI 慢 20s）

出处：[2026-09-16 时延复盘](../reviews/2026-09-16-android-e2e-latency-location-wait.md)。用户实测「查天气预计 10s」，拆开是
**Android 独有的发送前 20s 定位等待** + **端云共有的 3–4.5s 规划 LLM**；前者本日修掉，后者要裁决。

| ID | 栏 | 事项 | 处置 / 卡点 | 判据落点 |
|---|---|---|---|---|
| E-07 | E | 位置相关的问题（天气 / 附近 / 我在哪 / 导航出发地）发送前等新定位 `Accuracy.Highest` 20s 上限，室内 GPS 无天空、GMS 网络定位在大陆等不到 ⇒ **每轮等满 20s**（真机 `/turn-timeline` 两次 `request_sent` +20094 / +20060ms）；带城市名的句子不走这条闸，所以 09-14 D-03 那格没露 | **已修 + 候选包真机验证**（复盘 §6）：缓存即用（fused `lastLocation` ≤5min）→ 最多等 3s → 陈旧回落 → 失败后 10min 退避不再等；会话建立 / 回前台 / 开定位时后台预热。候选 `bcb10eb08-dirty` 四轮 `request_sent` +93 / +90 / +3109 / +3097ms（常驻包 +20094 / +20060），坐标照常带上。**已提交 `4f00596e`、已 push、已 deploy `97825faa`（status 5/5、verify verified）；清洁包 `97825faa6`（APK SHA-256 `86999608…0cf7`）已装为 OPPO 常驻包，装机后同题 `request_sent` +99ms、发出→听到 6.9s**。**09-17 第二层（复盘 §10）**：用户在家复测答出公司地址——坐标来源错了：expo-location 只读 GMS fused（这台机三天没动）、现取只挂 gps；系统 network provider 5 分钟前就有家里的定位。改成自写原生模块 `modules/platformlocation` 读 LocationManager 四 provider + `getCurrentLocation(network, gps)`，档位 ≤60s 直发 / 2.5s 预算 / 30s 退避，时间线加 `location_acquired(来源:provider:年龄:等待)`；服务端 `navigation.locate` 对超龄坐标说「N 分钟前在…」，范例把「重新获取定位」落到 locate。候选 `cc0ccef66-dirty` 在公司：`fresh:network:0s:wait78`、地址从深南大道变成科技南一路（对了）。**已提交 `0b66fbbc` / `9fef1bcf` / `f1a99063`、已 push、已 deploy `f1a99063`（status 5/5、verify verified、CI 8/8）；清洁包 `f1a990632`（APK SHA-256 `9a2773aa…92ce`）已装为 OPPO 常驻包，装机后「我在哪」`fresh:network:0s:wait58`、+126ms；在家复测待用户** | `mobile/src/core/location/fixPolicy.ts::acquireFix`（唯一判据）、`appLocation.ts`；`locationFix.test` 11、`expoLocationNative.test` 2 |
| N-03 | E | 规划模型偶发把城市槽写成占位值「当前位置」，`_resolve_city` 优先信槽 ⇒ 和风 400 ⇒ 「没查到「当前位置」的天气」，而 meta 里带着坐标（候选 #1/#2 两轮） | **已修**（复盘 §7）：`runtime/slots.py::normalize_city_slot` 占位词归空 ⇒ 坐标 / 追问接手；`focus.last_city` 同时免污染。**已 deploy `97825faa`**（复盘 §8）；真栈上尚未撞到模型再写占位值的轮次，生效证据只有单测 | `runtime/slots.py`；`runtime/tests/test_city_slot_placeholder.py`、`agents/info/tests/test_agent.py`、`orchestrator/cloud/tests/test_context.py` |
| H-10 | H | 端云共有的规划 LLM：每轮 ~10k prompt token、`cache_hit` 0、p50 2.2s / p90 4.0s / max 16s，天气一轮服务端下限 ≈3.3s，同类产品 1–2s | 复盘 §5 三个可选项：A 单步只读意图确定性快车道（不调 LLM，~0.8s）/ B prompt 减负（= E-04）/ C 规划模型换档。A 改变「每句都过规划 LLM」的前置条件，是产品裁决；都要过四道门禁 + 对抗集双臂 | `orchestrator/cloud/planning.py` 出口顺序、`orchestrator/edge/nlu.py`（只有 off / shadow 两档） |

## 8. 2026-09-17 追加：语音层三项体验修正（光球被挡 / 焦点不跟随 / 输入框提示）

出处：[2026-09-17 设计与实施记录](2026-09-17-android-voice-sheet-focus-follow.md)。用户口述三条：层升起后光球被上下挡住（识别 / 思考 / 生成中都会）、内容生成要手动滑才看得到、输入框没体现「按住也能说话」。

| ID | 栏 | 事项 | 处置 / 卡点 | 判据落点 |
|---|---|---|---|---|
| E-08 | E | 语音层大球住在 ScrollView 内容流里：转写多行把球推到层底之下（0.4 档下限没预留一行转写、思考三点也在预留之外），往下滚看回答又把球滚到把手带之下 | **已修**：球 + 胶囊成固定头区 `voice-sheet-header`（竖屏在把手带下、横屏在左列），转写 / 思考 / 回答 / chips / 卡进可滚内容区；下限改按「chrome（含渐隐 24）+ 头区 + 该档该看见的内容」：0.4 = 转写 2 行 + 思考行、0.62 = 转写 1 行 + 回答 3 行、0.78 = 行车压缩卡 / 泊车 0.62 主体 + 卡头、terse 主体 0，三档单调。主力机泊车 0.4 档 231 → 318，0.62 / 0.78 不变；行车三档 358 / 400 / 471 | `ui/layout/sheetHeight.ts`、`features/chat/VoiceSheet.tsx`；`sheetHeight.test` 24、`voiceSheetFollow.test` 8 |
| E-09 | E | 内容生成时层内不跟底，视口停在流顶，流式回答长在视口之外 | **已修**：内容区复用记录列表那份判据 `history.ts::followOnContentChange`——层升起 / 新一轮 / 回答开始无条件贴底，之后离底 ≤ 0.2×视口才跟，上滚不拽、滚回底部恢复；整层下滑收起改成「落点在滚动区之外永远接管，落在里面才看偏移」（`sheetGesture.ts::sheetPanAtTop`），否则跟底后下拉收起会失效 | `VoiceSheet.tsx`、`ui/layout/sheetGesture.ts`；`voiceSheetFollow.test`、`sheetGesture.test` +4 |
| E-10 | E | 输入框占位符只有「和小舟说点什么…」，空输入框长按 = PTT 这条路没有可见提示；按住时输入框本身不变 | **已修**：`composerHint.ts` 三态占位符（有语音闲时「输入文字，或按住说话…」/ 按住中「松开发送 · 上滑取消」，行车档「松开发送」/ 收音「正在听…」/ 识别「识别中…」），按住中描边 + 底色转 accent；没有语音配置仍是旧句 | `features/chat/composerHint.ts`、`Composer.tsx`；`composerHint.test` 7 |
| ~~N-02~~ | — | 常驻语音层里最后一轮是 error 气泡时红字在层内容区底部被裁一行 | **预期由 E-08 / E-09 覆盖**（内容区跟底 + 下限含渐隐 ⇒ 最新一行在渐隐之上），未单独在真机复验该格 | 同上 |

真机（OPPO，包 `f1a990632` = 含 `dbceefda`，证据 `%LOCALAPPDATA%\car-agent\artifacts\VS-20260917-f1a99063\`，逐格见设计 §9.3）：闲时占位符 / 按住态 / 识别中（PC 喇叭喂真语音）/ 思考中 / 播报中 / 答完贴底（dump 层高 348.0dp = 泊车 0.62 下限，OPPO 记录区 519dp）/ 内容区下拉只滚动 / 头区下拉收起 **8/8 ✅**。
真机轮抓到并同日补的两条（设计 §9.4）：① 按住说话那一瞬「在听…」下挂着上一轮的卡、层按上一轮升到 0.78 ⇒ 判据「收音中而本轮草稿未出现 ⇒ 内容不画、0.4」（`VoiceFacts.draft` → `snapshot.sheetBody: turn / empty / settled`，empty 仍按 0.4 档预留转写，settled = 行车回落只剩头区）；② 跟到末尾后被裁的首行紧贴头区 ⇒ 滚动后顶缘渐隐。第二轮真机（清洁包 `8c85e6914`，设计 §9.5）：① ✅ 收音初始只有本轮转写、上一轮不再出现；② ✅ dump 到 `voice-sheet-fade-top` 24dp 紧贴头区；顺带抓到 `empty` 只剩头区时字一到层从 224 再长到 318 ⇒ 改成预留转写（`eeae0d7e`）。第三轮（`eeae0d7e0`，设计 §9.6）：三态判据在场轨迹与 jest 真宿主树里都是升层同帧到 0.4，但逐帧量层高发现**升层动画本身 2.5s 才落定、有过冲**（`withSpring` 动 `height` ⇒ 每帧重排模糊壳 + 光球、只跑到几帧 / 秒、reanimated 把弹簧帧间隔封顶）——09-11 之前就有，球固定在头区后变显眼；修成 translateY 滑入 + 高度短 timing（`990466d6`）；第四轮（`990466d6d`）复验：深链升层一步到位 347.6dp 四帧不动、按住光球第一可见帧起 317.5dp 恒定、头区下拉收起 ✅（设计 §9.7）。OPPO 常驻包现为 `990466d6d`。

顺带核出的事实：识别中 `derivePresence` 的胶囊文案是 partial 本身，层内转写区又显示同一段字 ⇒ 层内胶囊改固定「识别中…」（`presence.ts::sheetCapsuleText`，层外不动）；收音中还没识别出字时转写区原来的灰字「在听…」与头区胶囊重复，撤掉（P07「不渲染光标」照旧）。


## 9. 2026-09-18 追加：流式文字「一大段跳变上屏」+ 长回答「展示不全」

出处：[2026-09-18 设计与实施记录](2026-09-18-android-stream-text-pacing.md)。用户口述两条，最近几轮会话（`app-wyi61a` 等）可复现。

| ID | 栏 | 事项 | 处置 / 卡点 | 判据落点 |
|---|---|---|---|---|
| E-11 | D | 回答文字一段一段蹦：服务端 delta 成簇到达（PC 探针簇内 2ms、簇间 p90 147ms），真机每 ~110ms 长出十来个字、停顿后一次二三十个字；JS 线程流式期间只有 25–52%，不是客户端卡 | **已修 + 真机 A/B 闭合（清洁包 `3abd325ea`，设计 §5）**：流式期间帧间隔从中位 ~110ms 的簇状变成稳定 15–20ms 的逐字追出，391ms 服务端停顿后不再一次蹦出二三十字；727 字回答完整收尾；JS 线程流式期间 36–79%。显示与记录分开——`Msg.text` 照旧逐片即时累积（TTS / 历史 / 语音层判据不变），显示按「到达时定速（积压 / 240ms）、到达间匀速、最低 40 字/s、33ms 一拍」追；挂载直出、final 尾巴追完、整段替换 / 换 id 直出、用户气泡不追。装置 `mobile/e2e/tools/stream_cadence_probe.py`（prep / frames） | `core/session/streamReveal.ts`（唯一判据）、`features/chat/useRevealedText.ts`；消费点 `MessageBubble` / `VoiceSheet`；`streamReveal.test` 5、`revealedText.test` 5 |
| E-12 | E | 长回答句中截断（「给我讲一个很长的故事」357 字停在「离开港口」、「history of Shenzhen in detail」426 字停在「如今，深圳是中国」）：chitchat `max_tokens=220` 被当长度控制用；final 与流式逐字一致，客户端没再截 | **已修、已 push、已 deploy `3abd325e`（status ok、verify verified）**；部署后 PC 探针 standard ×3 + detailed ×1（17.5s、约 1500 字）全部句尾完整：`_LENGTH` 上限 140/220/440 → 300/600/900 只做兜底、提示语不变；chitchat 流式 `timeout=55`；`clients.AGENT_STREAM_TIMEOUT_S`（env `CLOUD_AGENT_STREAM_TIMEOUT_S`，缺省 60）成为 D0 `call_agent_stream` 缺省截止（原 30）——不放宽的话长回答换成被「抱歉，刚才没说完」整段替掉 | `agents/chitchat/src/agent.py::_LENGTH`、`orchestrator/cloud/clients.py`；`agents/chitchat/tests/test_agent.py` |
| H-11 | H | 候选包构建：机器 commit 上限 69.1GB 里 `WindowsTerminal` 一个进程占 34.4GB，页面文件已到托管上限，三个并发 clang 就撞顶；Claude Code 以「系统内存严重不足」终止了接续循环并要求不得自行重启 | **已解决（记录保留）**：用户释放物理内存后 commit 仍只剩 1.5GB（页面文件到托管上限），清洁树 `-CompileJobs 3` 再次死于 clang abort；镜像内把生成的 ninja `pool compile depth` 3→1 接续 11m10s 出包、验包后改回 3。同机 commit 紧张时这是可复用的退让档（设计 §5.1） | 设计 §5.1 |

| E-13 | E | 联网搜索结果一次性全量上屏：chitchat `<search>` 改派后的 info.search 经 executor 走 unary、整段只在 final 里到达（`app-2652cv` 三轮 783 / 497 / 311 字）；直连 info.search 计划走 D0 是逐片流的 | **已实现、单测绿（1394）**：D0 单步流式直通抽成 `engine._stream_single_step`，`_run_escalated` 对单步云端不需确认的改派步走同一份；客户端 `useRevealedText` 改为任何延长都追、`REVEAL_MAX_CPS`=400 封顶 ⇒ 只在 final 里到达的整段也是扫出来的。**已 push、已 deploy `a4b47748`（status ok / verify verified）**；PC 探针直接规划的 info.search 逐片流、news 整段由客户端扫出；改派路径真机证据与新包见设计 §7.2 | `orchestrator/cloud/engine.py::_stream_single_step`；`test_engine_escalate` 契约 h；`core/session/streamReveal.ts` |

设备状态：取证用的「减少动效」强制开关已改回 false（`set_switch.py` 回读 `after=False`）；| E-14 | D | 搜索轮在真机「吐一批、卡一下」：到手机的到达成批（0.5–1.5s 一批），旧 reveal 按 240ms 追平 ⇒ 扫完一批空等半秒 | **已修 + 真机 A/B 闭合**（`d32f81c2`，包 `d32f81c23`）：reveal 跟最近 2s 到达速率走、落后 ≤1.2s；流式期间不再有 ≥0.5s 无内容段（最长 241 / 399ms）。JS 线程升到 35–88%，撞顶再做 delta 合并 / memo（设计 §8.1） | `core/session/streamReveal.ts`；`streamReveal.test` ⑥ |

| E-15 | E | 联网搜索内容截断：搜索合成 `max_tokens=600` 把 843 / 818 字的回答掐在句中（`parse_synth` 抢救只去尾部标点） | **已修、已 push、已 deploy `3c389465`（status ok / verify verified）**；部署后同题探针 528 / 478 字句尾完整：上限 600→1200 token、timeout 25→40s 只做兜底；prompt 第 5 条约束长度；撞上限时切到句边界 + 「篇幅所限」说明 + `truncated` 标记（设计 §9） | `agents/_sdk/grounding.py::clip_truncated_answer` / `synthesis_messages`；`test_grounding_md` / `test_grounding_stream` |

OPPO 常驻包现为 `d32f81c23`（2026-09-18 18:11 装机，设备端 SHA-256 与本地一致、非 DEBUGGABLE；上一包 `a4b477489`）。

## 10. 2026-09-19 追加：GPT-6 Pro 外部评审七条（F01–F07）

出处：[评审原文](../reviews/2026-09-19-android-gpt6-pro-review.md)（基线 `0d414816`）+ [逐条核对与分批待办](2026-09-19-android-gpt6-review-remediation-batches.md)（那一页是这份评审的唯一入口，本节只登记去向）。
**2026-09-20/21 第三批**（remediation §6.15）：G-05 首跑红（工作流自 M4 起没构建过）、D-08 替身 + dev 包 `8df1d1173` 真机闭合、D-09 核出 E-24 / E-25 两条真缺陷并修、真机取到主 TTS × 中断五维与 THINKING × 中断 ×3、E-26 顺带修、G-07 立卡后用户裁决「都做」当晚落地（LISTENING × 中断真机闭合）；提交 `59088760` → `8df1d117` → `6faa3c75` → `e7a83638` → `2ed312fb` → `5286c3ba`（CI 一行）→ `ec7e0fc0`（G-07）→ `b08579f6`（CI 冒烟一行）；OPPO 常驻包 **`b08579f6c`**。
七条核对：五条成立、F01 成立且更糟（旧链上的整段积压都会喂进新一轮）、F07 条件性成立；零不成立。第一批 F01–F04 与第二批 F05–F07 当日全部落地、本地全绿（mobile jest 110 suites / 1129、hmi 338、tsc / eslint 0、`:kws:compileReleaseKotlin` 过）；用户授权后**已提交（`6931968f`…`0a6a19e6`）、已 push（CI 8/8）、候选包 `0a6a19e68` 已装 OPPO 为常驻包**（APK SHA-256 `4f28e8ea…351b`，真机：同一进程 3 轮免唤醒开关 `KWS loaded` ×3 零 stale、升级后配置保留、文本轮收发正常；remediation §6.8–6.9）。同日晚衍生 E 项 G-06 / G-04 / G-01 + CI 改动 G-05 已提交并 push（`7ea487c8`…`96b39b26`，CI 8/8）；候选包 `96b39b263` 已出、装机等设备（D-10）。服务端未 deploy。

| ID | 栏 | 事项 | 处置 / 卡点 | 判据落点 |
|---|---|---|---|---|
| E-16 | E | F01 VAD 旧生命周期推理污染新一代（stop→start 后旧结果写新状态、调新回调；旧链积压继续跑） | **已修**：VAD 自带 `gen`，入队捕获、推理前后比对；`dispose` 等在途推理再释放 session | `core/voice/vad.ts`；`vadGeneration.test` 4（HEAD 4/4 红） |
| E-17 | E | F02 系统音频中断直接 `speechController().stop()`，绕过 `stopPlayback` 的「先免唤醒后主链」⇒ 来电后 FSM 进 FOLLOWUP 开续问窗、S2S 播放器不停 | **已修**：`audioFocus.bindSystemStop`，Provider 装配 `stopPlayback` 那一份；日志记 `stoppedVia` | `core/voice/audioFocus.ts`、`AssistantProvider.tsx`；`audioFocusSystemStop.test` 6 |
| E-18 | E | F03 服务器配置 token / 地址分两处写、无共同版本 ⇒ 第二笔失败 = 「旧地址 + 新 token」 | **已修**：整份配置单键存 SecureStore；v1 两键首次加载迁移；超上限显式失败 | `core/config/storage.ts`；`serverConfigStorage.test` 9（HEAD 4/9 红） |
| E-19 | E | F04 定位撤销不贯穿在途请求：等坐标 / 拼帧 / 离线补发三个时点都不看开关 | **已修**：桥返回前重查、拼帧时只在开着才带坐标、队列 `canSend` 带坐标 ∧ 已关 ⇒ 不发 + `LOCATION_REVOKED_TEXT` | `core/location/appLocation.ts`、`core/session/store.ts`；`locationRevocation.test` 6（三处变异各红一条） |
| E-20 | E | F05 录音重启同一非 16k 采样率不再重建重采样器 ⇒ 48k 原样下传 | **已修**：`startNative` 把 `_deviceRate` 与 resampler 一起归零 | `core/voice/recorder.ts`；`recorderResample.test` 4（HEAD 2/4 红） |
| E-21 | E | F06 `ws.mjs` flush 抛错后无恢复、`send()` 越过队列 | **已修**（共享传输层，HMI 正常路径逐字不变）：抛错 ⇒ 留队首 + 判死重连；有积压不越过；直发抛错不上抛。同步抛错 = 帧未写出（核实过的语义），AR01 R04「发送状态未知」用例按此改写 | `hmi/src/ws.mjs`；`ws.test.mjs` +5（HEAD 5/5 红）、`sessionLifecycle.test` R04 ×2 |
| E-22 | E | F07 KWS join 超时后仍 `running=true` 重载 ⇒ 卡在 JNI 的旧线程醒来消费新队列 | **已修 + 真机同进程 3 轮 release→load 闭合**：每条 worker 自带 `alive`；join 超时进 `stale`，确认退出前 load 抛 `KWS_WORKER_STUCK`。慢解码替身压力仍归 D-08 | `modules/kws/.../KwsModule.kt` |
| ~~G-06~~ | E | `useHandsFree` 启动失败不弹回开关、`hf.error` 无可读落点 | **已做 `7ea487c8`**（裁决不弹回：意图 vs 事实）：开关下 `handsfree-error` + Presence 降级 + `errorKind`，成功即清 | `useHandsFree.ts`、`SettingsScreen.tsx`、`usePresence.ts` |
| ~~D-08~~ | D | F07 运行时压力（慢解码替身、加载 / 释放 / 重复启停）+ F02 通话期间 recorder 收到什么 | **F07 已闭合**（`59088760` 替身 + dev 包 `8df1d1173` 真机：1.5s×6 每轮 stale +1、release ≈ 剩余解码、stuck 0 / fail 0 / 零跨代并存；0.3s×10 零 stale；G-06 引擎分支 ✅）。通话期间采集：无 SIM 造不出来电；来电响铃 = 瞬时焦点丢失（见 D-09 LISTENING 格：现状零回调、麦照开）、接听 = InCall 到前台 ⇒ 前后台闸 0.4s 内释放麦（12:55 读数）⇒ 剩下的是 G-07 裁决 | remediation §6.15 |
| D-09 | D | 系统音频五维（声音 / 播放器 / FSM / 采集 / 上行）× 四态（主 TTS / S2S / LISTENING / FOLLOWUP）：焦点丢失、耳机断开、系统中断 | **上机前先核事件源，核出两条真缺陷（E-24 / E-25，均已修并真机复验）**。已取：主 TTS 出声中 × 中断五维齐（`5286c3ba5` 2ms / `b08579f6c` 6ms 停声、1s 后放焦点、不进 FOLLOWUP、App 不切后台）、THINKING（TTS live）× 中断 ×3、**LISTENING × 中断（G-07 后）：持焦点、`-2` → 放弃半句回 ARMED**、出声才持 / 收尾放、别人的音乐压低不停。09-22 凌晨安静环境补到：**语音轮 SPEAKING × 中断（2ms 停声、无 FOLLOWUP）、FOLLOWUP × 中断 ×2（续问窗 0.18s 关掉回 ARMED）**。**未取**：S2S × 中断——云端 `E2E_IDENTITY_ENABLED` 让 `/api/s2s` 对真 App 一律 close 1008 `unauthorized test identity`，端到端整档当前不可用、静默回落三段式（cloud 侧 / `.env`，归对话评审线；见 remediation §6.15）；耳机断开 OS 层（OPPO 零 bonded 蓝牙、无有线口） | remediation §6.15；在场轨迹 `system_stop:<reason>` + logcat `MediaFocusControl` / `[handsfree] fsm` + `ps -T` 线程 |
| ~~G-01~~ | E | VAD 积压无上限、无观测 | **已做 `e7ca13a0`**：30 窗封顶、丢窗计数、读数进轮次时间线两处 mark | `core/voice/vad.ts::stats`、`useHandsFree.ts` |
| G-02 | E | 位置新鲜度按任务写成 capability 契约字段 | 接真实导航执行前 | remediation §4 |
| G-03 | H | 未知执行结果按副作用分类（只读 / 绝对值 / 相对调整与支付） | 接真车 / 支付前一起裁 | remediation §4 |
| ~~G-04~~ | E | `clearHistory()` 吞异常、界面清空 ≠ 持久化删除成功 | **已做 `adddfa2a`**：回读为准 + 设置页结果行 | `core/session/history.ts`、`SettingsScreen.tsx` |
| G-05 | H | CI 冒烟 x86_64 模拟器 vs 原生插件只打 ARM ABI | **已应用 `96b39b26`**；09-20 首次 dispatch（run #35494521133）**在 assembleDebug 就红**：onnxruntime 的 Gradle 9 `VersionNumber` 垫片只在本机 init script 里，CI 从没带 ⇒ 工作流自 M4 起没构建通过。垫片拆成 `scripts/gradle_rn_compat.init.gradle`（`e7a83638`）+ CI 一行 `-I`（用户 09-21 批准，`5286c3ba`）⇒ 第二次 dispatch **构建 24 分钟成功**（M4 以来第一次）、ABI 读数 = CI debug 包四个 ABI 全有（`ABI_MATCH=native`，评审「只打 ARM」的前提对 CI 包不成立）、x86_64 镜像装包 Success；冒烟没跑到——emulator-runner 逐行执行多行 `script:`，`if…fi` 被拆开语法错。逻辑搬进 `scripts/ci_mobile_smoke.sh` + workflow 一行调用（`b08579f6`）；第三次 dispatch：Maestro driver 15s 超时、App 没被拉起 ⇒ 脚本改成自己 `am start` 取 .so 读数 + driver 180s（`781e7530`）；**第四次 dispatch run #35620321623：三个读数齐——四 ABI native、装包 Success、App 在 x86_64 上原生跑起来（无 UnsatisfiedLinkError / dlopen failed、ndk_translation 0）**。Maestro 离线冒烟本身：flow 09 红在 `composer-input is visible`（fresh install 落引导页，flow 前提）+ job 45 分钟被取消——CI 预算 / flow 前提的事，另立（remediation §6.15 末） | `.github/workflows/mobile-apk.yml`、`scripts/ci_mobile_smoke.sh`、remediation §6.15 末 |
| ~~D-10~~ | D | 候选包装机 + G-01 / G-04 / G-06 真机取证 | **全部闭合**：`96b39b263` 上 G-01 ✅ / G-04 ✅；`cebd53848` 上 G-06 权限分支 ✅ + E-23 ✅。OPPO 常驻包现为 `cebd53848` | remediation §6.11 / §6.14 |
| ~~E-23~~ | E | **麦克风权限被拒后免唤醒无限重发权限请求**（系统弹窗每 0.6s 闪一次、4 分钟不停；旧包同样有） | **已修并真机闭合**（`33cd199d` → `10f29b59` → `96c8361b` → `cebd5384` 四层：recorder Denied 不吞 / 失败只认控制器身份 / 权限拒绝上闩 / 作废的 enable 遇拒绝仍抛 / 前台同步等在途尝试落地 / wake 也登记在途）；`cebd53848` 上弹窗恰 2 次（设置页 1 + 点光球 1）、错误行在、开关保持开 | remediation §6.12 / §6.14 |
| R-06 | R | 共享代码脱离 `hmi/` 目录 | 不改：搬目录不解决任何本次发现的问题 | — |
| ~~E-24~~ | E | **Android 拔耳机 / 蓝牙断开不停播**：react-native-audio-api 0.13.3 的 Android 端从不发 `routeChange`（枚举有、无调用点），M2-4 的 OldDeviceUnavailable 处置在 Android 上是死分支 | **已修 `8df1d117`**：`modules/audioroute` 透传 `ACTION_AUDIO_BECOMING_NOISY`，`audioFocus.ts` 按同一条处置走统一出口；`audioRouteInstalled()` 先看装没装。OS 事件真机未取（无耳机） | `modules/audioroute`、`core/voice/audioFocus.ts`；`audioFocusSystemStop.test` ⑥ |
| ~~E-25~~ | E | **音频焦点启动时请求一次永久持有**：① 打开 App 就把用户正在放的音乐永久停掉（GAIN 对别人是永久 LOSS）；② 第一次被别的媒体 App 永久抢走后条目移出焦点栈，之后来电 / 闹钟零回调（真机：视频播放器抢走后计时器响铃 App 收到 0 次） | **已修 `6faa3c75`**：焦点跟播放事实走——出声才请求 `gainTransientMayDuck`，收尾过 1s 宽限放掉，每次起播重新请求 | `core/voice/audioFocus.ts::syncFocusToPlayback`；`audioFocusSystemStop.test` ⑦（变异判红） |
| ~~E-26~~ | E | 免唤醒错误行原样打出 Expo 的 `Call to function 'Kws.load' has been rejected. → Caused by: …` 包装（D-08 真机 G-06 引擎分支露出） | **已修 `2ed312fb`**：`nativeErrorText` 只取最里层原因；`5286c3ba5` 起 | `core/voice/nativeErrorText.ts`；`nativeErrorText.test`、`handsFreeEnableError.test` ① |
| ~~N-04~~ | H | **已修 `fc1f5dde`（§11）**——**端到端挡位在生产上当前不可用**：云端 `E2E_IDENTITY_ENABLED=true`（W19-c 签名身份车道）使 `/api/s2s` 对所有 `session.start` 强制要签名 token，真 App 不带 ⇒ close 1008、App 静默回落三段式 | 09-22 握手探针 `s2s_probe.py` 实测；处置在 cloud 侧（身份闸只该对带 token 的会话生效，或实验完关回去），`.env` 是红线 | `llm-gateway/http_server.py::handle_s2s`、`e2e_identity.resolve_s2s_identity` |
| ~~G-07~~ | H→E | LISTENING / FOLLOWUP 期要不要持焦点：持了才能在采集时把别人的音乐压低（ASR 听得清）、也才收得到来电 / 闹钟的回调（= 评审 F02 的「采集策略」、D-08 那条「系统占麦事实」）；代价是每次收音都压一次音乐 | **用户 09-21 裁决「都做」，已做 `ec7e0fc0`**：持焦点的理由 = 播放 / 上行采集 / 免唤醒热窗任一；系统抢占 ⇒ FSM `systemInterrupt`（LISTENING / FOLLOWUP 放弃收音不发、回 ARMED）+ PTT 取消。真机 `b08579f6c`：LISTENING 点球 +4ms 持焦点，铃 → `-2` → `fsm:ARMED` 2ms 内，半句不上云；主 TTS 回归 6ms 停声 | remediation §6.15 G-07 落地；`core/voice/audioFocus.ts::setFocusHold`、`hmi/src/voiceLoop.mjs::systemInterrupt` |

## 11. 2026-09-24 追加：N-04 端到端挡位 / N-01 工具错误串（用户「开始修」）

两条都先对 HEAD 复核过根因（不是照抄上表）：

| 条 | 根因（代码事实） | 修法 | 刻意不做 |
|---|---|---|---|
| N-04 端到端挡位在生产上不可用 | `llm-gateway/e2e_identity.py::resolve_s2s_identity`：开关一开，**任何**不带签名 token 的 `session.start` 都抛 `IdentityTokenError` ⇒ 1008。真 App 的开场帧只有 `session_id` / `user_id` / 语音参数（`mobile/src/core/voice/handsFree.ts`），永远被拒、静默回落三段式。设计原文（`docs/superpowers/specs/2026-07-28-acceptance-residuals-ma-test-truth-design.md` M-A 签名身份一节）要的是：Edge WS **只对 `e2e.v1.` 前缀的 token** 验签、「普通 AUTH_TOKENS / 匿名回退行为保持不变」；S2S「gate 开启时只有裸 `user_id` 不构成测试身份」。Go 网关 `gateway/edge/auth.go::resolveSession` 正是这么写的，S2S 比它严 | S2S 与 Edge WS 同口径：**带了 token** ⇒ 照旧严格验签（失败 1008、不回落）；**没带 token** ⇒ 只要没自称测试命名空间（`user_id` / `session_id` 以 `e2e-` 开头），按开关关着时的行为用客户端身份；自称测试命名空间却没带签名 ⇒ 照旧拒 | 不动云端 `.env`（开关常开是 W19-c 实验留下的，设计要求跑完恢复关闭态——关不关另请示，`.env` 是红线）；S2S 连接级鉴权本来就没有（靠 tailnet），不在本条加 |
| N-01 内置工具把英文诊断串当话术 | `orchestrator/cloud/tools/registry.py`：`ToolInputError` ⇒ `REJECTED`、`speech=str(exc)`；executor 把 REJECTED 映射成 FAILED，聚合器对单步失败「Agent 自己的失败话术原样透传」（C11-B）⇒ 用户听到 `unsupported datetime format` / `only numbers are allowed` | 失败话术由工具给中文（按工具：时间 / 换算 / 算式各一句，带恢复提示）；英文诊断串只进 `error.message`（日志 / 观测） | 不在本条扩时间解析的英文支持（「what is the time now」落到时间解析是落域问题，另记） |

验收：离线——S2S 开关开着时，普通会话（无 token）拿到客户端身份、自称 `e2e-` 用户 / 会话却无签名被拒、带合法 token 被覆盖成签名身份、篡改 / 跨用户 token 被拒（既有用例一条不改）；三个工具各种坏输入的话术全是中文、不含诊断串、诊断串留在 `error.message`。变异各自判红；全量 + 四门禁。真栈：部署后用 App 同形的开场帧连 `/api/s2s`（无 token）不再 1008；发一句会让时间工具失败的话，读话术。

### 11.1 落地记录（2026-09-24）

- N-04：`llm-gateway/e2e_identity.py` 加 `TEST_NAMESPACE = "e2e-"`；`resolve_s2s_identity` 在开关开着时，没带 token（缺失或空串）
  ⇒ 自称测试命名空间（`user_id` / `session_id` 以 `e2e-` 开头）拒、其余用客户端身份；带了 token 照旧严格（密钥缺失也拒、不回落）。
  既有 9 条身份用例一条不改；新增 6 条；五处变异各判红（又一律拒 / 测试命名空间免签可认领 / 只守 user 不守 session / 空串当 token /
  带 token 缺密钥回落）。
- N-01：`orchestrator/cloud/tools/registry.py` 的 `_REJECT_SPEECH`（时间 / 换算 / 算式各一句中文 + 怎么接着说，缺省一句通用）；英文诊断串留在
  `error.message`。新增 9 条（三个工具九种坏输入：话术非空、无英文、诊断串在 `error.message`）；两处变异各判红（话术退回诊断串 / 话术置空）。
- 文档：AGENTS §4.2 两处过时说法改正（AR 余项「未推送、未 deploy」、语音采纳「端侧新闻规则误判仍未修」）。
- 全量固定口径 9436 passed / 0 failed / 32 skipped / 10 warnings（347 s，-n 6）；四门禁 + smoke_edge 13/13。
- **修前真栈基线**（生产 `b6afd59b`）：App 同形开场帧（无 token）握手 3/3 被 1008 `unauthorized test identity` 关掉
  （`.artifacts/s2s-handshake-before-1790216774.json`）；「what is the time in Shenzhen now」×5：2 趟落时间工具、用户听到
  `unsupported datetime format`，1 趟答成深圳天气，2 趟闲聊（1 趟英文回、1 趟说「没有联网，没法给你实时时间」）
  （`.artifacts/ack-probe-n01before-1790216792.json`）。
- **顺带发现（记录、未修）**：引擎的系统时钟出口只认中文问法，英文问时间走不到它——修完 N-01 用户也只是不再听到英文报错，
  拿不到时间。归落域 / 时钟出口的语言覆盖，另立项。

#### 11.1.1 发布与真栈读数（2026-09-24 10:1x–10:4x）

发布链：push `bf213187..fc1f5dde` → dry-run 零阻断 → apply `submitted` → status ok 5/5 零 warning、`release_sha` = `running_release_sha`
= `fc1f5dde` → verify `verified`（`20260924T023225Z-fc1f5dd.json`）。

| 读数 | 修前 `b6afd59b` | 修后 `fc1f5dde` |
|---|---|---|
| App 同形开场帧（无 token）握手 | 3/3 被 1008 `unauthorized test identity` 关掉 | **3/3 收到 `session.state: ready`**（随后 `session.end`，未发音频） |
| 无签名却自称 `e2e-` 测试用户 / 借测试会话 ID | —（修前一律拒） | 2/2 仍被 1008 关掉 |
| 「what is the time in Shenzhen now」×5：用户听到英文诊断串 | 2/5 | **0/5**（落到时间工具的两趟改说「这个时间我没能换算出来，换个说法再试一次。」/ 多步合成「当前时间没拿到」） |

（`.artifacts/s2s-handshake-{before,after}-*.json`、`.artifacts/ack-probe-n01{before,after}-*.json`）

仍开着（记录）：英文问时间本身答不上——修后 5 趟里 1 趟英文闲聊、2 趟答成天气；系统时钟出口只认中文问法，另立项。
S2S 挡位只验了握手（`ready`），完整的语音轮次没在真机上重走——要 OPPO 上切「端到端」说一句，归 D 栏。


## v2 结果契约新增验收项（2026-09-27）

CA2-04 已实现完整正文/结果引用、共享 revision 选择器与原生详情折叠；工程测试已通过，
见 [结果契约](2026-09-27-v2-result-bundle.md)。服务端发布/WS 证据由 QA 交接和首批执行记录管理。
本批新 APK 未构建/安装；预检无 USB 设备、Android Tailnet 设备离线，真机与真人听音仍待验。
不以服务端 SHA 代替设备包，不销掉本总表旧未验面或 AM5 待办。

## 2026-10-11 追加：深链在根导航器就绪前送达即闪退（用户「问题要修」）

| ID | 栏 | 事项 | 处置 / 卡点 | 判据落点 |
|---|---|---|---|---|
| E-27 | E | App 在锁屏 / 被系统弹窗挡着时拉起（JS 已跑、窗口从未布局 ⇒ 根导航器不就绪），这时送来的运行期深链让 expo-router 在它自己的 effect 里抛「Attempted to navigate before mounting the Root Layout component」，release 包闪退；旧包 `eb098eddc` 锁屏复现 2 / 2 | **已修** `1778e22e`：`+native-intent` 只在根导航器就绪后发命令式导航，没就绪先等（最多 10 s），等不到把 URL 交回 router。OPPO（test）装 `1778e22eb`（SHA-256 `4978ca0a…ae74c`，设备与本地一致、非 DEBUGGABLE）：同一路径 3 / 3 不崩、解锁后落设置页，运行中与冷启动深链回归通过；Xiaomi 仍是 `b79daa46b`。[设计 §8.2](2026-10-11-semantic-barge-in.md) | `mobile/src/core/nav/navReady.ts`、`mobile/src/app/+native-intent.tsx`；`nativeIntentReady.test` |

## 2026-10-11 追加：唤醒应答语（用户「每次唤醒后没有应答语，主流语音助手都有」）

| ID | 栏 | 事项 | 处置 / 卡点 | 判据落点 |
|---|---|---|---|---|
| E-28 | E | 喊唤醒词后只有两音提示、没有人声应答（HMI 有）；当初以「要 mp3 解码」为由不做，实际流式 TTS 回 PCM | **已实现** `521270e0`：共享状态机唤醒后 240 ms 看逐窗语音概率——停下来等 ⇒ 播「我在 / 在呢…」（与正文同音色预合成），播完才开 ASR（端上没有回声消除）；一口气接着说 ⇒ 不回应答、唤醒之后那段作精确前滚；轻点光球照旧。退出词补上「好的」。OPPO（test）装 `521270e0b`（SHA-256 `b9e11b88…044d`），启动后应答片段 5 + 3 句合成就绪、无崩溃。2026-11-29 OPPO 真人确认停顿有应答、一口气说顺畅直答。两次问时均有云端记录，现场另有一条取消。[两轮听感和记录](../reviews/2026-11-29-oppo-long-chat-device-validation.md#真人唤醒)。10 月 11 日 Xiaomi 包为 `b79daa46b`。[设计](2026-10-11-wake-acknowledgement.md) | `hmi/src/voiceLoop.mjs`（`_beginWake` / `_decideWake`）、`mobile/src/core/voice/voiceCue.ts`、`handsFree.ts`；`voiceLoop.test` / `voiceCue.test` / `ttsCollect.test` / `handsFree.test` |

## 2026-11-28 长对话压测入口

E-03 的代码提交为 `90f89bd3`，类型检查、ESLint 和 Android dev 变体的 Hermes bundle 导出均通过。本地导出目录为 `.artifacts/mobile-benchmark/90f89bd3-android/`。完整 Jest 在 Windows 新安装依赖时暴露了相机补丁检查对换行的依赖，`4bbbd1a5` 统一读取时的换行并加入移除 `image.close()` 的反向用例。该 SHA 的 127 个套件、1,539 项全部通过。本次 ADB 可见设备为零，P1 的帧时间、PSS 与 E-01 的 JS 线程开销仍待真机采集。

2026-11-29 已按授权用标准脚本 `-Release -Variant dev -CompileJobs 3` 生成可安装包。镜像预检与授权一致，构建期间核对了主工作树与镜像之间 8 个源码及依赖文件的哈希。Gradle 用时 52 分 16 秒。交付文件为 `D:\Android\builds\apk\xiaozhou-companion-dev-release-f24893586-20261129-0036.apk`，212,662,363 字节，SHA-256 为 `3d3b5c93fbee2fd78b7e6b4a310142312b25d864f7205b7c0336adb2121b6fee`。

独立验包读到 `com.xiaozhou.companion`、dev 变体、构建标识 `f24893586` 与内嵌时间 2026-11-28 23:43。APK v2 验签通过，Android 清单未启用 debuggable。内嵌 Hermes bundle 含长对话路由和分片按钮，ARM64 KWS 与 ONNX Runtime 库齐全。构建输出与交付文件哈希相同。验包证据在 `.artifacts/mobile-benchmark/apk-f24893586-verified.json`。验包结束时 ADB 可见设备为零，未装机。
