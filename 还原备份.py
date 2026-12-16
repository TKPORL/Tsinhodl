# -*- coding: utf-8 -*-
"""
还原脚本 —— 把 Internet Settings 注册表恢复到备份时的状态

用法：python 还原备份.py              （自动用 .backup 里最新的备份）
      python 还原备份.py 某个.json    （指定备份文件）

只影响 HKCU\\Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings，
不会碰系统其它设置。备份文件在 .backup 目录，可反复还原。
"""

import glob
import json
import os
import sys
import winreg

APP_DIR = os.path.dirname(os.path.abspath(__file__))
BACKUP_DIR = os.path.join(APP_DIR, '.backup')
REG_PATH = r'Software\Microsoft\Windows\CurrentVersion\Internet Settings'


def decode(item):
    value = item['value']
    if isinstance(value, dict) and '__bytes__' in value:
        return bytes.fromhex(value['__bytes__'])
    return value


def main():
    if len(sys.argv) > 1:
        path = sys.argv[1]
    else:
        files = sorted(glob.glob(os.path.join(BACKUP_DIR, '*.json')))
        if not files:
            print('没找到备份文件（%s 为空）' % BACKUP_DIR)
            return 1
        path = files[-1]

    with open(path, encoding='utf-8') as f:
        data = json.load(f)

    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, REG_PATH, 0, winreg.KEY_SET_VALUE)
    n = 0
    for name, item in data.items():
        winreg.SetValueEx(key, name, 0, item['type'], decode(item))
        n += 1
    winreg.CloseKey(key)

    # 通知系统立即生效
    import ctypes
    wininet = ctypes.WinDLL('wininet')
    wininet.InternetSetOptionW(None, 39, None, 0)
    wininet.InternetSetOptionW(None, 37, None, 0)

    print('已还原 %d 项，来源：%s' % (n, os.path.basename(path)))
    print('ProxyEnable =', data.get('ProxyEnable', {}).get('value'))
    print('ProxyServer =', data.get('ProxyServer', {}).get('value'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
