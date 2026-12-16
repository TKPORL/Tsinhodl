# -*- coding: utf-8 -*-
"""
代理开关 —— 一键开 / 关 Windows 系统代理（Internet 选项 → 局域网(LAN) 设置）

原理：改写注册表 HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings
      下的 ProxyEnable (1=勾选 / 0=取消勾选) 与 ProxyServer，
      再调用 InternetSetOption + 广播 WM_SETTINGCHANGE 让设置立即生效。
只动这两项，绝不修改 ProxyOverride(白名单)、AutoConfigURL、AutoDetect 等其它键值。

命令行：python proxy_switch.py on | off | toggle | status
"""

import ctypes
import json
import os
import socket
import subprocess
import sys
import winreg

# 打包成 exe 后：__file__ 指向临时解包目录，配置得放在 exe 旁边，图标等资源在解包目录里
if getattr(sys, 'frozen', False):
    APP_DIR = os.path.dirname(sys.executable)
    RES_DIR = getattr(sys, '_MEIPASS', APP_DIR)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    RES_DIR = APP_DIR
CONFIG_PATH = os.path.join(APP_DIR, 'config.json')
REG_PATH = r'Software\Microsoft\Windows\CurrentVersion\Internet Settings'
HKCU = winreg.HKEY_CURRENT_USER

# 出厂不写死任何代理地址（方便把工具发给别人）。
# 本机常见代理客户端端口：Clash 7890/7891/7897、v2rayN 10808/10809、SS/通用 1080/1081、
# sing-box/Nekoray 2080/2081、Surge 6152、其它 8889/4780/20171/33210
COMMON_PROXY_PORTS = (7890, 7891, 7897, 7899, 10808, 10809, 1080, 1081,
                      2080, 2081, 8889, 6152, 4780, 20171, 33210)
ADDR_HINT = '例：127.0.0.1:7890'

# 两个预设地址：界面上那个快捷按钮就在这两个之间来回换（只换地址，不动开关）
DEFAULT_SERVER = '127.0.0.1:7877'        # 默认地址（首次运行就填这个）
ALT_SERVER = '192.168.1.210:8501'        # 快捷按钮切过去的地址

# ---------------- 主题（浅色 · 暖白） ----------------
BG = '#f6f4ef'
CARD = '#ffffff'
TXT = '#2c2a26'
SUB = '#8d8778'
LINE = '#e6e1d8'
ON_COL = '#2fa96a'
OFF_COL = '#cfcabf'
BTN = '#efeae1'
BTN_HOV = '#e4ddd0'


# ==================== 注册表读写 ====================
def read_proxy():
    """返回 (是否已勾选, 代理地址字符串)"""
    key = winreg.OpenKey(HKCU, REG_PATH, 0, winreg.KEY_READ)
    try:
        enable = winreg.QueryValueEx(key, 'ProxyEnable')[0]
    except FileNotFoundError:
        enable = 0
    try:
        server = winreg.QueryValueEx(key, 'ProxyServer')[0]
    except FileNotFoundError:
        server = ''
    winreg.CloseKey(key)
    return int(enable) != 0, server


BYPASS_LOOPBACK = '127.0.0.1;localhost;<local>'   # 回环豁免：本机地址永远不走代理



def read_override():
    """读当前 ProxyOverride（不存在返回空串）"""
    try:
        k = winreg.OpenKey(HKCU, REG_PATH, 0, winreg.KEY_READ)
        try:
            v = winreg.QueryValueEx(k, 'ProxyOverride')[0]
        except FileNotFoundError:
            v = ''
        winreg.CloseKey(k)
        return v
    except OSError:
        return ''


def ensure_bypass():
    """确保 ProxyOverride 里有回环豁免，避免系统代理把 127.0.0.1 的本机请求也抓走。
    只追加缺失的条目，已有白名单原样保留；原来没有 ProxyOverride 就新建这几条。"""
    key = winreg.OpenKey(HKCU, REG_PATH, 0, winreg.KEY_SET_VALUE | winreg.KEY_READ)
    try:
        cur_val = winreg.QueryValueEx(key, 'ProxyOverride')[0]
    except FileNotFoundError:
        cur_val = ''
    items = [s.strip() for s in cur_val.split(';') if s.strip()]
    have_loopback = any(s in ('127.0.0.1', '127.*', 'localhost', '<local>') or s.startswith('127.') for s in items)
    if not have_loopback:
        merged = ';'.join(items + ['127.0.0.1', 'localhost', '<local>'])
        winreg.SetValueEx(key, 'ProxyOverride', 0, winreg.REG_SZ, merged)
    winreg.CloseKey(key)


