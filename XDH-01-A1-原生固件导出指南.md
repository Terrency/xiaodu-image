# XDH-01-A1 原生固件获取指南

> 核对时间：2026-12-06。核心结论：**没有可下载的原生固件，唯一途径是从你自己的设备里 dump 出来。**

---

## 一、为什么"下载一个原生系统"做不到

我把能找的渠道都查了一遍，结论很明确：

| 渠道 | 结果 |
|---|---|
| 官方（小度 App / 百度） | **从不提供整机固件包下载**，只通过 App 走 OTA 增量推送，固件包不落地给用户 |
| ROM 下载站（ROM官网 / ZNDS 等） | 只收录**带屏机型**：X8(XDH-0F-A1)、1S(NV2001)、1C(NV2101/2A-B1)。**没有这台无屏旗舰版 XDH-01-A1** |
| GitHub | 唯一专门收录这台机的项目 `retro98boy/amlogic-devices`，**只有教程和照片，没有任何固件镜像文件**；另一个 `SlimFS` 是自制 Buildroot 系统源码，不是原生系统 |
| 网盘 / 论坛 | 没有任何 XDH-01-A1 原生固件的公开分享 |

**更关键的是：就算别人给你一份他 dump 出来的原生固件，你也没法刷到自己机器上。** 原因有三：

1. **安全启动**：A113X 开了 Secure Boot，bootloader / boot0 / boot1 带签名，密钥烧在 eFUSE 里。别人的启动分区刷到你机器上验签过不了。
2. **bootloader 读不出来**：U-Boot 直接拒绝读出 bootloader 分区，连那个项目的作者都说"暂时未找到线刷回去的办法，可能只能拆芯片用编程器"。
3. **这台机的固件大概率因机而异**：设备序列号、校准数据、配网信息都在 `data`/`opt` 分区，别人的固件刷进来也是错的。

所以正确做法只有一个：**先把你自己机器里的原生系统完整导出一份，存到电脑上**。这既是"原生系统"，也是刷机/改造唯一的救命稻草。

---

## 二、权威资料来源

本指南整理自目前**唯一针对这台机做过完整底层研究**的项目：

`github.com/retro98boy/amlogic-devices` → `devices/baidu-xdh01a1/README.md`

作者确认了：12V 供电、A113X、128MiB DDR、128MiB NAND、AP6236 WiFi/BT，并且给出了完整的分区表和 dump 方法。他还成功做出了从 U 盘启动自制系统、进官方系统 root shell。这是目前这台机最可靠的一手资料。

---

## 三、先认清这台机的真实分区表

⚠️ **重要更正**：之前那份《刷机探路手册》里写的分区（`env/nanda/kernel1/...`）是**小米 L09G 的布局**，不是你这台机的。XDH-01-A1 的真实布局如下，dump 时务必按这个来。

**U-Boot 里 `mtd` 命令看到（含 bootloader）：**

```
0x000000000000-0x000000200000 : "bootloader"  2MB   ← U-Boot 拒绝读出，不能动
0x000000440000-0x000000640000 : "tpl"          2MB   ← 不能动
0x000000640000-0x000000a40000 : "boot0"        4MB   ← 内核 A
0x000000a40000-0x000000e40000 : "boot1"        4MB   ← 内核 B（优先启动）
0x000000e40000-0x000002240000 : "system0"     20MB   ← 根文件系统 A
0x000002240000-0x000003640000 : "system1"     20MB   ← 根文件系统 B（优先启动）
0x000003640000-0x000006c40000 : "opt"         54MB
0x000006c40000-0x000008000000 : "data"      19.25MB
```

**进系统后 `/proc/mtd`（少了 bootloader）：**

```
mtd0: 00200000 "tpl"      mtd1: 00400000 "boot0"   mtd2: 00400000 "boot1"
mtd3: 01400000 "system0"  mtd4: 01400000 "system1" mtd5: 03600000 "opt"
mtd6: 013c0000 "data"
```

🔴 **铁律**：只能动 `boot0` 起始地址**之后**的分区。`bootloader`、`tpl` 以及中间的 gap（可能含 BBT 和 U-Boot env）**绝对不要写、不要擦**，否则可能无法再启动——而且这两块没有线刷回去的办法。每次执行操作前，先 `cat /proc/mtd` 核对 mtd 编号是否正确。

---

## 四、准备工作

