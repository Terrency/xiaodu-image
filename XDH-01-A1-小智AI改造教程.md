# 小度 XDH-01-A1 爆改「小智 AI」语音助手 · 实施教程

> 目标：保留这台旗舰版的**音腔 + 喇叭 + 12V 供电**，把原厂 A113X/DuerOS 主板换掉，塞进 ESP32-S3，让喇叭 + 麦克风变成一台可接入任意大模型（DeepSeek / Qwen / 豆包 …）的语音对话助手。
>
> 资料核对时间：2026-12-05。项目迭代很快，命令/字段以文中给出的仓库 README 为准。

---

## 0. 先看清全局架构

```
┌─────────────── 音箱本体（你保留的）───────────────┐
│  12V/1A 电源 ──► DC-DC 降压 ──► 5V / 3.3V        │
│  大音腔 + 喇叭（原厂，音质底子好）                  │
│  顶盖麦克风孔 / 实体按键（可复用）                  │
└──────────────────────┬───────────────────────────┘
                       │ 飞线 / 接线
┌───────────────▼───────────────────────────┐
│ ESP32-S3 DevKitC-1（主控）                 │
│  ├─ INMP441 数字麦克风（听）               │
│  ├─ MAX98357A 数字功放 → 原喇叭（说）       │
│  ├─ 按键（唤醒/打断/音量）                  │
│  └─ Wi-Fi（连服务器）                      │
└──────────────────────┬────────────────────┘
                       │ WebSocket / MQTT+UDP（局域网）
┌───────────────▼───────────────────────────┐
│ 服务器（二选一）                           │
│  ① 官方云 xiaozhi.me —— 最快验证，免费      │
│  ② 自建 xiaozhi-esp32-server —— 接自己的LLM │
│     ASR( FunASR ) + LLM( DeepSeek ) + TTS   │
└────────────────────────────────────────────┘
```

**分工**：ESP32 只负责唤醒、录音、Opus 压缩、播放、按键；"听懂 + 组织回答"全在服务器。所以 ESP32 侧不用跑模型，16MB Flash + 8MB PSRAM 足够。

---

## 1. 两条实施路径，先选一条

| 路径 | 做法 | 优点 | 缺点 | 适合谁 |
|---|---|---|---|---|
| **A. 通用板 + 面包板/洞洞板**（本教程主线） | ESP32-S3 DevKitC + INMP441 + MAX98357A，飞线接进音箱 | 全部开源、资料最多、成本最低（约 ¥60–100）、坏了好换 | 要自己接线、走线要花心思 | **第一次动手，强烈推荐** |
| B. 小度专用集成板 | 网上"小度蓝牙音箱改装板"（ESP32-S3R8 + ES8311/ES7210 + AXP173） | 集成度高、按键/电池管理现成 | 源码/PCB 是**付费套件**，非公开仓库；且案例改的是带电池蓝牙款，非你这台插电款 | 想一步到位、愿意付费 |

> 建议：先走 A，用面包板在外面跑通（不拆机），确认语音链路 OK，再决定要不要拆机装进去或升级到 B。

---

## 2. 硬件采购清单（路径 A）

| 元件 | 规格要求 | 数量 | 参考价 | 说明 |
|---|---|---|---|---|
| ESP32-S3 开发板 | DevKitC-1，**16MB Flash + 8MB PSRAM** | 1 | ¥30–50 | 低于此规格慎买；认准 S3，不是 C3/普通 32 |
| INMP441 麦克风模块 | I2S 输出 | 1 | ¥5–10 | 若想用唤醒+打断，一个够；要 AEC 全双工才需要双麦 |
| MAX98357A 功放模块 | I2S，支持 4/8Ω | 1 | ¥5–10 | 直接推原喇叭 |
| DC-DC 降压模块 | 12V → 5V（≥1A） | 1 | ¥5–10 | 把音箱的 12V 降到 5V 给整系统供电 |
| OLED 显示屏（可选） | 0.96" I2C，SSD1306 128×64 | 1 | ¥8–15 | 显示状态/表情/Wi-Fi 信号，不是必须 |
| 轻触按键 | 4 脚 | 2–3 | ¥1 | 唤醒/打断、音量+/- |
| 面包板 + 杜邦线 | — | 1 套 | ¥10 | 先外部验证用 |
| USB 数据线 | 能传数据（不是纯充电线） | 1 | ¥5 | 烧录用 |
| 万用表 | — | 1 | — | 测喇叭阻抗、查短路，必备 |

