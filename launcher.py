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

def catalog_roots(extra_roots):
    return sorted({str(Path(p).expanduser().absolute()) for p in extra_roots})

def load_catalog(extra_roots=()):
    """Read the last inventory without probing packages, directories or programs."""
    cached = read_json(CONFIG/'catalog.json', None)
    if not isinstance(cached, dict) or cached.get('version') != 1:
        return None
    if cached.get('roots') != catalog_roots(extra_roots):
        return None
    data = cached.get('inventory')
    if not isinstance(data, dict) or not isinstance(data.get('tools'), list):
        return None
    if not isinstance(data.get('warnings'), list) or not isinstance(data.get('packages'), dict):
        return None
    required = ('id','name','category','description','cwd','source','package','apt_state','provenance')
    ids = set()
    for tool in data['tools']:
        if not isinstance(tool, dict) or any(not isinstance(tool.get(k), str) for k in required):
            return None
        if tool['id'] in ids or not isinstance(tool.get('terminal'), bool) or not isinstance(tool.get('recommended'), bool):
            return None
        ids.add(tool['id'])
        argv = tool.get('argv')
        if not isinstance(argv, list) or not argv or any(not isinstance(a, str) for a in argv):
            return None
    return data

def save_catalog(data, extra_roots=()):
    save_json(CONFIG/'catalog.json', dict(version=1, roots=catalog_roots(extra_roots), inventory=data))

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
    from tkinter import messagebox, filedialog, simpledialog
    bg, panel, line, fg, muted = '#1b1919', '#353333', '#494646', '#f5f4f4', '#bdb9bb'
    accent = '#b9dfc7'
    root = tk.Tk()
    root.title('DragonOS Tools')
    root.configure(bg=bg)
    root.geometry('900x550')
    root.minsize(680, 440)
    root.option_add('*Font', 'TkDefaultFont 10')
    state = read_json(CONFIG/'preferences.json', {})
    scan_roots = list(extra_roots)+state.get('extra_roots',[])
    favorites = set(state.get('favorites', []))
    modes = state.get('modes', {})
    data, selected_id, visible = {'tools': []}, None, []
    results = queue.Queue()
    search, category = tk.StringVar(), tk.StringVar(value='All tools')
    broad, terminal = tk.BooleanVar(), tk.BooleanVar(value=True)
    args, status = tk.StringVar(), tk.StringVar(value='Scanning installed tools…')
    shell = tk.Frame(root, bg=panel, highlightbackground=line, highlightthickness=1)
    shell.pack(fill='both', expand=True, padx=18, pady=16)
    shell.columnconfigure(0, weight=1)
    shell.rowconfigure(2, weight=1)
    header = tk.Frame(shell, bg=panel)
    header.grid(row=0, column=0, sticky='ew', padx=18, pady=(16, 10))
    tk.Label(header, text='◉  DragonOS Tools', bg=panel, fg=fg,
             font=('TkDefaultFont', 20, 'bold')).pack(side='left')
    def button(parent, text, command, primary=False):
        return tk.Button(parent, text=text, command=command, bg=accent if primary else panel,
                         fg=bg if primary else fg, activebackground='#53665a' if primary else '#464343',
                         activeforeground=fg, relief='flat', bd=0, padx=10, pady=5,
                         cursor='hand2', highlightthickness=1, highlightbackground=line)
    searchbox = tk.Frame(shell, bg=panel, highlightbackground=line, highlightthickness=1)
    searchbox.grid(row=1, column=0, sticky='ew', padx=18, pady=(0,10))
    tk.Label(searchbox, text='⌕', font=('TkDefaultFont', 18), bg=panel, fg=muted).pack(side='left', padx=(10,4))
    entry = tk.Entry(searchbox, textvariable=search, bg=panel, fg=fg, insertbackground=fg,
                     relief='flat', highlightthickness=0, font=('TkDefaultFont', 11))
    entry.pack(side='left', fill='x', expand=True, padx=4, pady=10)
    placeholder = tk.Label(entry, text='Search installed tools…', bg=panel, fg=muted, cursor='xterm')
    placeholder.place(x=0,y=0)
    placeholder.bind('<Button-1>', lambda e:entry.focus_set())
    def placeholder_state(*unused):
        if search.get() or root.focus_get() == entry:
            placeholder.place_forget()
        else:
            placeholder.place(x=0,y=0)
    entry.bind('<FocusIn>', placeholder_state)
    entry.bind('<FocusOut>', placeholder_state)
    body = tk.Frame(shell, bg=panel)
    body.grid(row=2, column=0, sticky='nsew', padx=18)
    body.columnconfigure(2, weight=1)
    body.rowconfigure(0, weight=1)
    sidebar = tk.Frame(body, bg=panel, width=150)
    sidebar.grid(row=0,column=0,sticky='nsw',padx=(0,12))
    tk.Label(sidebar, text='Categories', bg=panel, fg=fg, font=('TkDefaultFont', 10,'bold'), anchor='w').pack(fill='x', pady=(3,10))
    categories = tk.Listbox(sidebar, bg=panel, fg=muted, selectbackground='#444a46',
                            selectforeground=fg, relief='flat', bd=0, highlightthickness=0,
                            activestyle='none', exportselection=False, width=18, font=('TkDefaultFont', 11),
                            selectmode='browse')
    categories.pack(fill='both', expand=True)
    tk.Frame(body, bg=line, width=1).grid(row=0,column=1,sticky='ns',padx=(0,14))
    listing = tk.Frame(body, bg=panel)
    listing.grid(row=0,column=2,sticky='nsew')
    listing.columnconfigure(0,weight=1)
    listing.rowconfigure(0,weight=1)
    cards = tk.Canvas(listing,bg=panel,highlightthickness=0,bd=0,takefocus=True)
    cards.grid(row=0,column=0,sticky='nsew')
    scroll = tk.Scrollbar(listing,orient='vertical',command=cards.yview,bg=panel,troughcolor=panel,
                          activebackground=line,relief='flat',width=10)
    scroll.grid(row=0,column=1,sticky='ns')
    cards.configure(yscrollcommand=scroll.set)
    footer = tk.Frame(shell,bg=panel)
    footer.grid(row=3,column=0,sticky='ew',padx=18,pady=(10,6))
    footer.columnconfigure(1,weight=1)
    tk.Label(footer,text='Arguments',bg=panel,fg=muted).grid(row=0,column=0,sticky='w',padx=(0,10))
    arg_entry = tk.Entry(footer,textvariable=args,bg='#2b2929',fg=fg,insertbackground=fg,
                         relief='flat',highlightthickness=1,highlightbackground=line)
    arg_entry.grid(row=0,column=1,sticky='ew',ipady=6)
    tk.Checkbutton(footer,text='Terminal',variable=terminal,bg=panel,fg=muted,selectcolor=panel,
                   activebackground=panel,activeforeground=fg).grid(row=0,column=2,padx=8)
    toolsbar = tk.Frame(shell,bg=panel)
    toolsbar.grid(row=4,column=0,sticky='ew',padx=18,pady=(0,8))
    tk.Checkbutton(toolsbar,text='Include utilities / dependencies',variable=broad,bg=panel,fg=muted,
                   selectcolor=panel,activebackground=panel,activeforeground=fg).pack(side='left')
    tk.Label(shell,textvariable=status,bg=panel,fg=muted,anchor='w',font=('TkDefaultFont',9)).grid(
        row=5,column=0,sticky='ew',padx=18,pady=(0,10))
    by_id, category_names = {}, []
    def prefs():
        try:
            save_json(CONFIG/'preferences.json',dict(favorites=sorted(favorites),modes=modes))
        except OSError as e:
            messagebox.showerror('Cannot save preferences',str(e))
    def selected():
        return by_id.get(selected_id)
    def select(tool_id):
        nonlocal selected_id
        if tool_id is not None:
            cards.focus_set()
        if selected_id != tool_id:
            selected_id = tool_id
            t = selected()
            args.set('')
            terminal.set(modes.get(tool_id,t['terminal']) if t else True)
        launch_button.configure(state='normal' if selected() else 'disabled')
        paint()
    def fit(text, pixels, font):
        from tkinter import font as tkfont
        measure = tkfont.Font(root=root,font=font)
        if measure.measure(text) <= pixels:
            return text
        while text and measure.measure(text+'…') > pixels:
            text = text[:-1]
        return text+'…'
    def rounded(x1,y1,x2,y2,r=11,**kwargs):
        points = [x1+r,y1,x2-r,y1,x2,y1,x2,y1+r,x2,y2-r,x2,y2,x2-r,y2,
                  x1+r,y2,x1,y2,x1,y2-r,x1,y1+r,x1,y1]
        return cards.create_polygon(points,smooth=True,splinesteps=16,**kwargs)
    def paint(*unused):
        cards.delete('all')
        width = max(180,cards.winfo_width()-4)
        cards.configure(scrollregion=(0,0,width,max(1,len(visible)*108)))
        if not visible:
            cards.create_text(18,30,text='No matching tools' if data['tools'] else status.get(),
                              anchor='nw',fill=muted,font=('TkDefaultFont',11))
            return
        # Draw only cards near the viewport, even for thousands of candidates.
        first = max(0,int(cards.canvasy(0)//108)-1)
        last = min(len(visible),int(cards.canvasy(cards.winfo_height())//108)+2)
        for index in range(first,last):
            t = visible[index]
            y, tag = index*108, 'tool'+str(index)
            rounded(1,y+1,width,y+99,fill='#393c3a' if t['id']==selected_id else panel,
                    outline='#80978a' if t['id']==selected_id else line,width=1,tags=(tag,))
            cards.create_text(16,y+22,text='›_' if t['terminal'] else '▣',anchor='w',fill=fg,
                              font=('TkDefaultFont',12,'bold'),tags=(tag,))
            cards.create_text(42,y+22,text=fit(t['name'],width-100,('TkDefaultFont',11,'bold')),
                              anchor='w',fill=fg,font=('TkDefaultFont',11,'bold'),tags=(tag,))
            cards.create_text(16,y+51,text=fit(t['description'],width-36,('TkDefaultFont',10)),
                              anchor='w',fill=muted,font=('TkDefaultFont',10),tags=(tag,))
            cards.create_text(16,y+75,text=fit(t['argv'][0],width-36,('TkDefaultFont',10)),
                              anchor='w',fill=muted,font=('TkDefaultFont',10),tags=(tag,))
            star = 'star'+str(index)
            cards.create_text(width-23,y+22,text='★' if t['id'] in favorites else '☆',fill=accent if t['id'] in favorites else muted,
                              font=('TkDefaultFont',19),tags=(star,))
            cards.tag_bind(tag,'<Button-1>',lambda e,k=t['id']:select(k))
            cards.tag_bind(star,'<Button-1>',lambda e,k=t['id']:favorite(k))
    def filter_tools(*unused):
        placeholder_state()
        query,c = search.get().casefold(),category.get()
        visible[:] = [t for t in data['tools']
                      if (broad.get() or t['recommended'] or t['id'] in favorites)
                      and (c!='Favorites' or t['id'] in favorites)
                      and (c in ('All tools','Favorites') or t['category']==c)
                      and query in ' '.join([t['name'],t['description'],t['category'],t['package'],*t['argv']]).casefold()]
        if selected_id and all(t['id']!=selected_id for t in visible):
            select(None)
        cards.yview_moveto(0)
        status.set(f'{len(visible)} tools · {len(data.get("warnings",[]))} scan notices · Select a tool to launch')
        paint()
    def favorite(tool_id):
        favorites.symmetric_difference_update({tool_id})
        prefs()
        filter_tools()
    def launch():
        t = selected()
        if not t:
            return
        try:
            cmd = launch_argv(t,args.get(),terminal.get())
            logdir = CONFIG/'logs'
            logdir.mkdir(parents=True,exist_ok=True)
            with (logdir/'launch.log').open('ab') as log:
                subprocess.Popen(cmd,cwd=t['cwd'],stdout=log,stderr=log,start_new_session=True)
            modes[t['id']] = terminal.get()
            prefs()
            status.set('Started '+t['name']+' · output: '+str(logdir/'launch.log'))
        except (OSError,ValueError) as e:
            messagebox.showerror('Cannot launch tool',str(e))
    def details():
        t = selected()
        if t:
            messagebox.showinfo(t['name'],f'{t["description"]}\n\n{shlex.join(t["argv"])}\n\nFound through: {t["source"]}\nPackage: {t["package"] or "none"}\nAPT: {t["apt_state"]}\nImage origin: {t["provenance"]}')
    def refresh():
        refresh_button.configure(state='disabled')
        status.set('Scanning installed tools…')
        def worker():
            try:
                result = inventory(scan_roots)
                try:
                    save_catalog(result, scan_roots)
                except OSError as e:
                    result['warnings'].append('Could not save catalog for next startup: '+str(e))
                results.put(result)
            except Exception as e:
                results.put(e)
        threading.Thread(target=worker,daemon=True).start()
    def category_select(*unused):
        ids = categories.curselection()
        if ids:
            category.set(category_names[ids[0]])
    def poll():
        try:
            result = results.get_nowait()
            refresh_button.configure(state='normal')
            if isinstance(result,Exception):
                messagebox.showerror('Inventory failed',str(result))
                status.set('Scan failed; try Refresh')
            else:
                show_catalog(result)
        except queue.Empty:
            pass
        root.after(100,poll)
    def show_catalog(result):
        nonlocal data,by_id
        data,by_id = result,{t['id']:t for t in result['tools']}
        standard = ['GPS / GNSS','SDR','Sub-GHz','LoRa','Networking','Digital voice','Diagnostics']
        category_names[:] = ['All tools','Favorites']+standard+sorted({t['category'] for t in data['tools']}-set(standard))
        categories.delete(0,'end')
        for name in category_names:
            categories.insert('end',name)
        categories.selection_set(category_names.index(category.get()) if category.get() in category_names else 0)
        filter_tools()
    def export():
        path = filedialog.asksaveasfilename(defaultextension='.json',initialfile='dragonos-inventory.json')
        if path:
            try:
                save_json(Path(path),data)
                status.set('Inventory exported')
            except OSError as e:
                messagebox.showerror('Export failed',str(e))
    def add_tool():
        path = filedialog.askopenfilename(title='Choose an executable or Python script',initialdir='/usr/src')
        if not path:
            return
        name = simpledialog.askstring('Tool name','Display name:',initialvalue=Path(path).name)
        if name:
            custom = read_json(CONFIG/'custom.json',[])
            custom.append(dict(path=path,name=name,description='User-added tool',terminal=True))
            try:
                save_json(CONFIG/'custom.json',custom)
                refresh()
            except OSError as e:
                messagebox.showerror('Cannot add tool',str(e))
    launch_button = button(footer,'Launch',launch,True)
    launch_button.grid(row=0,column=3,padx=(0,0))
    launch_button.configure(state='disabled')
    button(toolsbar,'Details',details).pack(side='right',padx=(6,0))
    button(toolsbar,'Export',export).pack(side='right',padx=(6,0))
    button(toolsbar,'Add tool',add_tool).pack(side='right',padx=(6,0))
    refresh_button = button(header,'Refresh',refresh)
    refresh_button.pack(side='right')
    categories.bind('<<ListboxSelect>>',category_select)
    for v in (search,category,broad):
        v.trace_add('write',filter_tools)
    cards.bind('<Configure>',paint)
    # Repaint after scrolling because cards outside the viewport are virtualized.
    def scroll_to(*values):
        cards.yview(*values)
        paint()
    scroll.configure(command=scroll_to)
    def wheel(event):
        step = (-1 if event.delta>0 else 1) if event.delta else (-1 if event.num==4 else 1)
        cards.yview_scroll(step*3,'units')
        paint()
        return 'break'
    for event in ('<MouseWheel>','<Button-4>','<Button-5>'):
        cards.bind(event,wheel)
    def move(delta):
        if not visible:
            return 'break'
        ids = [t['id'] for t in visible]
        i = max(0,min(len(ids)-1,(ids.index(selected_id) if selected_id in ids else -1)+delta))
        select(ids[i])
        cards.yview_moveto(i*108/max(1,len(ids)*108))
        paint()
        return 'break'
    cards.bind('<Down>',lambda e:move(1))
    cards.bind('<Up>',lambda e:move(-1))
    cards.bind('<Return>',lambda e:launch())
    root.bind('<Control-f>',lambda e:entry.focus_set())
    cached = load_catalog(scan_roots)
    if cached is None:
        refresh()
    else:
        show_catalog(cached)
        status.set(f'{len(visible)} tools · Saved catalog · Refresh to check installed apps')
    poll()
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
