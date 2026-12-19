#include "sysinfo.h"

#include <stdio.h>
#include <string.h>
#include <sys/time.h>
#include <time.h>

#include "esp_app_desc.h"
#include "esp_attr.h"
#include "esp_log.h"
#include "esp_sntp.h"
#include "esp_system.h"
#include "esp_timer.h"
#include "settings.h"

static const char *TAG = "sysinfo";

// ---------------- unexpected-restart counter (kept since rev C; shown in `info`, the weekly status, the page) ------
static int s_crashes = -1;
static uint8_t s_last;

static bool is_crash(int r)
{
    return r == ESP_RST_BROWNOUT || r == ESP_RST_PANIC || r == ESP_RST_INT_WDT || r == ESP_RST_TASK_WDT ||
           r == ESP_RST_WDT;
}

static const char *reason_name(int r)
{
    switch (r) {
    case ESP_RST_POWERON: return "power-on";
    case ESP_RST_SW: return "restart";
    case ESP_RST_PANIC: return "crash";
    case ESP_RST_INT_WDT: case ESP_RST_TASK_WDT: case ESP_RST_WDT: return "watchdog";
    case ESP_RST_BROWNOUT: return "brown-out";
    case ESP_RST_EXT: return "reset pin";
    case ESP_RST_USB: return "USB reset";
    case ESP_RST_JTAG: return "JTAG reset";
    case ESP_RST_SDIO: return "SDIO reset";
    case ESP_RST_EFUSE: return "eFuse error";
    case ESP_RST_PWR_GLITCH: return "power glitch";
    case ESP_RST_CPU_LOCKUP: return "CPU lockup";
    default: return "unknown";
    }
}

// ---------------- wall clock ----------------
// The firmware's timers all run on gettimeofday() counted from the first power-up (the RTC timer keeps counting
// through deep sleep and software / crash resets; only a power-on, a chip reset or a brown-out restarts it).
// SNTP must not move that clock, so the real time is kept as an offset: wall = now + offset. The offset sits in
// RTC memory that no reset reloads, and is trusted only after resets that keep the RTC timer running.
#define WALL_MAGIC 0x6272696dU                       // "brim"
typedef struct { uint32_t magic; double offset, synced_at; } wall_t;
static RTC_NOINIT_ATTR wall_t s_wall;

static double mono_now(void)
{
    struct timeval tv;
    gettimeofday(&tv, NULL);
    return tv.tv_sec + tv.tv_usec / 1e6;
}

bool sysinfo_time_valid(void) { return s_wall.magic == WALL_MAGIC; }
double sysinfo_wall_now(void) { return sysinfo_time_valid() ? mono_now() + s_wall.offset : 0; }
bool sysinfo_need_sync(void) { return !sysinfo_time_valid() || mono_now() - s_wall.synced_at > 24 * 3600; }

static void fmt_time(double t, char *out, size_t n)
{
    if (t <= 0) { snprintf(out, n, "time unknown"); return; }
    time_t tt = (time_t)t;
    struct tm tm;
    gmtime_r(&tt, &tm);
    strftime(out, n, "%Y-%m-%d %H:%M UTC", &tm);
}

// ---------------- reset history (last RESETS_N resets that were not deep-sleep wakes) ----------------
#define RESETS_N 8
typedef struct {
    int64_t t;                                       // unix seconds, 0 = unknown
    uint8_t reason;                                  // esp_reset_reason_t
    char ver[15];
} reset_entry_t;
typedef struct {
    uint8_t head, count, unreported, pad;            // unreported: a crash not yet sent to the phone
    reset_entry_t e[RESETS_N];
} reset_log_t;
static reset_log_t s_log;
static int s_boot_idx = -1;                          // this boot's entry, for the time back-fill

static void log_save(void) { store_save("resets", &s_log, sizeof(s_log)); }