**合计约 ¥60–100**（不含万用表）。

关于这台机（XDH-01-A1）的已知参数：
- **供电：12V / 1A 圆口 DC**（产品页明确），所以必须降压，不能把 12V 直接进 ESP32。
- 喇叭：单声道，具体阻抗/功率**拆机后用万用表量**（一般 4Ω 或 8Ω），MAX98357A 都支持。
- 音腔：带被动低频振膜，音质底子好，这是这台机最值得保留的部分。

---

## 3. 接线（面包板方案，官方 v0.3+ 引脚）

> 以下引脚适用于 **ESP32-S3-DevKitC-1（44 脚标准版 / 果云 42 脚版）** 烧官方面包板固件。自己编译时 GPIO 可改。

### 3.1 音频（Simplex 模式，最易接）

| ESP32-S3 | INMP441 麦克风 | 说明 |
|---|---|---|
| GPIO4 | WS | 数据选择 |
| GPIO5 | SCK | 位时钟 |
| GPIO6 | SD | 数据输出 |
| 3V3 | VDD | 供电 |
| GND | GND | 地 |
| （短接） | L/R → GND | 单声道 |

| ESP32-S3 | MAX98357A 功放 | 说明 |
|---|---|---|
| GPIO7 | DIN | 数字信号 |
| GPIO15 | BCLK | 位时钟 |
| GPIO16 | LRC | 左右时钟 |
| 3V3（或 5V） | VIN | 供电 |
| GND | GND | 地 |
| （短接） | SD → GND | 使能（有些模块默认已接） |
| （短接） | GAIN → GND | 增益，BGA 小芯片可不接 |
| 功放 OUT+ / OUT- | 喇叭 + / - | 输出接原喇叭 |

### 3.2 可选外设

| ESP32-S3 | 模块 | 引脚 |
|---|---|---|
| GPIO41 | OLED SDA | I2C 数据 |
| GPIO42 | OLED SCK | I2C 时钟 |
| GPIO0（BOOT） | 按键 → GND | 唤醒 / 打断 |
| GPIO39 | 按键 → GND | 音量减（长按静音） |
| GPIO40 | 按键 → GND | 音量加 |

### 3.3 供电怎么接（针对插电的 XDH-01-A1）

```
音箱 12V 圆口 ─┬─► DC-DC 降压模块 IN
               │   DC-DC OUT(5V) ─┬─► ESP32 的 5V/VIN 引脚
               │                   └─► MAX98357A VIN（若你要 5V 推力）
ESP32 3V3 ─────┴─► INMP441 VDD、OLED VCC
所有模块 GND ───── 共地（务必共地，否则音频噪声/无输出）
```

> ⚠️ 上电前用万用表蜂鸣档确认 **GND 与 5V/3V3 之间没有短路**——接错短路会烧板子（有人因面包板供电孔正负极短路烧过两块板）。

---

## 4. 固件烧录（免开发环境，先用这条）

**先不拆音箱**，纯外部烤机验证。

### 4.1 下载固件
打开 `github.com/78/xiaozhi-esp32/releases`，找**对应板型**的固件包：
- 面包板 / DevKitC 方案 → 下载标注"面包板 / breadboard"的固件（zip 内含 `merged-binary.bin` 合并包，只烧这一个文件）。
- 若买了成品开发板（如立创实战派），下载其型号对应的固件（如 `lichuang-dev`）。

> 注意：新固件基于 **ESP-IDF 6.x**，旧的 5.x 教程里"选板型"的菜单细节可能不同，以仓库 README 为准。

### 4.2 烧录（三选一）
1. **网页烧录（最简单）**：小智官网 xiaozhi.me 提供网页版烧录工具，浏览器打开，选固件、选串口、点烧录。
2. **Flash Download Tool 3.9.7（Windows）**：
   - ChipType=ESP32-S3，WorkMode=Develop，LoadMode=UART
   - 加载 `merged-binary.bin`，地址填 `0x0`，勾选复选框
   - **固件和工具路径不要有中文**（否则加载 bin 报错）
   - 装 CH340/CP210x 驱动，设备管理器确认 COM 口；**用能传数据的线**，先按 BOOT 再插电进下载模式
3. **esptool（命令行 / Mac）**：
   ```bash
   esptool.py --chip esp32s3 -p <串口> write_flash 0x0 merged-binary.bin
   ```