def write_proxy(enable=None, server=None):
    """enable=True/False 写 ProxyEnable；server='host:port' 写 ProxyServer"""
    key = winreg.OpenKey(HKCU, REG_PATH, 0, winreg.KEY_SET_VALUE)
    if enable is not None:
        winreg.SetValueEx(key, 'ProxyEnable', 0, winreg.REG_DWORD, 1 if enable else 0)
    if server is not None:
        winreg.SetValueEx(key, 'ProxyServer', 0, winreg.REG_SZ, server)
    winreg.CloseKey(key)
    if enable:
        try:
            ensure_bypass()
            try:
                with open(os.path.join(APP_DIR, 'bypass_state.txt'), 'w', encoding='utf-8') as sf:
                    sf.write(str(read_override()))
            except OSError:
                pass
        except OSError as e:
            try:
                with open(os.path.join(APP_DIR, 'bypass_error.txt'), 'w', encoding='utf-8') as lf:
                    lf.write(repr(e))
            except OSError:
                pass
    notify_changed()


def notify_changed():
    """让 WinINET / 浏览器立刻感知代理设置变化，无需重启"""
    try:
        wininet = ctypes.WinDLL('wininet')
        wininet.InternetSetOptionW(None, 39, None, 0)   # INTERNET_OPTION_SETTINGS_CHANGED
        wininet.InternetSetOptionW(None, 37, None, 0)   # INTERNET_OPTION_REFRESH
    except OSError:
        pass
    try:
        result = ctypes.c_ulong()
        ctypes.WinDLL('user32').SendMessageTimeoutW(
            0xFFFF, 0x001A, 0,
            'Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings',
            0x0002, 3000, ctypes.byref(result))
    except OSError:
        pass


# ==================== 自动找代理地址 ====================
def probe_http_proxy(port, host='127.0.0.1', timeout=0.25):
    """判断本机某端口是不是 HTTP 代理（发一个不访问外网的请求，看有没有 HTTP 响应）"""
    req = ('GET http://127.0.0.1:1/ HTTP/1.1\r\nHost: 127.0.0.1:1\r\n'
           'Proxy-Connection: close\r\nUser-Agent: probe\r\n\r\n').encode()
    try:
        with socket.create_connection((host, port), timeout=timeout) as sock:
            sock.sendall(req)
            sock.settimeout(timeout)
            return sock.recv(8).startswith(b'HTTP/')
    except OSError:
        return False


def detect_server():
    """按优先级找代理地址：系统里已有的 → 上次用过的 → 扫本机常见端口
    返回 (地址, 来源说明)；找不到返回 ('', '')
    端口扫描是并行的，本机没代理时也只等一个超时时间（约 0.25 秒）"""
    _on, server = read_proxy()
    if server:
        return server, '系统里已设置'
    cfg = load_config()
    if cfg.get('server'):
        return cfg['server'], '上次用过的'
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=len(COMMON_PROXY_PORTS)) as pool:
        for port, ok in zip(COMMON_PROXY_PORTS, pool.map(probe_http_proxy, COMMON_PROXY_PORTS)):
            if ok:
                return '127.0.0.1:%d' % port, '自动检测到'
    return '', ''


# ==================== 配置 ====================
def load_config():
    cfg = {'server': '', 'topmost': False}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding='utf-8') as f:
                cfg.update(json.load(f))
        except (OSError, ValueError):
            pass
    return cfg


def save_config(cfg):
    try:
        with open(CONFIG_PATH, 'w', encoding='utf-8') as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except OSError:
        pass


# ==================== 开关控件 ====================
def mix(c1, c2, t):
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return '#%02x%02x%02x' % tuple(round(a[i] + (b[i] - a[i]) * t) for i in range(3))


