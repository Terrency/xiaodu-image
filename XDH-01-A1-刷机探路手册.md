# 小度 XDH-01-A1（A113X）刷机探路实操手册

> 核对时间：2026-12-05。这是一份**探路手册，不是成功教程**——每一步都有「继续 / 止损」判定点，请严格按顺序做，不要在没确认前一步时就跳到后面。

---

## 0. 先更新结论：从"基本不可行"到"有先例，但门槛研究级"

我之前的判断是"刷完整第三方系统基本不可行"。新查到的一条关键资料改变了其中一部分：

**2026-08，安全公司 Kulkan 针对小米 L09G 智能音箱（同样是一颗 Amlogic A113X + NAND）发表完整破解记录**：仅用一根 UART 线（不拆芯片、不用 JTAG、不刷固件），做到：
- 中断 U-Boot → dump BL33（安全监视器）到内存 → 逆向定位签名校验函数地址
- 用 `mw.l` 在**运行时打内存补丁**绕过 kernel 签名校验
- 通过串口把一个带 telnet 的自定义内核传进内存并启动 → 拿到 root shell

原文：`blog.kulkan.com/u-boot-as-an-attack-surface-on-a-xiaomi-l09g-smart-speaker`（Medium 同步）

**这说明 A113X 的 Secure Boot 不是铁板一块。** 但必须同时看清楚三条边界：

1. **那台机能成，有三个前提**：`bootdelay=1`（有 1 秒中断窗口）、`saveenv` 可随意写、U-Boot shell 可交互。你的 XDH-01-A1 **是否也这样，完全未知，必须实测**——这就是本手册前面几个阶段要确认的。
2. **它拿到的只是"shell + 内存里跑的自定义内核"，不是刷入完整第三方系统**。你的机器是 128MB SLC NAND，Armbian 最小镜像约 2GB，**装不下**。就算绕过签名，你也只能跑一个极简 Buildroot 或把内核放内存里玩。
3. **这是安全研究级操作**：要逆向 BL33、找函数地址、写串口传输小程序、交叉编译内核。不是照抄命令就能成的。L09G 那篇文章里的内存地址（`0x1ff25c80` 等）是**那台机专用**，你的机器全部要自己重新逆。

所以现实预期是：**探路很可能止步于第 2 或第 3 阶段；即便全部打通，终点也是一个 shell，不是一个能日常用的第三方系统。** 如果你只是想让音箱接 LLM，这条路（焊接+逆向+交叉编译）的性价比远低于开 ADB（见第 8 节）。

---

## 1. 风险与前提（动手前必读）

- 拆机、焊接 UART 会破坏外观，**失去保修**；操作失误可能**永久变砖**。
- 只对**你自己拥有**的设备操作。
- 你需要：能拆开这台圆柱音箱、能在小板焊点上焊细线、看得懂 8250/115200 串口输出、会用 Linux 命令行。
- 没有焊接工具和万用表，**不要开始**。

## 2. 硬件准备

| 物品 | 要求 | 用途 |
|---|---|---|
| USB-TTL 转接板 | CH340 / CP2102 / FT232，支持 **3.3V TTL** | 串口通信，**千万别用 5V** |
| 细导线 / 漆包线 | 30AWG 左右 | 焊 UART 测试点 |
| 烙铁 + 焊锡 + 助焊剂 | 尖头 | 焊小焊盘 |
| 万用表 | — | 找 GND、量电压、查短路 |
| 一台 Linux 电脑或 WSL | 装 `picocom`/`minicom`、`python3`、`binwalk`、`git` | 抓日志、dump、逆向 |
| Windows 备选 | PuTTY / MobaXterm | 只看串口、中断 U-Boot 够用；dump 仍需 Linux |

---

## 3. 阶段一：拆机 + 找 UART

