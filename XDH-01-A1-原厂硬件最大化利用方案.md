# XDH-01-A1 原厂硬件最大化利用方案 · DuerOS 技能转发接入外部 LLM

> 目标：**不拆机、不刷机、不换主控**，100% 保留原厂硬件（麦克风阵列、A113X、功放、音腔、按键、电源、红外），只把"大脑"换成外部 LLM。
>
> 核对时间：2026-12-05。

---

## 0. 为什么这条路最符合"利用原生硬件"

| 方案 | 原生硬件利用率 | 代价 |
|---|---|---|
| **DuerOS 技能转发**（本文） | **≈100%**：声学前端（3×PDM 麦 + AC108 波束成形/AEC）、主控、功放、音腔、按键、电源、红外全部保留并发挥作用 | 触发式交互、依赖百度云、老机型支持需实测 |
| 刷机探路 | 约 90%：硬件全留，但系统被换、且终点只是 shell | 焊接+逆向，128MB NAND 装不下第三方系统 |
| ESP32 接管 | 约 30%：只留音腔/喇叭/电源/按键，弃用原厂主控和麦克风阵列 | 买件+焊接+写驱动，AEC/波束成形全丢 |

**关键认知**：这台机最值钱的原生硬件不是喇叭，是**原厂远场语音前端**——3 颗 PDM 麦 + AC108 做的波束成形和回声消除，是 A113X 上跑的成熟算法。ESP32 方案和刷机方案都把它浪费了。技能转发方案让它继续工作，你只接管"回答内容"。

---

## 1. 先做可行性验证（最重要，别跳过）

2018 年的机器，最大的不确定性是：**百度是否还支持这台老机的自定义技能**。先用 10 分钟验证，别急着写代码。

1. 用**百度账号**登录 DuerOS 技能开放平台（DuerOS Bots Platform，DBP）。
2. 完成**开发者认证**——注意：多个资料显示申请自定义技能可能需要**企业/公司认证**，个人认证能否建技能以平台当前规则为准。先确认你的账号能进"创建新技能"。
3. 在控制台点「创建新技能」→ 类型选「自定义 → 从头开始」，填技能名称和**调用名称**（如"小问""问答助手"；不能带"小度"、不能同音重复）。
4. 关键一步：你的音箱用**同一个百度账号**登录，对音箱说「**小度小度，打开<调用名称>**」——看它能否识别并触发。
   - 能触发 → 平台支持这台机 → **继续**。
   - 提示"未找到该技能"或"该设备不支持" → 老机型被平台放弃 → 此路不通，退回刷机/ESP32 方案。

> 服务器地址必须是 **HTTPS**。本地调试用内网穿透（frp / ngrok / cloudflared tunnel）拿到一个 https 地址；正式用建议买个云服务器或走百度云 CFC 函数计算。

---

## 2. 服务端实现（Flask 骨架）

技能平台会向你的 HTTPS 地址 POST 一段 JSON（含用户说的话 `query` / `utterance`，字段以平台实际协议为准）。你返回一段文本，平台交给原厂 TTS 播报。

```python
# server.py  ——  依赖: pip install flask requests openai
from flask import Flask, request, jsonify
from openai import OpenAI
import os

app = Flask(__name__)

# 用 OpenAI 兼容接口接任意 LLM；DeepSeek / Qwen / 智谱都支持
client = OpenAI(
    api_key=os.getenv("LLM_API_KEY", "sk-你的密钥"),
    base_url=os.getenv("LLM_BASE_URL", "https://api.deepseek.com/v1"),
)
MODEL = os.getenv("LLM_MODEL", "deepseek-chat")

SYSTEM_PROMPT = """你是小度音箱上的语音助手。
用中文口语化回答，简洁（一般不超过80字），不要markdown、不要列表、不要特殊符号。
你是给耳朵听的，不是给眼睛看的。"""

@app.route("/dueros", methods=["POST"])
def dueros():
    data = request.get_json(force=True, silent=True) or {}
    # 字段名按平台实际协议调整：常见是 query / utterance / slots.user_utterance
    text = (data.get("query") or data.get("utterance")
            or data.get("slots", {}).get("user_utterance", ""))
    if not text:
        return jsonify({"reply": "我没听清，请再说一遍"})

    try:
        resp = client.chat.completions.create(
            model=MODEL,
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": text},
            ],
            timeout=4.5,   # 关键：技能平台通常 5 秒超时，留余量
            max_tokens=200,
        )
        answer = resp.choices[0].message.content.strip()
    except Exception as e:
        app.logger.warning(f"LLM error: {e}")
        answer = "抱歉，我这边开小差了，请再说一次"

    # 裁剪 + 去掉不适合播报的字符
    answer = answer.replace("*", "").replace("#", "")[:200]
    # 返回结构按平台协议调整；这里用最通用的 reply 字段示意
    return jsonify({"reply": answer})

if __name__ == "__main__":
    # 本地调试；正式用 gunicorn + nginx + HTTPS
    app.run(host="0.0.0.0", port=8443, ssl_context=("cert.pem", "key.pem"))
```

