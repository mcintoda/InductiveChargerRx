# Optimize later

Changes made for testing on board A1 that work but have a cost we haven't measured yet. Revisit each one when
current measurements are possible (sleep-current setup, `docs/bring-up.md`), before the firmware is frozen.

| # | What | Added | Why | Cost to measure | Options |
|---|---|---|---|---|---|
| 1 | **CPU up to 240 MHz during a bath and on the charger** (was capped at 80 MHz). `esp_pm` raises the CPU to the cap whenever a task runs, and `net.c` holds it at full speed during each Wi-Fi join and notification send. | `firmware/main/main.c` (both `esp_pm_config_t`), `firmware/main/net.c` (`fast()`) | Sending a notification took 6–10 s on A1 at 80 MHz (WPA3 join plus TLS handshake to ntfy.sh). | Bath-loop average current at 80 vs 240 MHz; time saved per send. | Keep 240 for sends only (cap 80, lock to 240 inside `fast()`, which needs a different cap per lock: not supported by `esp_pm`, so it means switching the cap around each send); or 160 MHz as a compromise. |
| 2 | **Wi-Fi stays joined from "nearly full" until the alarm repeats end** (up to 15 min after BATH FULL), instead of joining for each alert. Rejoins at most once a minute if it drops. | `firmware/main/main.c` (`s_keep_wifi`, `wifi_idle()`) | "BATH FULL" reaches the phone ~2.5 s sooner (no join). | Extra charge per bath: Wi-Fi connected with modem sleep (expected ~20–30 mA average) for a few minutes. | Stop at the first acknowledged alarm; stay joined only from 10 mm below the line; keep the TLS session too (HTTP keep-alive to ntfy.sh) to save the handshake as well. |
| 3 | **ntfy send time.** Even at full speed, most of the time goes to the TLS handshake and the round trip to ntfy.sh. | — | Measured 5.9 s and 10.2 s on A1 at 80 MHz. | Send time after #1 and #2. | TLS session resumption; a persistent connection while #2 holds Wi-Fi; a nearer ntfy server. |

**First result (A1, USB attached, `e979c1c`):** with #1 and #2, BATH FULL went from alarm decision to ntfy.sh in
3.0 s with no Wi-Fi join, against 8.4 s (2.4 s join + 6.0 s send) and 12.6 s (2.4 + 10.2) before.

Measure on battery with USB unplugged (USB keeps the board awake and changes the numbers).
