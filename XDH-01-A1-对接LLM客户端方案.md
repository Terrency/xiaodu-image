# XDH-01-A1 接入 LLM 对话：四条可行路线

> 目标：让这台音箱能通过语音和外部 LLM 对话。
> 约束：A113X（ARM A53 四核）、Linux 4.9.54 + Buildroot/UBIFS、3×PDM 麦 + AC108、D 类功放 + 喇叭、2.4G Wi-Fi。
> 已具备：Linux root shell（短接 NAND 后 drop 到 console）、完整原生固件备份。

---

## 先厘清一个事实：三条链路要同时打通

不管选哪条路线，"对 LLM 说话"都需要这三段：

```
唤醒 → 拾音（麦克风阵列）→ ASR（语音转文字）→ LLM → TTS（文字转语音）→ 播放（喇叭）
```

区别只在于**每一段放在设备端还是云端**。四条路线就是四种切分方式。

---

## 路线对比

| 路线 | 唤醒/拾音 | ASR | LLM | TTS/播放 | 改固件 | 难度 | 体验 |
|---|---|---|---|---|---|---|---|
| **A. DuerOS 技能转发** | 原厂 | 原厂 | 自建服务 | 原厂 TTS | 否 | ★★ | 触发式，依赖百度云 |
| **B. 原生 ARM 客户端 + 小智服务端**（推荐） | 设备端 | 服务端 | 服务端 | 服务端 TTS + 设备播放 | 仅加程序 | ★★★ | 接近小智体验 |
| **C. 原生 ARM 客户端 + 通用云 API** | 设备端 | 云 ASR API | 任意 LLM | 云 TTS + 设备播放 | 仅加程序 | ★★★★ | 完全自主可控 |
| **D. 音频前端 + 电脑代理** | 设备端 | 电脑 | 电脑 | 电脑 TTS 回传 | 仅加程序 | ★★★ | 依赖电脑常开 |

---

## 路线 A：DuerOS 自定义技能 + HTTPS 转发（零改机）

对音箱说"打开 XX 技能" → DuerOS 把识别到的文本 POST 到你的 HTTPS 服务 → 服务转发给 LLM → 返回文本 → **用原厂 TTS 播报**。

- 优点：不动固件、不冒险、原厂麦克风阵列的波束成形/AEC 全部保留。
- 缺点：触发式交互（非免唤醒连续对话）；依赖百度云；这是 2018 年的机型，自定义技能是否仍被支持**必须先实测**。
- 验证成本：约 10 分钟，见《XDH-01-A1-原厂硬件最大化利用方案.md》第 1 节。
- 结论：**最先验证，但不要押注**。

## 路线 B：原生 ARM 客户端 + 小智服务端（推荐主线）

`xiaozhi-esp32-server` 虽然名字带 esp32，但它的**服务端是纯网络协议**（WebSocket + Opus 音频流）。可以有 ESP32 固件之外的客户端。

做法：在这台音箱的 Linux 里跑一个 ARM 客户端，代替 ESP32 的角色：
1. 用 `tinyalsa`（系统里已确认存在）从 PDM 麦克风阵列录音；
2. Opus 编码后通过 WebSocket 推给小智服务端；
3. 服务端完成 ASR + LLM + TTS，把 TTS 音频流回传；
4. 客户端用 `tinyalsa` 把音频写到喇叭播放。

- 优点：复用小智全套能力（唤醒词、连续对话、音色），设备端只做"麦克风 + 喇叭 + 网络"。
- 关键：**Go 语言交叉编译**——`GOOS=linux GOARCH=arm GOARM=7` 一条命令生成 armhf 静态二进制（Go 静态链接，不依赖设备上的库），直接 scp 到设备 `/opt` 分区（54MB，够用）就能跑。
- 难点：① 确认 PDM 麦在 Linux 下的 tinyalsa 声卡/设备号；② 唤醒词方案（离线唤醒 or 按键触发）。
- 这是"把小智装进这台音箱"的正解——不是刷 ESP32 固件，而是跑 ARM 版客户端。

## 路线 C：原生 ARM 客户端 + 通用云 API

同 B，但 ASR/LLM/TTS 各自选云服务（如 Whisper API + DeepSeek + Edge TTS），不依赖小智协议。

- 优点：LLM 随便换、完全自主、没有协议绑定。
- 缺点：要自己串三段流式管线，延迟和回声处理都要自己调，工作量最大。

## 路线 D：音箱做音频前端 + 电脑代理

音箱端只跑一个极简转发程序（录音→网络→电脑；电脑回传音频→播放），LLM 和 ASR/TTS 都在电脑上。

- 优点：设备端程序最简单，电脑上什么都能跑。
- 缺点：必须电脑常开，不是独立音箱。

---

## 落地的前提：拿到"正常开机后"的 shell 和网络

现在拿到的是 **emergency shell**（system0 读失败 drop 下来的），里面**没有网卡、没有 USB 存储**——装客户端必须换成正常启动的系统环境。三个途径，按优先级：

