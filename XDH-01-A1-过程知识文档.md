# XDH-01-A1 改造过程知识文档

> 记录整个改造过程中踩过的坑、逆向出的算法、可复用的方法论。
> 面向：日后复现、移植到同类 Amlogic 音箱、或理解"为什么这么做"。

---

## 一、为什么导出的 img 都是整数大小？

NAND Flash 以**擦除块（erase block）**为最小单位，本设备 `erasesize=0x20000=128KB`。
导出工具按整块读取，镜像尾部用 `0xFF` 填充对齐到块边界；gzip 压缩 `FF` 填充后体积更规整。
所以 system0.img/system1.img 恰好 20MB（20971520 B）、boot0/boot1 恰好 4MB——这是 **NAND 块对齐**的正常现象，不是数据丢失。

---

## 二、架构判定：aarch64 内核 + armhf 用户态（最大的坑）

```
$ uname -m        → aarch64        （内核 64 位）
$ file /bin/busybox → ELF 32-bit ARM  （用户态 32 位）
$ /lib/ld-linux-armhf.so.3           （armhf 动态链接器）
```

**含义**：内核虽是 64 位，但所有用户态程序是 32 位 ARM（armhf）。
交叉编译必须 `GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0`，编出 32 位 ELF。
若编成 arm64，扔进设备会报 `exec format error`。
验证产物：`d[4]==1`（ELF class=32bit）、`d[18]==0x28`（machine=ARM）。

---

## 三、UBI 分区与"只读卷"问题

```
mtd4 system0  UBI  系统A
mtd5 system1  UBI  系统B（优先启动）
mtd6 opt      UBI  /opt（ubi2_0）
mtd7 data     UBI  /data（ubi1_0, rw）
```

- `/` 挂载为 `ubi0:rootfs (ro)`——system 分区的 rootfs 是**只读固化卷**，无法直接改文件
- `/opt` 挂载为 `/dev/ubi2_0 on /opt (ro)`——默认也是只读，需 `mount -o remount,rw /opt`
- 想改 `/etc/inittab` 必须重打包整个 UBIFS 镜像（需要 mkfs.ubifs + 精确 PEB/LEB 参数），Windows 上无此工具 → 放弃改 inittab 路线

---

## 四、拿到持久 root shell 的正解：nand_env 等长注入

### 尝试过但失败的路线
1. **改 inittab**：rootfs 只读 + UBIFS 压缩存储，明文搜不到 `rlogin`；无 mkfs.ubifs 重打包 → 失败
2. **U-Boot 短接 + setenv**：窗口极窄（bootdelay=0），且命中那次 NAND 损坏，`saveenv` 报 `MMC init failed` → 失败

### 成功的路线
修改 `/dev/nand_env`（U-Boot 环境分区）：

```python
OLD = b"init=/sbin/init"
NEW = b"init=/bin/sh   "   # 必须等长！15 字节，空格补齐
```

- 同时替换 `bootargs`、`initargs`、`initargs1` 三处
  - 关键坑：Amlogic storeboot 会按 `boot_part` 用 `initargs`/`initargs1` **覆盖** `bootargs`
  - 只改 bootargs 不够，必须把 initargs/initargs1 也改，否则切 system1 后仍被覆盖
- **CRC32 重算**：env 结构 `env_t{crc, data[ENV_SIZE]}`
  - `crc = zlib.crc32(data[4:65536]) & 0xffffffff`
  - 覆盖 data 从第 4 字节到 65536（不含前 4 字节 CRC 本身）
- **致命坑**：首次 dump 只有 65533 字节（串口传输截断丢 3 字节），导致 CRC 怎么算都不对；完整 dump 65536 字节后匹配
- `ubootenv` 工具可读写 env 并自动处理 CRC，但裸写 `/dev/nand_env`（dd）不会重算 CRC，需手动

### 恢复
用备份的 `nand_env_clean.bin` 写回前 1024 字节即可还原（用户曾误跑 restore.py，检查后重打 patch）。

---

## 五、rlogin challenge-response 认证逆向

设备串口登录不直接给 shell，而是先要 `rid`，输入正确 `rcode` 才进。

### 逆向方法
- 从同款设备的开源仓库 clone 到 `rlogin_crack/`，拿到同架构 ARM 的 `rlogin` 二进制
- 用 `capstone`（反汇编）+ `pyelftools`（ELF 解析）逆向 `check_sum` 和 `static_pass` 函数

### 逆向结果
```python
STATIC_PASS = "<32 位 hex，从固件 static_pass 函数提取，不入库>"  # 二进制内固定值

def calc_rcode(rid):
    # buf = "rlogin" + static_pass + rid
    # rcode = md5(buf).digest()[:4] 的 8 字符 hex
    return ''.join('%02x' % c for c in
                   hashlib.md5(('rlogin' + STATIC_PASS + rid).encode()).digest()[:4])
```

- `rid` 格式：`fid_随机hex`，来自 `/data/etc/bdinfo`
- 触发 rid：在 rlogin 提示符按 Ctrl+C 再回车
- 登录流程封装在 `rlogin_shell.py`

