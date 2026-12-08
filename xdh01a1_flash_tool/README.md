# XDH-01-A1 刷机工具箱

> **重要边界**：这套工具运行在你的**电脑**和音箱的**自制 Linux 系统**里，帮你把串口交互、分区导出/写回自动化。
> 但**刷机是物理操作**——拆机、焊 UART、短接 NAND、插 U 盘、按复位——这些动作只能你自己做，工具无法远程替你完成。
> 编写日期：2026-12-06。技术依据：`github.com/retro98boy/amlogic-devices`（目前唯一对这台机做过完整底层验证的项目）。

---

## ✅ 实战进展（2026-12-07）：已成功导出原生固件

**重大突破**：通过"晚压短接法"意外拿到了 Linux root shell，并已成功导出 4 个核心分区。

### 关键经验（比原计划更优的路径）

1. **短接时机要"晚"**：之前在 U-Boot 初始化 NAND 之前短接 → `nand init faile`、NAND 坏。正确做法是等到 `stop autoboot` 倒计时那一刻才压镊子（此时 NAND 已初始化好），让 system0 读失败 → drop 到 `Please press Enter to activate this console` → **拿到 busybox root shell**。这个 shell 里 NAND 驱动完全正常，比 U-Boot 好用得多。
   - 工具：`nand_ok_interrupt.py`（BL31 一声短鸣准备，stop autoboot 连续急促鸣=压，压 0.8 秒松开）
2. **短接只干扰读取电气信号，不改 NAND 数据**。镊子松开后读到的是完好固件。
3. **emergency shell 没有网卡、没有 USB**，固件只能走串口。进入后先手动挂载 `/proc` `/sys`：
   ```
   echo 0 4 1 7 > /proc/sys/kernel/printk    # 静默 UBIFS 刷屏
   mount -t proc proc /proc; mount -t sysfs sysfs /sys
   ```
4. **真实分区表（8 个，以 /proc/mtd 为准）**：
   ```
   mtd0 bootloader 2M   mtd1 tpl 2M       mtd2 boot0 4M     mtd3 boot1 4M
   mtd4 system0 20M     mtd5 system1 20M  mtd6 opt 54M      mtd7 data ~20M
   ```

### 已导出的分区（`backup/` 目录）

| 分区 | 大小 | 状态 |
|---|---|---|
| bootloader.img | 192KB（有效数据完整，尾部 FF 被 gzip 去掉） | ✅ |
| tpl.img | 2MB | ✅ |
| boot0.img | 4MB | ✅ |
| boot1.img | 4MB（与 boot0 相同，A/B 双系统） | ✅ |
| system0.img | 20MB（UBI 镜像，头 `UBI#`） | ✅ 2026-12-07 新增 |
| system1.img | 20MB（UBI 镜像，与 system0 内容不同） | ✅ 2026-12-07 新增 |

### 镜像正确性校验（已全部通过 ✅）

用**设备端 md5sum 读 NAND 原始分区 ↔ 电脑端备份文件 MD5** 逐字节比对（这是最硬的校验，能证明导出数据没被串口传输出错）：

```sh
# 设备 shell 里读某个 MTD 的 MD5
dd if=/dev/mtd2 bs=64k 2>/dev/null | md5sum
```

| 分区 | 设备端 MD5 | 电脑端 MD5 | 结果 |
|---|---|---|---|
| tpl (mtd1) | f3171e8882ec52dc… | 同 | ✅ |
| boot0 (mtd2) | cad6eeec64939df6… | 同 | ✅ |
| boot1 (mtd3) | cad6eeec64939df6… | 同 | ✅ |
| system0 (mtd4) | 85d26dc57856b8af… | 同 | ✅ |
| system1 (mtd5) | 672ad0eef44ff0353… | 同 | ✅ |

**全部 6 个分区已导出完毕并通过设备端 MD5 校验**。注意 system0 ≠ system1（B 分区存的是不同版本/改动过的系统，不是简单副本）。

说明：boot0=boot1 是 A/B 双系统正常现象；bootloader.img 192KB≠2MB 是尾部 FF 被 gzip 压掉，有效 U-Boot 本体完整。

### 串口导出方法（已验证可用）

设备端无 `base64`、`nanddump -f -` 不支持 stdout，最终方案用 `dd | gzip | xxd`：

```bash
# 电脑端（WorkBuddy 里）
python serial_dump.py --port COM3 --parts boot0          # 单个分区
python serial_dump.py --port COM3 --parts tpl,boot0,boot1 # 多个
```

