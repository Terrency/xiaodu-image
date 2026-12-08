# XDH-01-A1 路线 B 实施状态报告

> 更新：2026-12-07
> 目标：在这台音箱上跑一个 ARM 客户端，对接 LLM / 小智服务端，用原厂麦克风和喇叭对话。
> 当前阶段：能力探测完成 ✅、交叉编译工具链打通 ✅、"拿持久 shell" 遇到一个技术上需要决策的障碍。

---

## 一、已完成的准备工作（两张关键底牌已经到手）

### 1. 设备端能力探测（全部通过）

在 emergency shell 里只读实测（`capability_probe.py`，日志 `capability_probe.log`）：

| 能力 | 实测 | 判定 |
|---|---|---|
| 麦克风录音 | `tinycap`，输入源 PDMIN，8k/16k/32k/48k | ✅ |
| 喇叭播放 | `aplay`，声卡 AML-AXGSOUND，/dev/snd 播放节点齐全 | ✅ |
| UBI 工具 | ubiattach/ubimkvol/ubiupdatevol/ubiformat 全在 | ✅ |
| 交叉编译目标 | 用户态 ELF=32位 ARM(armhf)，glibc 2.23 | ✅ 明确 |
| 内存/存储 | 99MB 可用内存，opt 54MB + data 20MB | ✅ |
| WiFi | wpa_supplicant/wpa_cli/udhcpc 齐全（固件待正常系统确认） | ✅ |

**结论：路线 B 设备端三要素（麦克风 / 喇叭 / 网络栈）全部具备。**

### 2. 交叉编译工具链（已打通并实测）

- 已装 Go 1.23.5 到 `toolchain/go/`
- `GOOS=linux GOARCH=arm GOARM=7` 成功编出 armhf 静态二进制
- 验证产物 ELF：class=1(32bit)、machine=40(ARM)，与设备 `ld-linux-armhf.so.3` 完全匹配
- **结论：能编出这台音箱可执行的程序，Go 静态链接不依赖设备库，扔进 /opt 即可运行。**

---

## 二、当前障碍：拿"正常开机后的持久 shell"

### 为什么必须要这一步

现在拿到的是 **emergency shell**（短接 NAND 让 system0 的 UBIFS 读坏、drop 下来的），它的 rootfs 是**只读**的（`/etc` 报 `Invalid argument`，`/tmp`、`/opt` 都只读），**没有网卡**。要跑客户端，必须换成正常启动的系统环境。

### 原文作者（retro98boy）的做法

官方系统开机时串口登录要 `rid`（rlogin），作者通过改 system 分区的 `/etc/inittab` 让 ttyS0 直接进 `/bin/sh`：

```
#ttyS0::respawn:/usr/bin/rlogin          ← 注释掉（需要 rid）
ttyS0::respawn:-/bin/sh                  ← 启用（直接 root shell）
```

### 我们卡在哪一步（技术事实，非能力问题）

| 事实 | 影响 |
|---|---|
| 正常启动优先 **system1(mtd5)**（原文证实双分区优先 boot1/system1） | 要改的是 system1 的 inittab |
| system1 的 rootfs 是 **UBI static（只读固化卷）** | 挂载恒为 ro，无法直接写文件 |
| inittab 在 UBIFS 里是**压缩存储**（明文搜不到 `rlogin`） | 无法直接 patch 字节 |
| `ubiupdatevol` 可整体重写 static 卷，但需要 **UBIFS 镜像** | 而 mkfs.ubifs 生成镜像需要工具 |
| Windows 本机**无 mkfs.ubifs / WSL 被安全策略挡 / 无 Docker** | 无法在 PC 端生成 UBIFS 镜像 |

一句话：**改 inittab 本身不难，难在没有 mkfs.ubifs 来生成可写回的 UBIFS 镜像。**

---

## 三、四条可行路径（需要你拍板）

### 路径 1：U-Boot 环境变量注入 `init=/bin/sh`（推荐，最干净）

- 重启设备，短接停在 U-Boot cmd（用已验证的 `monitor_stream.py` + 短接技巧）
- `setenv bootargs ... init=/bin/sh`，`saveenv` 持久化
- 内核启动直接用 /bin/sh 作为 init → 绕过 rlogin，且系统正常初始化（有网卡）
- 优点：不碰任何 UBIFS 分区、零数据风险、可随时改回
- 风险：①需要你物理短接配合；②之前一次 saveenv 失败是那次 NAND 坏了，需挑 NAND 可用的周期；③`init=/bin/sh` 会跳过 rcS 脚本，网卡可能需要手动起（可在 shell 里 `udhcpc`/`wpa_supplicant` 补上）
- 依赖：**你的物理操作**（短接镊子）

