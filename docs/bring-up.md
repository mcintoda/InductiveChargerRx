# Bring-up and bench test plan (rev C hardware)

Work through these in order on the first boards. Each step lists what to measure, the pass criterion and,
where the design has a tunable, which constant or part to change. The firmware logs every sample over the
USB test pads (`idf.py monitor`), so most steps need only the log.

**Equipment:** bench supply with current limit, multimeter, LCR meter (100 kHz), µA power analyzer (e.g. Nordic PPK2),
a calibrated reference thermometer (±0.1 °C), 2–3 different Qi chargers, a clear container about 15 cm deep, a ruler,
a spray bottle, salt, a vacuum jar or hand vacuum pump, the spare 0603 capacitors and 0402 resistors (hand-parts items 12–13).

## 0. Bench setup
- **Flash each board once.** One command writes everything (bootloader, partition table, firmware, the unit's
  setup password and serial) in a single pass, and prints its quick start card:
**Bring-up cable (make once, 10 min):** cut the far end off any USB data cable (USB-A or USB-C to your computer).
Inside are four wires: **black GND, green D+, white D−, red +5 V**. Tape the red one off: brim has no 5 V input, and
5 V anywhere on the board would damage it. Solder the other three to the round test pads on the back of the board
(each is labeled with its function: 3V3 GND EN IO0 D+ D− in one row, BAT and REC below):

| Wire | Pad | Net |
|---|---|---|
| black | TP2 | GND |
| green | TP5 | USB D+ |
| white | TP6 | USB D− |

Power the board from its own battery (red wire to the square pad marked + under BATT, black to −), or with no battery from a bench supply set to
3.8 V / 500 mA on **TP7 (+, VBAT) and TP2 (−)**. The ESP32-S3's built-in USB then shows up on the computer as a serial
port: flashing and the console need no buttons. If a blank chip ever doesn't enter download mode, short **TP4 (IO0)
to GND** while touching **TP3 (EN) to GND** once, then flash. The wires come off again before assembly (the pads stay).

  ```
  cd firmware && idf.py build                                         # once, for all boards
  python3 tools/flash_unit.py --port /dev/ttyACM0 --serial A1         # per board, through the bring-up cable
  idf.py -p /dev/ttyACM0 monitor                                      # console + log
  ```
  That one image is used for the whole of bring-up: there is no separate bench or test build.
  - **USB attached** (the bring-up cable on TP5/TP6): brim never deep-sleeps. Where it would sleep, it waits awake for the same
    wake conditions (water, charger, tap, timer) and then wakes through a 1 ms deep sleep (a real wake: bath state and `fake` survive). The USB port drops for about a second; `idf.py monitor` reconnects by itself.
  - **USB unplugged:** it deep-sleeps for real, so sleep current and battery life are measured on the same image.
  - **Firmware changes during bring-up:** `idf.py -p <port> flash monitor` while the cable is on (not `app-flash`: after
    an upload from the settings page the board starts from the other firmware slot, which `app-flash` never resets); once the board is in its case, upload from the settings page (double-tap brim on its charger first).
  - Factory data again without reflashing the firmware: `flash_unit.py ... --factory-only`.
