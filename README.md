# XDH-01-A1 小度音箱 → LLM 对话改造

> 在 2018 年的小度智能音箱（Amlogic A113X）上，通过自研 armhf 客户端，
> 用原厂麦克风/喇叭对接大模型，实现"语音问 → 大模型答 → 语音播报"的完整链路。
> 本项目为实战记录，所有步骤均已在真机验证。更新：2026-12-08。

---

## 一句话现状

已拿到 **root shell**、打通 **交叉编译**、**WiFi 联网**、部署自研客户端 `llm_client v2.2-voice`，
实测 **文本→LLM→TTS→WAV 全链路**、**配置守护进程 + 开机自启**、**状态灯常亮**。
旧 API 端点后来补齐 Whisper(STT) + TTS，三阶段语音链路已打通（录音 5 秒 + STT 识别验证通过）。
真人语音输入由用户自行实测。

---

## 文档导航

| 文档 | 内容 | 适合谁 |
|---|---|---|
| **第二台设备移植指南.md** | 如何把方案复用到另一台设备 ★ | 想在第二台设备上复现的人 |
| README-项目总览.md | 成果入口、目录地图、技术结论、速查 | 想快速了解全貌 |
| XDH-01-A1-过程知识文档.md | 10 个硬核技术点的深度沉淀 | 想学底层原理 |
| XDH-01-A1-路线B实施状态.md | 完整实施记录（按时间线） | 想看每一步怎么走的 |
| XDH-01-A1-对接LLM客户端方案.md | 路线 A/B/C/D 对比 | 想评估方案选择 |
| XDH-01-A1-原生固件导出指南.md | NAND 分区导出方法 | 要备份原生固件 |
| XDH-01-A1-刷机探路手册.md | U-Boot / 短接 / NAND 实操 | 要底层操作 |
| XDH-01-A1-小智AI改造教程.md | 小智 AI 路线参考 | 比较其他方案 |
| XDH-01-A1-原厂硬件最大化利用方案.md | 不拆机方案参考 | 想少改硬件 |

---

## 目录结构

```
.
├── README.md                       ← 本文件（仓库首页）
├── 第二台设备移植指南.md            ← 复用本方案到新设备
├── README-项目总览.md               ← 详细总览
├── XDH-01-A1-*.md                   ← 8 份技术/实施文档
├── .gitignore                      ← 排除大文件/产物/密钥
│
├── llm_client/                     ← 自研 LLM 客户端（Go 纯标准库）
│   ├── main.go                     ← v2.2-voice：语音/文本/全模态三模式
│   ├── llm_client.json.example     ← 配置模板（脱敏，复制到 llm_client.json 用）
│   ├── build.sh                    ← armhf 交叉编译脚本
│   ├── start_llm.sh                ← 启动脚本
│   ├── llm_daemon.sh               ← 守护进程（trigger 文件触发对话）
│   └── optinit                     ← 开机自启（daemon + 灯常亮）
│
└── xdh01a1_flash_tool/             ← PC 端工具箱（Python）
    ├── rlogin_shell.py             ← rlogin 登录 + 串口 shell 封装 ★核心
    ├── serial_send3.py             ← 大文件可靠传输（gzip+分块+MD5）★核心
    ├── send_textfile.py            ← 小文本文件传输 ★核心
    ├── wifi_connect_verify.py      ← 一键连 WiFi + 验证（凭据由参数提供）★核心
    ├── light_control.py            ← 状态灯探测/控制
    ├── light_steady.sh             ← 灯常亮脚本
    ├── capability_probe.py         ← 设备能力只读探测
    ├── state_check.py              ← 设备状态快速检测
    └── ...                         ← 约 40 个一次性探路/注入脚本（见文档）
```

> 注：脚本间存在 `from rlogin_shell import` 依赖，均保持在同一目录，请勿单独移动。

---

## 未纳入 git 的内容（见 .gitignore）

- `toolchain/`（338MB Go 工具链）、`xdh01a1_flash_tool/backup/`（51MB 固件镜像）、`deliverables/`（33MB 成果包）、`pics/`（27MB 硬件照片）
- 编译产物 `llm_client/llm_client`、真实配置 `llm_client/llm_client.json`、测试音频、日志、第三方 clone `rlogin_crack/`

这些要么可重新生成，要么含设备私有数据/密钥，不适合入库。

---

## 安全提示

- 真实 API key、WiFi 密码**不入库**：配置用 `llm_client.json.example` 模板，WiFi 用 `wifi_connect_verify.py --ssid/--psk` 参数或环境变量提供
- 设备 rlogin **静态密码不入库**：`rlogin_shell.py` 依次从以下位置读取，仓库内只有占位说明
  1. 环境变量 `RL_STATIC_PASS`
  2. `xdh01a1_flash_tool/.rlogin_secret`（已 gitignore）
  3. `~/.config/xdh/rlogin_secret`
- LLM 服务地址同样不入库：`main.go` 从 `llm_client.json` 的 `base_url` 或环境变量 `LLM_BASE_URL` 读取，源码无硬编码
- 固件备份镜像含设备私有数据，仅本地保存

---

## 快速开始

1. **第二台设备**：直接读 `第二台设备移植指南.md`
2. **了解原理**：读 `XDH-01-A1-过程知识文档.md`
3. **设备已配好、想交互**：
   ```bash
   cd xdh01a1_flash_tool
   # 真人语音对话（推荐）：倒数 3 秒后对着音箱说话，自动打印识别结果与回答
   python voice_test.py

   # 或文本触发（--cmd 可多次）
   python rlogin_shell.py --port COM3 \
       --cmd "echo '你好' > /tmp/llm_trigger" \
       --cmd "sleep 8; cat /tmp/llm_answer"
   ```
   > 想听到声音，需确认设备 `/opt/etc/llm_daemon.sh` 里是 `NOAUDIO=""`；
   > 夜间静默改回 `NOAUDIO="-no-audio"` 并重启 daemon。
