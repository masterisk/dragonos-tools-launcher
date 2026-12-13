#!/usr/bin/env python3
"""Install for the current Linux user; never requests root privileges."""
import os
from pathlib import Path
import shutil
import subprocess
import sys

if sys.platform != 'linux':
    sys.exit('Run this installer on the uConsole Linux desktop.')
try:
    import tkinter
except ImportError:
    sys.exit('Missing Tkinter. Install python3-tk with your package manager, then rerun.')

source = Path(__file__).resolve().parent
data = Path(os.environ.get('XDG_DATA_HOME', str(Path.home()/'.local/share')))
target = data/'dragonos-tools'
target.mkdir(parents=True, exist_ok=True)
shutil.copy2(source/'launcher.py', target/'launcher.py')

def quote(value):
    # Desktop Entry Exec quoting, including literal percent and backslashes.
    value = str(value).replace('%', '%%')
    for c in ('\\', '"', '`', '$'):
        value = value.replace(c, '\\' + c)
    return '"' + value + '"'

desktop = '[Desktop Entry]\nType=Application\nName=DragonOS Tools\nComment=Search and launch installed radio tools\n'
desktop += 'Exec=' + quote(sys.executable) + ' ' + quote(target/'launcher.py') + '\n'
desktop += 'Icon=applications-science\nTerminal=false\nCategories=Utility;HamRadio;\n'
menu = data/'applications/dragonos-tools.desktop'
menu.parent.mkdir(parents=True, exist_ok=True)
menu.write_text(desktop, encoding='utf-8')
menu.chmod(0o755)
desk = Path.home()/'Desktop'
try:
    result = subprocess.run(['xdg-user-dir', 'DESKTOP'], capture_output=True, text=True, check=True)
    if result.stdout.strip():
        desk = Path(result.stdout.strip())
except (OSError, subprocess.CalledProcessError):
    pass
if desk != Path.home() and desk.is_dir():
    shortcut = desk/menu.name
    shutil.copy2(menu, shortcut)
    shortcut.chmod(0o755)
    print('Desktop shortcut:', shortcut, '(your desktop may ask you to trust it)')
print('Installed menu shortcut:', menu)
print('Open DragonOS Tools from the applications menu.')
