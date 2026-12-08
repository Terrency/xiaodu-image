# XDH-01-A1 小度音箱对接 LLM 改造 — 项目总览

> 最后更新：2026-12-08
> 目标：在这台 2018 年的小度音箱上跑自研 armhf 客户端，用原厂麦克风/喇叭对接 LLM，实现音箱对话大模型。

---

## 一、一句话现状

已拿到 **root shell**、打通 **交叉编译**、成功 **WiFi 联网**、部署自研客户端 `llm_client v2.4-voice`、
实测 **文本 LLM + TTS 全链路通过**、配置好 **守护进程 + 开机自启**、并让 **状态灯常亮停止闪烁**。
2026-12-08 语音链路打通：旧端点 `your-server-ip:3000` 补齐 **Whisper STT + TTS**，客户端走
三阶段语音（录音 → Whisper → Chat → TTS → 播放）。

**语音输入的方向性 bug（真人测试才暴露）**：麦克风挂在 **PCM device 2（PDM）**，
`0/1` 是 TDM dummy，录出来峰值恒为 `1`（数字静音）但文件大小完全正常，
所以"录音成功"假象骗过了之前所有检查。客户端 v2.4 起用 `record_dev`（默认 2）
并在录音后检查峰值，静音直接报错而不是白送 STT。

**关键修复（白天放开声音后才暴露）**：A113X 的 TDM 声卡 `hw_params` 只接受 **16000Hz**，而 OpenAI 兼容
TTS 固定返回 **24000Hz**，直接 `tinyplay` 会报 `failed to open for pcm 0,0`。夜间 `-no-audio` 只验证到
"WAV 生成成功"，覆盖不到播放。客户端现已在播放前做线性插值重采样 24k→16k **并复制成立体声**，
重写为 44 字节 stereo/PCM16/16000Hz 头。两个坑必须同时避开：只改头不改数据 → 2/3 倍速；
只输出 mono → `tinyplay` 固定按 2ch 消耗数据，时长与音调再被砍半。
omnirouter 全模态 `grok-voice-latest/think-fast` 仍因上游账号池空不可用，已不影响主链路。

> 当前交互：文本 `echo "你好" > /tmp/llm_trigger` → `cat /tmp/llm_answer`；
> 语音 `touch /tmp/llm_voice_trigger` 后对音箱说话，或 PC 端一键跑 `python voice_test.py`。
> 设备有 AEC，喇叭外放声会被麦克风抵消，**语音输入必须真人说话**。

---

## 二、目录结构（成果地图）

```
2026-12-05-19-25-07/
├── README-项目总览.md              ← 本文件：成果入口
├── XDH-01-A1-路线B实施状态.md       ← 最新实施状态 + 恢复执行顺序
├── XDH-01-A1-对接LLM客户端方案.md   ← 路线 A/B/C/D 方案对比
├── XDH-01-A1-刷机探路手册.md        ← U-Boot / 短接 / NAND 实操
├── XDH-01-A1-原生固件导出指南.md    ← 分区导出方法
├── XDH-01-A1-小智AI改造教程.md      ← 小智 AI 路线参考
├── XDH-01-A1-原厂硬件最大化利用方案.md
│
├── llm_client/                      ← 自研客户端（Go 纯标准库）
│   ├── main.go                      ← v2.2-voice：三阶段语音 / 文本+TTS / 全模态
│   ├── llm_client.json              ← 配置模板（API key/base_url/model）
│   ├── build.sh                     ← armhf 交叉编译脚本
│   ├── start_llm.sh                 ← 启动脚本
│   ├── llm_daemon.sh                ← 守护脚本
│   └── llm_client                   ← 编译产物 armhf ELF (5.4MB)
│
├── xdh01a1_flash_tool/              ← 全部工具与备份
│   ├── backup/                      ← 6 分区完整镜像 + env（MD5 校验）
│   │   ├── bootloader.img tpl.img boot0.img boot1.img
│   │   ├── system0.img system1.img
│   │   └── nand_env_*.bin
│   ├── rlogin_shell.py              ← rlogin 登录 + 串口 shell 封装（核心）
│   ├── serial_send3.py              ← 大文件可靠传输（gzip+uuencode+MD5）
│   ├── send_textfile.py             ← 小文本文件传输
│   ├── wifi_connect_verify.py       ← 一键连 WiFi + 联网验证
│   ├── light_control.py             ← 状态灯探测/控制（停闪/常亮）
│   ├── env_patch_final.py           ← /dev/nand_env 注入 init=/bin/sh
│   ├── capability_probe.py          ← 设备能力探测
│   └── ...（约 50 个探测/导出/注入脚本）
│
├── rlogin_crack/                    ← rlogin 逆向（capstone + pyelftools）
└── toolchain/go/                    ← Go 1.23.5 交叉编译工具链
```

---

## 三、关键技术结论（过程知识沉淀）

### 1. 硬件与架构
- 设备：XDH-01-A1，Amlogic **A113X/AXG**
- **内核 aarch64（64 位）+ 用户态 armhf（32 位）**——这是个坑，ELF 必须编成 32 位 ARM 才能跑
- 内存 ~117MB，可用 ~99MB；NAND 擦除块 128KB（这解释了为什么导出 img 都是整数大小）

