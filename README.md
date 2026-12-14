# DragonOS Tools Launcher

A lightweight Python/Tk application for the ClockworkPi uConsole. No pip packages, web server, or background service required. Python 3.9+ and Tkinter are needed.

## Install on the uConsole

Download and extract this repository, or clone it. Open a terminal in the `dragonos-tools-launcher` directory and run:

```sh
python3 -c 'import tkinter; print("Tkinter available")'
python3 install.py
```

If the first command reports that Tkinter is missing, install `python3-tk` using your normal package manager, then rerun the installer. The installer does not install dependencies or request elevated permissions.

Open **DragonOS Tools** from the applications menu. A shortcut is also copied to your configured Desktop directory if it exists. Your desktop may ask you to mark it trusted or allow launching. You can also start directly:

```sh
python3 launcher.py
```

The dark interface follows the original category-sidebar and tool-card preview. The window starts at 900 × 550 pixels and can be resized down to 680 × 440 for smaller desktop work areas. Search with Ctrl+F. Choose a category or Favorites, select a tool, enter optional arguments, choose Terminal or direct GUI launch, then click Launch. For cgps, optional arguments can be `-s`. No GPS service or hardware settings are changed.

After the first scan, startup loads the saved catalog without scanning packages or directories again. Click **Refresh** after installing, removing, or moving tools; it rescans without blocking the window and saves the updated catalog. The first launch after this update needs one scan to create the cache. A missing, unreadable, or incompatible cache is rebuilt automatically. **Export** saves the inventory, packages, warnings, and provenance to JSON. **Add tool** registers a particular executable or Python script missed by discovery. Launch mode and favorites persist; arguments reset when the selection changes.

The normal view shows recognized tools and desktop applications. Enable **Include utilities / dependencies / candidates** to inspect the broader inventory. APT's automatic/manual status is evidence about package-manager state, not proof of image origin. Unknown tools have conservative terminal defaults; change Terminal if a tool is graphical.

### Interface preview

![DragonOS Tools interface](docs/ui-preview.png)

Screenshot of the actual interface using sample GPS entries for layout verification; the installed application discovers tools on your own device.

### Update an existing installation

From your cloned repository directory:

```sh
git pull --ff-only && python3 install.py
```

Close and reopen DragonOS Tools after installing. Favorites and launch preferences are retained.

## Discovery and limits

- Reads installed dpkg package versions, descriptions, ownership lists, and APT automatic flags.
- Checks PATH, standard executable directories, and user-local binaries.
- Scans `/usr/src`, `/opt`, pipx virtual environments and `~/.pygpsclient/bin` for compiled programs and Python launchers.
- Reads system and user desktop entries, including Exec, Terminal and working directory. Unsupported field codes and explicit privilege-wrapper desktop commands are skipped and recorded in scan notices.
- Lists non-executable `.py` files as **Python candidates (review)** in the broad view. They may be library modules, examples, or need their own virtual environment. They are not assumed to be standalone apps. Use Add tool to select the appropriate console script, or run the original environment's wrapper.
- Source scanning does not follow directory symlinks; it skips common documentation/test directories and stops after 150,000 files, recording a notice. Not every executable is an end-user tool. Arbitrary home directories, shell aliases, JARs and GNU Radio flowgraphs are not automatically cataloged.
- No source checkout, package installer, service or privileged command is run during inventory. The launcher never prepends sudo or requests elevation. Tools themselves can perform their normal actions when explicitly launched.
- Arguments use shell-style quoting for spaces, but there is no shell expansion, piping, redirection or command substitution. Environment and working directory are inherited except for desktop entries' explicit Path. Desktop Exec parsing is conservative rather than a full desktop specification implementation.
- Terminal launch uses an available `x-terminal-emulator`, `lxterminal`, `xfce4-terminal`, or `xterm`. Output stays visible until Enter is pressed. GUI output and launch errors go to `~/.config/dragonos-tools/logs/launch.log` (or the corresponding XDG config directory).

Scan an additional virtual environment or source tree:

```sh
python3 launcher.py --scan-root "$HOME/radio-tools"
```

Export an inventory without opening a window (also works over SSH):

```sh
python3 launcher.py --inventory "$HOME/dragonos-inventory.json"
```

The export contains local paths and installed package details. Inspect it before sharing. This build has no remote upload feature.

## Research and image provenance — 13 December 2026

Rex's [DragonOS release thread](https://forum.clockworkpi.com/t/dragonos-7-1-y-for-the-uconsole-and-devterm/17289) describes the original port as Ubuntu 22.04 aarch64 with uConsole kernel/hardware adaptations. Later upstream DragonOS Pi64 releases use a different base; their current software lists cannot prove what is in an older Rex image.

The public repositories checked were:

- [ak-rex/akrex-arm-repo](https://github.com/ak-rex/akrex-arm-repo), tree `6c8d5abb3ae228316b1b86e0c0d1a76894aba36a`: APT packages and separate optional installers. Its [PyGPSClient installer](https://github.com/ak-rex/akrex-arm-repo/blob/main/extras/pygpsclient-install.sh) creates `~/.pygpsclient/bin`. The existence of this installer does not establish that PyGPSClient is preinstalled.
- [ak-rex/ClockworkPi-pi-gen](https://github.com/ak-rex/ClockworkPi-pi-gen), tree `57af1d15aafd5aaeb8b6d5e5925a3ce4e3c9b764`: describes a Trixie DevTerm/uConsole builder. The inspected tree has staged package lists but no DragonOS-specific stage or manifest. It was not treated as the manifest for this Ubuntu-based DragonOS image.
- [DragonOS upstream download documentation](https://cemaxecuter.com/download/) identifies `/usr/src` as the location of source-installed software; the launcher scans it.

No exact DragonOS image build script/package manifest matching this device's image revision was located in these sources. Therefore **image origin stays Unknown**. Recognized radio tools are catalog suggestions, not an image manifest. Libraries without launchable files stay in the package export; possible dependency executables are available in the broader view. Precisely separating image-added software from base packages, dependencies and later user additions requires a matching image manifest/build recipe and base-image comparison.


## Validation

Automated tests cover saved-catalog loading, changed scan roots, invalid-cache recovery, desktop field codes, literal argument handling, terminal selection, privilege-wrapper rejection, compiled/Python discovery, scan limits, preference persistence and provenance labeling. A Windows Tk interaction check exercises category filtering, search, card selection, saved favorites, and layout at 900 × 550 and 700 × 450 using fixture data. Startup checks also verified that the first run saves a catalog, the next run displays cards without calling the inventory scanner, and Refresh still invokes a scan. The rendered interface was also inspected. Linux terminal integration, menu installation and real hardware applications still need an on-device check.

To run the included checks:

```sh
python3 -m unittest -v test_launcher.py
```

## Remove

Delete `~/.local/share/dragonos-tools`, `~/.local/share/applications/dragonos-tools.desktop`, and the Desktop shortcut. Optionally delete `~/.config/dragonos-tools` to remove preferences, custom entries and logs. If you set XDG directories, use those locations instead. This does not remove any radio software.