**拆机顺序**（这台机的已知结构）：
1. 底部防滑垫下 4 颗十字螺丝 → 取下面盖。
2. 内部：主板固定在一侧，扬声器腔体在另一侧（带被动低频振膜，别戳破）。
3. 顶盖背面有一块**心形小板**：麦克风 + 实体按键（POWER）。
4. 背盖有 DC 电源输入小板：圆口 DC 12V + 一个 Micro USB（疑似调试口，**先试试这个口能不能出串口**）。
5. 主板屏蔽罩下有 **X-Powers AC108**（麦克风 ADC）、存储芯片。

**找 UART 的方法**：
1. 上电前用万用表蜂鸣档，机身/屏蔽罩/电源地 → 找 **GND**。
2. 找 TX：上电瞬间用万用表测各引脚对地电压，启动时**跳变**的引脚多半是 TX。
3. 或者对照同类 A113X 音箱：常见是板上预留 `RX / GND / TX` 三连焊盘（L09G 就是右上角标注 Rx/Gnd/Tx）。
4. 接法：转接板 `RX → 板子 TX`，`TX → 板子 RX`，`GND → 板子 GND`，**电压设 3.3V**。

**验证**：Linux 下
```bash
picocom -b 115200 /dev/ttyUSB0
```
Windows 用 PuTTY：Serial 线路，115200 8N1，Flow control = None。

上电，应该能看到 U-Boot / BL31 启动日志。看到 `NOTICE: BL31: AXG secure boot!` 之类的字样，说明找对了。

> ✅ **通过条件**：能抓到完整启动日志。
> 🛑 **止损**：完全无输出 → 检查 TX/RX 是否接反、波特率、是否 3.3V、焊点是否虚焊。

---

## 4. 阶段二：能否中断 U-Boot（第一个分水岭）

注意启动日志里的这一行：
```
Hit Enter or space or Ctrl+C key to stop autoboot -- : N
```
- `N > 0`：有中断窗口，狂按回车能进 U-Boot shell → **继续**。
- `N = 0` 或根本不出现：说明 `bootdelay=-1`，没有窗口 → **这台机基本到此为止**（L09G 能成正是因为它 =1）。

能进去后，先做两件事：

**① 确认 saveenv 是否能持久化**（第二个分水岭）
```
axg# setenv zzz TEST
axg# saveenv
axg# reset
# 重启后再 printenv zzz，如果还是 TEST → 可写 → 继续
```
L09G 的关键就是 `saveenv` 没被锁，可以改 `bootcmd` 注入持久化脚本。如果 saveenv 被锁或变量重启丢失，**后门路线断了**。

**② 摸清启动链**
```
axg# printenv bootcmd
axg# printenv bootargs
axg# printenv boot_part
axg# mtd list        # 或 mtdparts，看分区表
```
典型 A113X 启动链（L09G 实测）：
```
bootcmd=run storeboot
storeboot=if imgread kernel ${boot_part} ${loadaddr}; then bootm ${loadaddr}; fi;run update;
```
`imgread` 从 NAND 读 kernel 到 `${loadaddr}`（L09G 是 `0x1080000`），`bootm` 校验签名后启动。

> ✅ **通过条件**：能进 U-Boot shell + saveenv 可持久化。
> 🛑 **止损**：bootdelay=-1 → 没有交互入口，只剩拆芯片/编程器（-chip off），超出本手册范围，建议放弃。

---

## 5. 阶段三：全分区备份（无论后面成不成，都要做）

进 shell 后**第一件事是把整片 NAND dump 出来**。这是唯一救命稻草。

> ⚠️ **2026-12-06 更正**：下面这段 `env/nanda/kernel1/...` 的分区布局是**小米 L09G 的**，不是 XDH-01-A1 的！XDH-01-A1 的真实分区是 `bootloader / tpl / boot0 / boot1 / system0 / system1 / opt / data`，完整的 dump 命令和分区表见本目录**《XDH-01-A1-原生固件导出指南.md》**。以那份为准。