1. **改 system1 的 inittab（已验证方法）**：retro98boy 正是靠改 system1 的 `inittab` 取消 ttyS0 的 shell 注释，才拿到官方 root shell。我们已有 root shell 且 NAND 可写，理论上可以直接在这个 shell 里 `ubiattach` + `mount -t ubifs` 挂上 system1，改 inittab，正常重启后串口就有持久 root shell，且 DuerOS 系统自带 Wi-Fi 连接。
2. **DuerOS 官方 ADB 调试通道**：对音箱说"打开技能开发助手"→ 开启 adb 调试 → 在开发者平台配置设备 SN + 替换 adbkey → `adb shell`。无需拆机，但老机型是否支持存疑，需实测。
3. **U 盘启动自制系统**：需要扩展 Type-A 口 + 刷 SlimFS，成本最高，作为兜底。

---

## 实测能力探测结果（2026-12-07，emergency shell 内只读探测）

用 `capability_probe.py` 在 shell 里只读跑了一轮，路线 B 的关键能力逐一验证：

| 能力项 | 实测结果 | 判定 |
|---|---|---|
| 内核/架构 | `Linux 4.9.54 aarch64`，SMP，root(uid=0) | ✅ root shell |
| **用户态架构** | ELF `class=01 machine=0x28` = **32位 ARM(armhf)**；`ld-linux-armhf.so.3` + glibc 2.23 | ⚠️ **关键：交叉编译必须 armv7 armhf，不是 aarch64** |
| 内存 | 117MB 总 / 99MB 可用 | ✅ 够跑客户端 |
| **音频工具** | `/usr/bin/tinycap`(录音)、`tinymix`、`amixer`、`aplay` 齐全 | ✅ tinyalsa 可用 |
| **声卡** | `AML-AXGSOUND`，`/dev/snd/` 有 controlC0 + pcmC0D0c(录)/D0p(放)+D1c/D1p/D2c | ✅ 设备节点齐全 |
| **麦克风通路** | amixer 显示源=**PDMIN**，pdm dclk 3.072m，支持 8k/16k/32k/48k | ✅ PDM 麦已配置 |
| tinycap 用法 | `tinycap file.wav \| -- [-D卡][-d设备][-c声道][-r采样率][-b位宽][-t秒]`；`--` 输出裸 PCM 到 stdout | ✅ 可录音 |
| 网络接口 | 当前只有 `lo`（emergency shell 无网卡，属预期） | ⚠️ 需正常系统才有 wlan0 |
| WiFi 工具 | `wpa_supplicant`、`wpa_cli`、`udhcpc` 齐全 | ✅ 软件栈完整 |
| WiFi 固件 | `/lib/firmware/` 不存在 | ⚠️ 固件可能在 UBI 其他卷/内建，待正常系统确认 |
| **UBI 工具** | `ubiattach`/`ubidetach`/`ubimkvol`/`ubirmvol`/`ubinize` 齐全；`/dev/ubi0`、`ubi0_0`、`ubi_ctrl` 在 | ✅ 可挂载 system1 |
| 当前挂载 | `ubi0:rootfs / ubifs ro`（只读 rootfs） | ℹ️ rootfs 只读，但可另挂分区 |
| 传输工具 | busybox 有 `nc`/`wget`/`tftp`/`uuencode` | ✅ 可推送二进制 |
| 运行时 | 仅 `/bin/sh`、`/bin/ash`；**无 python/gcc/make** | ⚠️ 必须交叉编译后推送 |
| 存储分区 | mtd6=opt(54MB)、mtd7=data(20MB)；`/opt` `/data` `/tmp` 可写 | ✅ 空间充足 |

**探测结论**：路线 B 的**设备端三要素（麦克风录音 / 喇叭播放 / UBI 可挂载）全部具备**，且交叉编译目标明确为 **armv7 armhf（Go: `GOARCH=arm GOARM=7`）**——与之前的假设一致，但这次是 ELF 头实测坐实。剩下的唯一前置条件是：**拿到正常开机后的 shell + 网络**（改 inittab 或 ADB），emergency shell 里没有网卡是预期现象，不是障碍。

## 推荐的推进顺序

1. ~~**现在**：路线 A 的 10 分钟实测（零成本，若成立最省事）。~~（待定，探测优先）
2. ~~**同时**：能力探测~~ ✅ **已完成（见上表）**：路线 B 的设备端能力全部具备。
3. **下一步（二选一）**：
   - **改 inittab 拿持久 shell**：在 emergency shell 里 `ubiattach` system1 → `mount -t ubifs` → 改 inittab → 重启拿持久 shell + Wi-Fi。这是路线 B 的必经之路。
   - **路线 A 10 分钟实测**：零成本验证 DuerOS 技能转发是否仍可用。
4. **拿到 shell 后**：配 Wi-Fi → 交叉编译 Go 客户端（`GOARCH=arm GOARM=7`）→ 用 nc/wget 推送到 `/opt` → 跑通"录音→服务端→播放"。
5. **兜底**：ADB 通道 or U 盘系统。

---

## 风险与止损

- **改 inittab 有变砖风险**：只改 system1（B 分区），system0 保持原样；改前备份已做（system0/system1 镜像都在 `backup/`）。出问题可擦 system1 让系统回落到 system0。
- **不要碰 bootloader / tpl / boot0 / boot1**：Secure Boot 核心，写了无法恢复。
- **客户端只在 `/opt` 分区运行**，不覆盖任何原生分区文件，随时可删。
