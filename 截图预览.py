# -*- coding: utf-8 -*-
"""
截图预览 —— 把界面渲染出来并存成 预览图.png

只做两件事：构建界面、截图。不读不写任何代理设置，跑完自动关窗。
用法：python 截图预览.py
"""

import ctypes
import os
import time
import tkinter as tk

from PIL import ImageGrab

import proxy_switch as ps

APP_DIR = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(APP_DIR, '预览图.png')


class RECT(ctypes.Structure):
    _fields_ = [('left', ctypes.c_long), ('top', ctypes.c_long),
                ('right', ctypes.c_long), ('bottom', ctypes.c_long)]


def capture(self):
    self.update_idletasks()
    self.update()
    self.attributes('-topmost', True)
    self.lift()
    time.sleep(0.4)
    self.update()

    # 取窗口真实可见外框（含标题栏，去掉不可见的缩放边框），避免截到桌面
    hwnd = ctypes.windll.user32.GetAncestor(self.winfo_id(), 2)  # GA_ROOT
    rect = RECT()
    got = ctypes.windll.dwmapi.DwmGetWindowAttribute(
        hwnd, 9, ctypes.byref(rect), ctypes.sizeof(rect))  # DWMWA_EXTENDED_FRAME_BOUNDS
    if got != 0:
        ctypes.windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
    bbox = (rect.left, rect.top, rect.right, rect.bottom)

    time.sleep(0.3)
    img = ImageGrab.grab(bbox=bbox, all_screens=True)
    img.save(OUT)
    print('已生成：%s  尺寸：%s' % (OUT, img.size))
    self.destroy()


tk.Tk.mainloop = capture
ps.run_gui()