在 U-Boot 里看分区：
```
axg# mtd list
```
AXG 平台常见分区布局（**L09G 参考，本机不适用**，具体以你机器 printenv 为准）：
```
env  nanda  kernel1  nandb  rootfs1  nandc  kernel2
nandd  rootfs2  nande  misc  nandf  private  nandg  crashlog  nandh
```

**dump 方案 A：U-Boot 里 dump 到串口，电脑接收**
```
axg# nand read ${loadaddr} 0 <len>
axg# # 用 md.b 输出，电脑端脚本拼接（慢，但不需要系统起来）
```

**dump 方案 B（推荐）：先想办法进系统 shell，用 dd + nc**
如果原系统能起来、能开 ADB（见第 8 节），在 shell 里：
```sh
dd if=/dev/nandX of=/tmp/part.img
nc -l -p 8888 < /tmp/part.img     # 传到电脑
```
电脑：`nc <音箱IP> 8888 > backup/nandX.img`

> 重点备份：`nand_env`（含 bootcmd）、两个 `kernel`、两个 `rootfs`、`misc`。

---

## 6. 阶段四：判断 Secure Boot 强弱 / eFUSE 状态

两条并行判断：

**① 签名校验是否真的生效**（L09G 的验证法）
加载 kernel 后，改内存里的 `init=` 参数指向 `/sh`，再 `bootm`：
```
axg# imgread kernel ${boot_part} ${loadaddr}
axg# # Android boot image magic 在 loadaddr，cmdline 在 +0x40
axg# mw.b 0x1080056 0x2f    # '/'  地址按你机器实际改
axg# mw.b 0x1080057 0x73    # 's'
axg# mw.b 0x1080058 0x68    # 'h'
axg# bootm ${loadaddr}
```
- 报 `check fail ... ERR=1376` 之类 → 签名校验生效，走"运行时补丁"路线。
- 直接起（没校验）→ 那你运气很好，可以直接改内核参数。

**② eFUSE 是否锁死 USB 启动**
查 A113X 的 OTP/efuse 寄存器，或看 BootROM 是否接受 USB 烧录工具。参考 U-Boot 官方文档：A113X 属于 AXG 系列，BootROM 支持 USB Device 启动（USB ID `1b8e:c003`），可用 pyamlboot / Amlogic USB Burning Tool。但**量产机常烧 eFUSE 关掉 USB 启动**——这是 L09G 案例之外另一台联想时钟被彻底堵死的原因。

实测法：短接/进入 USB 烧录模式，电脑 `lsusb` 看是否出现 `1b8e:c003`。
- 出现 → 有底层救援/烧录通道，配合 pyamlboot 可加载 payload（见第 7 节）。
- 不出现 → USB 启动被锁，只能走 UART + U-Boot 补丁路线。

---

## 7. 阶段五：运行时绕过（研究级，L09G 方法论）

这是整条路最难的部分，照搬不了，只能给方法论：

1. **dump BL33**：U-Boot 运行时把重定位后的 BL33 从 DRAM dump 出来（L09G 是反汇编 U-Boot 二进制找 `serial_getc/putc` 等函数地址）。
2. **逆向定位签名校验函数**：在 BL33 里找 `bootm` 调用的验签函数（L09G 用 `mw.l` 在运行时 patch 掉它）。
3. **运行时打补丁**：
   ```
   axg# mw.l <函数地址> <patched指令>
   ```
4. **传自定义内核**：U-Boot 本身没有文件传输功能。L09G 作者写了个用 `serial_getc/serial_putc` 的小 C 程序，带 `CHDR` 魔数 + 长度 + CRC32 校验，从串口收内核写进 RAM。地址全部要自己逆向。
5. **启动**：`bootm <addr>`，验证签名已被绕过。

现成工具：
- `pyamlboot`（`github.com/superna9999/pyamlboot`）：支持 GXL/GXM/GXBB 的 `boot.py`，能加载 kernel/dtb/ramfs 到内存。**支持列表里明确有 A113D，A113X 未明确**——需要你自己确认协议是否兼容。

