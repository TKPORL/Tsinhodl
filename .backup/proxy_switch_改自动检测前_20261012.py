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
import subprocess
import sys
import winreg

APP_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(APP_DIR, 'config.json')
REG_PATH = r'Software\Microsoft\Windows\CurrentVersion\Internet Settings'
HKCU = winreg.HKEY_CURRENT_USER
DEFAULT_SERVER = '192.168.1.44:8502'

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


def write_proxy(enable=None, server=None):
    """enable=True/False 写 ProxyEnable；server='host:port' 写 ProxyServer"""
    key = winreg.OpenKey(HKCU, REG_PATH, 0, winreg.KEY_SET_VALUE)
    if enable is not None:
        winreg.SetValueEx(key, 'ProxyEnable', 0, winreg.REG_DWORD, 1 if enable else 0)
    if server is not None:
        winreg.SetValueEx(key, 'ProxyServer', 0, winreg.REG_SZ, server)
    winreg.CloseKey(key)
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


# ==================== 配置 ====================
def load_config():
    cfg = {'server': DEFAULT_SERVER, 'topmost': False}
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
    root.title('代理开关')
    root.configure(bg=BG)
    root.resizable(False, False)

    ico = os.path.join(APP_DIR, '图标.ico')
    if os.path.exists(ico):
        try:
            root.iconbitmap(ico)
        except tk.TclError:
            pass

    W, H = 400, 312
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
            messagebox.showwarning('代理地址为空', '请先填写代理地址，例如 %s' % DEFAULT_SERVER)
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
    entry.insert(0, _srv0 or cfg.get('server', DEFAULT_SERVER))

    def on_apply():
        addr = entry.get().strip()
        if not addr:
            messagebox.showwarning('代理地址为空', '请填写代理地址，例如 %s' % DEFAULT_SERVER)
            return
        on_now, srv_now = read_proxy()
        if addr != srv_now:
            write_proxy(server=addr)
            cfg['server'] = addr
            save_config(cfg)
            paint(*read_proxy())
        apply_btn.configure(text='已应用')
        root.after(1200, lambda: apply_btn.configure(text='应用'))

    apply_btn = mk_btn(form, '应用', on_apply, size=9, padx=10, pady=4)
    apply_btn.pack(side='left', padx=(8, 0))

    tk.Label(card, text='地址可改；改完点「应用」，代理开着时立即生效', font=(FONT, 9),
             bg=CARD, fg=SUB).pack(anchor='w', padx=20, pady=(6, 0))

    # ---- 底部按钮 ----
    bottom = tk.Frame(card, bg=CARD)
    bottom.pack(side='bottom', fill='x', padx=20, pady=(0, 16))

    mk_btn(bottom, '打开 Windows 代理设置',
           lambda: subprocess.Popen('control inetcpl.cpl,,4', shell=True)).pack(side='left')
    mk_btn(bottom, '退出', lambda: (save_config(cfg), root.destroy())).pack(side='right')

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
        root.after(1200, poll)

    def on_close():
        cfg['server'] = entry.get().strip() or DEFAULT_SERVER
        save_config(cfg)
        root.destroy()

    root.protocol('WM_DELETE_WINDOW', on_close)

    on, server = read_proxy()
    switch.set(on, animate=False)
    paint(on, server)
    if cfg.get('topmost'):
        root.attributes('-topmost', True)
    root.after(600, poll)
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
        write_proxy(enable=True, server=(server or cfg.get('server', DEFAULT_SERVER)))
    elif cmd == 'off':
        write_proxy(enable=False)
    elif cmd == 'toggle':
        cfg = load_config()
        write_proxy(enable=not on,
                    server=((server or cfg.get('server', DEFAULT_SERVER)) if not on else None))
    else:
        print('用法：proxy_switch.py on|off|toggle|status')
        return 2
    on2, server2 = read_proxy()
    print('代理状态：%s  地址：%s' % ('已开启' if on2 else '已关闭', server2 or '(空)'))
    return 0


if __name__ == '__main__':
    if len(sys.argv) > 1:
        sys.exit(run_cli(sys.argv[1].lower()))
    run_gui()