### 4.3 首次配网 + 连官方云（最快听到声音）
1. 上电，板子开热点或用 BluFi；手机连热点，填 2.4G Wi-Fi 的 SSID/密码（**5G 多数 ESP32 进不去**）。
2. 去 `xiaozhi.me` 注册账号（个人免费），绑定设备，选一个模型（如 Qwen 实时模型）。
3. 喊唤醒词「小智小智」→ 说话 → 几秒内语音回答。能对话就说明整条链路 OK。

> 这一步先跑通，再往下接自己的 LLM。别一上来就搭服务端，排错成本高。

---

## 5. 接入自己的 LLM（私有服务端）

官方云够用，但想用 DeepSeek / 自定义人设 / 本地数据，就自建服务端。官方推荐 Python 版 `xinnan-tech/xiaozhi-esp32-server`（MIT，华南理工刘思源团队），用 Docker 最省事。

### 5.1 最简 Docker 部署（只跑 server）

**① 装 Docker**（略，Linux/Windows Docker Desktop 均可）。

**② 建目录结构**
```bash
mkdir -p xiaozhi-server/data xiaozhi-server/models/SenseVoiceSmall
```

**③ 下载语音识别模型**（默认本地 FunASR，约几百 MB）
- 魔搭：`https://modelscope.cn/models/iic/SenseVoiceSmall/resolve/master/model.pt`
- 或百度网盘（提取码 qvna）：见仓库 Deployment.md
- 下载后放到 `models/SenseVoiceSmall/model.pt`

**④ 下载两个配置文件**
- `docker-compose.yml` → 放到 `xiaozhi-server/` 根目录
- `config.yaml` → 放到 `xiaozhi-server/data/`，重命名为 `.config.yaml`（注意前面有点）

（都在仓库 `xiaozhi-server/` 目录下，点 RAW 下载。）

**⑤ 配置 `.config.yaml`：把 LLM 换成 DeepSeek**

在 `data/.config.yaml` 里（只写要覆盖的项，其余走默认），核心结构：
```yaml
server:
  websocket: ws://<你的局域网IP>:8000/xiaozhi/v1/

selected_module:
  ASR: FunASR
  LLM: DeepSeekLLM
  TTS: EdgeTTS          # 免费，无需密钥

LLM:
  DeepSeekLLM:
    api_key: sk-你的DeepSeek密钥
    base_url: https://api.deepseek.com/v1
    model_name: deepseek-chat

prompt: |
  你是小智，一个简洁、幽默的语音助手。用中文口语化回答，不要太长。
```
> ⚠️ 字段名/模块名以仓库最新 `config.yaml` 里的注释为准（项目迭代快）。任何 OpenAI 兼容接口都能接，DeepSeek/Qwen/智谱/LM Studio 都行。TTS 用 EdgeTTS 免费；想要更自然音色可换火山引擎等。

**⑥ 启动**
```bash
cd xiaozhi-server
docker compose up -d
docker logs -f xiaozhi-esp32-server
```
看到类似日志即成功：
```
OTA接口是   http://192.168.x.x:8003/xiaozhi/ota/
Websocket地址是 ws://192.168.x.x:8000/xiaozhi/v1/
```
> Docker 日志里的地址可能不准，**以电脑实际局域网 IP 为准**：`ws://<电脑IP>:8000/xiaozhi/v1/`，OTA `http://<电脑IP>:8003/xiaozhi/ota/`。

### 5.2 让设备指向你的服务器（免改固件）

1. 确认设备烧的是 **1.6.1 以上**预编译固件。
2. 设备进配网模式 → 页面顶部点「**高级选项**」→ 填入 OTA 地址 `http://<电脑IP>:8003/xiaozhi/ota/` → 保存 → 重启。
3. 浏览器打开该 OTA 地址，显示"OTA接口运行正常，websocket集群数量：X"即通。
4. 唤醒小智，服务端日志出现连接即成功。

> 自建服务端的完整功能（多用户、智控台、声纹、知识库、MCP）走"全模块安装"，见仓库 `Deployment_all.md`。起步先用最简版。

---

## 6. 进阶：自己编译固件（要改唤醒词 / 引脚 / 板型时）

官方已打包好预编译固件，多数人**不用编译**。若要定制：

```bash
git clone https://github.com/78/xiaozhi-esp32.git
cd xiaozhi-esp32
# 安装 ESP-IDF v6.0.1+（推荐 release/v6.1 分支）；5.x 已不支持
idf.py set-target esp32s3
idf.py menuconfig
```
menuconfig 里重点：
- `Xiaozhi Assistant → Board Type`：选你的板（面包板/对应开发板）
- `ESP Speech Recognition`：选唤醒词（如"小智小智"）
- 自定义服务器：OTA/WebSocket 地址（或按 5.2 在配网高级选项里填，免编译）