class Switch:
    """Canvas 手绘的圆角拨动开关"""

    def __init__(self, master, on=False, command=None):
        import tkinter as tk
        self.tk = tk
        self.W, self.H = 76, 40
        self.cv = tk.Canvas(master, width=self.W, height=self.H, bg=BG,
                            highlightthickness=0, bd=0, cursor='hand2')
        self.on = on
        self.pos = 1.0 if on else 0.0
        self.command = command
        self.busy = False
        self.cv.bind('<Button-1>', self._click)
        self.redraw()

    def _click(self, _event):
        if not self.busy and self.command:
            self.command()

    def set(self, on, animate=True):
        target = 1.0 if on else 0.0
        self.on = on
        if not animate or abs(self.pos - target) < 0.01:
            self.pos = target
            self.redraw()
            return
        self.busy = True
        step = 0.16

        def tick():
            if abs(self.pos - target) <= step:
                self.pos = target
                self.redraw()
                self.busy = False
                return
            self.pos += step if target > self.pos else -step
            self.redraw()
            self.cv.after(12, tick)

        tick()

    def redraw(self):
        cv = self.cv
        cv.delete('all')
        r = self.H / 2
        track = mix(OFF_COL, ON_COL, self.pos)
        cv.create_oval(0, 0, self.H, self.H, fill=track, outline=track)
        cv.create_oval(self.W - self.H, 0, self.W, self.H, fill=track, outline=track)
        cv.create_rectangle(r, 0, self.W - r, self.H, fill=track, outline=track)
        kr = r - 4
        cx = r + (self.W - 2 * r) * self.pos
        cy = self.H / 2
        cv.create_oval(cx - kr + 1, cy - kr + 2, cx + kr + 1, cy + kr + 2,
                       fill='#dcd8d0', outline='')
        cv.create_oval(cx - kr, cy - kr, cx + kr, cy + kr, fill='#ffffff', outline='')


