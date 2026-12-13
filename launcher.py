#!/usr/bin/env python3
"""DragonOS Tools: local inventory and unprivileged Tk launcher. Python 3.9+."""
import argparse
import configparser
import json
import os
from pathlib import Path
import queue
import shlex
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone

CONFIG = Path(os.environ.get('XDG_CONFIG_HOME', str(Path.home() / '.config'))) / 'dragonos-tools'
# Suggestions, NOT a manifest or a claim that these are installed.
CATALOG = {}
def known(category, gui, description, names):
    for name in names.split():
        CATALOG[name] = (category, gui, description)

known('GPS / GNSS', False, 'GPS position and satellite dashboard (gpsd client)', 'cgps')
known('GPS / GNSS', False, 'GPS receiver and protocol diagnostics', 'gpsmon')
known('GPS / GNSS', False, 'Read GPS data from gpsd', 'gpspipe')
known('GPS / GNSS', True, 'Graphical GPS receiver and satellite monitoring', 'xgps pygpsclient')
known('SDR', True, 'Software defined radio receiver and spectrum display', 'gqrx sdrpp SDRPlusPlus CubicSDR sdrangel SigDigger')
known('SDR', True, 'Build and run radio signal processing flowgraphs', 'gnuradio-companion')
known('SDR', True, 'Inspect recorded radio signals', 'inspectrum urh qspectrumanalyzer')
known('SDR', False, 'RTL-SDR capture, tuning, spectrum or hardware utility', 'rtl_test rtl_sdr rtl_tcp rtl_fm rtl_power rtl_eeprom')
known('SDR', False, 'HackRF hardware information, capture or spectrum utility', 'hackrf_info hackrf_transfer hackrf_sweep')
known('SDR', False, 'Enumerate and inspect SoapySDR devices', 'SoapySDRUtil')
known('SDR', True, 'Configure LimeSDR hardware', 'LimeSuiteGUI')
known('SDR', False, 'Configure or inspect SDR hardware', 'LimeUtil bladeRF-cli airspy_info airspy_rx')
known('Sub-GHz', False, 'Decode supported low power sensor and remote transmissions', 'rtl_433')
known('LoRa', False, 'Manage Meshtastic radios', 'meshtastic')
known('Digital voice', False, 'Decode supported digital voice radio signals', 'dsd dsd-fme dsdcc multimon-ng')
known('Amateur radio', True, 'Amateur radio digital modes', 'fldigi wsjtx js8call qsstv quisk')
known('Amateur radio', True, 'Configure radios or track satellites', 'chirp chirpw flrig gpredict')
known('Amateur radio', False, 'Software packet radio modem', 'direwolf')
known('Aircraft / maritime', False, 'Decode aircraft or maritime radio data', 'dump1090 readsb dump978 dumpvdl2 dumphfdl rtl_ais aisdecoder')
known('Aircraft / maritime', True, 'Satellite or aeronautical signal decoding', 'satdump JAERO jaero')
known('Networking', True, 'Inspect captured network traffic', 'wireshark')
known('Networking', False, 'Network discovery, capture or diagnostics', 'kismet tcpdump tshark nmap iperf3')
known('Diagnostics', False, 'Serial terminal', 'minicom picocom screen')
known('Diagnostics', False, 'uConsole AIO board controls; review arguments before use', 'aiov2_ctl')

def read_json(path, default):
    try:
        return json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return default