```bash
idf.py build
idf.py -p <串口> flash monitor
```
- 编译报错先 `idf.py fullclean` 再 build；切换 SDK 后要在 ESP-IDF 目录 `git submodule update --init --recursive` 并 `source export.sh`。
- Linux 比 Windows 编译快、坑少。

---

## 7. 装进音箱外壳（机械改造）

外部跑通后再拆机装进去：

1. **拆机**：底部防滑垫下 4 颗十字螺丝 → 开面盖 → 主板与喇叭腔分置两边 → 拆屏蔽罩 → 顶盖背面"心形"小板是 **麦克风 + 按键**，底部小板是 DC 电源输入（圆口 DC + 一个 Micro USB）。
2. **保留**：喇叭腔（含被动振膜）、圆口 DC 电源座、顶盖麦克风孔与按键。
3. **拆除/断开**：原 A113X 主板（DuerOS 那块）不再使用。
4. **供电**：从 DC 电源座引 12V → DC-DC 降压 → 给 ESP32/功放供电（见 3.3）。
5. **喇叭**：把 MAX98357A 的 OUT± 接到原喇叭两根线（极性反了只是相位反，不影响出声）。
6. **麦克风**：把 INMP441 的进声孔对准顶盖原麦孔固定（可用热熔胶），线尽量短、远离功放和天线。
7. **按键**：复用顶盖实体按键 → GPIO0（唤醒/打断）、GPIO39/40（音量）。
8. **固定与散热**：ESP32 + 功放用扎带/热熔胶固定在腔体外空闲处，别挡住振膜；降压模块注意散热。

> 音腔是这台机的灵魂，接线别破坏腔体密封，否则低频会漏、音质大幅下降。

---

## 8. 调试验证清单（按顺序排错）

| 步骤 | 现象 | 不正常怎么办 |
|---|---|---|
| ① 上电 | 指示灯/OLED 有反应 | 查供电、共地、是否短路 |
| ② 联网 | OLED 显示 Wi-Fi 信号强 | 确认 2.4G；信号弱影响体验；4G 模块天线远离麦克风 3cm 以上 |
| ③ 唤醒 | 喊「小智小智」灯亮/亮屏 | 确认唤醒词配置；麦克风 L/R、WS/SCK 接线 |
| ④ 对话 | 说完几秒内语音回答 | 看服务端日志；检查 OTA/ws 地址、API Key、TTS |
| ⑤ 打断 | 说话中按键能打断 | 按键接 GPIO0；固件 ≥0.3.1 |

服务端侧常见问题（见仓库 `FAQ.md`）：识别成韩/日文、TTS 超时、"文件不存在"、4G 连不上自建服务等。

---

## 9. 跑通之后可以玩的

- **换人设/音色**：服务端 `prompt` 字段 + TTS 音色（EdgeTTS 免费或火山克隆）。
- **自定义唤醒词**：固件 menuconfig 选，或用网页版自定义资源生成器（唤醒词/字体/表情/背景）。
- **MCP 控家电**：设备端 GPIO 控灯/舵机；云端 MCP 接 Home Assistant / 米家 / 联网搜索 / 知识库。
- **局域网/离线**：唤醒在本地；对话内容走网络。要完全离线得本地跑 ASR+LLM+TTS（门槛高，效果降级，不推荐起步就做）。

---

## 10. 关键资料入口（收藏）

- 小智固件：`github.com/78/xiaozhi-esp32`（文档 docs.xiaozhi.me；国内镜像 gitcode.com/GitHub_Trending/xia/xiaozhi-esp32）
- 官方烧录/接线教程：`xiaozhi.me/xz-docs`（面包板接线、ESP-IDF 编译）
- 私有服务端：`github.com/xinnan-tech/xiaozhi-esp32-server`（README / Deployment.md / FAQ.md）
- 免编译配置自定义服务器：仓库 `docs/firmware-setting.md`
- 自定义资源生成器：`github.com/78/xiaozhi-assets-generator`

---

### 一句话行动顺序
**买件 → 面包板接线（第3节）→ 烧预编译固件连官方云听响（第4节）→ 搭 Docker 服务端接 DeepSeek（第5节）→ 全跑通后拆机装壳（第7节）。**

先把第 4 节跑通，卡在哪一步把现象发我，我帮你对着排。
