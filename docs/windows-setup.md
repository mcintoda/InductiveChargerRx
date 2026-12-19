# Windows PC setup for building and flashing brim

How to set up a Windows 10/11 PC to build the firmware, flash boards through the bring-up cable and use the bench
console. This was tested on the first brim boards (2026-12). The board side of bring-up is in [bring-up.md](bring-up.md).

## 1. One-time install (PowerShell, normal user)

```powershell
winget install --id Git.Git -e
winget install --id Python.Python.3.11 -e
Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
```
Close PowerShell and open a new window. Then install ESP-IDF **v5.3.6**. Use exactly this version: older 5.3.x releases
carry known Mbed TLS CVEs (see `docs/sbom/`), and newer releases are untested with this firmware.
```powershell
git config --global core.longpaths true
git clone -b v5.3.6 --recursive https://github.com/espressif/esp-idf.git C:\esp\esp-idf
C:\esp\esp-idf\install.ps1 esp32s3
```
This takes 10–30 minutes and ends with "All done!". Keep the install path short with no spaces, and outside OneDrive.

## 2. Get the code and build

```powershell
C:\esp\esp-idf\export.ps1
cd $HOME
git clone https://github.com/mcintoda/brim.git
cd brim
git checkout claude/new-hardware-project-design-clfgwc
cd firmware
idf.py build
```

**Every new PowerShell window** needs these two lines first. Without them, `idf.py` and `esptool` are not found:
```powershell
C:\esp\esp-idf\export.ps1
cd $HOME\brim\firmware
```

## 3. Flash a board

1. Power the board: a bench supply at 3.7 V (100 mA limit for the first power-up) with + on **BAT** and − on **GND**, or
   a battery on the BATT holes.
2. Plug in the bring-up cable (see [bring-up.md](bring-up.md) §0): white to D−, green to D+, black to GND, red not
   connected.
3. Find the port with `Get-PnpDevice -Class Ports -PresentOnly` and look for "USB Serial Device (COMx)". Windows
   needs no driver.

| Task | Command |
|---|---|
| First flash of a new board (firmware plus serial number plus setup password) | `python tools\flash_unit.py --port COM5 --serial A1` |
| Update the firmware over USB (keeps the serial number, password and settings) | `idf.py -p COM5 flash monitor` |
| Console only | `idf.py -p COM5 monitor` (quit with **Ctrl+]**) |
| Show a unit's setup network and password again | `type labels\A1-card.txt` |

On a **new** board use `flash_unit.py` first: `idf.py flash` writes the firmware but not the factory data, and the
unit then refuses to open its setup network. On a board that has been through `flash_unit.py`, `idf.py flash` leaves
the factory data and settings alone.

**Use `flash`, not `app-flash`.** The board has two firmware slots. An update from the settings page goes into the
other slot and makes the board start from there. `app-flash` always writes slot 1 and does not change which slot
starts, so after a Wi-Fi update the board keeps running the uploaded firmware and the USB flash seems to do
nothing. The monitor then warns "Checksum mismatch between flashed and built applications", and `App version` in the
boot log shows the old version. `flash` also resets the slot choice to slot 1.

## 4. Faster builds

A normal update (`git pull`, then `idf.py -p COM5 flash monitor`) recompiles only the changed files and should take
30–60 s. These settings keep it that way:

1. **Exclude the build folders from Windows Defender.** Defender scans every file the compiler writes, which makes
   builds 2–3× slower. Run this once in an **Administrator** PowerShell:
   ```powershell
   Add-MpPreference -ExclusionPath "C:\esp", "$env:USERPROFILE\.espressif", "$env:USERPROFILE\brim"
   ```
   If you use a different antivirus, add the same three folders there.
2. **Turn on ccache**, which ESP-IDF installs. It reuses earlier compile results after a full rebuild. Run this once,
   then open a new PowerShell window:
   ```powershell
   [Environment]::SetEnvironmentVariable("IDF_CCACHE_ENABLE", "1", "User")
   ```
3. **Use one command.** `flash` builds first, so a separate `idf.py build` is not needed.
4. **Avoid full rebuilds.** Do not delete `build\` or `sdkconfig` unless asked to. A full rebuild (5–10 min) also
   happens once when a new firmware setting is added to `main/Kconfig.projbuild`.
5. **Keep the project off OneDrive-synced folders.** Syncing slows builds a lot.

`sdkconfig` is a generated local file, made from `sdkconfig.defaults` plus each setting's default. It keeps the values
from the build that created it. When a setting's default changes (for example the LED brightness), delete `sdkconfig`
once so it is regenerated: `Remove-Item sdkconfig`, then build.

## 5. Common errors

| Error | Fix |
|---|---|
| `idf.py` / `esptool` not recognized, or `No module named esptool` | Run `C:\esp\esp-idf\export.ps1` in this window |
| `can't open file 'C:\WINDOWS\system32\tools\...'` | Wrong folder: `cd $HOME\brim\firmware` |
| "Running scripts is disabled" | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` |
| Path or long-path errors during install | `git config --global core.longpaths true`, then rerun `install.ps1 esp32s3` (it resumes) |
| Port busy | Close any other monitor, Arduino IDE or PuTTY window |
| No COM port appears | Swap the green and white wires. If it still doesn't appear: hold IO0 to GND, tap EN to GND once, then let go of IO0 |