- Test-only settings with an unmeasured battery cost are listed in [optimize-later.md](optimize-later.md).
- **USB console** (`brim>` prompt in `idf.py monitor`, whenever a computer is attached):

  | Command | Does |
  |---|---|
  | `info` | Firmware version, unexpected restarts, settings (no password), which parts answered, bath state |
  | `sensors` | One reading of everything: touch raw counts and level, a fresh FDC1004 pF reading, water °C, battery mV / %, charger, gravity |
  | `fake <mm>` / `fake off` | Pretend the water is at that level: drives the real alert rules, phone and sounder, with no water. Turns itself off after 30 min, when USB has been unplugged for 20 s, or before brim goes into a real (battery) deep sleep, so a forgotten fake can't run the battery down with alerts |
  | `alert nearly`, `full`, `hot`, `battery` or `test` | Send one alert now (phone + light + sounder) |
  | `led <state>`, `led red/green/blue`, `led bright <pct>`, `beep`, `beep chirp` | Check every light pattern, each LED color (D1 polarity) and the sounder; set brightness (default 10 %, `CONFIG_BRIM_LED_BRIGHTNESS`) |
  | `log` | Print the last bath as CSV (also on the settings page: *Last bath log*) |
  | `verbose` | `verbose on` / `verbose off`: the full Wi-Fi / network driver log, or warnings only (the default; also hides the harmless `wifi:Invalid MMIE` lines from the WPA3 mesh). Lasts until unplugged; set the boot default in menuconfig, *brim → Verbose Wi-Fi log* |
  | `recal` | Replace the dry calibration (device dry) and save it |
  | `resets` | Restart history: the last 8 restarts (not deep-sleep wakes) with UTC time, cause and firmware. The time comes from SNTP whenever brim is online, and survives crashes and deep sleep. A crash, watchdog reset or brown-out is also sent to the phone once ("brim restarted unexpectedly") |
  | `web` | Open the charger-mode settings page for 10 min, unlocked (the USB console counts as the device in hand): settings, bath log, restart history, **firmware upload** (`build\brim.bin`). For testing over-the-air updates without a Qi pad. The page shows a progress bar, says in words why a file was refused, then waits for the restart and confirms the new version; the console logs each step (`update: receiving …`, 25/50/75 %, `firmware updated: A -> B` after the restart, when the page reopens for 3 min) |
- **Current measurement.** The battery is soldered to J1 with wires: put the PPK2 (ampere-meter mode) in series with
  the red lead. Test pads: TP7 VBAT, TP1 3V3, TP8 RECT (Qi rectifier), TP2 GND.
- **Level rig.** A clear container, a 1.2 mm plastic sheet (or an open cup, no plug) clamped flat against the board's
  electrode side with no air gap, a ruler taped beside it. Pour in 5 mm steps and log `sensors` or the bath log.
  Calibration is kept in flash, so re-soldering the battery doesn't make brim re-learn from scratch.
- **Real baths with a sealed unit:** put it on the charger afterwards, tap "brim is charging", and download
  *Last bath log (CSV)* from the settings page: 2 s samples of level, temperature, top pad, wet, alarm.
- **Record results** per board in [bring-up-log.md](bring-up-log.md) and against the **Bench** requirements (docs/requirements.md) in the Bring-up tab of the
  cost-model spreadsheet.

## 1. Power-up (board only, no battery)
| Check | Pass | If not |
|---|---|---|
| Resistance VBAT–GND and 3V3–GND before power | > 10 kΩ | Look for solder bridges at U2 (QFN) and U1 |
| 3.7 V at J1 from a bench supply, 100 mA limit | 3V3 = 3.30 V ± 2 % | Check U4 orientation |
| Flash through the bring-up cable (§0), board powered from J1 or TP7: `tools/flash_unit.py` | A serial port appears; boots to the `brim>` console; `info` shows the firmware | Swap D+/D− (green/white) if no port appears; check the red wire is not connected; IO0/EN recovery (§0) |
| Idle current in deep sleep, dry, off the charger (normal build) | **≤ 30 µA** (target 20 µA) | Check that GPIO12 is low (TMP117 rail off) and nothing back-feeds through SDA/SCL |

## 2. Touch electrodes (in the closed enclosure)
| Check | Pass | Tunable |
|---|---|---|
| Raw counts, dry, all 7 channels | Stable within ±0.5 % over 1 min | `TOUCH_PAD_SHIELD_DRV_L2` in `sense_touch.c`: raise it if the shield load is higher than expected (counts unstable or very low) |
| Lower into water in 5 mm steps, log `level` and `pads full` against the ruler | Each pad gains ≥ 15 % when fully covered. Level within ±2 mm after one fill | `LVL_FRINGE_MM` (level.h) is the fixed offset: set it to the mean error |
| Spray water on the dry wall above the waterline | The level does not move by more than one pad and settles within 30 s | If worse: confirm idle channels are HIGHZ. Compare `TOUCH_PAD_CONN_GND` to see the difference |
| Repeat with salty water (1 tsp per liter) | As above | Raise `LVL_WET_FRAC` / `LVL_CHAIN_FRAC` if films chain up |
| Deep-sleep wake: lower until the wake pad (PAD1, or PAD2 with the FDC1004 fitted) is half covered | Wakes within 1 s | `lvl_wake_threshold()` factor (0.5) and `touch_pad_sleep_channel_set_work_time` |
| FDC1004 (if fitted): the boot log says `FDC1004 fitted`. In `compare` mode the dry `pf1..pf4` are steady to ±0.01 pF and CAPDAC settles | Each covered pad gains ≥ 3 pF | CAPDAC auto-range in `fdc1004.c`. Then run the protocol in [sensing-options.md](sensing-options.md) |