### 2. 分区布局（mtd）
| 分区 | 大小 | 用途 |
|---|---|---|
| mtd0-3 | bootloader/tpl/boot0/boot1 | 启动链 |
| mtd4/5 | system0/system1 (20MB each) | 双系统，优先 boot1/system1 |
| mtd6 | opt (54MB) | 可写的 /opt（ ubi2_0，默认 ro，需 remount rw）|
| mtd7 | data (20MB) | 用户数据（ubi1_0，rw）|

### 3. 拿 root shell 的历程（多次失败后的正解）
- 改 inittab 失败：system1 是 UBI static 只读卷，无法写文件；无 mkfs.ubifs
- U-Boot 短接注入失败：窗口太窄 + NAND 坏块导致 saveenv 失败
- **正解**：改 `/dev/nand_env` 的 `initargs`/`initargs1`，把 `init=/sbin/init` 等长替换为 `init=/bin/sh   `（等长 15 字节），并重算 CRC32
  - CRC = `zlib.crc32(data[4:65536])`，覆盖 data[4:] 到 65536
  - 首次 dump 只有 65533 字节（串口截断丢 3 字节）导致 CRC 误判，完整 dump 后解决

### 4. rlogin 认证逆向
- 官方串口登录要 `rid`（challenge-response）
- 算法：`rcode = md5("rlogin" + static_pass + rid)[:4] 的 8 字符 hex`
- `static_pass` = 二进制内固定 32 位 hex 值（**不入库**，由 `RL_STATIC_PASS` 环境变量或 `.rlogin_secret` 提供）
- rid 格式 `fid_随机hex`，来自 `/data/etc/bdinfo`
- **关键**：rlogin 的 `/bin/sh` stdout 未连串口、stderr 连着 → 命令输出必须 `1>&2`

### 5. 可靠串口传输大文件
- 直接传大文件会 tty 死锁
- 方案：gzip 压缩 → uuencode → 6KB 分块 → `cat` 流式接收 → 每块 MD5 确认
- Git Bash 会把 `/opt/xxx` 转成 `D:/.../opt/xxx` → 调用脚本加 `MSYS_NO_PATHCONV=1`

### 6. API 能力探测（2026-12-08）
| 端点 | Chat | TTS | STT | 全模态 |
|---|---|---|---|---|
| your-server-ip:3000 | ✅ qwen3-coder-30b | ✅ tts-1/tts-1-hd | ✅ whisper-1 | ❌ |
| omnirouter.vip | ✅ grok-4.7-cli | ✅ grok-tts | ❌ | ❌ 账号池空 |

- 旧端点后来补齐了 Whisper + TTS，现已能跑完整三阶段语音链路（已实测 TTS→Whisper 闭环识别准确）
- TTS 支持 `response_format=wav`（返回 RIFF/WAVE，设备可直接播）
- 全模态 `grok-voice-latest` / `grok-voice-think-fast-*` 模型已上线但上游账号池空（报"暂无可用账号"），服务端问题
- API key / base_url 不写死在文档，见 `llm_client.json.example`

### 7. 客户端设计演进
- v1.0：录音→Whisper STT→Chat→TTS→播放（三段式）
- v2.0-omni：录音→grok-voice 全模态→播放
- v2.1-split：文本→Chat→TTS→播放（分离式，配合全模态账号池空时期）
- **v2.2-voice（当前）**：三种模式齐全
  - `-voice`：录音→Whisper STT→Chat→TTS→播放（完整语音链路，默认推荐）
  - `-text "问题"`：文本→Chat→TTS→播放
  - `-omni`：全模态（账号恢复后用）
  - `-no-audio`：生成 WAV 但不播放（夜间静默验证）
  - `-loop`：从 stdin 逐行读文本对话
  - 录音限时用 tinycap 小写 `-t` + Go 定时器兜底（防无限录音）

---

## 四、当前待办

1. ✅ 新客户端 `v2.2-voice` 串口传输（357 块，MD5 校验通过）
2. ✅ 传配置 + CA 证书 → 静默验证（`-no-audio`，不播放）通过
3. ✅ **状态灯常亮停止闪烁**（kill -STOP hardware + PWM 常亮）
4. ✅ 启用 `/opt/etc/optinit` 自启（setsid daemon + 灯常亮）
5. ✅ 语音链路全流程打通：修复 tinycap `-t` 参数 bug，录音正常 5 秒
6. 🔄 真人语音输入实测（用户自行测试；AEC 会抵消喇叭播放声，需真人说话）
7. ⏸ 全模态：待服务端账号池恢复后切回 `-omni`

---

## 五、恢复执行速查

见 `XDH-01-A1-路线B实施状态.md` 第六节。核心命令：
```bash
cd xdh01a1_flash_tool
# 传输（MSYS_NO_PATHCONV 必须加，防路径转换）
MSYS_NO_PATHCONV=1 python serial_send3.py --port COM3 --local ../llm_client/llm_client --remote /opt/llm_client
MSYS_NO_PATHCONV=1 python send_textfile.py --port COM3 --local ../llm_client/llm_client.json --remote /opt/etc/llm_client.json
# 静默验证（不播放）
python rlogin_shell.py --port COM3 --cmd "/opt/llm_client -v" --cmd "/opt/llm_client -c /opt/etc/llm_client.json -text '你好' -no-audio"
# 灯光常亮
python light_control.py --port COM3 --probe
python light_control.py --port COM3 --steady
```
