// Firmware version, unexpected restarts (crash, watchdog, brown-out) and the reset history, kept across power
// cycles. Also the wall clock (SNTP, kept as an offset so the firmware's own timers never jump).
#pragma once
#include <stdbool.h>
#include <stddef.h>

void sysinfo_boot(void);                   // call once after nvs_flash_init: records this reset
const char *sysinfo_version(void);         // git describe of the build, e.g. "a043b57-dirty"
int sysinfo_crashes(void);                 // unexpected restarts since the last factory reset
const char *sysinfo_last_crash(void);      // "brown-out", "crash", "watchdog", or "none"
void sysinfo_clear(void);                  // factory reset

// reset history: the last 8 resets other than deep-sleep wakes, newest first, one line each
int sysinfo_format_resets(char *buf, size_t n);
// a crash / watchdog / brown-out not yet sent to the phone: fills msg and returns true
bool sysinfo_crash_unreported(char *msg, size_t n);
void sysinfo_crash_reported(void);

bool sysinfo_time_valid(void);             // the real time is known (synced since the last power-on)
double sysinfo_wall_now(void);             // unix seconds, 0 if unknown
bool sysinfo_need_sync(void);              // never synced since power-on, or more than a day ago