## 3. Temperature
| Check | Pass |
|---|---|
| Container at 30 / 37 / 40 / 45 °C, compare with the reference thermometer after 3 min | ±0.3 °C (sensor ±0.1 °C plus the wall gradient) |
| Step from 25 °C to 40 °C water: time to within 0.5 °C, and the settled offset vs the reference thermometer | Record both (TMP117 sits behind PAD1, not on an isolated tab, so expect several minutes and a small low offset). The 38 °C too-hot alert needs the offset known: correct it in firmware if > 0.5 °C |

## 4. Wireless charging (BQ51050B + TDK WR303050-12F5-ID)
| Check | Pass | Tunable |
|---|---|---|
| Coil inductance with the plug's back wall on a Qi transmitter (Ls′) and in free air (Ls) | Ls′ ≈ 8.2 µH | C_s = 1 / ((2π·100 kHz)² · Ls′): today 3 × 100 nF + 10 nF. C_d = 1 / ((2π·1 MHz)² · Ls − 1/C_s): today 3.3 nF |
| Charges on 3 different Qi pads (LED on, CHG_N low) | Starts within 5 s on each | Re-tune C_s, C_d. Check that the coil is centered under the Qi ring |
| Charge current (ammeter in series with the battery) | 120–170 mA (set 143 mA); terminates near 60 mA | R1 (ILIM, 2k). Below the characterized range: TI E2E says accuracy is reduced |
| **Charge termination** at 4.2 V | Current tapers, CHG_N goes high, transmitter stops. Never ends on the 10 h timer | R3 (TERM, 10k → ~60 mA at 143 mA). If it fails to terminate: 4.7k (≈ 28 mA, just under TI’s 30 mA guidance) or wire TERM to the firmware |
| Coil and battery temperature while charging (sealed enclosure, 25 °C room) | < 45 °C | Lower the charge current (raise R1) |
| Foreign-object detection | No false FOD trips on any pad | R_FOD (R2, 196R) per TI's FOD calibration procedure |

## 5. Radio and notifications
| Check | Pass |
|---|---|
| RSSI with the device in the bracket in the real tub (water filled to the alarm level) | ≥ −80 dBm |
| ntfy: fill a container past pad 6 | iPhone gets "Bath nearly full" then "BATH FULL", plus repeats while still filling, stopping when the "tap" stops |
| Wi-Fi off during a fill | Alarm is retried and logged; nothing crashes |

## 5b. Rev C: motion, sounder, RGB LED
| Check | Pass | If not |
|---|---|---|
| Boot log: `LIS2DW12 fitted` | WHO_AM_I = 0x44 at 0x19 | Check U7 orientation (pin 1 top-left, ST shows a bottom view) and that SA0/CS read high |
| Tap the case while it sleeps | Wakes, one battery-color flash, back to sleep within ~1 s | INT1 must idle HIGH (CTRL3 H_LACTIVE); scope GPIO21 |
| Deep-sleep current with the accelerometer armed | ≤ 2 µA above the rev B figure | LIS2DW12 must be in low-power mode 1 at 12.5 Hz; SA0 and CS tied high (no pull-up current) |
| LED colors (README table) | All three colors light (LEDC PWM on GPIO26 / 18 / 47 through R33-R35, 196 R). Rail stays ≥ 3.0 V with all three on; tune `GAIN[]` in status.c for color balance | LED anode is SENSE_3V3 (GPIO12), so no LED while the rail is off |
| FDC1004 noise with the LED breathing | Same σ as with the LED off (the LED pauses during each conversion) | Keep `status_quiet()` around `fdc_read_all()` |
| Piezo bonded in the plug, enclosure closed | Clearly audible from the next room with the door open. Sweep 2–7 kHz, set `BUZ_HZ` to the loudest | Try a thinner bond line (cyanoacrylate, not silicone) or a disc closer to the plug's center |
| Double-tap during an alarm | Two green flashes + chirp, no more repeats | Lower the tap threshold (TAP_THS 0x09 = 0.56 g) if taps through the bracket are missed |
| Tilt the device 45° out of the bracket during a fill | "brim is tilted" after 20 s | Check the learned reference: it is taken at the start of the bath |
| Double-tap **before** the alarm, during the fill | Nothing happens; the alarm still beeps and repeats later | `policy_ack()` must only act while the alarm sounds |
| Drop brim flat into the full test tub | "brim is under water" within 10 s, no BATH FULL, no extra "tilted" | Check the accelerometer's `upright` (tilt reference learned at the start of the bath) |