**返回格式必须严格匹配 DuerOS 技能协议**（不同技能类型字段不同）。在技能控制台的"配置服务"里填 HTTPS 地址后，用平台的**模拟器**先测通，再上真机。

### 让它支持多轮对话
技能默认单次问答。要做连续对话：
- 在服务端维护 `session_id → 历史消息` 的字典（生产环境用 Redis），把上下文带进 `messages`；
- 或开技能的 `shouldEndSession: false` + 多轮意图（平台支持的话）。

### TTS 的两种选择
1. **用原厂百度 TTS**（推荐，最省事）：服务端只返回文本，平台用自带 TTS 播。音色是百度默认的，但完全不碰硬件。
2. **自定义音色**：服务端调 EdgeTTS / 火山 TTS 生成音频，返回音频 URL 给技能播放。延迟更高，但音色可选。

---

## 3. 让交互更像"真助手"（不刷机的前提下）

技能是触发式的，每次要喊「打开XX」。几个改善技巧：

- **缩短调用名**：如"小问""帮我问"，减少口令长度。
- **配置意图和词槽**：在技能控制台配置常见问法（"问一下……""帮我查……"），提高识别率。
- **用"连续对话"配置**：部分技能类型支持多轮，配合服务端 session 实现几轮追问。
- **配合红外**：这台机带红外遥控家电，技能里可以加控制意图，让 LLM 顺带做家居控制（原厂硬件又被利用了一层）。

---

## 4. ADB 辅助：不改系统也能多做的事

如果还能开官方 ADB（小度开发者后台 + adbkey，见之前教程），在这台机上还能：

- `adb shell` 看系统、替换开机音效/提示音；
- 装 APK（早期 DuerOS 部分版本兼容 Android 应用，能否装需实测）；
- 设自启动脚本，在开机后自动做点小事。

**但 ADB 改不了语音链路**——唤醒、ASR、TTS 都在 DuerOS 闭源进程里，root 之前动不了。所以 ADB 是补充，不是主线。

---

## 5. 这条路的天花板（诚实说明）

| 你想要的 | 能否做到 |
|---|---|
| 用原厂麦克风远场唤醒 | ✅ 原厂硬件全程工作 |
| 用原厂音腔喇叭播报 | ✅ 原厂 TTS 播报 |
| 接任意外部 LLM | ✅ 服务端转发，DeepSeek/Qwen/本地模型都行 |
| 自定义人设/记忆 | ✅ 服务端 prompt + session 实现 |
| 免唤醒连续自然对话 | ❌ 技能是触发式，这是平台限制，不是硬件限制 |
| 完全离线不上云 | ❌ 唤醒本地，但识别/回答走百度云 + 你的 LLM |
| 完全替换掉小度助手 | ❌ 不改系统做不到；要替换就得刷机/换主控 |

---

## 6. 决策建议

- **想最大化利用原生硬件 + 快速见效** → 走这条路（技能转发）。先做第 1 节的可行性验证，10 分钟出结果。
- **验证发现老机型不支持技能** → 退回刷机探路手册（第 1、2 步先测 U-Boot 能否中断），或重新考虑 ESP32。
- **想免唤醒连续对话 / 完全离线** → 这两点技能方案给不了，只能换主控（ESP32）或刷机，原生硬件利用率必然下降——这是不可兼得的取舍。

---

## 7. 资料入口

- DuerOS 技能开放平台：登录 `dueros.baidu.com` / 百度智能云搜索 "DuerOS Bots Platform"
- 创建自定义技能官方文档：`market.cloud.baidu.com/doc/CFC/s/1jwvz4147`
- 用 CFC 构建 Custom Skill：`cloud.baidu.cn/doc/CFC/s/yjwvz426y`
- 第三方 AI 对接方法参考：`17golang.com/article/395957.html`
- 内网穿透 HTTPS：cloudflared tunnel / frp / ngrok
- 本目录其他方案：`XDH-01-A1-刷机探路手册.md`、`XDH-01-A1-小智AI改造教程.md`

---

### 一句话行动
**先验证第 1 节：建个技能，对音箱说「打开XX」看它答不答。** 答了就写代码接 DeepSeek；不答就说明老机型被平台放弃，再回头走刷机路线。