1. **拆机 + 焊 UART**：4pin 连接器里有 UART，115200 8N1。具体找法见《刷机探路手册》第 3 节。
2. **扩展 USB Type-A**（用于接 U 盘导出数据）：主板有 Micro-USB 焊盘和 USB 2.0 DP/DM 测试点。注意 `USB_PWR` 触点无法由 GPIO 控制输出 5V，**需要外接 12V→5V 降压模块**给 U 盘供电，或用一个带外部供电的 USB Hub。
3. **一个 U 盘**（FAT32，容量 ≥ 128MB）。
4. **Linux 电脑** + USB-TTL 转接板（3.3V）。

---

## 五、方法 A：短接 NAND 进 U-Boot，导出到 U 盘（推荐，不依赖系统起来）

这台机原厂 `bootdelay=0`，正常开机**停不到 U-Boot cmd**。项目作者给出的办法是**短接 NAND 强制制造加载失败**：

### 5.1 进入 U-Boot cmd

1. 板子**下电**，镊子搭在 NAND 短接点上但先不短接（短接点位置见项目 README 的 `nand-short.jpg` 图）。
2. 上电，眼睛盯着串口终端，**等跑码进入 U-Boot 的瞬间立刻短接** NAND。
   - 太早 → 还没进 U-Boot 就卡死；太晚 → 已经进内核卡死。
   - 建议先让设备正常启动几次，熟悉 bootlog 节奏再动手。
3. NAND 不可用 → U-Boot 加载不了内核 → 自然停在 `axg_s420_v1#` 提示符。
4. 松开镊子后执行 `nand info`：
   - 能列出 Device 0/1 → 本次上电 NAND 仍可用，继续下面步骤；
   - 无输出 → 本次 NAND 彻底不可用，重新短接重试（换时机），或执行 5.4 的临时方案。

### 5.2 用 U-Boot 把各分区写到 U 盘

在 `axg_s420_v1#` 下依次执行：

```
usb reset
usb dev 0
nand read 0x1080000 tpl     0x200000
usb write 0x1080000 0        0x1000
nand read 0x1080000 boot0    0x400000
usb write 0x1080000 0x1000   0x2000
nand read 0x1080000 boot1    0x400000
usb write 0x1080000 0x3000   0x2000
nand read 0x1080000 system0  0x1400000
usb write 0x1080000 0x5000   0xa000
nand read 0x1080000 system1  0x1400000
usb write 0x1080000 0xf000   0xa000
nand read 0x1080000 opt      0x3600000
usb write 0x1080000 0x19000  0x1b000
nand read 0x1080000 data     0x13c0000
usb write 0x1080000 0x34000  0x9e00
```

### 5.3 在电脑上把分区从 U 盘拆成独立文件

U 盘插到 Linux 电脑（下面假设设备是 `/dev/sda`，**务必先 `lsblk` 确认，别搞错盘**）：

```bash
sudo dd if=/dev/sda of=./tpl     bs=512 skip=0      count=4096   status=progress
sudo dd if=/dev/sda of=./boot0   bs=512 skip=4096   count=8192   status=progress
sudo dd if=/dev/sda of=./boot1   bs=512 skip=12288  count=8192   status=progress
sudo dd if=/dev/sda of=./system0 bs=512 skip=20480  count=40960  status=progress
sudo dd if=/dev/sda of=./system1 bs=512 skip=61440  count=40960  status=progress
sudo dd if=/dev/sda of=./opt     bs=512 skip=102400 count=110592 status=progress
sudo dd if=/dev/sda of=./data    bs=512 skip=212992 count=40448  status=progress
```

导出的 `boot0 + boot1 + system0 + system1` 就是原生系统的核心，全部存好。

### 5.4 如果松开镊子后 NAND 不可用了

临时从 U 盘启动系统（在 U 盘里放好自制固件和 `boot.scr`）：

```
setenv bootcmd 'echo try usb; if usb start; then run try_usbdrive_bootcmd; fi; echo fallback vendor; run storeboot'
setenv try_usbdrive_bootcmd 'for usbdevnum in 0 1 2 3; do if fatload usb ${usbdevnum} 1020000 boot.scr; then setenv devtype usb; setenv devnum $usbdevnum; autoscr 1020000; fi; done'
run bootcmd
```

U 盘系统的内核会重新初始化 NAND，此时就能用 `nanddump` 正常读写了（见方法 B）。

