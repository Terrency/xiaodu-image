"""交互式串口终端：实时显示设备输出 + 你敲的命令实时发送显示 + 短接时机蜂鸣提示。
用法（在 PowerShell 或 Git Bash 里）：
    python serial_term.py --port COM3

操作说明：
  - 设备输出实时滚动显示（无前缀）
  - 你敲键盘，回车后发送，显示 [TX]> 你的命令
  - 听到急促蜂鸣 = U-Boot 出现，立刻用力压合镊子
  - 看到提示符 axg_s420_v1# 时会短蜂鸣报喜，然后敲 help / nand info 验证
  - Ctrl+C 退出（日志自动存 serial_term.log）
"""
import argparse
import sys
import threading
import time

import serial

try:
    import msvcrt
    HAVE_MSVCRT = True
except ImportError:
    HAVE_MSVCRT = False

try:
    import winsound

    def beep(freq, dur):
        winsound.Beep(freq, int(dur * 1000))
except ImportError:
    def beep(freq, dur):
        print("\a", end="", flush=True)


MARKS = [
    ("BL31安全启动", "BL31:"),
    ("U-Boot横幅", "U-Boot 2015"),
    ("内核启动", "Starting kernel"),
]

PROMPT = "axg_s420_v1#"


def note(msg):
    """带边框的提示行（避免和设备输出交织，单独换行打印）"""
    print(f"\n┃┃ {msg} ┃┃\n", flush=True)


def reader_loop(ser, log, stop, seen, lock):
    buf = bytearray()
    while not stop.is_set():
        try:
            d = ser.read(4096)
        except Exception:
            break
        if not d:
            continue
        text = d.decode("utf-8", "replace")
        with lock:
            sys.stdout.write(text)
            sys.stdout.flush()
            log.write(text)
            log.flush()
        buf.extend(d)
        if len(buf) > 60000:
            del buf[:30000]
        tail = bytes(buf[-8000:]).decode("utf-8", "replace")

        with lock:
            for name, marker in MARKS:
                if (name, marker) not in seen and marker in tail:
                    seen.add((name, marker))
                    if name == "U-Boot横幅":
                        note(">>> 压！立刻用力压合镊子，压住不放！ <<<")
                        for _ in range(5):
                            beep(1400, 0.12)
                    elif name == "内核启动":
                        note("[x] 内核已启动 —— 这次偏晚，断电重来")
                    else:
                        note(f"[阶段] {name}")

            if PROMPT in tail and ("提示符", PROMPT) not in seen:
                seen.add(("提示符", PROMPT))
                note("[✓] 看到提示符！敲 echo UBTOK9 回车验证（有独立 UBTOK9 行=成功）")
                for _ in range(3):
                    beep(1600, 0.15)


def typer_loop(ser, log, stop, lock):
    line = ""
    while not stop.is_set():
        if not HAVE_MSVCRT:
            # 非 Windows：读标准输入
            try:
                ch = sys.stdin.read(1)
            except Exception:
                break
            if ch == "\n":
                with lock:
                    ser.write((line + "\r").encode("ascii", "replace"))
                    print(f"\n[TX]> {line}", flush=True)
                    log.write(f"\n[TX]> {line}\n")
                    log.flush()
                line = ""
            else:
                line += ch
            continue
        if not msvcrt.kbhit():
            time.sleep(0.02)
            continue
        ch = msvcrt.getwch()
        if ch == "\x03":  # Ctrl+C
            note("Ctrl+C —— 退出终端")
            stop.set()
            return
        if ch == "\x1a":  # Ctrl+Z
            stop.set()
            return
        if ch in ("\r", "\n"):
            with lock:
                ser.write((line + "\r").encode("ascii", "replace"))
                print(f"\n[TX]> {line}", flush=True)
                log.write(f"\n[TX]> {line}\n")
                log.flush()
            line = ""
        elif ch == "\x08":
            line = line[:-1]
        elif ch == "\x00" or ch == "\xe0":  # 功能键前缀，吞掉下一个
            msvcrt.getwch()
        else:
            line += ch
            # 实时回显正在输入的内容（放 [TX]> 预览会有干扰，先静默累积）
            # 简单做法：打印字符
            sys.stdout.write(ch)
            sys.stdout.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    log = open("serial_term.log", "a", encoding="utf-8", errors="replace")
    stop = threading.Event()
    seen = set()
    lock = threading.Lock()

    print("=" * 62, flush=True)
    print(f"交互式串口终端已连接 {args.port} @ {args.baud}", flush=True)
    print("设备输出实时显示；你敲的命令回车后发送并显示 [TX]> 前缀", flush=True)
    print("短接操作：镊子轻搭不压 → 上电 → 急促蜂鸣 → 立刻压住不放", flush=True)
    print("成功验证：看到 axg_s420_v1# 后敲 echo UBTOK9 看是否有独立结果行", flush=True)
    print("Ctrl+C 退出 | 日志: serial_term.log", flush=True)
    print("=" * 62 + "\n", flush=True)

    tr = threading.Thread(target=reader_loop, args=(ser, log, stop, seen, lock), daemon=True)
    tr.start()
    try:
        typer_loop(ser, log, stop, lock)
    finally:
        stop.set()
        tr.join(timeout=2)
        ser.close()
        log.close()
        print("\n[TX]> 终端已关闭，日志已保存 serial_term.log", flush=True)


if __name__ == "__main__":
    main()
