# brim firmware (ESP-IDF 5.3.6, ESP32-S3)

| Module | What it does |
|---|---|
| `main.c` | State machine: **setup** (access point + form), **charger** (settings / OTA page, dry recalibration, factory-reset gesture), **bath** (sleep until PAD1 is wet, then track the fill every 2 s) |
| `level.c` | Level from the 6 electrodes + dry REF: per-pad learned full-wet value, REF drift compensation, chaining to reject water films, "top of pad n" detection. Pure C |
| `rate.c` | Least-squares fill rate over 60 s and time-to-alarm. Pure C |
| `policy.c` | What to send and when: filling (optional), nearly full (~2 min), **BATH FULL** (urgent, repeated every 60 s while still rising, max 15 min; above 60 mm the REF pad decides "still rising"), too hot, under water, low battery. Pure C |
| `sense_touch.c` | Touch peripheral: 7 channels, **driven shield on T14**, **idle channels high-impedance**, denoise; PAD1 as the deep-sleep wake channel |
| `tmp117.c` | One-shot ×8-averaged temperature over I²C, sensor powered from GPIO12 only while measuring |
| `power.c` | Battery voltage (ADC, 1M/1M divider), Qi-present, charge status, LED |
| `net.c` | Wi-Fi, ntfy HTTPS POST (CA bundle), setup / settings page, firmware upload (OTA) |
| `settings.c` | NVS settings: Wi-Fi, ntfy topic (random), alarm pad, hot-water limit, "notify when filling" |

## Build
```
. $IDF_PATH/export.sh          # ESP-IDF v5.3.6 (5.3.2 and older carry known Mbed TLS CVEs: docs/sbom/)
idf.py set-target esp32s3
idf.py build
```
**First flash: three wires, no buttons.** There is no USB socket on the board. Cut the end off a USB data cable and
solder black (GND), green (D+) and white (D−) to test pads TP2, TP5 and TP6; tape off the red +5 V wire (brim has no
5 V input). Power the board from its battery, or a 3.8 V bench supply on TP7 (+) / TP2 (−). Details:
[docs/bring-up.md §0](../docs/bring-up.md). Then run:

    idf.py -p /dev/ttyACM0 flash monitor      # Windows: -p COMx; macOS: /dev/cu.usbmodem*

No buttons and no pins to short. esptool resets the chip into its bootloader through the ESP32-S3's
built-in USB-Serial/JTAG, and a blank chip enumerates on its own. The firmware stays awake while a computer is
attached. Unsolder the wires before assembly. IO0 (TP4) and EN (TP3) are only for recovery.
Later updates: put brim on its charger, open the settings page, upload `build/brim.bin`.

## Release builds and production
Three builds share one flash layout: development (`idf.py build`), **signed release** (`sdkconfig.release`: only
signed images boot or upload) and **production** (`sdkconfig.production`: Secure Boot V2, flash and NVS encryption,
JTAG off; irreversible). Each unit is flashed once with `tools/flash_unit.py`: firmware and its setup-network password in
one pass, plus the card and Wi-Fi QR code. Commands, the signing key and the per-unit steps: [`docs/security.md`](../docs/security.md).
Boards flashed before 2026-11-23 need `idf.py erase-flash` once (the partition table moved to 0xC000).

## Bring-up builds and tools
- **Windows PC setup, flashing and faster builds:** [docs/windows-setup.md](../docs/windows-setup.md)
- **Before the boards arrive:** run it on an ESP32-S3-DevKitC-1 ([docs/devkit-test.md](../docs/devkit-test.md));
  `sdkconfig.devkit` only moves red to GPIO39. Never flash that build onto a brim board.
- **One flash per board:** `idf.py build`, then `python3 tools/flash_unit.py --port <port> --serial A1` (bootloader,
  partitions, app and factory data in one write). The same image does all of bring-up: with USB attached it never
  deep-sleeps (it waits awake for the wake conditions and restarts like a wake); unplugged it sleeps normally.
  Code changes: `idf.py flash` while the cable is on (not `app-flash`, which leaves the board on a Wi-Fi-uploaded slot), the settings page's upload after.
- **USB console** (`brim>`; any build while a computer is attached): `info`, `sensors`, `fake <mm>|off`,
  `alert nearly|full|hot|battery|test`, `led <state>`, `beep [chirp]`, `log`, `recal`. See docs/bring-up.md §0.