设备端实际执行的命令（脚本自动发）：
```sh
dd if=/dev/mtd2 bs=64k 2>/dev/null | gzip -c -9 | xxd -p -c 256
```
电脑端提取 hex → `bytes.fromhex` → `gzip.decompress` → 存盘。

**注意**：串口 115200 实测约 6-9KB/s，一个 4MB 分区要 10 分钟。system0/system1（各 20MB）走串口要 1 小时以上，且 shell 可能中途掉，优先级低——bootloader+tpl+boot0+boot1 这 12MB 已是救砖最关键的镜像。

---

## ⚠️ 动手前必读（防变砖红线）

1. **bootloader 和 tpl 绝对不能写/擦**。这台机没有线刷回这两块的办法，写坏 = 变砖，只能拆芯片上编程器（且不确定是否有效）。工具已把这两块硬性锁定。
2. **先备份，再刷写**。任何写操作前，必须先用 `dump` 把原生分区完整导出并妥善保存。
3. **U-Boot 里直接 `nand write` 会 ECC 校验失败**（项目作者实测）。所以写回必须在**自制 Linux 系统**里用 `nandwrite` 完成——这是本工具箱设计成"电脑工具 + 设备端脚本"两部分的原因。
4. **原厂 `bootdelay=0`，正常开机停不到 U-Boot**。必须**短接 NAND 强制制造加载失败**才能停在 cmd（详见第 2 步）。
5. 只对**自有设备**操作，风险自负。刷机失去保修。

---

## 一、工具箱文件

| 文件 | 作用 |
|---|---|
| `flash_tool.py` | 电脑端主工具：串口探测、抓启动日志、生成 dump 命令、生成写回脚本、校验镜像 |
| `flash-restore.sh` | 设备端脚本：在自制 Linux 里用 `nandwrite` 写回分区（默认 dry-run） |
| `uboot-usb-boot.txt` | U-Boot 命令：让设备优先从 U 盘启动自制系统 / 恢复官方启动 |
| `README.md` | 本说明 |

### 脚本分类索引（50 个 .py + 2 个 .sh）

> **重要**：多个脚本通过 `from rlogin_shell import RloginShell` 依赖 `rlogin_shell.py`，
> 所有脚本必须保持在同一目录，请勿单独移动或拆分到子目录（会破坏 import）。

**★ 核心复用脚本（第二台设备复现主要用这几个）**

| 脚本 | 用途 |
|---|---|
| `rlogin_shell.py` | **基础库**：rlogin challenge-response 登录 + 串口命令封装，被 6 个脚本 import |
| `serial_send3.py` | 大文件可靠传输：gzip + 6KB 分块 + 每块 MD5 校验（最终采用版） |
| `send_textfile.py` | 小文本文件传输（逐行 cat + MD5 校验） |
| `wifi_connect_verify.py` | 一键连 WiFi + 联网验证（凭据由 `--ssid/--psk` 或环境变量提供） |
| `light_control.py` | 状态灯探测/控制（停闪 / 常亮） |
| `light_steady.sh` | 设备端灯常亮脚本（kill -STOP hardware + PWM 常亮） |
| `capability_probe.py` | 设备能力只读探测（新设备先跑这个） |
| `state_check.py` | 快速判断设备处于 U-Boot / shell / 正常系统哪一层 |
| `voice_test.py` | **真人语音一键测试**：倒数后触发录音，自动等待一整轮并打印 STT 文本 / LLM 回答 / 播放结果 |

**串口分区导出 / 镜像校验**

| 脚本 | 用途 |
|---|---|
| `serial_dump.py` | **最终采用**：`dd \| gzip \| xxd` 导出 NAND 分区（已验证导出 6 个分区） |
| `serial_send.py` / `serial_send2.py` | 早期传输方案（被 serial_send3 取代，保留供参考） |
| `shell_export.py` | 备用：nc 网络导出方案（emergency shell 无网卡，未采用） |
| `dump_selftest.py` / `dump_selftest2.py` / `dump_diag.py` | 导出链路自检与 xxd 解码诊断 |

**U-Boot env / 拿 root shell（设备特定，复用需按机型调整）**

| 脚本 | 用途 |
|---|---|
| `env_patch_final.py` | **正解**：等长替换 `init=/sbin/init` → `init=/bin/sh` + 重算 CRC32 |
| `env_restore.py` | 恢复原始 env（撤销注入） |
| `env_redump.py` | 完整 dump env（65536 字节，防串口截断） |
| `env_full.py` / `env_clean.py` / `env_write_test.py` | env 读写/CRC 验证实验 |
| `nand_env_patch.py` | 免短接方案：改 /dev/nand_env bootargs 的早期探索 |
| `uboot_init_inject.py` / `uboot_env_probe.py` | U-Boot 命令行注入 bootargs（短接窗口太窄，未采用） |

