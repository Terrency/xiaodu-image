"""一体化 U-Boot 停驻会话：监测启动 → 提示压镊 → 自动验证 → 自动读分区表 → 持久化 bootdelay
用法：python uboot_session.py --port COM3 --seconds 150
"""
import argparse
import time

import serial

PROMPT = b"axg_s420_v1#"


def beep(n=3, freq=1400, dur=0.15):
    try:
        import winsound
        for _ in range(n):
            winsound.Beep(freq, int(dur * 1000))
            time.sleep(0.03)
    except Exception:
        pass


def collect(ser, seconds, log):
    out = bytearray()
    end = time.time() + seconds
    while time.time() < end:
        d = ser.read(4096)
        if d:
            out.extend(d)
            log.write(d)
            log.flush()
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--seconds", type=int, default=150)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    buf = bytearray()
    log = open("uboot_session.log", "wb")
    start = time.time()
    seen = set()
    marks = [
        ("BL31安全启动", "BL31:"),
        ("U-Boot横幅", "U-Boot 2015"),
        ("内核启动", "Starting kernel"),
    ]
    state = "listen"  # listen -> stabilize -> verify -> done
    stab_start = 0.0
    attempts = 0

    print(">>> 监听已启动。镊子轻触红圈位置的引脚（不压）。听到急促蜂鸣立刻用力压合！<<<", flush=True)
    print(">>> 成功判定标准：命令真的执行（不是只有回显）<<<\n", flush=True)

    while time.time() - start < args.seconds:
        d = ser.read(4096)
        now = time.time()
        if d:
            buf.extend(d)
            log.write(d)
            log.flush()
            text = bytes(buf[-30000:]).decode("utf-8", "replace")
            for name, marker in marks:
                if (name, marker) not in seen and marker in text:
                    seen.add((name, marker))
                    print(f"  [{now - start:6.2f}s] {name}", flush=True)
                    if name == "U-Boot横幅":
                        beep(5, 1400, 0.12)
                        print("  >>> 压！立刻用力压合镊子，压住不放！ <<<", flush=True)
                    if name == "内核启动":
                        print("  [x] 内核已启动 —— 这次偏晚，断电重来", flush=True)

            if state == "listen" and PROMPT in bytes(buf[-4096:]):
                state = "stabilize"
                stab_start = now
                print(f"  [{now - start:6.2f}s] 看到提示符！稳定 2.5 秒后自动验证...", flush=True)

        if state == "stabilize":
            if now - stab_start > 2.5:
                state = "verify"
            elif d:
                stab_start = now

        if state == "verify":
            attempts += 1
            print(f"\n  [验证 #{attempts}] 发送 echo UBTOK9 ...", flush=True)
            ser.reset_input_buffer()
            ser.write(b"echo UBTOK9\r")
            out = collect(ser, 6, log)
            t = out.decode("utf-8", "replace")
            lines = [ln.strip() for ln in t.splitlines() if ln.strip()]
            ok = any(("UBTOK9" in ln and "echo" not in ln) for ln in lines)
            print(f"  -> 收 {len(out)} 字节: {repr(t[:250])}", flush=True)
            if ok:
                beep(6, 1600, 0.18)
                print("\n" + "=" * 62, flush=True)
                print("[成功] 命令真的执行了！真正停在 U-Boot 命令行！", flush=True)
                print("=" * 62 + "\n", flush=True)
                for cmd in ("version", "printenv", "nand info", "nand device"):
                    ser.reset_input_buffer()
                    ser.write((cmd + "\r").encode("ascii"))
                    out = collect(ser, 10, log)
                    print(f"=== {cmd} ===", flush=True)
                    print(out.decode("utf-8", "replace")[:1800], flush=True)
                print("\n[关键一步] 设置 bootdelay=15 并持久化（以后断电就能进 U-Boot，不用镊子）", flush=True)
                ser.reset_input_buffer()
                ser.write(b"setenv bootdelay 15\r")
                collect(ser, 3, log)
                ser.write(b"saveenv\r")
                out = collect(ser, 15, log)
                print(out.decode("utf-8", "replace")[:900], flush=True)
                ser.write(b"printenv bootdelay\r")
                out = collect(ser, 6, log)
                print("bootdelay 确认:", out.decode("utf-8", "replace")[:300], flush=True)
                log.close()
                ser.close()
                print("\n>>> 现在可以松开镊子了！所有信息已存到 uboot_session.log", flush=True)
                print(">>> 下次只需上电时按住回车即可中断 U-Boot", flush=True)
                return
            print("  [x] 只有回显无执行 —— U-Boot 挂了（压早了，NAND 初始化阶段挂），断电重来", flush=True)
            state = "listen"
            buf.clear()

    log.close()
    ser.close()
    print("\n[结束] 时限到。完整日志在 uboot_session.log", flush=True)


if __name__ == "__main__":
    main()