### 路径 2：PC 端搭 mkfs.ubifs，走标准 UBIFS 重打包

- 下载 mtd-utils 源码（已下到 `toolchain/mtd-utils.tar.gz`）或 Debian .deb 提取 mkfs.ubifs
- 但 Windows 编译需要 zlib/lzo 开发库，或用 WSL（被安全策略挡，需你放行）
- 流程：解包 system1.img → 改 inittab → mkfs.ubifs 重打包 → ubiupdatevol 写回
- 优点：最标准、改完就是持久的官方 shell（含 rcS 网卡）
- 风险：工具链搭建繁琐；重打包需保证 PEB/LEB 参数完全一致（PEB=128K, LEB=126976, min_io=2048）
- 依赖：放行 WSL 或接受 Windows 交叉编译方案

### 路径 3：ADB 调试通道（零改机，但存疑）

- 对音箱说"打开技能开发助手"→ 开 adb → 开发者平台配 SN + 替换 adbkey → `adb shell`
- 优点：完全不动固件、不拆机
- 风险：这是 2018 年机型，无屏版是否支持 ADB 存疑；需百度开发者平台账号
- 依赖：你的百度账号 + 实测

### 路径 4：DuerOS 技能转发（路线 A，绕过 shell 需求）

- 根本不拿 shell，用 DuerOS 自定义技能把识别文本 POST 到你的 LLM 服务，原厂 TTS 播报
- 优点：零风险、10 分钟可验证
- 缺点：触发式交互、依赖百度云、体验不如路线 B
- 依赖：建技能 + 一个公网 HTTPS 服务

---

## 四、我的建议

**先验证路径 3（ADB，零成本零风险，10 分钟）** —— 如果成立，直接省掉所有底层改造。

若不成立，**走路径 1（U-Boot init=/bin/sh）** —— 配合你短接，我准备好完整命令序列，挑 NAND 可用的周期写入。这条路最干净，且交叉编译工具链已就绪，拿到 shell 后立刻能推进客户端。

路径 2 作为路径 1 反复失败后的兜底（需要你放行 WSL）。

---

## 五、下一步无论选哪条，都已就绪的东西

- ✅ Go 交叉编译工具链（`toolchain/go/`，可直接编 armhf 客户端）
- ✅ 6 个分区完整固件备份（`backup/`，全部 MD5 校验通过，任何操作可回退）
- ✅ 设备能力探测结论（麦克风/喇叭/UBI 工具全可用）
- ✅ 所有探测/导出工具（`xdh01a1_flash_tool/`）

---

## 六、2026-12-08 更新：切换到 grok-voice 全模态方案

### 关键决策：从"分离式 STT+LLM+TTS"改为"全模态单请求"
- 原方案客户端走 Whisper STT → Chat → TTS 三段，需要三个 OpenAI 兼容接口。
- 实测两个服务都不提供 STT/TTS，三段链路走不通。
- 用户改用 **grok-voice-latest**（xAI speech-to-speech 全模态模型），
  经 omnirouter.vip 网关包装为标准 OpenAI Chat Completions（audio in/out），
  **一条请求完成"语音识别 + LLM 思考 + 语音合成"**，不再需要独立 STT/TTS。

### API 端点状态
| 端点 | key | 状态 |
|---|---|---|
| your-server-ip:3000 + qwen3-coder-30b | sk-jpMec... | Chat 可用，无 STT/TTS（已弃用） |
| omnirouter.vip + grok-voice-latest | sk-IKeow... | 模型已上线(/v1/models 可见)，但上游账号池空，报 503/400 "暂无可用账号" |

- 2026-12-08 00:37 重试：模型通道已开通，但 `no available chat account / 暂无可用账号`，
  属服务端账号池问题，需用户在 omnirouter.vip 后台修复（加账号/充值/启用渠道）。

### 已完成（离线准备，2026-12-08 00:42）
- ✅ 客户端改造为全模态版 `llm_client v2.0-omni`（`llm_client/main.go`）
  - 请求体遵循 OpenAI audio 规范：`messages[].content=[{type:input_audio,...}]` + `modalities:[text,audio]` + `audio:{voice,format:wav}`
  - 响应解析 `choices[0].message.audio.data`（base64）→ 补 WAV 头 → tinyplay 播放
  - 新增 `-text "..."` 纯文本调试模式（账号恢复后先验证链路，不依赖录音）
  - 新增 `-no-audio` 只打印不播放；WAV 头自动补全（支持 24kHz PCM16 raw）
