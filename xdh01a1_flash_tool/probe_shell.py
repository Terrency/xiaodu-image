"""探测串口 console 是否可交互：发送回车/命令，看是否有 shell 提示符与回显。
用法：python probe_shell.py --port COM3
纯只读探测，不会修改设备。
"""
import argparse
import time

import serial


def drain(ser, seconds):
    out = bytearray()
    end = time.time() + seconds
    while time.time() < end:
        d = ser.read(4096)
        if d:
            out.extend(d)
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--baud", type=int, default=115200)
    args = ap.parse_args()

    ser = serial.Serial(args.port, args.baud, timeout=0.2)
    print(f"[*] {args.port} 已打开，先清空并静默 2 秒 ...", flush=True)
    drain(ser, 2)
    ser.reset_input_buffer()

    print("[*] 发送 3 个回车，探测 shell 提示符 ...", flush=True)
    for _ in range(3):
        ser.write(b"\r\n")
        time.sleep(0.3)
    r1 = drain(ser, 3)
    print("---- 回车响应 ----")
    print(r1.decode("utf-8", "replace")[:3000])

    ser.reset_input_buffer()
    marker_txt = "echo ===PROBE_%d===" % (int(time.time()) % 100000)
    marker = (marker_txt + "\r\n").encode("ascii")
    print(f"[*] 发送命令: {marker_txt}", flush=True)
    ser.write(marker)
    r2 = drain(ser, 4)
    print("---- 命令响应 ----")
    print(r2.decode("utf-8", "replace")[:3000])

    ser.reset_input_buffer()
    print("[*] 发送 'id' 探测当前用户 ...", flush=True)
    ser.write(b"id\r\n")
    r3 = drain(ser, 3)
    print("---- id 响应 ----")
    print(r3.decode("utf-8", "replace")[:2000])

    ser.close()
    joined = (r1 + r2 + r3).decode("utf-8", "replace")
    print("=" * 60, flush=True)
    if "===PROBE_" in joined or "uid=" in joined:
        print("[OK] 检测到命令回显/执行，console 可交互 —— 很可能已拿到 shell！", flush=True)
    elif "#" in r1.decode("utf-8", "replace") or "$" in r1.decode("utf-8", "replace"):
        print("[?] 看到提示符字符但无命令回显，可能需要先登录或波特率/回显设置问题。", flush=True)
    else:
        print("[!] 无命令回显，console 可能是只读日志口，或需要特定方式进 shell。", flush=True)


if __name__ == "__main__":
    main()
