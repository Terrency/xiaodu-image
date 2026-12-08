#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""wifi_connect_verify.py - 天线接好后一键连接 WiFi 并验证联网。

前置：USB 串口已接、设备已开机、rlogin 可登录。
动作：
  1. 写 /data/wifi/wpa_supplicant.conf（SSID / 密码由参数或环境变量提供）
  2. 启动 wpa_supplicant + 连接 + udhcpc 拿 IP
  3. 验证：ping 网关
  4. 等待 DHCP 期间打印扫描信号强度，便于判断天线是否接好

用法:
  python wifi_connect_verify.py --port COM3 --ssid "你的WiFi名" --psk "你的密码"
  或设环境变量 WIFI_SSID / WIFI_PSK 后直接运行。

注意：不要把真实密码写进脚本或提交到 git。
"""
import argparse, time, sys, os
from rlogin_shell import RloginShell

CONF = "/data/wifi/wpa_supplicant.conf"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default="COM3")
    ap.add_argument("--ssid", default=os.environ.get("WIFI_SSID", ""), help="WiFi SSID（或环境变量 WIFI_SSID）")
    ap.add_argument("--psk", default=os.environ.get("WIFI_PSK", ""), help="WiFi 密码（或环境变量 WIFI_PSK）")
    ap.add_argument("--api-key", default=os.environ.get("LLM_API_KEY", ""), help="可选：用于 API 探测的 key")
    args = ap.parse_args()
    SSID, PSK = args.ssid, args.psk
    if not SSID or not PSK:
        print("[FAIL] 请通过 --ssid/--psk 或环境变量 WIFI_SSID/WIFI_PSK 提供 WiFi 凭据"); sys.exit(1)

    sh = RloginShell(args.port, quiet=True)
    if not sh.login():
        print("[FAIL] rlogin 登录失败，检查串口/设备"); sys.exit(1)
    print("[OK] 已登录 root shell", flush=True)
    sh.cmd("echo 0 0 0 0 > /proc/sys/kernel/printk 2>/dev/null")
    sh.cmd("dmesg -n 0 2>/dev/null")

    # 1. 写配置（用 cat 逐行，避免特殊字符续行）
    conf_lines = [
        "ctrl_interface=/var/run/wpa_supplicant",
        "update_config=1",
        "network={",
        '    ssid="%s"' % SSID,
        "    scan_ssid=1",
        '    psk="%s"' % PSK,
        "    key_mgmt=WPA-PSK",
        "}",
    ]
    sh.s.reset_input_buffer()
    sh.s.write(("cat > %s\n" % CONF).encode()); time.sleep(0.3)
    sh.s.read(4096)
    for ln in conf_lines:
        sh.s.write((ln + "\n").encode()); sh.s.flush(); time.sleep(0.03)
    time.sleep(0.3); sh.s.write(b"\x04"); time.sleep(0.5); sh.s.read(4096)
    print("[OK] WiFi 配置已写入 %s" % CONF, flush=True)

    # 2. 确认驱动 + 扫描信号
    print(sh.cmd("ifconfig wlan0 up; echo DRV=$(lsmod 2>/dev/null | grep -c dhd)"), flush=True)
    sh.cmd("wpa_cli -i wlan0 scan >/dev/null 2>&1")
    time.sleep(3)
    r = sh.cmd("wpa_cli -i wlan0 scan_results | grep -i %s" % SSID)
    print("[SCAN] %s" % r, flush=True)
    print("  (信号值 -50~-70 良好；-90 以下说明天线未接好/距离过远)", flush=True)

    # 3. 启动 wpa_supplicant（若未运行则重启）
    sh.cmd("killall wpa_supplicant 2>/dev/null")
    time.sleep(0.5)
    sh.cmd("wpa_supplicant -Dnl80211 -iwlan0 -c%s -B" % CONF)
    time.sleep(2)
    # 添加/启用网络
    sh.cmd("wpa_cli -i wlan0 add_network")
    sh.cmd('wpa_cli -i wlan0 set_network 0 ssid \'"%s"\'' % SSID)
    sh.cmd('wpa_cli -i wlan0 set_network 0 psk \'"%s"\'' % PSK)
    sh.cmd("wpa_cli -i wlan0 set_network 0 key_mgmt WPA-PSK")
    sh.cmd("wpa_cli -i wlan0 enable_network 0")
    sh.cmd("wpa_cli -i wlan0 reconnect")

    # 4. 等 DHCP
    print("[WAIT] 等待 WiFi 连接 + DHCP（最多 30s）...", flush=True)
    got_ip = False
    for i in range(15):
        time.sleep(2)
        r = sh.cmd("ifconfig wlan0 | grep -o 'inet addr:[0-9.]*'")
        if "inet addr:" in r and "0.0.0.0" not in r:
            print("[OK] 拿到 IP: %s" % r.strip(), flush=True)
            got_ip = True
            break
        st = sh.cmd("wpa_cli -i wlan0 status | grep wpa_state")
        print("  %2ds: %s" % ((i+1)*2, st.strip()), flush=True)

    if got_ip:
        # 启动 udhcpc（若 wpa 未自动获取）
        sh.cmd("udhcpc -i wlan0 -n -q >/dev/null 2>&1 &")
        time.sleep(3)
        print("[NET] " + sh.cmd("ping -c 2 -W 2 223.5.5.5 2>&1 | tail -3"), flush=True)
        if args.api_key:
            print("[API] " + sh.cmd("wget -q -T 15 -O - https://omnirouter.vip/v1/models --header 'Authorization: Bearer %s' 2>&1 | head -c 300" % args.api_key), flush=True)
    else:
        print("[FAIL] 未拿到 IP。检查：①天线是否接好 ②WiFi 信号强度 ③密码是否正确", flush=True)

    sh.close()


if __name__ == "__main__":
    main()