- **Last bath log:** 2 s samples (up to 512) saved to flash before each sleep; *Last bath log (CSV)* on the settings
  page, or `log` on the console.
- **Calibration** (pads and FDC1004) is saved to flash when it changes and reloaded after a power loss; a factory
  reset keeps it. **Firmware version and unexpected restarts** show on the settings page and in the weekly "brim OK".

## Host tests (no hardware)
```
make -C test          # level estimation, film rejection, drift, fill rate, alarm policy
```

## Use
1. First power-up: join Wi-Fi **brim-setup-XXXX**; the setup form pops up (captive portal; else http://192.168.4.1).
   Enter Wi-Fi, pick the alarm pad, **Copy** the ntfy topic and subscribe to it in the free ntfy app, then Save.
   brim joins the Wi-Fi and sends **"brim is connected"**. Wrong password: setup re-opens with an error (cyan blink).
2. On the Qi charger it sends a silent **"brim is charging"** alert; tap it for the settings page (10 minutes),
   which also has **Send a test alert** and the firmware upload. Saving or uploading there needs a **double-tap on
   brim** first (unlocks for 2 min; physical presence), see [`docs/security.md`](../docs/security.md).
3. Factory reset: put it on the charger 3 times within 20 s; it flashes red fast, then **double-tap it within 10 s**
   to confirm (a pad that keeps dropping the connection can't erase it by accident). No accelerometer: no confirmation.
4. On the charger brim stays awake (the pad powers it): charging light the whole time, settings page for the first
   10 min, one silent "brim is charging" per placement, check-ins on schedule. Lifted off: back to watching.
5. After BATH FULL, a top-up (the water rising again after it had stopped for 2 min) sends **BATH FILLING AGAIN**,
   even if the first alarm was silenced. Near the line brim checks every minute while someone is in the bath.
6. Battery: "battery low" below 20 % (during a bath or at a check-in); below 3.45 V it sends "battery empty" once and
   sleeps until it is put on a charger.
4. Level sensing (settings page): `FDC1004` (default; falls back to touch on boards without U5), `Touch` (ratiometric) or `Compare`.
   Compare logs `CMP,...` lines on the USB console for the bench protocol in `docs/sensing-options.md`.

## On the device (rev C)
The phone gets every alert through ntfy. The device also signals on its own, so a full bath is noticed even when
the phone is in another room or the Wi-Fi is down.

| LED (RGB, 5 mA per color) | Meaning |
|---|---|
| Cyan blink | Waiting for Wi-Fi setup (join **brim-setup-XXXX**) |
| Amber breathing / green steady | On the charger: charging / charged |
| Dim blue blip every 4 s | Watching a bath |
| Yellow slow breathing | Nearly full (about 2 min to go) |
| Red fast blink + 3 × 3 beeps | Bath full. Repeats every minute while it keeps rising, for up to 15 min |
| White steady | Alarm silenced on the device (double-tap) |
| Magenta breathing | Water above your temperature limit |
| Orange double blink | brim is tilted / out of its bracket |
| One 1 s flash (green / yellow / red) | Tapped or picked up while asleep: battery above 50 % / above 20 % / below |

**Check-in.** Every 2 days brim wakes, joins Wi-Fi for a few seconds and re-schedules a "brim hasn't checked in"
message 70 h ahead on the ntfy server (same sequence ID, so it replaces the previous one). If brim goes quiet (flat
battery, Wi-Fi gone, broken), the server delivers it. Once a week it also sends a silent "brim OK · battery %".
**Temperature:** "too hot" above 38 °C by default (quick-set 38 / 40 / 42 on the settings page) and an optional
"cooling down" level, both changed over Wi-Fi on the settings page.

| Gesture | Effect |
|---|---|
| **Double-tap the case** during an alarm | Acknowledge: no more repeats or beeps this bath (two green flashes + a chirp) |
| Tap or pick it up while it sleeps | Shows the battery color, then back to sleep |

Other checks:
- **Tilt.** At the start of each bath brim learns which way is "up" in its bracket. If it is tilted more than
  30° for 20 s while the bath is filling, the phone gets "brim is tilted".
- The piezo tone defaults to 4 kHz (`BUZ_HZ` in `buzzer.c`). Tune it to the loudest frequency of the disc once it
  is bonded into the plug.
