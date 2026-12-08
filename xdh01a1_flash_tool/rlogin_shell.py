#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
XDH-01-A1 小度音箱 rlogin 登录 + 串口 shell 封装。

破解算法（逆向自同款 rlogin ARM 二进制，见 rlogin_crack/）：
  static_pass = 二进制内固定值（32 位 hex，不入库，见下方「凭据来源」）
  rcode = md5("rlogin" + static_pass + rid)[:4] 的 8 字符 hex
  rid 格式 = fid_随机hex，来自 /data/etc/bdinfo

凭据来源（按优先级，均不写进仓库）：
  1. 环境变量 RL_STATIC_PASS
  2. 脚本同目录的 .rlogin_secret（已 gitignore）
  3. ~/.config/xdh/rlogin_secret

关键：rlogin 的 system("/bin/sh") stdout 未连串口，但 stderr 连着。
      所以所有命令输出必须加 "1>&2" 才能看到。

用法：
  from rlogin_shell import RloginShell
  with RloginShell('COM3') as sh:
      sh.cmd('id')
      out = sh.capture('cat /proc/cmdline')
  # 或命令行：
  #   python rlogin_shell.py --port COM3 --cmd "id"
  #   python rlogin_shell.py --port COM3 --script myscript.txt
"""
import serial, time, re, hashlib, sys, os, argparse

# 设备 rlogin 静态密码不入库：依次从环境变量、本地 gitignored 文件读取。
_HERE = os.path.dirname(os.path.abspath(__file__))
_SECRET_PATHS = (
    os.path.join(_HERE, ".rlogin_secret"),
    os.path.expanduser("~/.config/xdh/rlogin_secret"),
)


def _load_static_pass():
    v = os.environ.get("RL_STATIC_PASS", "").strip()
    if v:
        return v
    for p in _SECRET_PATHS:
        try:
            if os.path.isfile(p):
                with open(p, "r", encoding="utf-8") as f:
                    v = f.read().strip()
                if v:
                    return v
        except OSError:
            pass
    return ""


STATIC_PASS = _load_static_pass()


def calc_rcode(rid):
    if not STATIC_PASS:
        raise RuntimeError(
            "缺少 rlogin 静态密码。请设置环境变量 RL_STATIC_PASS，"
            "或把 32 位 hex 写入 %s（已 gitignore），"
            "或 ~/.config/xdh/rlogin_secret。" % _SECRET_PATHS[0])
    return ''.join('%02x' % c for c in hashlib.md5(
        ('rlogin' + STATIC_PASS + rid).encode()).digest()[:4])

class RloginShell:
    def __init__(self, port='COM3', baud=115200, quiet=True):
        self.s = serial.Serial(port, baud, timeout=0.3)
        self.s.reset_input_buffer()
        self.quiet = quiet
        self.logged_in = False
        self._login_done = False

    def _read(self, wait=0.3, idle=1.0, cap=8):
        """读串口直到 idle 秒无数据。返回 str。"""
        out = b''
        time.sleep(wait)
        end = time.time() + idle
        while time.time() < end:
            d = self.s.read(16384)
            if d:
                out += d
                end = time.time() + idle
                if len(out) > cap * 1024 * 1024:
                    break
            else:
                time.sleep(0.05)
        return out.decode('utf-8', 'replace')

    def _drain(self, wait=0.5):
        self.s.reset_input_buffer()
        time.sleep(wait)

    def login(self, attempts=6):
        """确保进入 root shell。幂等：若已在 shell 则直接返回。"""
        # 先探测是否已在 shell：发一个带标记的命令
        self._drain(0.2)
        self.s.write(b'echo __WB_SHELL_PROBE__ 1>&2\r\n')
        t = self._read(wait=0.6, idle=1.2)
        if '__WB_SHELL_PROBE__' in t and ('/ #' in t or '#' in t):
            self.logged_in = True
            self._login_done = True
            if not self.quiet: print('[rlogin] 已在 shell')
            return True

        # 不在 shell：Ctrl+C 回到 rlogin 主循环，触发 rid
        for attempt in range(attempts):
            self.s.write(b'\x03')
            time.sleep(0.6)
            self.s.reset_input_buffer()
            self.s.write(b'\r\n')
            t = self._read(wait=0.8, idle=1.5)
            rids = re.findall(r'rid\s*:\s*([0-9a-f]+_[0-9a-f]+)', t)
            if not rids:
                if not self.quiet: print('[rlogin] 第%d次无 rid: %r' % (attempt+1, t[-120:]))
                continue
            rid = rids[-1]
            rcode = calc_rcode(rid)
            if not self.quiet: print('[rlogin] rid=%s rcode=%s' % (rid, rcode))
            self.s.write((rcode + '\r\n').encode())
            time.sleep(1.5)
            # 验证：发探测命令
            self.s.write(b'echo __WB_SHELL_PROBE__ 1>&2\r\n')
            t2 = self._read(wait=0.6, idle=1.2)
            if '__WB_SHELL_PROBE__' in t2:
                self.logged_in = True
                self._login_done = True
                if not self.quiet: print('[rlogin] 登录成功')
                return True
            else:
                if not self.quiet: print('[rlogin] rcode 未被接受，重试: %r' % t2[-150:])
        return False

    def cmd(self, command, wait=0.5, idle=1.2):
        """执行命令并返回输出。命令输出默认自动走 stderr (1>&2)。

        rlogin 的 /bin/sh stdout 未连串口、只有 stderr 连着，所以默认补 1>&2。
        但命令里只要已有任何重定向（> / >> / 1>&2 / 2>&1 / &>），就必须原样发送：
        否则自动追加的 1>&2 会覆盖掉用户写的 `> 触发文件`，造成"命令发了却没生效"。
        需要精确控制重定向时用 raw_cmd()。
        """
        if not self.logged_in:
            if not self.login():
                raise RuntimeError('rlogin 登录失败')
        # 静默内核日志减少干扰（第一次）
        c = command
        if not any(t in c for t in ('1>&2', '2>&1', '>&2')) and '>' not in c:
            c = c + ' 1>&2'
        self.s.reset_input_buffer()
        self.s.write((c + '\r\n').encode())
        out = self._read(wait=wait, idle=idle)
        # 去掉命令回显首行和提示符
        lines = out.splitlines()
        clean = []
        for ln in lines:
            if ln.strip() == c.strip():
                continue
            if ln.strip() in ('/ #', '#', 'sh:'):
                continue
            clean.append(ln)
        return '\n'.join(clean)

    def raw_cmd(self, command, wait=0.5, idle=1.2):
        """原样发送命令（不自动加 1>&2），用于需要精确控制的场景。"""
        if not self.logged_in:
            if not self.login():
                raise RuntimeError('rlogin 登录失败')
        self.s.reset_input_buffer()
        self.s.write((command + '\r\n').encode())
        return self._read(wait=wait, idle=idle)

    def close(self):
        try:
            self.s.close()
        except Exception:
            pass

    def __enter__(self):
        self.login()
        return self

    def __exit__(self, *a):
        self.close()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', default='COM3')
    ap.add_argument('--cmd', action='append', default=[], help='要执行的命令（可多次）')
    ap.add_argument('--script', help='从文件逐行读取命令执行')
    ap.add_argument('--verbose', action='store_true')
    args = ap.parse_args()

    cmds = list(args.cmd)
    if args.script:
        with open(args.script, 'r', encoding='utf-8') as f:
            cmds += [ln.rstrip('\n') for ln in f if ln.strip() and not ln.startswith('#')]

    with RloginShell(args.port, quiet=not args.verbose) as sh:
        for c in cmds:
            print('=== ' + c + ' ===')
            print(sh.cmd(c))

if __name__ == '__main__':
    main()
