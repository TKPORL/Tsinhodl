# -*- coding: utf-8 -*-
"""
重新打包成 exe —— 改了 proxy_switch.py 之后跑一次这个，就会生成新的 Tsinho代理开关.exe

用法：双击本文件，或命令行 python 打包exe.py
产物：项目目录下的 Tsinho代理开关.exe（单文件、免安装、对方不用装 Python）
"""

import os
import subprocess
import sys

APP_DIR = os.path.dirname(os.path.abspath(__file__))
PY = r'C:\Users\Administrator\.workbuddy\binaries\python\envs\proxy-switch\Scripts\python.exe'
EXE_NAME = 'Tsinho代理开关'


def main():
    if not os.path.exists(PY):
        print('打包环境不在了：%s' % PY)
        print('重建方法：')
        print(r'  C:\Python314\python.exe -m venv "%s"' % os.path.dirname(os.path.dirname(PY)))
        print(r'  "%s" -m pip install pyinstaller' % PY)
        return 1

    ico = os.path.join(APP_DIR, 'app.ico')
    cmd = [PY, '-m', 'PyInstaller', '--noconfirm', '--onefile', '--noconsole',
           '--name', 'ProxySwitch', '--icon', ico, '--add-data', ico + ';.',
           '--distpath', APP_DIR, '--workpath', os.path.join(APP_DIR, 'build'),
           '--specpath', os.path.join(APP_DIR, 'build'),
           os.path.join(APP_DIR, 'proxy_switch.py')]
    print('开始打包，大约需要半分钟…')
    code = subprocess.run(cmd, cwd=APP_DIR).returncode
    if code:
        print('打包失败，退出码 %d' % code)
        return code

    src = os.path.join(APP_DIR, 'ProxySwitch.exe')
    dst = os.path.join(APP_DIR, EXE_NAME + '.exe')
    os.replace(src, dst)   # 直接覆盖旧的 exe
    print('打包完成：%s  （%.1f MB）' % (dst, os.path.getsize(dst) / 1024 / 1024))
    return 0


if __name__ == '__main__':
    sys.exit(main())