void sysinfo_boot(void)
{
    esp_reset_reason_t r = esp_reset_reason();
    uint8_t rec[2] = {0, 0};                         // {count (saturating), last reason}
    store_load("crash", rec, sizeof(rec));
    if (is_crash(r)) {
        if (rec[0] < 255) rec[0]++;
        rec[1] = (uint8_t)r;
        store_save("crash", rec, sizeof(rec));
    }
    s_crashes = rec[0];
    s_last = rec[1];

    bool rtc_kept = r == ESP_RST_DEEPSLEEP || r == ESP_RST_SW || r == ESP_RST_PANIC || r == ESP_RST_INT_WDT ||
                    r == ESP_RST_TASK_WDT;
    if (!rtc_kept) memset(&s_wall, 0, sizeof(s_wall));

    if (!store_load("resets", &s_log, sizeof(s_log)) || s_log.head >= RESETS_N || s_log.count > RESETS_N)
        memset(&s_log, 0, sizeof(s_log));
    if (r == ESP_RST_DEEPSLEEP) return;              // routine wakes: not history (and no flash wear)
    reset_entry_t *e = &s_log.e[s_log.head];
    memset(e, 0, sizeof(*e));
    e->t = (int64_t)sysinfo_wall_now();             // a crash keeps the clock: it gets its real time
    e->reason = (uint8_t)r;
    strlcpy(e->ver, esp_app_get_description()->version, sizeof(e->ver));
    s_boot_idx = s_log.head;
    s_log.head = (s_log.head + 1) % RESETS_N;
    if (s_log.count < RESETS_N) s_log.count++;
    if (is_crash(r)) s_log.unreported = 1;
    log_save();
}

// SNTP hands the time here instead of settimeofday() (this overrides ESP-IDF's weak default)
void sntp_sync_time(struct timeval *tv)
{
    double t = tv->tv_sec + tv->tv_usec / 1e6;
    if (t < 1.7e9) return;                           // not a plausible date: ignore
    s_wall.offset = t - mono_now();
    s_wall.synced_at = mono_now();
    s_wall.magic = WALL_MAGIC;
    sntp_set_sync_status(SNTP_SYNC_STATUS_COMPLETED);
    if (s_boot_idx >= 0 && s_log.e[s_boot_idx].t == 0) {   // this boot happened before the clock was known
        s_log.e[s_boot_idx].t = (int64_t)(t - esp_timer_get_time() / 1e6);
        log_save();
    }
    char when[32];
    fmt_time(t, when, sizeof(when));
    ESP_LOGI(TAG, "time synced: %s", when);
}

int sysinfo_format_resets(char *buf, size_t n)
{
    int len = 0;
    buf[0] = 0;
    for (int i = 0; i < s_log.count && len < (int)n; i++) {         // newest first
        const reset_entry_t *e = &s_log.e[(s_log.head + RESETS_N - 1 - i) % RESETS_N];
        char when[32];
        fmt_time((double)e->t, when, sizeof(when));
        len += snprintf(buf + len, n - len, "%s  %-10s firmware %s\n", when, reason_name(e->reason), e->ver);
    }
    if (!s_log.count) len = snprintf(buf, n, "no restarts recorded\n");
    return len < (int)n ? len : (int)n - 1;
}

bool sysinfo_crash_unreported(char *msg, size_t n)
{
    if (!s_log.unreported) return false;
    for (int i = 0; i < s_log.count; i++) {                          // the newest crash
        const reset_entry_t *e = &s_log.e[(s_log.head + RESETS_N - 1 - i) % RESETS_N];
        if (!is_crash(e->reason)) continue;
        char when[32];
        fmt_time((double)e->t, when, sizeof(when));
        snprintf(msg, n, "brim restarted after a %s (%s, firmware %s). It recovered and is watching again. "
                 "%d unexpected restart(s) so far.", reason_name(e->reason), when, e->ver, sysinfo_crashes());
        return true;
    }
    s_log.unreported = 0;
    return false;
}

void sysinfo_crash_reported(void)
{
    s_log.unreported = 0;
    log_save();
}

const char *sysinfo_version(void) { return esp_app_get_description()->version; }
int sysinfo_crashes(void) { return s_crashes < 0 ? 0 : s_crashes; }
const char *sysinfo_last_crash(void) { return s_last ? reason_name(s_last) : "none"; }

void sysinfo_clear(void)
{
    uint8_t rec[2] = {0, 0};
    store_save("crash", rec, sizeof(rec));
    s_crashes = 0;
    s_last = 0;
    memset(&s_log, 0, sizeof(s_log));
    s_boot_idx = -1;
    log_save();
}