- ✅ 配置模板更新：`llm_client/llm_client.json`（新 key/base_url/model/voice=alloy→eve）
- ✅ armhf 交叉编译通过：ELF 32bit ARM, gzip 后 2.2MB
- ✅ WiFi 一键连接验证脚本：`xdh01a1_flash_tool/wifi_connect_verify.py`
  - 自动写 WiFi 配置（SSID/密码由 --ssid/--psk 参数或环境变量提供）→ 扫描信号 → 启动 wpa_supplicant → DHCP → ping 验证

### 当前阻塞（需用户处理）
1. **服务端**：omnirouter.vip 的 grok-voice-latest 上游账号池空（暂无可用账号）。
2. **硬件**：USB 串口 COM3 从系统消失（当前仅 COM1，且非音箱），设备掉线/串口线脱落。
   - 影响：无法登录 rlogin shell，无法把新二进制/配置传到设备。
   - 恢复后：用 `serial_send3.py` 传二进制、`send_textfile.py` 传配置。
3. **天线**：WiFi 天线未接，之前 -99 dBm 无法连接（已解释，非配置问题）。

### 恢复后的执行顺序（备好，随时可执行）
```
# ① 传新二进制（约 360 块，需几分钟）
cd xdh01a1_flash_tool
MSYS_NO_PATHCONV=1 python serial_send3.py --port COM3 --local ../llm_client/llm_client --remote /opt/llm_client

# ② 传新配置
MSYS_NO_PATHCONV=1 python send_textfile.py --port COM3 --local ../llm_client/llm_client.json --remote /opt/etc/llm_client.json

# ③ 设备端验证二进制
python rlogin_shell.py --port COM3 --cmd "/opt/llm_client -v" --cmd "/opt/llm_client -c /opt/etc/llm_client.json -text '你好' -no-audio"

# ④ 接好天线后连 WiFi
python wifi_connect_verify.py --port COM3

# ⑤ 真实语音对话测试
python rlogin_shell.py --port COM3 --cmd "/opt/llm_client -c /opt/etc/llm_client.json"
```

---

## 七、2026-12-08 最终成果（完成）

### 已完成并实测通过
| 项目 | 状态 | 证据 |
|---|---|---|
| WiFi 联网 | ✅ | 天线接好 -53 dBm，IP 192.168.18.33，ping 10ms |
| 新客户端 v2.1-split 传输 | ✅ | 357 块，MD5 `7599ae4a...79138f` 校验通过 |
| TLS 证书问题 | ✅ | 传 ISRG Root X1 到 /opt/certs/ca.pem，`SSL_CERT_FILE` 环境变量 |
| 文本 LLM + TTS 全链路 | ✅ | 多次静默验证，助手正常中文回复，WAV 383KB/122KB |
| 守护进程 | ✅ | trigger 文件触发 → LLM → TTS → 结果写 /tmp/llm_answer |
| optinit 自启 | ✅ | setsid 启动 daemon，PID 文件防重复，执行验证通过 |
| **状态灯常亮** | ✅ | kill -STOP 冻结 hardware 服务 + PWM 三通道常亮，稳定不闪 |

### 状态灯控制方法（关键）
- 灯由 `/sys/class/led_pwm/pwm{1,2,3}_{enable,duty}` 控制（RGB 三通道）
- 闪烁根源：`/usr/bin/hardware` 服务周期性改 duty/enable；kill 会被 init respawn
- 正解：`kill -STOP <hardware_pid>` 冻结（不退出→不 respawn），再写 PWM 常亮
  - `duty=40000`（约61%），三通道同值→白光；`enable=1`
  - 已固化到 `optinit` 和 `light_steady.sh`，开机自动执行

### 夜间静默约束（用户要求）
- 验证全程用 `-no-audio`：只生成 WAV 文件，**不播放**，不扰民
- 守护脚本 `NOAUDIO="-no-audio"` 默认静默；白天要播放注释掉该行即可
- 语音输出实测留到白天

### 当前可用交互方式（文本输入，无需 STT）
```sh
# 方式1：直接触发守护进程
echo "你好" > /tmp/llm_trigger
cat /tmp/llm_answer        # 几秒后读取回复

# 方式2：命令行单次
SSL_CERT_FILE=/opt/certs/ca.pem /opt/llm_client -c /opt/etc/llm_client.json -text "你好" -no-audio
```