> 想让这台机以后**插 U 盘就从 U 盘启动、不插就启动官方系统**（上面的 `setenv ... + saveenv && reset` 可持久化）。自制固件项目：`github.com/retro98boy/SlimFS`（Buildroot 源码，`make ... baidu-xdh01a1_defconfig` 编译）。

---

## 六、方法 B：进官方系统 root shell，用 nanddump 导出（更完整，能拿到 bootloader）

原厂系统 shell 登录需要 `rid`，直接进不去。项目作者的办法是**改 system1 分区里的 inittab 绕过登录**。前提是你已经能通过方法 A 从 U 盘启动、并能读写 NAND。

1. 进自制系统后，挂载官方 system1（这台机优先启动 boot1/system1）：

```sh
cat /proc/mtd
ubiattach /dev/ubi_ctrl -m 4
mount -t ubifs ubi0_0 /mnt
```

2. 修改 `/mnt/etc/inittab`，把这一行取消注释并改成 shell：

```
# 原来（被注释）：
# ttyS0::respawn:-/bin/sh
```
确保有一行 `ttyS0::respawn:-/bin/sh` 生效（去掉 `rlogin` 那行）。

3. 重启进**官方系统**，串口直接就是 root shell，不用 rid。嫌百度服务刷屏的话：

```sh
mkdir /backup
mv /etc/init.d/S* /backup/    # 关掉所有自启动服务
```

4. 现在能看到完整分区表（含 bootloader），用 nanddump 导出：

```sh
cat /proc/mtd
# mtd0: bootloader  mtd1: tpl  mtd2: boot0  mtd3: boot1
# mtd4: system0     mtd5: system1  mtd6: opt  mtd7: data

nanddump -f /tmp/bootloader --bb=skipbad --noecc --omitoob /dev/mtd0
nanddump -f /tmp/tpl        --bb=skipbad --noecc --omitoob /dev/mtd1
nanddump -f /tmp/boot0      --bb=skipbad --noecc --omitoob /dev/mtd2
nanddump -f /tmp/boot1      --bb=skipbad --noecc --omitoob /dev/mtd3
```

5. 传回电脑：能联网就 `nc` / `scp`；不能联网就把 `/tmp/bootloader` 先 `nandwrite` 到一个普通分区（如 boot0，先备份），再启动到自制系统 dump 出来，用 dd 取前 `0x200000` 字节即是 bootloader。

---

## 七、导出后怎么保存和使用

- **保存**：把导出的 8 个分区文件打包，算好 MD5/SHA256，存两份（电脑 + 网盘）。这是你的原生系统完整备份。
- **恢复**：Bootloader 和 tpl **不要动**。boot0/boot1/system0/system1 可以在自制系统里用 `flash_erase` + `nandwrite` 写回（注意：在 U-Boot 里用 `nand write` 写回会 ECC 校验失败，必须用自制 Linux 里的 `nandwrite`）。
- **分析**：`binwalk` 看分区结构，UBI 镜像用 `ubireader_extract_images` 解出 rootfs。
- **用途**：这份备份才是你后面做任何改造（刷自制系统、改 shell、甚至试 Secure Boot 绕过）的安全底线。

---

## 八、几句实话

1. **别指望"下载现成原生固件"**：官方不给、网上没有、别人给的也刷不进你的机器。这句话是本指南的全部前提。
2. **导出原生系统 = 必须拆机 + 焊接 + 短接 NAND**，这是绕不过去的体力活。但好消息是：项目作者已经验证了这条路**能走通**，不是纸上谈兵。
3. **这套方法同时解决了之前手册的两个死结**：① 原厂 `bootdelay=0` 停不到 U-Boot → 用短接 NAND 强制停；② 官方 shell 要 rid → 改 inittab 绕过。所以《刷机探路手册》里"能否中断 U-Boot"这个止损点，现在有了明确的破解办法。
4. 拿到的原生系统只是**备份和恢复用的镜像**。如果你想要的是"能日常用的第三方系统"，128MB NAND 仍是硬伤——真正可落地的是那个 Buildroot 自制系统（SlimFS），目标是极简音频终端，而不是 Armbian。

---

## 九、资料入口

- 权威项目：`github.com/retro98boy/amlogic-devices`（`devices/baidu-xdh01a1/README.md`，含所有短接点/接线照片）
- 自制系统源码：`github.com/retro98boy/SlimFS`（Buildroot 外置树）
- A113X 相关研究：本目录《XDH-01-A1-刷机探路手册.md》
- A113X BootROM dump：`haxx.in/posts/dumping-the-amlogic-a113x-bootrom/`