def save_json(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8')
    tmp.replace(path)

def capture(argv, warnings):
    try:
        p = subprocess.run(argv, text=True, capture_output=True, timeout=30)
        if p.returncode:
            warnings.append('Could not read: ' + shlex.join(argv))
        return p.stdout
    except (OSError, subprocess.TimeoutExpired) as e:
        warnings.append(str(e))
        return ''

def executable(path):
    return path.is_file() and os.access(path, os.X_OK)

def desktop_argv(value, name, icon, filename):
    """Conservative Exec parser: no shell, reject unknown/embedded field codes."""
    args = []
    for token in shlex.split(value):
        if token in ('%f', '%F', '%u', '%U'):
            continue
        if token == '%i':
            if icon:
                args.extend(['--icon', icon])
        elif token == '%c':
            args.append(name)
        elif token == '%k':
            args.append(str(filename))
        else:
            if '%' in token.replace('%%', ''):
                raise ValueError('Unsupported desktop Exec field code')
            args.append(token.replace('%%', '%'))
    if not args:
        raise ValueError('Empty desktop Exec')
    return args

def package_data(warnings):
    packages = {}
    fmt = '${binary:Package}\t${db:Status-Status}\t${Version}\t${Section}\t${binary:Summary}\n'
    for line in capture(['dpkg-query', '-W', '-f=' + fmt], warnings).splitlines():
        parts = line.split('\t', 4)
        if len(parts) == 5 and parts[1] == 'installed':
            name, _, version, section, desc = parts
            packages[name] = dict(version=version, section=section, description=desc)
    automatic = set(capture(['apt-mark', 'showauto'], warnings).splitlines())
    owners = {}
    for listing in Path('/var/lib/dpkg/info').glob('*.list'):
        pkg = listing.name[:-5]
        if pkg not in packages and pkg.split(':')[0] not in packages:
            continue
        try:
            for line in listing.read_text(errors='replace').splitlines():
                owners[line] = pkg
        except OSError as e:
            warnings.append(str(e))
    return packages, automatic, owners

def scan_paths(roots, warnings, limit=150000):
    count = 0
    for root in roots:
        if not root.exists():
            continue
        def error(e):
            warnings.append(str(e))
        for folder, dirs, files in os.walk(root, followlinks=False, onerror=error):
            dirs[:] = [d for d in dirs if d not in ('.git', '__pycache__', 'node_modules', 'include', 'doc', 'docs', 'test', 'tests')]
            for name in files:
                count += 1
                if count > limit:
                    warnings.append('Source scan file limit reached; use Add tool for missed paths.')
                    return
                p = Path(folder) / name
                if executable(p) or p.suffix == '.py':
                    yield p

def inventory(extra_roots=()):
    warnings = []
    packages, automatic, owners = package_data(warnings)
    tools = {}
    def add(path, argv=None, name=None, desc=None, terminal=None, source='Executable', cwd=None, preferred=False):
        path = Path(path)
        if not path.is_file():
            return
        key = str(path.absolute())
        if source == 'Desktop entry':
            key += '::' + json.dumps(argv, ensure_ascii=False)
            existing = tools.get(str(path.absolute()))
            if existing and existing['argv'] == argv:
                del tools[str(path.absolute())]
        base = path.name
        category, gui, hint = CATALOG.get(base, ('Other', False, 'Discovered executable; purpose not verified'))
        pkg = owners.get(str(path), '')
        meta = packages.get(pkg, packages.get(pkg.split(':')[0], {}))
        apt_state = ('automatic / possible dependency' if pkg.split(':')[0] in automatic else 'manual') if pkg else 'not owned by dpkg'
        if key in tools and source != 'Desktop entry':
            return
        tools[key] = dict(id=key, name=name or base, argv=argv or [key], category=category,
                          description=desc or (hint if base in CATALOG else meta.get('description', hint)),
                          terminal=not gui if terminal is None else terminal, cwd=cwd or str(path.parent),
                          source=source, package=pkg, apt_state=apt_state,
                          provenance='Unknown: no matching image manifest',
                          recommended=preferred or base in CATALOG or source == 'Desktop entry')
    # PATH and standard locations also capture Python console entry-point wrappers.
    bin_roots = set(os.environ.get('PATH', '').split(os.pathsep)) | {'/usr/bin', '/usr/sbin', '/usr/local/bin', '/usr/local/sbin', str(Path.home()/'.local/bin')}
    for folder in sorted(bin_roots):
        if not folder:
            continue
        try:
            for p in Path(folder).iterdir():
                if executable(p):
                    add(p)
        except OSError:
            pass
    roots = [Path('/usr/src'), Path('/opt'), Path.home()/'.local/share/pipx/venvs', Path.home()/'.local/pipx/venvs', Path.home()/'.pygpsclient/bin']
    roots.extend(Path(p).expanduser() for p in extra_roots)
    for p in scan_paths(roots, warnings):
        is_python = p.suffix == '.py' and not executable(p)
        # Non-executable Python files may be modules: list as candidates, never auto-run.
        interpreter = next((q for q in [p.parent/'python', p.parent/'python3'] if executable(q)), Path(sys.executable))
        add(p, [str(interpreter), str(p)] if is_python else None,
            source='Python candidate (review)' if is_python else 'Local/source executable')
    # User desktop entries override system entries, including Hidden tombstones.
    data_dirs = os.environ.get('XDG_DATA_DIRS', '/usr/local/share:/usr/share').split(':')
    data_dirs.append(os.environ.get('XDG_DATA_HOME', str(Path.home()/'.local/share')))
    desktops = {}
    for folder in data_dirs:
        appdir = Path(folder)/'applications'
        for p in appdir.rglob('*.desktop'):
            desktops[str(p.relative_to(appdir)).replace('/', '-')] = p
    for p in desktops.values():
        cp = configparser.ConfigParser(interpolation=None, strict=False)
        try:
            cp.read(p, encoding='utf-8')
            d = cp['Desktop Entry']
            if d.get('Type', '') != 'Application' or d.getboolean('Hidden', fallback=False):
                continue
            if not d.get('Exec') or (d.get('TryExec') and not shutil.which(d['TryExec'])):
                continue
            args = desktop_argv(d['Exec'], d.get('Name', p.stem), d.get('Icon', ''), p)
            cmd = shutil.which(args[0])
            if not cmd:
                continue
            # Explicit privilege wrappers are never launched by this catalog.
            if Path(cmd).name in ('sudo', 'pkexec', 'gksudo', 'su', 'doas'):
                warnings.append('Skipped privileged desktop entry: ' + str(p))
                continue
            args[0] = cmd
            add(cmd, args, d.get('Name'), d.get('Comment'), d.getboolean('Terminal', fallback=False),
                'Desktop entry', d.get('Path') or str(Path.home()), True)
        except (OSError, ValueError, configparser.Error, KeyError) as e:
            warnings.append('Desktop entry ' + str(p) + ': ' + str(e))
    for item in read_json(CONFIG/'custom.json', []):
        try:
            p = Path(item['path']).expanduser().absolute()
            add(p, [sys.executable, str(p)] if p.suffix == '.py' and not executable(p) else None,
                item.get('name'), item.get('description'), item.get('terminal', True), 'User-added', preferred=True)
        except (KeyError, TypeError):
            warnings.append('Invalid custom entry')
    return dict(created=datetime.now(timezone.utc).isoformat(), platform=sys.platform,
                image_provenance='Unverified; manual/automatic APT flags do not establish image origin.',
                packages=packages, tools=sorted(tools.values(), key=lambda x:x['name'].lower()), warnings=warnings)

def launch_argv(tool, arguments, terminal, which=shutil.which):
    argv = list(tool['argv']) + shlex.split(arguments)
    if Path(argv[0]).name in ('sudo', 'pkexec', 'gksudo', 'su', 'doas'):
        raise ValueError('Privilege wrappers are not launched. Use a separate terminal if needed.')
    if terminal:
        # Only the fixed terminal helper is executed; arguments remain separate argv items.
        helper = [sys.executable, str(Path(__file__).absolute()), '--terminal-run', *argv]
        for name, flag in [('x-terminal-emulator','-e'), ('lxterminal','-e'), ('xfce4-terminal','-x'), ('xterm','-e')]:
            found = which(name)
            if found:
                return [found, flag, *helper]
        raise ValueError('No supported terminal found (x-terminal-emulator, lxterminal, xfce4-terminal, xterm).')
    return argv

def terminal_run(argv):
    try:
        code = subprocess.call(argv)
        print('\nExited with status', code)
    except OSError as e:
        print(e)
    try:
        input('Press Enter to close...')
    except EOFError:
        pass

def gui(extra_roots=()):
    import tkinter as tk
    from tkinter import ttk, messagebox, filedialog, simpledialog
    root = tk.Tk()
    root.title('DragonOS Tools')
    root.geometry('700x450')
    root.minsize(580, 380)
    root.columnconfigure(0, weight=1)
    root.rowconfigure(2, weight=1)
    state = read_json(CONFIG/'preferences.json', {})
    favorites = set(state.get('favorites', []))
    modes = state.get('modes', {})
    data = {'tools': []}
    results = queue.Queue()
    search, category, broad = tk.StringVar(), tk.StringVar(value='All tools'), tk.BooleanVar()
    args, terminal, status = tk.StringVar(), tk.BooleanVar(value=True), tk.StringVar(value='Scanning...')
    top = ttk.Frame(root, padding=6)
    top.grid(row=0, column=0, sticky='ew')
    top.columnconfigure(1, weight=1)
    ttk.Label(top, text='Search').grid(row=0, column=0, padx=(0,6))
    entry = ttk.Entry(top, textvariable=search)
    entry.grid(row=0, column=1, sticky='ew')
    cats = ttk.Combobox(top, textvariable=category, state='readonly', width=22)
    cats.grid(row=0, column=2, padx=6)
    bar = ttk.Frame(root, padding=(6,0))
    bar.grid(row=1, column=0, sticky='ew')
    ttk.Checkbutton(bar, text='Include utilities / dependencies / candidates', variable=broad).pack(side='left')
    body = ttk.Panedwindow(root, orient='vertical')
    body.grid(row=2, column=0, sticky='nsew', padx=6, pady=4)
    listing = ttk.Frame(body)
    listing.columnconfigure(0, weight=1)
    listing.rowconfigure(0, weight=1)
    tree = ttk.Treeview(listing, columns=('category','source'), show='tree headings', selectmode='browse', height=8)
    tree.heading('#0', text='Tool')
    tree.heading('category', text='Category')
    tree.heading('source', text='Found through')
    tree.column('#0', width=240)
    tree.column('category', width=140)
    tree.column('source', width=180)
    tree.grid(row=0, column=0, sticky='nsew')
    scroll = ttk.Scrollbar(listing, command=tree.yview)
    scroll.grid(row=0, column=1, sticky='ns')
    tree.configure(yscrollcommand=scroll.set)
    body.add(listing, weight=3)
    detail = tk.Text(body, height=5, wrap='word', font=('TkDefaultFont', 10))
    body.add(detail, weight=1)
    bottom = ttk.Frame(root, padding=6)
    bottom.grid(row=3, column=0, sticky='ew')
    bottom.columnconfigure(1, weight=1)
    ttk.Label(bottom, text='Arguments').grid(row=0, column=0)
    ttk.Entry(bottom, textvariable=args).grid(row=0, column=1, sticky='ew', padx=6)
    ttk.Checkbutton(bottom, text='Terminal', variable=terminal).grid(row=0, column=2)
    ttk.Label(root, textvariable=status, anchor='w').grid(row=4, column=0, sticky='ew', padx=6)
    by_id = {}
    def prefs():
        try:
            save_json(CONFIG/'preferences.json', dict(favorites=sorted(favorites), modes=modes))
        except OSError as e:
            messagebox.showerror('Cannot save preferences', str(e))
    def selected():
        ids = tree.selection()
        return by_id.get(ids[0]) if ids else None
    def filter_tools(*unused):
        old = tree.selection()
        tree.delete(*tree.get_children())
        query = search.get().casefold()
        for t in data['tools']:
            if not broad.get() and not t['recommended'] and t['id'] not in favorites:
                continue
            c = category.get()
            if c == 'Favorites' and t['id'] not in favorites:
                continue
            if c not in ('All tools', 'Favorites') and t['category'] != c:
                continue
            if query not in ' '.join([t['name'], t['description'], t['category'], t['package'], *t['argv']]).casefold():
                continue
            tree.insert('', 'end', iid=t['id'], text=('★ ' if t['id'] in favorites else '') + t['name'], values=(t['category'],t['source']))
        if old and tree.exists(old[0]):
            tree.selection_set(old)
        status.set(f'{len(tree.get_children())} shown / {len(data["tools"])} discovered · {len(data.get("warnings", []))} scan notices')
    def show(*unused):
        t = selected()
        detail.configure(state='normal')
        detail.delete('1.0','end')
        if t:
            detail.insert('end', f'{t["description"]}\n{shlex.join(t["argv"])}\nPackage: {t["package"] or "none"} · {t["apt_state"]}\nImage origin: {t["provenance"]}')
            terminal.set(modes.get(t['id'], t['terminal']))
            args.set('')
        detail.configure(state='disabled')
    def launch():
        t = selected()
        if not t:
            return
        try:
            cmd = launch_argv(t, args.get(), terminal.get())
            logdir = CONFIG/'logs'
            logdir.mkdir(parents=True, exist_ok=True)
            with (logdir/'launch.log').open('ab') as log:
                subprocess.Popen(cmd, cwd=t['cwd'], stdout=log, stderr=log, start_new_session=True)
            modes[t['id']] = terminal.get()
            prefs()
            status.set('Started ' + t['name'] + ' · output: ' + str(logdir/'launch.log'))
        except (OSError, ValueError) as e:
            messagebox.showerror('Cannot launch tool', str(e))
    def favorite():
        t = selected()
        if t:
            favorites.symmetric_difference_update({t['id']})
            prefs()
            filter_tools()
    def refresh():
        refresh_button.configure(state='disabled')
        status.set('Scanning installed tools...')
        def worker():
            try:
                results.put(inventory(list(extra_roots) + state.get('extra_roots', [])))
            except Exception as e:
                results.put(e)
        threading.Thread(target=worker, daemon=True).start()
    def poll():
        nonlocal data, by_id
        try:
            result = results.get_nowait()
            refresh_button.configure(state='normal')
            if isinstance(result, Exception):
                messagebox.showerror('Inventory failed', str(result))
                status.set('Scan failed; try Refresh')
            else:
                data = result
                by_id = {t['id']:t for t in data['tools']}
                cats['values'] = ['All tools','Favorites'] + sorted({t['category'] for t in data['tools']})
                filter_tools()
        except queue.Empty:
            pass
        root.after(100, poll)
    def export():
        path = filedialog.asksaveasfilename(defaultextension='.json', initialfile='dragonos-inventory.json')
        if path:
            try:
                save_json(Path(path), data)
                status.set('Inventory exported')
            except OSError as e:
                messagebox.showerror('Export failed', str(e))
    def add_tool():
        path = filedialog.askopenfilename(title='Choose an executable or Python script', initialdir='/usr/src')
        if not path:
            return
        name = simpledialog.askstring('Tool name', 'Display name:', initialvalue=Path(path).name)
        if not name:
            return
        custom = read_json(CONFIG/'custom.json', [])
        custom.append(dict(path=path, name=name, description='User-added tool', terminal=True))
        try:
            save_json(CONFIG/'custom.json', custom)
            refresh()
        except OSError as e:
            messagebox.showerror('Cannot add tool', str(e))
    refresh_button = ttk.Button(bar, text='Refresh', command=refresh)
    refresh_button.pack(side='right')
    ttk.Button(bar, text='Export', command=export).pack(side='right')
    ttk.Button(bar, text='Add tool', command=add_tool).pack(side='right')
    ttk.Button(bottom, text='Favorite ★', command=favorite).grid(row=1,column=0,pady=(5,0))
    ttk.Button(bottom, text='Launch', command=launch).grid(row=1,column=2,pady=(5,0))
    ttk.Label(bottom, text='Arguments use quotes; shell operators are literal.').grid(row=1,column=1)
    for v in (search, category, broad):
        v.trace_add('write', filter_tools)
    tree.bind('<<TreeviewSelect>>', show)
    root.bind('<Control-f>', lambda e:entry.focus_set())
    refresh()
    poll()
    entry.focus_set()
    root.mainloop()

def main():
    if len(sys.argv)>1 and sys.argv[1] == '--terminal-run':
        terminal_run(sys.argv[2:])
        return
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--inventory', metavar='FILE', help='Export JSON without opening the GUI')
    parser.add_argument('--scan-root', action='append', default=[], help='Additional source/venv directory (repeatable)')
    opts = parser.parse_args()
    if opts.inventory:
        save_json(Path(opts.inventory), inventory(opts.scan_root))
    else:
        try:
            gui(opts.scan_root)
        except ImportError:
            sys.exit('Tkinter is unavailable. Install python3-tk, then run again.')

if __name__ == '__main__':
    main()