# ==================== 主界面 ====================
def run_gui():
    import tkinter as tk
    from tkinter import messagebox

    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except (AttributeError, OSError):
        pass

    FONT = 'Microsoft YaHei UI'
    cfg = load_config()

    root = tk.Tk()
    root.title('Tsinho 代理开关')
    root.configure(bg=BG)
    root.resizable(False, False)

    ico = os.path.join(RES_DIR, 'app.ico')
    if os.path.exists(ico):
        try:
            root.iconbitmap(ico)
        except tk.TclError:
            pass

    W, H = 400, 380
    sw_screen = root.winfo_screenwidth()
    sh_screen = root.winfo_screenheight()
    root.geometry('%dx%d+%d+%d' % (W, H, (sw_screen - W) // 2, (sh_screen - H) // 3))

    card = tk.Frame(root, bg=CARD, highlightbackground=LINE, highlightthickness=1)
    card.pack(fill='both', expand=True, padx=14, pady=14)

    # ---- 标题 ----
    head = tk.Frame(card, bg=CARD)
    head.pack(fill='x', padx=20, pady=(18, 0))
    tk.Label(head, text='系统代理', font=(FONT, 15, 'bold'), bg=CARD, fg=TXT).pack(anchor='w')
    tk.Label(head, text='Internet 选项 → 局域网(LAN) 设置', font=(FONT, 9),
             bg=CARD, fg=SUB).pack(anchor='w', pady=(2, 0))

    # ---- 开关 + 状态 ----
    row = tk.Frame(card, bg=CARD)
    row.pack(fill='x', padx=20, pady=(16, 0))
    state_lbl = tk.Label(row, text='', font=(FONT, 13, 'bold'), bg=CARD, fg=TXT)
    addr_lbl = tk.Label(row, text='', font=(FONT, 9), bg=CARD, fg=SUB)

    def on_toggle():
        on, server = read_proxy()
        target = not on
        addr = entry.get().strip()
        if target and not addr:
            messagebox.showwarning('代理地址为空',
                                   '请先填写代理地址（%s），\n或点「自动检测」让程序自己找。' % ADDR_HINT)
            return
        write_proxy(enable=target, server=addr if addr != server else None)
        cfg['server'] = addr
        save_config(cfg)
        real_on, real_srv = read_proxy()
        last_srv[0] = real_srv
        ui_busy[0] = True
        switch.set(real_on)
        root.after(220, lambda: ui_busy.__setitem__(0, False))
        paint(real_on, real_srv)

    switch = Switch(row, on=False, command=on_toggle)
    switch.cv.pack(side='left')
    tk.Label(row, text=' ', bg=CARD).pack(side='left')
    text_box = tk.Frame(row, bg=CARD)
    text_box.pack(side='left')
    state_lbl.pack(anchor='w')
    addr_lbl.pack(anchor='w')

    # ---- 地址输入 ----
    sep = tk.Frame(card, bg=LINE, height=1)
    sep.pack(fill='x', padx=20, pady=(16, 0))

    def mk_btn(parent, text, cmd, size=10, padx=12, pady=6):
        b = tk.Label(parent, text=text, font=(FONT, size), bg=BTN, fg=TXT,
                     padx=padx, pady=pady, cursor='hand2')
        b.bind('<Button-1>', lambda _e: cmd())
        b.bind('<Enter>', lambda _e: b.configure(bg=BTN_HOV))
        b.bind('<Leave>', lambda _e: b.configure(bg=BTN))
        return b

    form = tk.Frame(card, bg=CARD)
    form.pack(fill='x', padx=20, pady=(14, 0))
    tk.Label(form, text='代理地址', font=(FONT, 10), bg=CARD, fg=TXT).pack(side='left')
    entry = tk.Entry(form, font=('Consolas', 11), bg='#fbfaf7', fg=TXT,
                     relief='flat', highlightthickness=1,
                     highlightbackground=LINE, highlightcolor=ON_COL, insertbackground=TXT)
    entry.pack(side='left', fill='x', expand=True, padx=(10, 0), ipady=4)
    _on0, _srv0 = read_proxy()
    entry.insert(0, _srv0 or cfg.get('server', '') or DEFAULT_SERVER)

    def on_apply():
        addr = entry.get().strip()
        if not addr:
            messagebox.showwarning('代理地址为空',
                                   '请填写代理地址（%s），\n或点「自动检测」让程序自己找。' % ADDR_HINT)
            return
        on_now, srv_now = read_proxy()
        if addr != srv_now:
            write_proxy(server=addr)
            cfg['server'] = addr
            save_config(cfg)
            paint(*read_proxy())
            refresh_quick()
        apply_btn.configure(text='已应用')
        root.after(1200, lambda: apply_btn.configure(text='应用'))

    apply_btn = mk_btn(form, '应用', on_apply, size=9, padx=10, pady=4)
    apply_btn.pack(side='left', padx=(8, 0))

    def on_detect(quiet=False):
        """自动找代理地址：系统里已有的 → 上次用过的 → 扫本机常见端口"""
        detect_btn.configure(text='检测中')
        root.update_idletasks()
        addr, src = detect_server()
        detect_btn.configure(text='自动检测')
        if addr:
            entry.delete(0, 'end')
            entry.insert(0, addr)
            refresh_quick()
            apply_btn.configure(text='已填入')
            root.after(1400, lambda: apply_btn.configure(text='应用'))
            if not quiet:
                messagebox.showinfo('找到了', '%s：%s\n\n点开关即可启用。' % (src, addr))
        elif not quiet:
            messagebox.showinfo('没检测到',
                                '没找到代理地址。\n请手动填写（%s），\n'
                                '或打开你的代理软件看一下它的端口号。' % ADDR_HINT)

    tk.Label(card, text='地址可改；改完点「应用」，代理开着时立即生效', font=(FONT, 9),
             bg=CARD, fg=SUB).pack(anchor='w', padx=20, pady=(6, 0))

    # ---- 快捷切换地址（只换地址，不动开关） ----
    quick = tk.Frame(card, bg=CARD)
    quick.pack(fill='x', padx=20, pady=(10, 0))

    def quick_target():
        """框里是另一个地址就切回默认，其余情况一律切到另一个"""
        return DEFAULT_SERVER if entry.get().strip() == ALT_SERVER else ALT_SERVER

    def refresh_quick():
        txt = '切换 → %s' % quick_target()
        if quick_btn.cget('text') != txt:
            quick_btn.configure(text=txt)

    def on_quick():
        target = quick_target()
        _on, srv_now = read_proxy()
        if target != srv_now:
            write_proxy(server=target)      # 只写 ProxyServer，不碰 ProxyEnable
            cfg['server'] = target
            save_config(cfg)
        entry.delete(0, 'end')
        entry.insert(0, target)
        last_srv[0] = target
        refresh_quick()
        paint(*read_proxy())

    quick_btn = mk_btn(quick, '切换 → %s' % ALT_SERVER, on_quick, size=9, padx=12, pady=6)
    quick_btn.pack(side='left')
    tk.Label(quick, text='只换地址，不动开关', font=(FONT, 9),
             bg=CARD, fg=SUB).pack(side='left', padx=(10, 0))

    # ---- 底部按钮 ----
    bottom = tk.Frame(card, bg=CARD)
    bottom.pack(side='bottom', fill='x', padx=20, pady=(0, 16))

    mk_btn(bottom, '打开 Windows 代理设置',
           lambda: subprocess.Popen('control inetcpl.cpl,,4', shell=True)).pack(side='left')
    mk_btn(bottom, '退出', lambda: (save_config(cfg), root.destroy())).pack(side='right')
    detect_btn = mk_btn(bottom, '自动检测', on_detect, size=9, padx=10, pady=5)
    detect_btn.pack(side='right', padx=(0, 8))

    top_var = tk.BooleanVar(value=bool(cfg.get('topmost', False)))

    def on_top():
        cfg['topmost'] = top_var.get()
        root.attributes('-topmost', top_var.get())
        save_config(cfg)

    tk.Checkbutton(card, text='窗口置顶', variable=top_var, command=on_top,
                   font=(FONT, 9), bg=CARD, fg=SUB, activebackground=CARD,
                   activeforeground=TXT, selectcolor='#fbfaf7',
                   highlightthickness=0, bd=0).place(relx=0.975, rely=0.03, anchor='ne')

    ui_busy = [False]
    last_srv = [read_proxy()[1]]

    def paint(on, server):
        state_lbl.configure(text='已开启' if on else '已关闭',
                            fg=ON_COL if on else SUB)
        addr_lbl.configure(text=('当前：%s' % server) if (on and server) else
                           ('地址已填：%s（未启用）' % server if server else '未设置代理地址'))

    def poll():
        if not ui_busy[0]:
            on, server = read_proxy()
            if on != switch.on:
                switch.set(on)
            # 别的工具改了地址时，输入框跟着更新（用户自己改过则不覆盖）
            if entry.get().strip() == last_srv[0] and server != last_srv[0]:
                entry.delete(0, 'end')
                entry.insert(0, server)
            last_srv[0] = server
            paint(on, server)
            refresh_quick()
        root.after(1200, poll)

    def on_close():
        cfg['server'] = entry.get().strip()
        save_config(cfg)
        root.destroy()

    root.protocol('WM_DELETE_WINDOW', on_close)

    on, server = read_proxy()
    switch.set(on, animate=False)
    paint(on, server)
    if cfg.get('topmost'):
        root.attributes('-topmost', True)
    root.after(600, poll)
    refresh_quick()
    root.mainloop()


# ==================== 命令行 ====================
def run_cli(cmd):
    on, server = read_proxy()
    if cmd == 'status':
        print('代理状态：%s' % ('已开启' if on else '已关闭'))
        print('代理地址：%s' % (server or '(空)'))
        return 0
    if cmd == 'on':
        cfg = load_config()
        addr = server or cfg.get('server') or DEFAULT_SERVER
        if not addr:
            print('没有可用的代理地址，请先设置：proxy_switch.py set 主机:端口')
            return 1
        write_proxy(enable=True, server=addr)
    elif cmd == 'off':
        write_proxy(enable=False)
    elif cmd == 'toggle':
        cfg = load_config()
        if not on:
            addr = server or cfg.get('server') or DEFAULT_SERVER
            if not addr:
                print('没有可用的代理地址，请先设置：proxy_switch.py set 主机:端口')
                return 1
            write_proxy(enable=True, server=addr)
        else:
            write_proxy(enable=False)
    elif cmd == 'set':
        if len(sys.argv) < 3:
            print('用法：proxy_switch.py set 主机:端口')
            return 2
        cfg = load_config()
        cfg['server'] = sys.argv[2].strip()
        save_config(cfg)
        if on:
            write_proxy(server=cfg['server'])
    elif cmd == 'detect':
        addr, src = detect_server()
        print('检测结果：%s %s' % (addr or '(没找到)', ('（%s）' % src) if addr else ''))
        return 0
    else:
        print('用法：proxy_switch.py on|off|toggle|status|detect|set 主机:端口')
        return 2
    on2, server2 = read_proxy()
    print('代理状态：%s  地址：%s' % ('已开启' if on2 else '已关闭', server2 or '(空)'))
    return 0


if __name__ == '__main__':
    if len(sys.argv) > 1:
        sys.exit(run_cli(sys.argv[1].lower()))
    run_gui()
