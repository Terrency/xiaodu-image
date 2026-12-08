"""serial_send.py - 通过串口把 PC 文件传到设备（gzip + uuencode，busybox 兼容）。
设备端用: uudecode -o <remote> /tmp/u.uu && gzip -d <remote>
用法: python serial_send.py --port COM3 --local llm_client/hello_min --remote /opt/hello_min
"""
import argparse, serial, time, binascii, gzip, sys


def open_ser(port):
    s = serial.Serial(port, 115200, timeout=0.2)
    s.reset_input_buffer()
    return s


def quiet(s):
    s.write(b"\n"); time.sleep(0.4)
    s.write(b"stty -echo\n"); time.sleep(0.4)
    s.write(b"echo 0 0 0 0 > /proc/sys/kernel/printk 2>/dev/null\n"); time.sleep(0.6)
    s.reset_input_buffer()


def restore_echo(s):
    s.write(b"stty echo\n"); time.sleep(0.2)


def wait_prompt(s, prompt=b"/ #", timeout=6):
    out = b""; end = time.time() + timeout
    while time.time() < end:
        d = s.read(8192)
        if d:
            out += d
            if out.rstrip().endswith(prompt):
                return out
        else:
            time.sleep(0.05)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--local", required=True)
    ap.add_argument("--remote", required=True)
    args = ap.parse_args()

    raw = open(args.local, "rb").read()
    gz = gzip.compress(raw, compresslevel=9)
    print(f"[PC] 原始 {len(raw)} B, gzip {len(gz)} B", flush=True)

    # 生成 uuencode 文本（设备端 uudecode 需要 begin/end 行）
    # begin 行格式: begin <mode> <name>
    uu_lines = ["begin 755 payload"]
    # b2a_uu 每次最多 45 字节，需分块调用
    uu_data_lines = []
    for i in range(0, len(gz), 45):
        uu_data_lines.append(binascii.b2a_uu(gz[i:i+45], backtick=False).decode("ascii").rstrip("\n"))
    uu_lines.extend(uu_data_lines)
    uu_lines.append("end")
    uu_lines.append("UU_END")
    payload = ("\n".join(uu_lines) + "\n").encode("ascii")
    print(f"[PC] uuencode {len(payload)} B, {len(uu_lines)} 行", flush=True)

    s = open_ser(args.port)
    quiet(s)

    # 启动接收：cat 写到 /tmp/p.uu
    s.reset_input_buffer()
    s.write(b"cat > /tmp/p.uu\n")
    time.sleep(0.6)
    s.read(4096)

    # 分块发送，每块 40 行，块间小停顿防溢出
    t0 = time.time()
    lines = payload.splitlines(keepends=True)
    CH = 40
    sent = 0
    for i in range(0, len(lines), CH):
        chunk = b"".join(lines[i:i+CH])
        s.write(chunk)
        s.flush()
        sent += len(chunk)
        time.sleep(0.12)
        if (i // CH) % 10 == 0:
            print(f"  TX {sent}/{len(payload)} B, {time.time()-t0:.0f}s", flush=True)
    # Ctrl+D 结束 cat 输入
    time.sleep(0.5)
    s.write(b"\x04")
    time.sleep(1.0)
    resp = wait_prompt(s, timeout=10)
    print(f"[TX] 完成 {time.time()-t0:.0f}s", flush=True)
    tail = resp.decode("utf-8", "replace")
    print("  响应:", tail[-150:], flush=True)

    # 解码 + 解压
    s.reset_input_buffer()
    s.write(b"grep -c UU_END /tmp/p.uu\n")
    time.sleep(1.2)
    chk = s.read(4096).decode("utf-8", "replace")
    print("  UU_END 计数:", chk.strip()[-80:], flush=True)

    s.reset_input_buffer()
    dec = f"uudecode -o /tmp/p.gz /tmp/p.uu && gzip -d -c /tmp/p.gz > {args.remote} && chmod +x {args.remote} && ls -l {args.remote} && echo DECODE_OK"
    s.write((dec + "\n").encode())
    time.sleep(2.5)
    out = wait_prompt(s, timeout=8)
    print("[DEV] 解码:", out.decode("utf-8", "replace")[-400:], flush=True)

    restore_echo(s)
    s.close()


if __name__ == "__main__":
    main()