### 待办（非阻塞）
- 白天做语音输出实测（去掉 -no-audio，tinyplay 播放 WAV）
- 全模态 `-omni` / STT：待 omnirouter.vip 账号池恢复
- 若要语音输入：需另配 STT 或等全模态账号

---

## 八、2026-12-08 06:55 探测：grok-voice-think-fast

用户要求尝试 `grok-voice-think-fast`。模型列表中确认存在两个版本：
`grok-voice-think-fast-1.0`、`grok-voice-think-fast-2.0`（均支持 openai / openai-response 端点）。

### 探测结果（全部失败，账号池问题）
| 模型 | 端点 | 结果 |
|---|---|---|
| grok-voice-think-fast-1.0 | /v1/chat/completions | ❌ [404102] no available chat account / [502203] 暂无可用账号 |
| grok-voice-think-fast-2.0 | /v1/chat/completions | ❌ 同上（重试 x3 均失败） |
| grok-voice-think-fast-2.0 | /v1/responses | ❌ 同上（responses_failed） |
| grok-voice-think-fast-2.0 | /v1/audio/transcriptions | ❌ [502203] 暂无可用账号 (502) |
| grok-voice-latest（对照） | chat / responses / STT | ❌ 同上 |

### 对照（证明 key 与调用方式正常）
| 模型 | 端点 | 结果 |
|---|---|---|
| grok-4.7-cli | /v1/chat/completions | ✅ 200，正常中文回复 |
| grok-tts | /v1/audio/speech (wav) | ✅ 200，45KB WAV (RIFF...WAVE) |

### 结论
`grok-voice-think-fast` 系列与 `grok-voice-latest` 同属全模态 voice 模型，**模型已上线但上游账号池为空**，
Chat / Responses / STT 全端点返回"暂无可用账号"。文本模型与 TTS 正常，说明 key 鉴权与调用格式无误，
问题纯在服务端账号池分配。我方无法绕过，需用户在 omnirouter.vip 后台为该 voice 模型绑定可用上游账号。

---

## 九、2026-12-08 09:55 更新：旧端点补齐 STT/TTS，恢复三阶段语音链路

### 服务端模型更新（http://your-server-ip:3000/）
用户告知旧端点模型已更新。拉取 `/v1/models` 确认现有 4 个模型：

| 模型 | 能力 | 实测 |
|---|---|---|
| qwen3-coder-30b | 文本 LLM | ✅ 200，正常中文对话 |
| whisper-1 | STT 语音识别 | ✅ 200，返回 {"text":...} |
| tts-1 | TTS 标准音质 | ✅ 200，129644 字节 WAV |
| tts-1-hd | TTS 高清音质 | ✅ 200，129644 字节 WAV |

### 关键验证：TTS -> Whisper 闭环
- TTS 生成原文：`你好，语音合成测试`
- Whisper 识别结果：`你好,语音合成测试。`
- 内容完全一致（仅标点差异），证明 STT/TTS 均真实可用，不是空通道。
- TTS 输出参数：单声道 / 24000Hz / 16bit PCM WAV，设备 tinyplay 可直接播放。
- 注意：上传音频文件必须带 `.wav` 扩展名，否则网关报 `unsupported audio format`。

### 客户端改造（v2.2-voice）
在 v2.1-split 基础上新增三阶段语音模式：
- 新增 `-voice`：tinycap 录音 -> Whisper STT -> Chat -> TTS -> tinyplay
- 新增 `stt_model` 配置字段（whisper-1）
- 保留 `-text` / `-omni` / `-loop` / `-no-audio`
- 默认配置切到新服务：base_url=http://your-server-ip:3000/v1
  - chat_model=qwen3-coder-30b，tts_model=tts-1，tts_voice=alloy
- armhf 交叉编译通过（5439640 字节，gzip 2.2MB）

### 部署状态
- ✅ 设备旧版已备份：/opt/llm_client.v2.1、/opt/etc/llm_client.json.v2.1
- ✅ 新配置已传输（MD5 43e9ffff...，526 字节）
-   新二进制串口传输中（后台任务）
-   待传输完成后：静默验证 `-text -no-audio` 与 `-voice -no-audio`
-   静默约束继续生效：验证不播放声音

