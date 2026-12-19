# Bring-up log

Results per board, in the order of [bring-up.md](bring-up.md). Copy the pass/fail results into the Bring-up tab of the
cost-model spreadsheet as well.

## Board A1 (panel 0003, FDC1004 build): 2026-12-17 to 2026-12-19

| Step | Result | Notes |
|---|---|---|
| Visual check, pin 1 | ✅ | From photos: U2, U5, U7 pin 1 in the right place. U4, Q1 and U1 can only fit one way. The 4 empty resistor footprints next to R17 (R15, R16, R17, R20) are for the touch build only |
| Resistance BAT–GND, 3V3–GND | — | Not recorded |
| First power-up, 3V3 / current | — | Not recorded. Board boots on a 3.7 V bench supply at BAT and GND |
| Bring-up cable, USB enumeration | ✅ | COM port on Windows, no driver |
| Flash (`flash_unit.py`, serial A1) | ✅ | Setup network `brim-setup-2475` |
| Boot log | ✅ | `FDC1004 fitted, wake pad 2`, `LIS2DW12 fitted` |
| `sensors`: TMP117 | ✅ | 22.1–22.3 °C at room temperature |
| `sensors`: battery ADC | ✅ | 3704–3730 mV on a 3.7 V supply |
| `sensors`: FDC1004, dry, open board | ✅ | 6.54 / 3.68 / 3.84 / 4.32 pF, repeats within 0.01 pF. With the battery fitted: 6.37 / 3.58 / 3.75 / 4.24 pF, pads 5, 6 and REF repeat within ±0.005 pF. Pad 1 jumped once to 6.88 (USB cable or hand near it?): watch for it |
| `sensors`: touch raw, dry, open board | ✅ | 18.6k 73.8k 73.0k 74.8k 15.9k 15.6k 15.2k, repeats within 0.1 % |
| `sensors`: LIS2DW12 | ✅ | 0.01 / −0.00 / 0.99 g lying flat |
| LED `red` / `green` / `blue` | ✅ | Each color correct, so D1 is fitted the right way round. Brightness default set to 10 % |
| Piezo `beep` | — | Piezo not fitted yet |
| Wi-Fi setup, "brim is connected" | ✅ | WPA3 home mesh network, RSSI −56 to −85 dBm on the open board depending on which access point it joins. ntfy 200, watchdog check-in 200 |
| `alert test` | ✅ | Notification on the phone |
| `fake 200`, full alarm | ✅ | BATH FULL notification received, LED flashes red |
| Battery fitted | ✅ | 3708–3716 mV |
| Qi charging | — | |
| Deep-sleep current | — | |

### Firmware fixes found on this board
- **Over-the-air update tested from the bench `web` page:** upload, check, restart and confirmation all worked
  (`firmware updated: 4cfe891 -> 4cfe891`). Found with it:
  - **USB flashes after a Wi-Fi update seemed to do nothing.** The upload made the board start from `ota_1`.
    `idf.py app-flash` writes `ota_0` and leaves the boot choice alone, so the board kept running the uploaded build
    ("Checksum mismatch between flashed and built applications", `App version` unchanged). Use `idf.py flash`, which
    also resets the boot choice. The docs now say so.
  - The page gave no progress and the board logged nothing; a dropped upload showed only `httpd_sock_err: error in
    recv : 104`. The page now has a progress bar, refusal reasons and a confirmation after the restart, and the
    serial log follows each step (`4cfe891`).
  - The reopened page and the boot check-in joined Wi-Fi at once: `sta is connecting, cannot set config`. Joins are
    now one at a time (`00f9915`).
- **An alert was lost when one Wi-Fi join timed out** ('brim is tilted' not sent). Unsent alerts are now queued and
  retried, and marked late when they finally go out (`771ff16`).
- **Restart history with UTC times and a crash notification** added (`46a9aa4`, console `resets`). The first
  `time synced` came 3 s after boot.
- Bench log readability: Wi-Fi driver messages off unless `verbose on`, start and end lines for every Wi-Fi join and
  notification, columns in the level line, `pads full n/6` instead of `top pad n`.
- **FDC1004 timeout again, and the 4 pF values shifted by one channel**, when `sensors` ran while the main loop was
  sampling. Nothing serialized the sensors between tasks: two FDC1004 sweeps interleaved on the chip, and the
  bus reference count was not atomic. Added a recursive `sensor_lock()` around every sensor sequence (FDC sweep
  plus touch pause, TMP117 conversion, touch read, each I2C transfer, rail acquire and release).
- **`fake 200` restarted the board and then no alarm came.** The USB-attached wait woke up with `esp_restart()`,
  which reloads RTC data, so the fake level (and the bath state) was lost. It now wakes through a 1 ms deep sleep,
  a real wake that keeps RTC memory. The log line also got easier to read: `--` instead of `nan`, battery voltage,
  and a `.` per dry sample.
- **First DNS lookup after each Wi-Fi join failed** (`getaddrinfo() returns 202` after 7 s; the next lookup 4 s later
  worked) on the home mesh network, so the watchdog check-in failed on 2 boots in a row. Added a backup resolver
  (1.1.1.1, which lwIP uses only when the router's DNS times out) and 3 tries for the check-in, as alerts already
  had.
- **Stack overflow in task console_repl** on `alert test`. The console ran with ESP-IDF's default 4 KB stack, but
  `alert` joins Wi-Fi and does the TLS handshake from that task. Raised to 10 KB (the main task has 8 KB).
- `61e9a66`: **FDC1004 read failed: ESP_ERR_TIMEOUT.** At `CONFIG_FREERTOS_HZ=100`, `pdMS_TO_TICKS(4)` is 0 ticks, so
  the DONE poll never waited. The 3 ms sensor-rail power-up delay had the same bug. Rule from now on: never ask for
  less than 10 ms through `pdMS_TO_TICKS`. Use whole ticks, or `esp_rom_delay_us` for short waits.
- `5ece1a6`: **`sensors` showed 0.00 0.00 0.00 g.** Setup mode never configures the LIS2DW12, so it stayed powered
  down. `sensors` now starts it when needed, and reads the FDC1004 live.
- `61e9a66`, `748cb23`: LED far too bright at full drive. Added a brightness scale (`CONFIG_BRIM_LED_BRIGHTNESS`,
  default 10 %, plus `led bright <pct>`) and `led red|green|blue`.
- `i2c.master: Please check pull-up resistances` and `gpio:` pin dumps, about once a second: harmless, now silenced (`app_main` log levels). The pull-ups are external (10k on the
  switched rail), so the internal ones are off on purpose.