### stdout/stderr 坑
`rlogin` 调用的 `/bin/sh` 的 **stdout 未连串口，stderr 连着**。
所以所有命令输出必须加 `1>&2` 才能在串口看到。`rlogin_shell.py` 的 `cmd()` 自动处理。

---

## 六、串口可靠传输大文件

### 问题
- 大文件直接串口发 → tty 缓冲区死锁，中途卡住
- BusyBox 无 `rz/sz`，无 `scp`（初期）

### 方案（serial_send3.py）
1. PC 端 gzip 压缩（5.4MB → 2.2MB）
2. 分成 6KB 块
3. 每块 uuencode 编码，按 256 字节/片、15ms 间隔发送（防 tty 溢出）
4. 设备端 `cat > file.uu` 流式接收
5. `uudecode` + `cat >> gz` 追加，每块校验累计字节数
6. 全部完成后 `gzip -d` 解压，`md5sum` 校验

### 坑
- Git Bash 会把 `/opt/xxx` 参数转成 `D:/Program Files/.../opt/xxx` → 所有调用加 `MSYS_NO_PATHCONV=1`
- 文本传输 `split("\n")` 会多一个换行 → 用 `splitlines()`
- 内核 UBIFS 坏块日志刷屏 → `echo 0 0 0 0 > /proc/sys/kernel/printk` + `dmesg -n 0`

---

## 七、交叉编译工具链

- Go 1.23.5 装在 `toolchain/go/`（Windows 版 go.exe）
- 编译命令：`GOOS=linux GOARCH=arm GOARM=7 CGO_ENABLED=0 go build -ldflags="-s -w"`
- 纯标准库，无 CGO 依赖 → 静态链接，扔进 /opt 即可运行
- 编译产物用 gzip 压缩后串口传输

---

## 八、音频能力

- 录音：`/usr/bin/tinycap file.wav -D 0 -d 0 -c 1 -r 16000 -b 16 -T 5`
- 播放：`/usr/bin/tinyplay file.wav -D 0 -d 0`
- **无 aplay**（探测时列出的 aplay 在 emergency shell 环境有差异，实际正常系统用 tinyplay）
- 声卡：AML-AXGSOUND，PDM 麦克风输入
- 输出采样率 24kHz（grok-tts 输出），设备 tinyplay 可直接播 WAV

---

## 九、API 网关的"账号池"概念（omnirouter.vip 踩坑）

New API 类网关的错误信息分层，能精确定位问题：

| 错误 | 含义 | 归属 |
|---|---|---|
| `Invalid token` (401) | key 本身无效 | 用户 key |
| `model_not_found` (404) | 模型名不对/分组无此模型 | 模型配置 |
| `No available channel under group default` (503) | 分组没绑定该模型通道 | 服务端渠道配置 |
| `no available chat account / 暂无可用账号` | 模型通道有，但上游账号池空/耗尽 | 服务端账号池 |

排查顺序：先看 `/v1/models` 能否列出模型 → 再 Chat 文本 → 最后 STT/TTS/全模态。
`/chat/completions`（无 `/v1`）返回的是官网 SPA 网页，不是 API——别被误导。

---

## 十、方法论沉淀

1. **先探测再动手**：`capability_probe.py` 只读实测所有能力，避免盲目改机
2. **完整备份先行**：6 分区镜像 + env 全部 MD5 校验，任何操作可回退
3. **错误信息分层解读**：从 HTTP 状态码和 error code 精确定位是哪一层的问题
4. **逐步验证**：每个阶段（shell、编译、传输、联网、API）单独验证通过再进入下一步
5. **夜间静默约束**：语音输出测试用 `-no-audio` 只生成文件不播放，避免扰民

---

## 补充：tinycap 限时参数是小写 -t（不是 -T）

在设备端做语音全流程验证时发现，录音一直无法停止（in.wav 增长到 2.6MB，客户端卡在录音阶段）。

### 根因
- 代码里用的是 `tinycap ... -T 5`（大写 T），但该 tinycap（2018 版，18896 字节）不认识大写 -T，参数被忽略，导致无限录音。
- 用 `strings /usr/bin/tinycap | grep Usage` 找到真实用法：
  `tinycap file.wav [-D card] [-d device] [-c channels] [-r rate] [-b bits] [-p period_size] [-n n_periods] [-t time_in_seconds]`
- 限时参数是**小写 `-t`**。

### 验证
`tinycap /tmp/lt.wav -D 0 -d 0 -c 1 -r 16000 -b 16 -t 4` → 生成 131116 字节（16000Hz×2B×4s），进程自动退出。✅

### 附带发现
- 设备无 `timeout` 命令；SIGINT 也不能让 tinycap 收尾。
- 因此客户端 record() 改为：用小写 `-t`，并加 Go 定时器兜底（secs+3 秒后强制 Kill），防止参数再次失效时永久卡住。
- 设备内核日志刷屏可 `echo 0 0 0 0 > /proc/sys/kernel/printk` 关闭（`dmesg -n 0` 在此设备报 Invalid argument）。
- Go armhf 程序录音时内核会打印 `syscall 434` 警告（time64 相关），非致命，程序继续运行。