### 守护脚本升级（待传输）
- `llm_daemon.sh` 新增语音触发：`touch /tmp/llm_voice_trigger` 后录音 5 秒，走 Whisper -> Chat -> TTS
- 文本触发 `/tmp/llm_trigger` 保持兼容
- `start_llm.sh` 修正 daemon 路径为 `/opt/etc/llm_daemon.sh`，改用 setsid 启动
- `start_llm.sh once` 改为 `-voice -no-audio`，便于静默调试
- 三个 shell 脚本均通过 `sh -n` 语法检查

### 语音全流程验证中发现的 bug（2026-12-08 10:25）
- 首轮语音验证：客户端卡在录音阶段，in.wav 增长到 2.6MB 不停。
- 根因：tinycap 限时参数是小写 `-t`，代码误用大写 `-T`（无效），导致无限录音。
- 验证：改用 `-t 4` → 131116 字节、进程自动退出，确认修复方向正确。
- 已修改 main.go 的 record()：`-T`→`-t` + Go 定时器兜底强制 kill。
- 重新编译（v2.2-voice-fix）并后台传输中（task KiXpbb）。
- 传输完成后重跑语音全流程：录音→Whisper→Chat→TTS→播放。

---

## 十、2026-12-08 14:xx 白天放开声音：发现并修复播放采样率坑

用户确认可以人工测试。设备状态复核：COM3 在线、root shell、`/opt` rw、
WiFi -66 dBm / 192.168.18.33、daemon 在跑、灯常亮（PWM 1/2/3 = 40000）、
二进制 `2.2-voice` md5 `e58bbb...` 与本地一致。

### 准备动作
- daemon `NOAUDIO="-no-audio"` → `NOAUDIO=""`（白天播放），并重启 daemon（PID 10997）
- 设备 `record_secs` 5 → 15（真人说话留窗口），注释同步
- 修正 `/tmp/llm_daemon.pid` 为实际 daemon PID

### 文本→播放验证（首次真实出声）
LLM 回答正常、TTS 生成 405644 字节 WAV，但 `tinyplay` 报
`failed to open for pcm 0,0` → `播放失败: exit status 1`。
夜间 `-no-audio` 只验证到 WAV 生成，**从未验证过打开声卡**。

### 根因
A113X 的 TDM 声卡 `hw_params` **只接受 16000Hz**，而 TTS 固定返回 24000Hz。
对照实验：tinycap 录的 16kHz WAV 能播；把 TTS WAV 头 rate 用 `dd` 改成 16000 也能播。
（详细排查链见 `XDH-01-A1-过程知识文档.md` 末尾「TTS 24kHz 与声卡 16kHz 不匹配」）

### 修复（两层坑）
客户端升级 **v2.3-voice**：`play()` 前调用 `resampleToDeviceRate()`，
对 PCM 做线性插值重采样 24k→16k、**并复制成 L/R 立体声**，重写 44 字节
stereo/PCM16/16000Hz 头。
- 只改头不改数据 → 2/3 倍速、音调变低
- 只输出 mono → `tinyplay` 固定按 2ch 消耗数据，时长和音调再砍半
  （内核 `lrclk(16000)` 正确但 `tdm playback enable→stop` 只有一半时长；`-c 1` 无效）；
  1 秒 stereo 测试音实测 0.90 秒，确认正解。

Go 单元测试验证帧数、头字段、L/R 一致、长度、幂等；armhf 交叉编译通过。
第一版 mono 二进制 md5 `7aabddf...`，定稿 stereo 版 md5 `9c21d65...`。

### 顺带解决：/opt 已满
首次传输最后一步 `gzip: write: No space left on device` —— 不是 /tmp 满
（tmpfs 90MB，还有 81MB），而是 `/opt` 43MB **100% 满，仅剩 12KB**。
改为先解压到 `/tmp/llm_client_new`，校验 MD5 后 `rm /opt/llm_client`
释放 5.4MB 再 `cp` 回去。后续传输直接落到 `/tmp` 再就地替换。

### 同批修复的基础库 bug
`rlogin_shell.py` 的 `cmd()` 无条件追加 `1>&2`，会把 `echo ... > /tmp/llm_trigger`
覆盖成 `... 1>&2`，**触发文件根本没写进去**（第一次文本触发就是这样空转了 90 秒）。
现改为：命令含任何重定向即原样发送。

### 新增交付物
`xdh01a1_flash_tool/voice_test.py` —— PC 端真人语音一键测试：
倒数 3 秒 → 触发录音 → 自动等待整轮 → 打印 STT 文本 / LLM 回答 / 播放结果 → 可循环。

### 待用户执行
真人语音输入测试（设备有 AEC，必须真人说话，不能用外放代替）。