### 5a. Real-tub situations (the simulator's scenarios, on a real bath)
`make -C firmware/test scenarios` plays these against the firmware logic with a modeled bath. These checks are the
same situations with real water, sensors and sloshing. Use the bath log CSV (settings page) to see what brim saw.
| Situation | Pass | If not |
|---|---|---|
| Fill at full tap flow | "Nearly full" ≥ 60 s before BATH FULL; BATH FULL within 2 mm of the arrows | FDC build: check PAD2–4 still read on touch (`sensors`) so the rate starts below 40 mm |
| Water 8 mm under the line, slosh hard by hand for 5 min | No BATH FULL | Check `bath_sample()` spreads its 4 readings over ~1.6 s; measure the tub's slosh period |
| At the line, alarm silenced; lower a 2 L jug in (≈ +12 mm), splash | No "filling again", no repeats | Log the trend snapshots; the step must fail `policy_sustained_rise()` |
| At the line, alarm silenced; tap left at a dribble | "Filling again" before the water is 15 mm over the line | Lower the 2 mm minimum rise in `policy_sustained_rise()` |
| Pause the fill 6 min at a third of the way, resume | Wakes within one pad of resuming; a fresh "nearly full" | The in-bath sleep must arm the next dry pad (`pad_above()`) |
| Drain fully, refill within 5 min | Second bath gets its own "nearly full" and BATH FULL | Dry spell ≥ 2 min must end the bath (`POLICY_SESSION_END_S`) |
| 41 °C water, cool to 36 °C, then add hot to 42 °C | Two "too hot" alerts | Re-arm hysteresis `POLICY_HOT_REARM_C` |

## 6. Power budget
| Check | Pass |
|---|---|
| Deep sleep, dry (target ~20 µA: touch wake every ~0.48 s, RT9080 LDO) | ≤ 30 µA |
| Charge used by a 25 min simulated bath (PPK2) | ≤ 5 mAh |
| Projected life on 320 mAh at one bath per day | ≥ 4 months (estimate ~6) |

## 7. Enclosure (print one cup + plug first)
| Check | Pass | Tunable |
|---|---|---|
| Measure bore and plug skirt / groove | Radial gap 1.05–1.25 mm with the O-ring fitted | `PLUG_CLR`, `GLAND_DEPTH` in `hardware/mech/enclosure.py` |
| Plug insertion force with grease | Pushes in by hand, does not back out unscrewed | Same |
| Vacuum bubble test (closed device in water under light vacuum) | No bubble stream | Groove finish, O-ring size (90 × 1.5 → 89 × 1.5) |
| 1 h at 0.5 m in 45 °C water, then 20 cycles 15 ↔ 45 °C | Humidity dot stays dry | |
| Bracket on the tub with the two suction cups, device in, 24 h with water | Stays put | `KEY_*` keyhole sizes for the cups you bought |

## 8. Full system
A real bath: wake on PAD1, notifications at the right time, temperature within 0.3 °C of the reference, sleep after
the tap is off, and a "drained" reset afterwards. Record any false alarm with its log.

## Known checks still open in the design
- **ERC:** KiCad 7's command line has no electrical rules check. Run *Inspect → Electrical Rules Checker* in the KiCad app
  (or kicad-cli 8+) once. `hardware/tools/verify_netlist.py` already proves the drawn wiring matches the intended netlist.
- **PCB routing:** see `docs/pcb-routing.md`.