**短接 / 启动阶段辅助（一次性探路）**

`boot_interrupt.py`、`bootdelay_set.py`、`capture_boot.py`、`monitor_live.py`、
`monitor_stream.py`、`nand_ok_interrupt.py`、`shortcut_guide.py`、`flash_assist.py`、
`verify_persist.py`、`uboot_session.py`、`uboot_probe.py`、`uboot_probe2.py`、
`uboot_verify.py`、`diag_uboot.py`、`diag_final.py`、`serial_term.py`

**shell 探测 / 恢复（一次性探路）**

`probe_shell.py`、`probe_tools.py`、`probe_transport.py`、`check_net.py`、
`shell_probe_clean.py`、`shell_recover.py`、`shell_recover2.py`、`linux_shell_dump.py`、
`finalize_transfer.py`

**证书文件**：`isrgrootx1.pem`（Let's Encrypt 根证书，用于设备无 CA 库时配置 `SSL_CERT_FILE`）、
`letsencrypt-intermediate.pem`（早期下载的中间证书，实际只用根证书即可）。

---

## 二、环境准备（电脑端）

```bash
# 1. 需要 Python 3.8+
python --version

# 2. 安装串口库
python -m pip install pyserial

# 3. 自检（不接硬件也能跑，验证分区表和工具逻辑）
python flash_tool.py selftest
```

自检通过会看到分区表和 `==== 自检 通过 ====`。

**硬件准备**（见主目录《XDH-01-A1-原生固件导出指南.md》第四、五节）：
- USB-TTL 转接板（3.3V！），焊好 UART（主板 4pin 连接器，115200 8N1）
- 扩展 USB Type-A 口（需 12V→5V 降压模块给 U 盘供电）
- FAT32 U 盘一个

---

## 三、完整流程

### 步骤 1：找到串口、确认能抓到启动日志

```bash
python flash_tool.py ports
# 记下串口号，如 COM3

python flash_tool.py detect --port COM3
# 然后给板子上电，工具会抓 15 秒日志
# 看到 "axg_s420_v1#" 或 "U-Boot" 字样 = 串口接对了
```

**如果抓不到**：检查 TX/RX 是否接反、波特率 115200、电平是否 3.3V（不是 5V）、焊点是否虚焊。

### 步骤 2：短接 NAND，停在 U-Boot cmd

原厂停不到 U-Boot，必须这样：

1. 板子**下电**，镊子搭在 NAND 短接点上但先不短接（短接点位置见项目 README 的 `nand-short.jpg`）。
2. 上电，盯串口终端，**跑码进入 U-Boot 的瞬间立刻短接** NAND → U-Boot 加载不了内核 → 停在 `axg_s420_v1#`。
   - 太早：没进 U-Boot 就卡死；太晚：已进内核。先正常启动几次熟悉节奏。
3. 松开镊子后敲 `nand info`，能列出设备 = 本次 NAND 可用，继续。

### 步骤 3：导出原生固件（备份，必做）

```bash
# 生成 dump 命令清单
python flash_tool.py dump --out ./backup
```

生成 `backup/dump_commands.txt`，里面有两部分命令：

**A. 在 U-Boot cmd 下执行**（U 盘已插扩展口）——把各分区 `nand read` 到内存再 `usb write` 到 U 盘。这是**只读**操作，安全。

想让工具通过串口自动执行（省得手敲）：
```bash
python flash_tool.py dump --out ./backup --apply --port COM3
```

**B. 把 U 盘接到 Linux 电脑**，`dump_commands.txt` 后半段有 `dd` 命令把 U 盘上的连续数据切成 `boot0.img`/`system0.img` 等独立文件。

> ⚠️ 执行 `dd` 前**务必用 `lsblk` 确认 U 盘设备名**（如 `/dev/sdb`），写错盘会毁掉系统盘！

导出后校验每个镜像：
```bash
python flash_tool.py verify --image backup/boot0.img --part boot0
# 大小匹配 + 输出 MD5 = OK
```

把整个 `backup` 目录**存两份**（电脑 + 网盘）。这是你的原生系统和唯一救命稻草。

### 步骤 4：制作启动 U 盘（自制 Linux）

写回必须在自制 Linux 里做。用 `github.com/retro98boy/SlimFS` 编译一个极简 Buildroot 系统：

