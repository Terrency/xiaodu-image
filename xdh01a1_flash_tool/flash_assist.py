"""短接辅助（概率法 + 自动验证）：
1. 实时播报启动阶段
2. BL1 出现后提示持续快速点触镊子（覆盖整个读内核窗口，容错高）
3. 串口静默后自动发 help 验证是否真的停在 U-Boot cmd（看命令执行结果，不看回显）
4. 成功后自动跑 nand info 判断 NAND 可用性
用法：python flash_assist.py --port COM3 --seconds 90
"""
import argparse
import sys
import time

import serial

STAGES = [
    ("BL1",        "AXG:BL1"),
    ("BL2/BL31",   "BL31:"),
    ("U-Boot",     "U-Boot 2015"),
    ("NAND扫描",   "Creating 1 MTD"),
    ("加载内核",   "Starting kernel"),
    ("Linux内核",  "Booting Linux on physical CPU"),
    ("应用层",     "rid  :"),
]


def beep(n=3, freq=1200, dur=0.12):
    try:
        import winsound
        for _ in range(n):
            winsound.Beep(freq, dur)
            time.sleep(0.06)
    except Exception:
        for _ in range(n):
            sys.stdout.write("\a"); sys.stdout.flush(); time.sleep(0.12)


def banner(msg, ch="!"):
    print("\n" + ch * 60, flush=True)
    print(f"{ch*2} {msg}", flush=True)
    print(ch * 60 + "\n", flush=True)


def drain(ser, seconds):
    out = bytearray()
    end = time.time() + seconds
    while time.time() < end:
        d = ser.read(2048)
        if d:
            out.extend(d)
    return out.decode("utf-8", "replace")


def send(ser, cmd, wait=3.0):
    ser.reset_input_buffer()
    ser.write((cmd + "\r").encode("ascii"))
    return drain(ser, wait)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=90)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    ser.reset_input_buffer()
    banner("开始！先给音箱上电。看到 BL1 提示后开始反复点触镊子")
    print("手法：镊子快速『接触-松开-接触-松开』每秒2-3次，持续到内核阶段或我喊停。", flush=True)
    print("原理：多点点覆盖 1.3 秒窗口，总有一击让 U-Boot 读 NAND 失败。\n", flush=True)

    start = time.time()
    buf = bytearray()
    seen = set()
    win_started = False
    verified = False
    last_data_t = time.time()
    result = "timeout"

    while time.time() - start < args.seconds:
        d = ser.read(2048)
        if d:
            buf.extend(d)
            last_data_t = time.time()
            text = buf.decode("utf-8", "replace")
            for name, marker in STAGES:
                key = (name, marker)
                if key not in seen and marker in text[-15000:]:
                    seen.add(key)
                    t = time.time() - start
                    print(f"  [{t:6.1f}s] {name}", flush=True)
                    if name == "BL1":
                        banner(">>> 现在开始快速点触镊子！别停，一直点到内核阶段 <<<", "-")
                        win_started = True
                    if name == "加载内核":
                        print("  [!] 内核已启动 —— 若没停住，断电重来再点触\n", flush=True)
            # 检测到提示符
            if any(p in text[-2000:] for p in ("axg_s420_v1#", "g9a42d9e#")):
                banner("看到 U-Boot 提示符！正在自动验证命令是否真的能执行...")
                beep(3)
                break

        # 点触窗口开始后，若静默 8 秒 → 自动验证
        if win_started and not verified and (time.time() - last_data_t) > 8:
            verified = True
            banner("串口静默 8 秒 —— 自动验证是否停在 U-Boot cmd")
            r = send(ser, "help", wait=4)
            print(f"  help 返回 {len(r)} 字节", flush=True)
            # 回显只有 'help\r\n'；真正执行会列出命令名
            cmds = ["nand", "usb", "printenv", "saveenv", "boot", "md", "cp"]
            executed = sum(1 for c in cmds if c in r.replace("help", ""))
            if executed >= 3:
                banner("成功！停在 U-Boot cmd（命令能执行）", "=")
                beep(5, 1400, 0.2)
                print("[*] 自动执行 nand info 验证 NAND：", flush=True)
                print(send(ser, "nand info", wait=4)[:2000], flush=True)
                print("\n>>> 现在可以跑 flash_tool.py dump 导出备份了！", flush=True)
                result = "SUCCESS"
                break
            else:
                banner("失败：命令无执行结果 —— 设备卡死，松开镊子断电重来", "!")
                print(f"  help 原始返回: {repr(r[:300])}", flush=True)
                result = "FAILED"
                break

    ser.close()
    text = buf.decode("utf-8", "replace")
    with open("flash_assist.log", "w", encoding="utf-8") as f:
        f.write(text)
    print("\n" + "=" * 60, flush=True)
    print(f"结果={locals().get('result','timeout')}, 阶段={[s[0] for s in STAGES if s in seen]}", flush=True)
    print("完整日志已保存 flash_assist.log", flush=True)


if __name__ == "__main__":
    main()