> 🛑 **现实止损点**：绝大多数个人开发者会在这一步停下——需要 ARM 汇编、TrustZone、U-Boot 内部机制、交叉编译的系统知识。到了这里，你已经投入了拆机+焊接+逆向的大量时间。

---

## 8. 阶段六：即使成功，你能得到什么（诚实预期）

| 目标 | 可行性 |
|---|---|
| 拿到 root shell / telnet | ✅ L09G 先例证明可行（前提满足时） |
| 内存里跑一个极简 Linux / 自定义内核 | ✅ 可行 |
| dump 原厂固件、分析分区 | ✅ 可行 |
| 刷入完整 Armbian / 通用 Linux | ❌ 128MB NAND 装不下（最小镜像约 2GB） |
| 刷入精简 Buildroot 做音频终端 | ⚠️ 理论可行，要自己裁剪到十几 MB，工作量极大 |
| 变成接 LLM 的语音助手 | ❌ 这条路绕远了，见下 |

**如果你的真实目标还是"接外部 LLM"，刷机是绕远路。** 这台机唯一稳妥的软件通道是**官方 ADB**（我上一轮给过，这里复述要点）：

1. 百度账号申请小度开发者，音箱用**同一账号**登录；
2. 后台注册应用（只填包名）、添加音箱背面 **SN**；
3. 对音箱说「**打开技能开发助手**」→ 开 ADB 开关；
4. `adb devices` 看到 unauthorized → 从后台下 **adbkey** 替换 `~/.android/adbkey*`；
5. `adb kill-server && adb start-server` → `adb install` 装 APK、`adb shell` 进系统。

这条路不拆机、不碰 Secure Boot、不改分区，风险低得多。虽然装不了 `xiaodu-x8-llm`（那是带屏 X8 的），但能做自动化、替换开机音效、挂自启动脚本。

---

## 9. 决策速查（贴在手边）

```
拆机 → 找到 UART？
  否 → 找 TX/GND、查接线 → 仍无 → 止损
  是 ↓
看到 autoboot 倒计时且 N>0？
  否（bootdelay=-1）→ 止损（除非上编程器 chip-off）
  是 ↓
能进 U-Boot shell + saveenv 可持久化？
  否 → 止损
  是 ↓
全分区 dump 备份 → 签名校验测试
  没校验 → 直接改 cmdline，海阔天空
  有校验 ↓
USB 烧录口是否开放（1b8e:c003）？
  是 → pyamlboot 加载 payload
  否 → UART + BL33 逆向 + 运行时补丁（研究级）
       ↓
     拿到 shell ≠ 拿到第三方系统（128MB NAND 硬伤）
```

---

## 10. 资料入口

- Kulkan 破解原文（A113X / L09G）：`blog.kulkan.com/u-boot-as-an-attack-surface-on-a-xiaomi-l09g-smart-speaker`
- Amlogic 启动流程与 USB Boot：`docs.u-boot-project.org/en/v2023.04/board/amlogic/boot-flow.html`
- pyamlboot：`github.com/superna9999/pyamlboot`
- 小度开发者 / ADB：`blog.csdn.net/hhh314159/article/details/124675984`
- 之前整理的改造教程（ESP32 路线，备用）：本目录 `XDH-01-A1-小智AI改造教程.md`

---

### 我的实话

按 Kulkan 的先例，这台机的 Secure Boot **有可能**被绕过——这是比之前更乐观的判断。但那是安全研究员的工作级别，且终点是"一个 shell"，不是"能日常用的第三方系统"。**128MB NAND 这个硬伤绕不过去。**

如果你享受破解过程本身：按第 3→4 节走，把"能否中断 U-Boot + saveenv 是否可写"作为分水岭，第一步测完就知道值不值得继续。
如果你只想要结果（音箱接 LLM / 能装 App）：回到第 8 节的官方 ADB，或重新考虑 ESP32 方案。

需要我把第 3 节的 UART 引脚排查 + 第 4 节 U-Boot 中断命令，整理成一份可以逐条照抄的极简命令清单吗？
