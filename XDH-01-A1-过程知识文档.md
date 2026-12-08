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

---

## 补充：TTS 24kHz 与声卡 16kHz 不匹配（白天放开声音才暴露）

夜间用 `-no-audio` 只能验证到"WAV 生成成功"，**覆盖不到 tinyplay 打开声卡**。
白天放开播放后立刻失败：

```
TTS 音频 405644 字节, 头=RIFF
播放: tinyplay /tmp/llm_client/out.wav
failed to open for pcm 0,0
错误: 播放失败: exit status 1
```

### 定位过程（逐步排除）
1. WAV 头合法：`RIFF/WAVE/fmt 16/PCM/1ch/24000Hz/16bit/data`，字节数与 byte rate 都对。
2. 设备未被占用：`/proc/asound/card0/pcm0p/sub0/status` = `closed`；`hardware` 进程（被 `kill -STOP`）的 fd 里没有 snd 节点。
3. 临时 `kill -CONT hardware` 后仍失败 → 与灯常亮冻结无关。
4. 试 `-r 48000/16000/44100`、`-c 2`、`-b 32`、`-p 256` 全部失败；注意该版 tinyplay 的
   usage 与实际选项表不一致（`-b` 报 `unknown option`），命令行覆盖不可靠。
5. **决定性对照**：用 tinycap 刚录的 `/tmp/wb_t.wav`（16kHz）播放 → 成功
   （`tdm playback enable → stop`）；TTS 的 24kHz WAV → 必失败。
6. 把 TTS WAV 头里的 rate 用 `dd` 改成 16000 再播 → **成功**。

结论：**A113X 的 TDM 声卡 `hw_params` 只接受 16000Hz**。录音内核日志也印证了原生配置
（`lrclk(16000)`、`slots(2)`、`slot_width(32)`）。播放失败时内核只打印
`frddrs[0] registered → released`，连 `aml_dai_set_tdm_sysclk` 都没走到。

### 为什么不能只改 WAV 头
改头只是骗过 `pcm_open`，但数据仍是 24000 个采样/秒，声卡按 16000 播放 →
**语速变慢 1.5 倍、音调变低**，不是正确结果。必须对 PCM 数据做重采样。

### 最终解法（客户端 v2.3-voice）
`play()` 之前调用 `resampleToDeviceRate()`：
- 扫描 chunk 找 `fmt`/`data`（TTS 头可能带额外 chunk，不能写死 44 字节偏移）
- 按 `pos = i*srcRate/dstRate` + 小数部分线性插值，把 24kHz 抽成 16kHz
- 重写标准 44 字节头：**stereo / PCM16 / 16000Hz / byte rate 64000 / block align 4**
- 已是 16kHz stereo 则跳过（幂等）；单元测试验证帧数、头字段、L/R 一致、文件长度、二次调用不变

### 第二层坑：输出必须立体声（否则时长/音调再砍半）
改完采样率后虽然能出声，但内核日志显示 `lrclk(16000)` 正确、播放时长却只有一半：
一段 5.7 秒的 TTS 只播了 2.82 秒。原因是 **tinyplay 固定按 2ch 消耗数据**
（内核 `slots(2)`），打印 `2 ch` 也印证了这点；给它 mono 数据时，91600 个样本
被当作 45800 个 stereo 帧 → 时长与音调同时压缩一半。试 `-c 1` 无效（三种参数
播放时长都是 2.82 秒）。

正解：**每个重采样后的样本复制成 L/R 两声道**，数据体积翻倍，`frames = data/4`
才等于真实帧数。对照验证：1 秒 stereo/16k 测试音实测播放 0.90 秒 ✅；
同长度 mono 会被压成约 0.45 秒。

### 另一个基础库 bug（同批修复）
`rlogin_shell.py` 的 `cmd()` 无条件给命令追加 `1>&2`，会把用户写的
`echo ... > /tmp/llm_trigger` 覆盖成 `echo ... > /tmp/llm_trigger 1>&2`，
**触发文件根本没写进去**，表现是"命令发了但设备毫无反应"。
现改为：命令里只要含任何重定向（`>` / `>>` / `1>&2` / `2>&1`）就原样发送。
需要精确控制时用 `raw_cmd()`。这个坑排查时很隐蔽，务必注意。

---

## 补充：麦克风在 PCM device 2（PDM），`-d 0` 录出来是纯静音

白天第一次真人测试，现象是"说话后没有任何回答"：
`/tmp/llm_answer` 里停在 `[2/3] 语音识别（Whisper）...`，日志报
`STT 失败: Post .../audio/transcriptions: dial tcp ...: i/o timeout`。

一开始怀疑网络（WiFi -69dBm，确实偶发抖动），但把录好的 `in.wav` 直接
curl 打 STT 时接口 200 正常返回 `{"text":""}` —— 于是转向检查录音内容。

### 关键判据：统计 PCM 峰值

设备上没 python/numpy，用 busybox 的 `od + awk` 就能算（注意本机 awk
**没有编译 math 支持**，`sqrt()` 会报 `Math support is not compiled in`，
改用"最大绝对值 + 平均绝对值 + 超阈值计数"）：

```sh
od -An -v -td2 -j44 /tmp/llm_client/in.wav | awk '
{for(i=1;i<=NF;i++){v=$i<0?-$i:$i; if(v>m)m=v; s+=v; n++; if(v>300)a++}}
END{printf "n=%d max=%d avgabs=%.0f >300:%d\n", n,m,s/n,a}'
```

结果 `max=1`：15 秒 24 万个采样点，峰值只有 1（满量程 32767）——**数字静音**。
文件大小完全正常（483372 字节 ≈ 15.1 秒 @16k mono），所以只看文件长度永远发现不了。

### 声卡结构

```
cat /proc/asound/pcm
00-00: TDM-A-dummy multicodec-0 : playback 1 : capture 1
00-01: TDM-B-dummy dummy-1      : playback 1 : capture 1
00-02: PDM-dummy dummy-2        :          capture 1     ← 真麦克风
```

逐个设备录 3 秒比对：

| 设备 | 峰值 | 平均绝对值 |
|---|---|---|
| `-d 0` TDM-A | 1 | 1 |
| `-d 1` TDM-B | 0 | 0 |
| `-d 2` PDM | **32765** | **5447** |

麦克风挂在 PDM 上，而客户端原来写死 `-d 0`，等于一直在录一个没接麦克风的
dummy 通道。**播放仍用 `-d 0`**（那条通路是好的，已验证）。

### 修复（客户端 v2.4-voice）

- 配置项 `record_dev`（默认 `2`），`record()` 用 `-d $record_dev`
- 录音后调 `wavPeak()` 检查峰值，`< 30` 直接报
  `录音是全静音（峰值 N），检查 record_dev 是否指向真实麦克风`，
  不再把静音白白送去 STT
- `wavPeak()` 用 `findDataChunk()` 定位 data 块（WAV 头可能带额外 chunk）
- STT 改为重试 3 次（间隔 2 秒）：这条 WiFi 链路偶发 SYN 丢失，
  单次失败就作废一整轮 15 秒录音代价太大

### 教训
"文件大小正确" ≠ "内容正确"。音频链路的验证必须看**电平**，
录音看峰值、播放看内核 `lrclk()` 与 `tdm playback enable→stop` 的时长。