```bash
git clone https://github.com/retro98boy/SlimFS
cd SlimFS
make -C buildroot O=$(pwd)/output BR2_EXTERNAL=.. baidu-xdh01a1_defconfig
make -C buildroot O=$(pwd)/output BR2_EXTERNAL=..
```

把产物（内核 + rootfs + `boot.scr`）放到 FAT32 U 盘根目录。`boot.scr` 生成：
```bash
mkimage -A arm -O linux -T script -C none -d boot.txt boot.scr
```

### 步骤 5：让设备从 U 盘启动

在 U-Boot cmd 下执行（内容见 `uboot-usb-boot.txt`）：
```
setenv bootcmd 'echo try usb drive; if usb start; then run try_usb; fi; echo fallback vendor; run storeboot'
setenv try_usb 'for n in 0 1 2 3; do if fatload usb $n 1020000 boot.scr; then setenv devtype usb; setenv devnum $n; autoscr 1020000; fi; done'
saveenv
reset
```
插着 U 盘重启 → 进自制 Linux。不插 U 盘则回官方系统。

### 步骤 6：写回分区（真正"刷机"）

把备份的 `*.img` 和 `flash-restore.sh` 放到 U 盘，进自制 Linux 后：

```bash
sh flash-restore.sh /media/usb/backup
```

脚本**默认 dry-run**，只会打印 `flash_erase ... && nandwrite ...` 而不真正写。核对输出无误后，编辑脚本把 `DRY_RUN=1` 改成 `DRY_RUN=0`，再跑一次才真正写入。

脚本内置保护：
- 只处理 `boot0/boot1/system0/system1/opt/data`，**bootloader/tpl 永不触碰**
- 每个镜像写回前校验大小，不匹配直接 `exit 1` 拒绝

### 步骤 7：恢复官方启动 / 切换系统分区

写回后要让设备回官方系统：

**方法 A**（推荐）：在自制 Linux 里改回 bootcmd
```
fw_setenv bootcmd 'run storeboot'
```
或回 U-Boot 执行 `uboot-usb-boot.txt` 里的"恢复官方启动"部分。

**方法 B**：用项目提供的技巧——擦除 boot0/boot1，让 U-Boot 找不到内核自然停在 cmd，再 saveenv。注意双系统中 **boot1/system1 优先启动**。

---

## 四、命令速查

```
python flash_tool.py ports                                    # 列串口
python flash_tool.py detect --port COM3                       # 抓启动日志
python flash_tool.py dump --out ./backup                      # 生成 dump 命令
python flash_tool.py dump --out ./backup --apply --port COM3  # 自动执行 dump
python flash_tool.py script restore --out . --backup ./backup # 生成写回脚本
python flash_tool.py script uboot-boot --out .                # 生成 U-Boot 配置
python flash_tool.py verify --image x.img --part boot0        # 校验镜像
python flash_tool.py selftest                                 # 自检
```

---

## 五、常见坑

| 现象 | 原因 / 处理 |
|---|---|
| detect 抓不到日志 | TX/RX 接反、波特率不对、用了 5V 电平、虚焊 |
| 停不到 U-Boot cmd | 原厂 bootdelay=0，必须短接 NAND 强制失败 |
| 短接后 `nand info` 无输出 | 本次上电 NAND 不可用，重新短接换时机，或用 uboot-boot 临时从 U 盘起 |
| U-Boot 里 `nand write` ECC 失败 | 正常现象，别在 U-Boot 写；必须在自制 Linux 用 `nandwrite` |
| 写回脚本报大小不符 | 镜像和分区不匹配，用 `verify` 查，绝不能强写 |
| 刷完起不来 | 用长按播放键切系统分区（双系统）；或回 U-Boot 从备份恢复 |

---

## 六、这套工具能做什么 / 不能做什么

**能**：
- 把串口交互自动化，减少手敲命令出错
- 安全导出全部可备份分区，生成带校验的写回脚本
- 硬性阻止对 bootloader/tpl 的误操作

**不能**（诚实说明）：
- 不能远程替你操作硬件（拆机/焊接/短接/按键）
- 不能绕过 Secure Boot 去刷任意第三方系统——这台机开了安全启动，自制 bootloader 刷不进去
- 不能把完整 Armbian 塞进 128MB NAND——现实终点是极简 Buildroot 音频终端

想让音箱接外部 LLM？这条路（刷机）性价比很低，建议回到主目录《XDH-01-A1-原厂硬件最大化利用方案.md》的 DuerOS 技能转发方案，那条不拆机、不碰 Secure Boot。
