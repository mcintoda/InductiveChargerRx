# Try the firmware on a dev board (before the brim boards arrive)

The firmware has never run on real hardware. An ESP32-S3 dev board has the same chip, so most of it can be
tested now: flashing, the `brim>` console, setup and Wi-Fi, alerts, updates over Wi-Fi, the LED patterns, the
buzzer and the charger / sleep behaviour. Then bring-up day only has to deal with the new boards.
What a dev board can't test: Qi charging, the battery, real level sensing, and the TMP117 / FDC1004 /
LIS2DW12 sensors (unless you add breakouts, see the end).

## 1. Parts (about $25)

| Item | Notes |
|---|---|
| **ESP32-S3-DevKitC-1-N8** (Espressif, or a clone with the same pinout) | N8 = 8 MB flash, no PSRAM, like brim's module. The N8R8 also works |
| Breadboard + jumper wires (male-male) | |
| **RGB LED, 5 mm, common anode** | Common anode like brim's LED. A common-cathode LED will not work |
| 3 × 220 Ω resistors | brim uses 196 Ω; 220 Ω is the nearest common value |
| 2 × 1 kΩ resistors | Piezo drive, like brim |
| 1 × 10 kΩ resistor | Fake battery reading for the unplugged test (step 4.7) |
| One of the 20 mm piezo discs from the brim order | Or any passive piezo disc / buzzer (not an "active" buzzer with a built-in oscillator) |
| USB cable to your computer | The DevKitC has two USB-C ports, see 2 |

## 2. Wiring

The DevKitC has two USB ports. **Use the one marked "USB"** (the chip's own USB, GPIO19/20), the same
connection as brim's bring-up cable. The one marked "UART" goes through a separate USB chip: it powers the board
without the chip's USB, which step 4.7 uses.

| From | To | Why |
|---|---|---|
| LED common anode (longest leg) | **GPIO12** | On brim the LED anode is on the sensor rail that GPIO12 switches |
| LED red leg → 220 Ω | **GPIO39** | Dev-board build only: brim's red pin GPIO26 isn't on the DevKitC headers |
| LED green leg → 220 Ω | **GPIO18** | |
| LED blue leg → 220 Ω | **GPIO47** | |
| Piezo lead 1 → 1 kΩ | **GPIO16** | Driven in antiphase, like brim |
| Piezo lead 2 → 1 kΩ | **GPIO17** | |
| Jumper (fit / remove) | **GPIO13 ↔ GND** | Fitted = "on a Qi pad" (brim's Qi-present signal) |
| Jumper (fit / remove) | **GPIO40 ↔ GND** | Fitted = "charging"; removed (on the pad) = "charged" |
| A short loose wire (optional) | **GPIO1** | Touching it = water on pad 1 (the wake pad) |

Leave everything else unconnected. A missing sensor is detected and skipped, and with the native USB attached the
battery reads "unknown", so nothing goes to sleep or reports an empty battery.

## 3. Install, build, flash

1. Install **ESP-IDF v5.3.6**: Espressif's "Get Started" guide for ESP32-S3 (Windows installer, or the
   Linux / macOS script). Use exactly 5.3.6.
2. Build the dev-board version (it only moves red to GPIO39):
   ```
   cd firmware
   . $IDF_PATH/export.sh            # Windows: use the "ESP-IDF 5.3 CMD" shortcut instead
   idf.py -B build-devkit -D SDKCONFIG=build-devkit/sdkconfig -D SDKCONFIG_DEFAULTS="sdkconfig.defaults;sdkconfig.devkit" build
   ```
3. Plug into the **USB** port. A serial port appears (`/dev/ttyACM0`, `COMx`, or `/dev/cu.usbmodem…`). Flash
   it the same way a brim board will be flashed, with a made-up serial number:
   ```
   python3 tools/flash_unit.py --port /dev/ttyACM0 --serial DEV1 --build build-devkit
   idf.py -B build-devkit -p /dev/ttyACM0 monitor
   ```
   A blank DevKitC normally enters download mode by itself. If it doesn't, hold **BOOT**, tap **RESET**,
   release BOOT, and run the command again.

**Never put the dev-board build on a brim board** (red would be on the wrong pin). For brim, use the normal
`idf.py build`.

## 4. Tests

Tick them off. Anything that fails, copy the monitor output and send it over.

| # | Do | Expect |
|---|---|---|
| 4.1 | Monitor running; press Enter | `brim>` prompt. `info` shows the firmware version and "FDC1004 absent, LIS2DW12 absent" |
| 4.2 | First start: on your phone, join Wi-Fi **brim-setup-XXXX** (password on the label `flash_unit.py` printed) | The setup page opens (else go to http://192.168.4.1). LED: setup pattern (cyan breathing) |
| 4.3 | Enter your Wi-Fi, subscribe to the shown ntfy topic in the ntfy app, Save | Restarts, joins Wi-Fi, ntfy shows **"brim is connected"** |
| 4.4 | `alert test`, then `alert full` | Both notifications arrive; "BATH FULL" is urgent |
| 4.5 | `led setup`, `charging`, `charged`, `monitor`, `nearly`, `alarm`, `hot`, `attention`, `ok`, `off` | Each matches the README colour table; ramps are smooth with no flicker; red is not much brighter than green / blue (else tune `GAIN[]` in status.c) |
| 4.6 | `beep chirp`, then `beep` | One chirp, then the full alarm (3 × 3 beeps). Loud enough with the disc in your fingers? The bonded disc will be louder |
| 4.7 | **Real sleep behaviour.** Unplug the USB port; plug the **UART** port instead (power only). Connect GPIO9 → 10 kΩ → 3V3 (reads as a full battery). Fit the GPIO13 jumper | Charger mode: the charging pattern breathes **smoothly and continuously**. This is the fix of 2026-12-12: before it, the light died whenever the chip light-slept. Remove GPIO40's jumper: steady green (charged) |
| 4.8 | Still on UART power: remove the GPIO13 jumper | It goes to deep sleep (LED off). Touch the GPIO1 wire: it wakes (bath mode). Put the jumper back: charger mode again |
| 4.9 | Back on the **USB** port with Wi-Fi set up: fit the GPIO13 jumper ("put on the charger") | ntfy shows **"brim is charging"** with a link to the settings page. Within 2 minutes (with no accelerometer, changes are unlocked only for the first 2 min on the pad) open it and upload `build-devkit/brim.bin`: it completes, restarts into the new image, and `info` still works |
| 4.10 | Remove the GPIO13 jumper. Then `fake 200` (pretend the water is 200 mm up) | Within about a minute: **BATH FULL** notification, the alarm sound and the red alarm light, as in a real bath. `fake off`, then restart (RESET button) to end it |

## 5. Optional: real sensors on breakouts

A **TMP117 breakout** (for example Adafruit 4821) shows the temperature path working. Wire VIN → **GPIO12**
(it is powered only while measuring, like on brim), GND → GND, SDA → **GPIO10**, SCL → **GPIO11**. Its default
address 0x48 is brim's. `sensors` then shows the temperature. The FDC1004 and LIS2DW12 have no common breakouts;
those wait for the real boards.
