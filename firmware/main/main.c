// brim bath monitor - main state machine.
//
//   SETUP    no Wi-Fi stored: access point "brim-setup-XXXX", form at http://192.168.4.1
//   CHARGER  on a Qi pad: settings + OTA page for 10 min, dry-baseline recalibration;
//            3 placements within 20 s = factory reset
//   BATH     deep sleep until PAD1 gets wet (touch wake); then track the fill every 2 s,
//            notify via ntfy, sleep again once the level is steady or the bath is drained
//
// On the device itself (rev C): RGB status LED, piezo sounder for local alarms (works without Wi-Fi),
// double-tap on the case = acknowledge the alarm, LIS2DW12 wakes on motion (tap / pick up -> battery color)
// and flags a tilted / fallen device during a bath.
//
// Level sensing (settings page, docs/sensing-options.md):
//   fdc      FDC1004 on PAD1 / PAD5 / PAD6 / REF (alarm region 40..60 mm only) (default)
//   touch    ESP32-S3 touch, ratiometric live reference (automatic fallback when no FDC1004 answers)
//   compare  both run; every sample is logged as a CMP line on the USB console; alarms from touch
#include <math.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/time.h>

#include "accel.h"
#include "bathlog.h"
#include "board.h"
#include "buzzer.h"
#include "driver/usb_serial_jtag.h"
#include "esp_console.h"
#include "esp_log.h"
#include "esp_ota_ops.h"
#include "fdc1004.h"
#include "fdclevel.h"
#include "esp_pm.h"
#include "esp_sleep.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "level.h"
#include "net.h"
#include "nvs_flash.h"
#include "policy.h"
#include "power.h"
#include "rate.h"
#include "sensor_bus.h"
#include "sense_touch.h"
#include "settings.h"
#include "status.h"
#include "sysinfo.h"
#include "tilt.h"
#include "tmp117.h"

static const char *TAG = "brim";

// survives deep sleep
static RTC_DATA_ATTR lvl_cal_t s_cal;
static RTC_DATA_ATTR policy_t s_policy;
static RTC_DATA_ATTR bool s_policy_ready;
static RTC_DATA_ATTR double s_placed_at[3];   // last three charger placements (for factory reset)
static RTC_DATA_ATTR fdc_cal_t s_fdc;
static RTC_DATA_ATTR fdc_state_t s_fdc_st;      // CAPDAC per channel
static RTC_DATA_ATTR bool s_fdc_probed, s_fdc_fitted;
static RTC_DATA_ATTR bool s_acc_probed, s_acc_fitted;
static RTC_DATA_ATTR tilt_t s_tilt;
static RTC_DATA_ATTR lvl_cal_t s_cal_saved;     // what is in flash, to write only when the calibration changed
static RTC_DATA_ATTR fdc_cal_t s_fdc_saved;

// calibration survives deep sleep in RTC memory, and a power loss (battery re-soldered, ran flat) in flash
static void cal_save(void)
{
    if (s_cal.valid && memcmp(&s_cal, &s_cal_saved, sizeof(s_cal)) && store_save("cal", &s_cal, sizeof(s_cal)) == ESP_OK)
        s_cal_saved = s_cal;
    if (s_fdc.valid && memcmp(&s_fdc, &s_fdc_saved, sizeof(s_fdc)) && store_save("fdccal", &s_fdc, sizeof(s_fdc)) == ESP_OK)
        s_fdc_saved = s_fdc;
}
static bool s_rail_held;                       // sensor rail kept on while awake (FDC fitted)
static volatile bool s_web_running;              // bench `web` page open: don't sleep or wake under it
static RTC_DATA_ATTR float s_fake_mm = NAN;    // bench console: pretend the water is at this level (NAN = off)
static RTC_DATA_ATTR double s_fake_t, s_nousb_t;   // when it was set; since when USB has been gone (0 = attached)
#define FAKE_MAX_S   (30 * 60)                    // a forgotten fake can't run the battery down with alerts:
#define FAKE_NOUSB_S 20                           // off after 30 min, or once USB has been unplugged for 20 s

static double now_s(void);

// called every sample and every second of the USB wait. USB drops for ~1 s on each wake (the 1 ms deep sleep), so
// "unplugged" needs 20 s in a row
static void fake_expire(void)
{
    if (isnan(s_fake_mm)) return;
    double t = now_s();
    if (usb_serial_jtag_is_connected()) s_nousb_t = 0;
    else if (s_nousb_t == 0) s_nousb_t = t;
    const char *why = t - s_fake_t > FAKE_MAX_S ? "30 min passed"
                      : (s_nousb_t > 0 && t - s_nousb_t > FAKE_NOUSB_S) ? "USB unplugged" : NULL;
    if (why) {
        s_fake_mm = NAN;
        ESP_LOGW(TAG, "fake level off: %s", why);
    }
}
static float s_last_pf[FDC_CH];                // last FDC1004 reading, for the console

static settings_t s_set;

static double now_s(void)
{
    struct timeval tv;
    gettimeofday(&tv, NULL);   // RTC timer keeps running through deep sleep
    return tv.tv_sec + tv.tv_usec / 1e6;
}


// battery for alerts and status: unknown (-1) while a computer is attached (bench work, often on a bench supply
// instead of the cell; the console's "sensors" still shows the raw reading)
static int batt_level(void) { return usb_serial_jtag_is_connected() ? -1 : power_battery_level(); }

// PAD1 cannot wake the chip when the FDC1004 links are fitted: with the rail off its ESD diodes clamp the pad
static int wake_pad(void) { return s_fdc_fitted ? 2 : 1; }

// during a bath: the lowest pad on the touch peripheral that is not yet half wet, to wake as soon as the water
// rises again (a paused fill resumed). FDC build: only PAD2..4 are on touch. 0 = none above the water
static int pad_above(const lvl_result_t *r)
{
    for (int pad = 1; pad <= LVL_PADS; pad++) {
        bool on_touch = s_fdc_fitted ? (pad >= 2 && pad <= 4) : true;
        if (on_touch && r->raw_frac[pad - 1] < 0.5f) return pad;
    }
    return 0;
}

// with the FDC1004 fitted the sensor rail must stay on while the touch peripheral measures (see wake_pad)
static void hold_rail(bool on)
{
    i2c_master_bus_handle_t bus;
    if (on && !s_rail_held && s_fdc_fitted) s_rail_held = sensor_bus_acquire(&bus) == ESP_OK;
    else if (!on && s_rail_held) { sensor_bus_release(); s_rail_held = false; }
}

static bool fdc_sample(float pf[FDC_CH])
{
    sensor_lock();                                    // the whole sweep: the console and the main loop both sample
    sense_pause();                                    // the touch FSM must not drive the pads meanwhile
    status_quiet(true);                               // and the LED current must not move the shared rail
    esp_err_t err = fdc_read_all(&s_fdc_st, pf);
    if (err == ESP_OK) memcpy(s_last_pf, pf, sizeof(s_last_pf));
    status_quiet(false);
    sense_resume();
    sensor_unlock();
    if (err != ESP_OK) ESP_LOGW(TAG, "FDC1004 read failed: %s", esp_err_to_name(err));
    return err == ESP_OK;
}

// One bath sample = the mean of 4 readings spread over ~1.6 s. Bath water sloshes back and forth with a ~2 s
// period (a 1.6 m tub's seiche); a single quick reading every 2 s would alias that into a slow fake rise or fall.
// Pads respond linearly to the wetted area, so the mean is the mean water level.
#define SAMPLE_SPREAD 4
static bool bath_sample(int mode, uint32_t raw[LVL_CH], float pf[FDC_CH])
{
    uint64_t acc[LVL_CH] = {0};
    float pacc[FDC_CH] = {0};
    int nf = 0;
    for (int i = 0; i < SAMPLE_SPREAD; i++) {
        uint32_t r1[LVL_CH];
        if (sense_read(r1, 2) == ESP_OK)
            for (int k = 0; k < LVL_CH; k++) acc[k] += r1[k];
        float p1[FDC_CH];
        if (mode != SENSE_TOUCH && fdc_sample(p1)) {
            for (int k = 0; k < FDC_CH; k++) pacc[k] += p1[k];
            nf++;
        }
        if (i < SAMPLE_SPREAD - 1) vTaskDelay(pdMS_TO_TICKS(400));
    }
    for (int k = 0; k < LVL_CH; k++) raw[k] = (uint32_t)(acc[k] / SAMPLE_SPREAD);
    for (int k = 0; k < FDC_CH; k++) pf[k] = nf ? pacc[k] / nf : 0;
    if (nf) memcpy(s_last_pf, pf, sizeof(s_last_pf));
    return nf > 0;
}

// out of the water: refresh the dry baselines (alpha 1 = replace)
static void calibrate_dry(float alpha)
{
    hold_rail(true);
    uint32_t raw[LVL_CH];
    sense_read(raw, 8);
    if (!s_cal.valid || alpha >= 1) lvl_cal_init(&s_cal, raw);
    else lvl_track_dry(&s_cal, raw, alpha);
    float pf[FDC_CH];
    if (s_fdc_fitted && fdc_sample(pf)) {
        if (!s_fdc.valid || alpha >= 1) fdc_cal_init(&s_fdc, pf);
        else for (int i = 0; i < FDC_CH; i++) s_fdc.base[i] += alpha * (pf[i] - s_fdc.base[i]);
    }
}

// ---------------- check-in: brim says it's alive, the ntfy server says when it isn't ----------------
#define CHECKIN_S (48 * 3600.0)      // re-arm the watchdog every 2 days...
#define WATCHDOG_DELAY "70h"         // ...which fires after ~3 days of silence (ntfy.sh's limit is 3 days)
#define STATUS_S (7 * 24 * 3600.0)   // and a silent "brim OK" once a week
#define RETRY_S (6 * 3600.0)
static RTC_DATA_ATTR double s_next_checkin, s_next_status;
static RTC_DATA_ATTR bool s_empty_sent;
#define BATT_EMPTY_MV 3450           // RT9080 needs ~3.5 V for 3.3 V at Wi-Fi peaks; the cell's PCM cuts at ~2.5-3 V

// a crash / watchdog / brown-out since the last report: tell the phone once (needs Wi-Fi already up)
static void report_crash(void)
{
    char m[300];
    if (!sysinfo_crash_unreported(m, sizeof(m))) return;
    int mv = power_battery_mv();
    size_t l = strlen(m);
    if (mv > 0) snprintf(m + l, sizeof(m) - l, " Battery %.2f V.", mv / 1000.0);
    if (net_ntfy(&s_set, "brim restarted unexpectedly", m, 3, "warning") == ESP_OK) sysinfo_crash_reported();
}

// every phone notification ends with the battery voltage (bench and field diagnostics)
static esp_err_t ntfy(const char *title, const char *msg, int prio, const char *tags, const char *click)
{
    char m[400];
    int mv = power_battery_mv();
    if (mv > 0) snprintf(m, sizeof(m), "%s Battery %.2f V.", msg, mv / 1000.0);
    else snprintf(m, sizeof(m), "%s", msg);
    esp_err_t err = net_ntfy_click(&s_set, title, m, prio, tags, click);
    if (err == ESP_OK) report_crash();                 // online anyway: send a pending crash report too
    return err;
}

static void checkin(bool online)
{
    double now = now_s();
    if (!online && !net_wifi_connect(&s_set, 15000)) {
        s_next_checkin = now + RETRY_S;
        net_wifi_stop();
        return;
    }
    int code = net_watchdog(&s_set, WATCHDOG_DELAY);
    report_crash();
    // 2xx: armed. 4xx: this server can't schedule (old or self-hosted ntfy): don't keep retrying every 6 h
    s_next_checkin = now + ((code >= 200 && code < 300) || (code >= 400 && code < 500) ? CHECKIN_S : RETRY_S);
    int pct = batt_level();
    if (!power_on_charger() && pct >= 0 && pct < POLICY_LOW_BATT_PCT && !s_policy.lowbat_sent) {
        char m[96];
        snprintf(m, sizeof(m), "Battery at %d %%. Put brim on a Qi charger soon.", pct);
        if (ntfy("brim battery low", m, 3, "battery", NULL) == ESP_OK) s_policy.lowbat_sent = true;
    }
    if (now >= s_next_status) {
        char m[256];
        if (power_on_charger()) snprintf(m, sizeof(m), "On the charger. brim checks in every 2 days, and you'll get an "
                                         "alert if it goes quiet for 3.");
        else snprintf(m, sizeof(m), "Battery %d %%. brim checks in every 2 days, and you'll get an alert if it goes "
                      "quiet for 3.", pct < 0 ? 0 : pct);
        size_t l = strlen(m);
        snprintf(m + l, sizeof(m) - l, " Firmware %s.", sysinfo_version());
        l = strlen(m);
        if (sysinfo_crashes())
            snprintf(m + l, sizeof(m) - l, " %d unexpected restart(s), last: %s.", sysinfo_crashes(), sysinfo_last_crash());
        if (ntfy("brim OK", m, 1, "white_check_mark", NULL) == ESP_OK) s_next_status = now + STATUS_S;
    }
    if (!online) net_wifi_stop();
}

static void bench_console_start(void);


// A computer on the USB port (the bring-up cable on TP5/TP6) means bench work: deep sleep would turn the port off,
// so wait awake for whatever would have woken brim, then take a 1 ms deep sleep: a real deep-sleep wake, so RTC
// memory (calibration, bath state, the console's fake level) survives. esp_restart() would not keep it: ESP-IDF
// reloads RTC data on every reset except a deep-sleep wake. The USB port drops for about a second.
// The console, the log and esptool's automatic reset into the bootloader keep working. Unplug: real deep sleep.
// Returns only when the computer was unplugged.
static void usb_wait(int touch_pad, uint64_t timer_s)
{
    ESP_LOGW(TAG, "USB attached: staying awake (wake pad %d, timer %llus)", touch_pad, timer_s);
    bench_console_start();
    bool charger = power_on_charger();
    double t0 = now_s();
    while (usb_serial_jtag_is_connected()) {
        vTaskDelay(pdMS_TO_TICKS(1000));
        fake_expire();
        const char *why = NULL;
        if (power_on_charger() != charger) why = charger ? "taken off the charger" : "put on the charger";
        else if (timer_s && now_s() - t0 >= timer_s) why = "timer";
        else if (s_acc_fitted && accel_events()) why = "moved or tapped";
        if (!why && touch_pad) {
            uint32_t raw[LVL_CH];
            lvl_cal_t c = s_cal;
            if ((!isnan(s_fake_mm) && s_fake_mm > lvl_pad_top_mm(touch_pad) - 4.5f) ||
                (sense_read(raw, 2) == ESP_OK && lvl_compute(&c, raw).raw_frac[touch_pad - 1] >= 0.5f))
                why = "water at the wake pad";
        }
        if (why && s_web_running) why = NULL;        // the bench page is open (maybe mid-upload): wake after it
        if (why) {
            // the 1 ms deep sleep resets the USB port: the monitor shows a COM error, then reconnects
            ESP_LOGW(TAG, "wake: %s (USB reconnects)", why);
            vTaskDelay(pdMS_TO_TICKS(50));            // let the log line out first
            esp_sleep_enable_timer_wakeup(1000);      // on top of the sources sleep_now armed: fires first
            esp_deep_sleep_start();
        }
    }
    ESP_LOGI(TAG, "USB unplugged: sleeping");
}

// touch_pad: wake when the water reaches this pad (wake_pad() when dry, pad_above() during a bath; 0 = timer only)
static void pend_retry(bool now);
static bool s_keep_wifi;                         // see wifi_idle()

static void sleep_now(int touch_pad, uint64_t timer_s)
{
    pend_retry(true);                                // last try for alerts that missed the Wi-Fi
    s_keep_wifi = false;
    net_wifi_stop();
    status_led(LED_OFF);
    hold_rail(false);
    cal_save();
    bathlog_save();
    if (touch_pad) sense_arm_wake(touch_pad, lvl_wake_threshold(&s_cal, touch_pad));
    // ext1, any low: put on a Qi pad (QI_DET_N) or moved / tapped (LIS2DW12 INT1, active low)
    uint64_t ext1 = 0;
    if (!power_on_charger()) ext1 |= 1ULL << PIN_QI_DET_N;
    if (s_acc_fitted && accel_arm_wake() == ESP_OK) ext1 |= 1ULL << PIN_ACC_INT;
    if (ext1) esp_sleep_enable_ext1_wakeup(ext1, ESP_EXT1_WAKEUP_ANY_LOW);
    if (s_next_checkin > 0) {                        // never sleep through a check-in
        double dt = s_next_checkin - now_s();
        uint64_t c = dt < 60 ? 60 : (uint64_t)dt;
        if (!timer_s || c < timer_s) timer_s = c;
    }
    if (timer_s) esp_sleep_enable_timer_wakeup(timer_s * 1000000ULL);
    if (usb_serial_jtag_is_connected()) usb_wait(touch_pad, timer_s);
    if (!isnan(s_fake_mm)) {                          // a real battery sleep: the bench session is over
        s_fake_mm = NAN;
        ESP_LOGW(TAG, "fake level off: USB unplugged");
    }
    ESP_LOGI(TAG, "deep sleep (wake pad %d, timer %llus)", touch_pad, timer_s);
    esp_deep_sleep_start();
}

// alerts that couldn't go out (Wi-Fi down, or one join timed out on the first board's mesh): retried from the bath
// loop and once more before sleeping, then sent marked as late. Oldest first; the oldest is dropped when full
#define PEND_MAX       4
#define PEND_RETRY_S   45
#define PEND_GIVE_UP_S (2 * 60 * 60)
static policy_out_t s_pend[PEND_MAX];
static double s_pend_t[PEND_MAX], s_pend_next;
static int s_npend;

// near the line, Wi-Fi stays joined so "BATH FULL" skips the ~2.5 s join (OPTIMIZE: docs/optimize-later.md #2)
static void wifi_idle(void)
{
    if (!s_keep_wifi) net_wifi_stop();
}

static void pend_drop(int i)
{
    memmove(&s_pend[i], &s_pend[i + 1], (s_npend - i - 1) * sizeof(s_pend[0]));
    memmove(&s_pend_t[i], &s_pend_t[i + 1], (s_npend - i - 1) * sizeof(s_pend_t[0]));
    s_npend--;
}

static void pend_add(const policy_out_t *o)
{
    if (s_npend == PEND_MAX) { ESP_LOGW(TAG, "alert queue full: dropping '%s'", s_pend[0].title); pend_drop(0); }
    s_pend[s_npend] = *o;
    s_pend_t[s_npend++] = now_s();
    s_pend_next = now_s() + PEND_RETRY_S;
    ESP_LOGW(TAG, "'%s' not sent: retrying every %d s", o->title, PEND_RETRY_S);
}

static void pend_retry(bool now)
{
    if (!s_npend || (!now && now_s() < s_pend_next)) return;
    s_pend_next = now_s() + PEND_RETRY_S;
    while (s_npend && now_s() - s_pend_t[0] > PEND_GIVE_UP_S) {
        ESP_LOGW(TAG, "'%s' given up after 2 h without Wi-Fi", s_pend[0].title);
        pend_drop(0);
    }
    if (!s_npend) return;
    if (!net_wifi_connect(&s_set, 15000)) { ESP_LOGW(TAG, "still no Wi-Fi: %d alert(s) waiting", s_npend); return; }
    while (s_npend) {
        policy_out_t o = s_pend[0];
        int late = (int)((now_s() - s_pend_t[0]) / 60);
        if (late >= 1) {
            size_t n = strlen(o.msg);
            snprintf(o.msg + n, sizeof(o.msg) - n, " (%d min late: no Wi-Fi)", late);
        }
        if (ntfy(o.title, o.msg, o.priority, o.tags, NULL) != ESP_OK) break;
        ESP_LOGI(TAG, "'%s' sent on retry", o.title);
        pend_drop(0);
    }
    wifi_idle();
}

static bool send(const policy_out_t *o)
{
    bool ok = false;
    if (net_wifi_connect(&s_set, 15000)) {
        for (int i = 0; i < 3 && !ok; i++) {
            ok = ntfy(o->title, o->msg, o->priority, o->tags, NULL) == ESP_OK;
            if (!ok) vTaskDelay(pdMS_TO_TICKS(2000));
        }
    }
    if (ok && s_npend) pend_retry(true);              // online again: then the older ones, marked late
    wifi_idle();              // the radio is the biggest load: off between alerts (reconnecting takes ~2 s)
    if (!ok) pend_add(o);
    return ok;
}

// phone notification plus the local signal on the device: the sounder covers "bath full" even when the
// phone is in another room or the Wi-Fi is down
static void notify(const policy_out_t *o)
{
    bool urgent = o->ev == EV_ALARM || o->ev == EV_SUBMERGED;
    if (urgent && !s_policy.acked) { status_led(LED_ALARM); buzzer_alarm(); }
    bool sent = send(o);
    if (!sent && (o->ev == EV_NEARLY_FULL || o->ev == EV_TOO_HOT)) buzzer_alarm();
}

static void notify_text(const char *title, const char *msg, int prio, const char *tags)
{
    policy_out_t o = {.ev = EV_NONE, .priority = prio};
    snprintf(o.title, sizeof(o.title), "%s", title);
    snprintf(o.msg, sizeof(o.msg), "%s", msg);
    snprintf(o.tags, sizeof(o.tags), "%s", tags);
    if (settings_provisioned(&s_set)) send(&o);
}

// ---------------- bench console (USB, whenever a computer is attached) ----------------
static int cmd_info(int argc, char **argv)
{
    printf("firmware %s, unexpected restarts %d (last: %s)\n", sysinfo_version(), sysinfo_crashes(), sysinfo_last_crash());
    printf("Wi-Fi '%s' %s, topic %s, server %s\n", s_set.ssid, s_set.wifi_ok ? "verified" : "not verified", s_set.topic,
           s_set.ntfy_host);
    printf("alarm pad %d, hot > %.1f C, cool < %.1f C (0 = off), sensing %d (0 touch, 1 FDC, 2 compare)\n",
           s_set.alarm_pad, s_set.temp_limit_c, s_set.temp_cool_c, s_set.sense_mode);
    printf("FDC1004 %s, LIS2DW12 %s, calibration %s, bath %s, fake level %s\n", s_fdc_fitted ? "fitted" : "absent",
           s_acc_fitted ? "fitted" : "absent", s_cal.valid ? "valid" : "none", s_policy.active ? "active" : "none",
           isnan(s_fake_mm) ? "off" : "on");
    printf("next check-in in %.0f s\n", s_next_checkin - now_s());
    return 0;
}

static int cmd_sensors(int argc, char **argv)
{
    uint32_t raw[LVL_CH];
    if (sense_read(raw, 4) == ESP_OK) {
        lvl_cal_t c = s_cal;                                  // a copy: reading must not teach the calibration
        lvl_result_t r = lvl_compute(&c, raw);
        printf("touch raw:");
        for (int i = 0; i < LVL_CH; i++) printf(" %lu", (unsigned long)raw[i]);
        printf("\nlevel %.1f mm, pads full %d/6, wet %d, REF %.2f\n", r.level_mm, r.top_full, r.wet, r.raw_frac[LVL_REF]);
    }
    float pf[FDC_CH];
    if (s_fdc_fitted && fdc_sample(pf)) printf("FDC pF: %.3f %.3f %.3f %.3f\n", pf[0], pf[1], pf[2], pf[3]);
    float c;
    if (tmp117_read(&c) == ESP_OK) printf("water %.2f C\n", c);
    int mv = power_battery_mv();
    printf("battery %d mV (%d %%), on charger %d, charging %d\n", mv, power_battery_level(), power_on_charger(),
           power_charging());
    float g[3];
    if (s_acc_fitted && accel_ensure_running() == ESP_OK && accel_gravity(g) == ESP_OK) printf("gravity %.2f %.2f %.2f g\n", g[0], g[1], g[2]);
    return 0;
}

#ifndef CONFIG_BRIM_WIFI_VERBOSE
#define CONFIG_BRIM_WIFI_VERBOSE 0
#endif
RTC_DATA_ATTR static int8_t s_verbose = -1;          // -1 = Kconfig default; kept across deep-sleep wakes

// the ESP-IDF network drivers: dozens of INFO lines per Wi-Fi join (state changes, PHY calibration, DHCP, TLS)
static void net_log_verbose(bool on)
{
    static const char *tags[] = {"wifi", "wifi_init", "phy_init", "phy", "net80211", "pp", "esp_netif_handlers",
                                 "esp_netif_lwip", "esp-tls", "esp-tls-mbedtls", "HTTP_CLIENT", "httpd",
                                 "httpd_txrx", "httpd_parse", "httpd_sess", "httpd_uri", "esp_https_ota",
                                 "esp_ota_ops", "dhcpc", "dhcps", "esp_sntp", "sntp", "esp-x509-crt-bundle"};
    for (int i = 0; i < (int)(sizeof(tags) / sizeof(tags[0])); i++)
        esp_log_level_set(tags[i], on ? ESP_LOG_INFO : ESP_LOG_WARN);
}

// "wifi:Invalid MMIE" (error level, so a tag level can't hide it without hiding real Wi-Fi errors): on a WPA3 mesh
// the access points broadcast signed management frames that brim can't check until its join has finished, so it
// drops them (correctly) and says so, often twice per join. Filtered out of the log unless `verbose on`
static vprintf_like_t s_log_out;
static int log_filter(const char *fmt, va_list ap)
{
    if (!s_verbose) {
        char line[160];
        va_list cp;
        va_copy(cp, ap);
        vsnprintf(line, sizeof(line), fmt, cp);
        va_end(cp);
        if (strstr(line, "Invalid MMIE")) return 0;
    }
    return s_log_out(fmt, ap);
}

static int cmd_verbose(int argc, char **argv)
{
    if (argc >= 2 && (!strcmp(argv[1], "on") || !strcmp(argv[1], "off"))) {
        s_verbose = !strcmp(argv[1], "on");
        net_log_verbose(s_verbose);
    }
    printf("Wi-Fi / network log: %s (verbose on|off)\n", s_verbose ? "verbose" : "warnings only");
    return 0;
}

static int cmd_led(int argc, char **argv)
{
    static const char *names[] = {"off", "setup", "charging", "charged", "monitor", "nearly", "alarm", "hot",
                                  "attention", "ok"};
    static const led_state_t states[] = {LED_OFF, LED_SETUP, LED_CHARGING, LED_CHARGED, LED_MONITOR, LED_NEARLY,
                                         LED_ALARM, LED_HOT, LED_ATTENTION, LED_OK};
    for (int i = 0; argc > 1 && i < (int)(sizeof(names) / sizeof(names[0])); i++)
        if (!strcmp(argv[1], names[i])) { status_led(states[i]); return 0; }
    if (argc > 1 && !strcmp(argv[1], "red")) { status_rgb(255, 0, 0); return 0; }
    if (argc > 1 && !strcmp(argv[1], "green")) { status_rgb(0, 255, 0); return 0; }
    if (argc > 1 && !strcmp(argv[1], "blue")) { status_rgb(0, 0, 255); return 0; }
    if (argc > 1 && !strcmp(argv[1], "bright")) {
        if (argc > 2) status_brightness(atoi(argv[2]));
        printf("LED brightness %d %%\n", status_brightness_get());
        return 0;
    }
    printf("led off|setup|charging|charged|monitor|nearly|alarm|hot|attention|ok|red|green|blue\n"
           "led bright [1-100]\n");
    return 1;
}

static int cmd_beep(int argc, char **argv)
{
    if (argc > 1 && !strcmp(argv[1], "chirp")) buzzer_chirp();
    else buzzer_alarm();
    return 0;
}

static int cmd_fake(int argc, char **argv)
{
    if (argc < 2) { printf("fake <mm above the bottom of pad 1> | fake off\n"); return 1; }
    s_fake_mm = strcmp(argv[1], "off") ? strtof(argv[1], NULL) : NAN;
    s_fake_t = now_s();
    s_nousb_t = 0;
    if (isnan(s_fake_mm)) printf("fake level off\n");
    else printf("pretending the water is at %.1f mm (off by itself after 30 min, or 20 s after USB is unplugged)\n",
                s_fake_mm);
    return 0;
}

static int cmd_alert(int argc, char **argv)
{
    static const struct { const char *name; policy_event_t ev; int prio; const char *title, *msg; } A[] = {
        {"nearly", EV_NEARLY_FULL, 4, "Bath nearly full", "Bench test: about 2 min to go."},
        {"full", EV_ALARM, 5, "BATH FULL", "Bench test: at the target level."},
        {"hot", EV_TOO_HOT, 4, "Bath too hot", "Bench test: above your limit."},
        {"battery", EV_LOW_BATTERY, 3, "brim battery low", "Bench test: battery low."},
        {"test", EV_NONE, 3, "brim bench test", "Bench test alert."},
    };
    for (int i = 0; argc > 1 && i < (int)(sizeof(A) / sizeof(A[0])); i++)
        if (!strcmp(argv[1], A[i].name)) {
            policy_out_t o = {.ev = A[i].ev, .priority = A[i].prio};
            snprintf(o.title, sizeof(o.title), "%s", A[i].title);
            snprintf(o.msg, sizeof(o.msg), "%s", A[i].msg);
            snprintf(o.tags, sizeof(o.tags), "bathtub");
            notify(&o);                                       // phone + the device's own light and sounder
            return 0;
        }
    printf("alert nearly|full|hot|battery|test\n");
    return 1;
}

// bench: the charger-mode settings page (settings, bath log, firmware upload) without a Qi pad. A computer on the
// USB console means the device is in hand, which is what the double-tap proves on the pad, so it opens unlocked
static net_status_t s_bench_st = {.battery_pct = -1};
static void web_task(void *arg)
{
    int minutes = (int)(intptr_t)arg;
    net_hold(true);
    if (!net_wifi_connect(&s_set, 15000)) {
        printf("web: can't join '%s'\n", s_set.ssid);
    } else {
        s_bench_st.battery_pct = power_battery_level();
        s_bench_st.charging = power_charging();
        net_web_start(&s_set, &s_bench_st);
        net_unlock(minutes * 60);
        printf("web: settings page at http://%s/ for %d min, unlocked\n"
               "web: firmware update: choose firmware\\build\\brim.bin there; progress shows here and on the page\n",
               net_ip(), minutes);
        for (int i = 0; i < minutes * 60; i++) {
            if (net_ota_done() || net_web_saved()) {
                printf("web: %s, restarting\n", net_ota_done() ? "new firmware saved" : "settings saved");
                vTaskDelay(pdMS_TO_TICKS(1500));
                esp_restart();
            }
            if (i && i % 60 == 0 && minutes * 60 - i <= 120)
                printf("web: page closes in %d min\n", (minutes * 60 - i) / 60);
            vTaskDelay(pdMS_TO_TICKS(1000));
        }
        net_web_stop();
        printf("web: settings page closed\n");
    }
    net_hold(false);
    net_wifi_stop();
    s_web_running = false;
    vTaskDelete(NULL);
}

static void web_open(int minutes)
{
    s_web_running = true;
    if (xTaskCreate(web_task, "web", 8192, (void *)(intptr_t)minutes, 4, NULL) != pdPASS) s_web_running = false;
}

static int cmd_resets(int argc, char **argv)
{
    static char buf[8 * 64];
    sysinfo_format_resets(buf, sizeof(buf));
    printf("restart history, newest first (%s):\n%s", sysinfo_time_valid() ? "clock synced" : "clock not synced yet",
           buf);
    return 0;
}

static int cmd_web(int argc, char **argv)
{
    if (!settings_provisioned(&s_set) || !s_set.wifi_ok) { printf("web: set up Wi-Fi first\n"); return 1; }
    if (s_web_running) { printf("web: already open\n"); return 0; }
    web_open(10);
    return s_web_running ? 0 : 1;
}

static void print_chunk(const char *text, size_t len, void *ctx) { fwrite(text, 1, len, stdout); }
static int cmd_log(int argc, char **argv)
{
    bathlog_save();
    printf("%d samples\n", bathlog_csv(print_chunk, NULL));
    return 0;
}

static int cmd_recal(int argc, char **argv)
{
    calibrate_dry(1);
    cal_save();
    printf("dry calibration replaced and saved (keep the device dry)\n");
    return 0;
}

static void bench_console_start(void)
{
    static bool started;
    if (started) return;
    started = true;
    static const esp_console_cmd_t cmds[] = {
        {.command = "info", .help = "firmware, settings, detected parts, state", .func = cmd_info},
        {.command = "sensors", .help = "read every sensor once", .func = cmd_sensors},
        {.command = "led", .help = "led <state>|red|green|blue|bright <pct>: show a light pattern or set brightness", .func = cmd_led},
        {.command = "beep", .help = "beep [chirp]: the full-alarm sound, or one chirp", .func = cmd_beep},
        {.command = "fake", .help = "fake <mm>|off: pretend the water is at a level (drives the real alerts)",
         .func = cmd_fake},
        {.command = "alert", .help = "alert nearly|full|hot|battery|test: send one alert now", .func = cmd_alert},
        {.command = "log", .help = "print the last bath log as CSV", .func = cmd_log},
        {.command = "resets", .help = "restart history: the last 8 restarts with time, cause and firmware", .func = cmd_resets},
        {.command = "web", .help = "open the settings / firmware-upload page for 10 min (as on the charger)", .func = cmd_web},
        {.command = "verbose", .help = "verbose on|off: full Wi-Fi / network driver log, or warnings only",
         .func = cmd_verbose},
        {.command = "recal", .help = "replace the dry calibration (device must be dry)", .func = cmd_recal},
    };
    esp_console_repl_t *repl = NULL;
    esp_console_repl_config_t rc = ESP_CONSOLE_REPL_CONFIG_DEFAULT();
    rc.prompt = "brim>";
    // commands run in this task: `alert` joins Wi-Fi and does the TLS handshake to ntfy (~6-8 KB of stack, like the
    // 8 KB main task that normally sends alerts). The 4 KB default overflowed on the first board's `alert test`
    rc.task_stack_size = 10 * 1024;
    esp_console_dev_usb_serial_jtag_config_t dev = ESP_CONSOLE_DEV_USB_SERIAL_JTAG_CONFIG_DEFAULT();
    if (esp_console_new_repl_usb_serial_jtag(&dev, &rc, &repl) != ESP_OK) return;
    esp_console_register_help_command();
    for (int i = 0; i < (int)(sizeof(cmds) / sizeof(cmds[0])); i++) esp_console_cmd_register(&cmds[i]);
    esp_console_start_repl(repl);
}


// ---------------- charger ----------------
static bool factory_reset_gesture(void)
{
    s_placed_at[0] = s_placed_at[1];
    s_placed_at[1] = s_placed_at[2];
    s_placed_at[2] = now_s();
    return s_placed_at[0] > 0 && s_placed_at[2] - s_placed_at[0] < 20.0;
}

// 3 placements in 20 s can also be a pad that keeps dropping the connection: with the accelerometer fitted, ask
// for a double-tap within 10 s (fast red flashing) before erasing anything
static bool confirm_reset(void)
{
    if (!s_acc_fitted) return true;
    accel_awake();
    accel_events();
    for (int i = 0; i < 25; i++) {                        // ~10 s
        status_flash(255, 0, 0, 1, 200);
        if (accel_events() & ACC_EV_DOUBLE_TAP) return true;
    }
    ESP_LOGI(TAG, "factory reset not confirmed");
    memset(s_placed_at, 0, sizeof(s_placed_at));
    return false;
}

static void charger_mode(bool placed)
{
    if (placed && factory_reset_gesture() && confirm_reset()) {
        ESP_LOGW(TAG, "factory reset");
        // cancel the pending "hasn't checked in" alert so the old topic doesn't get it in 3 days
        if (s_set.topic[0] && net_wifi_connect(&s_set, 8000)) net_watchdog(&s_set, NULL);
        net_wifi_stop();
        s_next_checkin = s_next_status = 0;
        sysinfo_clear();
        status_flash(255, 0, 0, 10, 80);
        settings_erase();
        memset(s_placed_at, 0, sizeof(s_placed_at));
        esp_restart();
    }
    calibrate_dry(0.5f);

    net_status_t st = {.battery_pct = -1};
    bool online = net_wifi_connect(&s_set, 15000);
    if (online) {
        net_web_start(&s_set, &st);
        char url[40], msg[96];
        snprintf(url, sizeof(url), "http://%s/", net_ip());
        snprintf(msg, sizeof(msg), "Tap for settings (open for 10 min): %s", url);
        if (placed) ntfy("brim is charging", msg, 1, "battery", url);   // priority 1: silent
        checkin(true);
    }
    // changes need physical presence: a double-tap on the device (no accelerometer: the first 2 min on the pad)
    if (s_acc_fitted) { accel_awake(); accel_events(); }
    else net_unlock(120);
    double t0 = now_s();
    while (now_s() - t0 < 10 * 60 && power_on_charger()) {
        if (s_acc_fitted && (accel_events() & ACC_EV_DOUBLE_TAP)) {
            net_unlock(120);
            status_flash(0, 255, 0, 2, 150);
        }
        st.battery_pct = batt_level();
        st.charging = power_charging();
        status_led(st.charging ? LED_CHARGING : LED_CHARGED);
        if (net_ota_done()) { vTaskDelay(pdMS_TO_TICKS(1500)); esp_restart(); }
        if (net_web_saved()) { vTaskDelay(pdMS_TO_TICKS(1500)); esp_restart(); }
        vTaskDelay(pdMS_TO_TICKS(1000));
    }
    net_web_stop();
    net_wifi_stop();
    // stay with it while it charges (the pad powers it): keep the charging light on and notice the lift-off.
    // Light sleep between checks; Wi-Fi only for a due check-in
    esp_pm_config_t pm = {.max_freq_mhz = 240, .min_freq_mhz = 40, .light_sleep_enable = true};   // 240 only under net's lock
    esp_pm_configure(&pm);
    while (power_on_charger()) {
        status_led(power_charging() ? LED_CHARGING : LED_CHARGED);
        if (now_s() >= s_next_checkin) checkin(false);
        vTaskDelay(pdMS_TO_TICKS(2000));
    }
    sleep_now(wake_pad(), 0);
}

// ---------------- bath ----------------
static void bath_mode(void)
{
    if (!s_policy_ready) {
        policy_init(&s_policy, lvl_pad_top_mm(s_set.alarm_pad), s_set.temp_limit_c, s_set.notify_filling);
        s_policy_ready = true;
    }
    s_policy.alarm_mm = lvl_pad_top_mm(s_set.alarm_pad);
    s_policy.temp_limit_c = s_set.temp_limit_c;          // settings may have changed on the charger
    policy_set_cool(&s_policy, s_set.temp_cool_c);

    int mode = s_set.sense_mode;
    if (mode != SENSE_TOUCH && !(s_fdc_fitted && s_fdc.valid)) {
        ESP_LOGW(TAG, "FDC1004 not fitted: using touch sensing");
        mode = SENSE_TOUCH;
    }
    int alarm_pad = s_set.alarm_pad;
    if (mode == SENSE_FDC && alarm_pad < 5) {            // the FDC only sees PAD5 / PAD6 (the settings page offers only those)
        ESP_LOGW(TAG, "FDC mode: alarm pad %d not covered, using pad 5", alarm_pad);
        alarm_pad = 5;
        s_policy.alarm_mm = lvl_pad_top_mm(alarm_pad);
    }
    if (!s_policy.active) {                           // a new bath
        fdc_bath_start(&s_fdc);                       // forget the last reference-liquid value
        s_tilt.ref_valid = false;                     // learn "upright" again from this mounting
    }
    hold_rail(true);
    if (s_acc_fitted) accel_awake();
    bool log_open = s_policy.active;                  // a bath in progress (woken from an in-bath sleep): keep its log
    if (log_open) bathlog_begin(false, now_s());

    rate_t rate;
    rate_init(&rate, 60);
    uint32_t raw[LVL_CH];
    float temp = NAN;
    int batt = -1, batt_mv = -1, dots = 0;
    double t_line = 0;                                // last full log line (dry samples print '.')
    double t_start = now_s(), t_temp = 0, t_batt = 0, t_dry = 0, t_steady = 0, t_join = 0;
    esp_pm_config_t pm = {.max_freq_mhz = 240, .min_freq_mhz = 40, .light_sleep_enable = true};   // 240 only under net's lock
    esp_pm_configure(&pm);

    for (;;) {
        double t = now_s();
        pend_retry(false);                                // alerts that missed the Wi-Fi earlier
        if (power_on_charger()) esp_restart();            // taken out and put on the charger
        float pf[FDC_CH] = {0};
        bool fdc_ok = bath_sample(mode, raw, pf);       // ~1.7 s: readings spread across the slosh period
        lvl_cal_t other = s_cal;                          // the other touch method, without learning (compare only)
        lvl_result_t r = lvl_compute(&s_cal, raw);
        fdc_result_t fr = {0};
        if (fdc_ok) fr = fdc_level(&s_fdc, pf);
        if (mode == SENSE_COMPARE) {
            other.ratiometric = !s_cal.ratiometric;
            lvl_result_t o = lvl_compute(&other, raw);
            float learned = s_cal.ratiometric ? o.level_mm : r.level_mm, ratio = s_cal.ratiometric ? r.level_mm : o.level_mm;
            // CMP,t,learned_mm,ratio_mm,fdc_mm(-1 = below window),top_touch,top_fdc,drift,raw1..raw7,pf1..pf4
            ESP_LOGI("CMP", "%.1f,%.1f,%.1f,%.1f,%d,%d,%.4f,%lu,%lu,%lu,%lu,%lu,%lu,%lu,%.3f,%.3f,%.3f,%.3f", t - t_start,
                     learned, ratio, fdc_ok && fr.in_window ? fr.level_mm : -1.0f, r.top_full, fr.top_full, r.drift,
                     (unsigned long)raw[0], (unsigned long)raw[1], (unsigned long)raw[2], (unsigned long)raw[3],
                     (unsigned long)raw[4], (unsigned long)raw[5], (unsigned long)raw[6], pf[0], pf[1], pf[2], pf[3]);
        }
        if (mode == SENSE_FDC) {                          // drive the policy from the FDC
            if (!fdc_ok) { vTaskDelay(pdMS_TO_TICKS(300)); continue; }
            r.wet = fr.pad1_wet;
            // below the alarm window: PAD2..4 are still on touch (fill rate, "nearly full" ~30 mm earlier)
            r.level_mm = fr.in_window ? fr.level_mm : (fr.pad1_wet ? lvl_lower_mm(&r) : 0);
            r.top_full = fr.top_full;
            r.raw_frac[LVL_REF] = fr.ref_frac;
            r.all_wet = fr.ref_wet && fr.top_full == 6;
        }
        fake_expire();
        if (!isnan(s_fake_mm)) {                          // bench console "fake": pretend the water is at s_fake_mm
            r.wet = s_fake_mm > 0;
            r.level_mm = fminf(fmaxf(s_fake_mm, 0), LVL_RANGE_MM);
            r.top_full = 0;
            for (int k = 1; k <= LVL_PADS; k++) if (s_fake_mm >= lvl_pad_top_mm(k)) r.top_full = k;
            r.all_wet = false;
            r.raw_frac[LVL_REF] = 0;
        }
        if (r.wet && (t - t_temp > 10 || isnan(temp))) {  // the TMP117 tab is underwater before PAD1
            float c;
            if (tmp117_read(&c) == ESP_OK) temp = c;
            t_temp = t;
        }
        if (t - t_batt > 60 || batt < 0) {
            batt = batt_level();
            batt_mv = power_battery_mv();                 // shown even with USB attached (bench supply or cell)
            t_batt = t;
        }
        if (r.wet) rate_add(&rate, (float)(t - t_start), r.level_mm);

        // upright in its bracket? (tells "fell in" from "the water came up")
        float g[3];
        bool g_ok = s_acc_fitted && accel_gravity(g) == ESP_OK;
        int upright = (g_ok && s_tilt.ref_valid) ? tilt_angle_deg(g, s_tilt.ref) <= TILT_LIMIT_DEG : -1;
        policy_in_t in = {.now_s = t, .wet = r.wet, .all_wet = r.all_wet, .level_mm = r.level_mm,
                          .ref_frac = r.raw_frac[LVL_REF], .at_alarm = r.top_full >= alarm_pad,
                          .temp_c = temp, .battery_pct = batt, .upright = upright};
        in.rate_ok = rate_mm_per_min(&rate, &in.rate_mm_min);
        in.eta_s = rate_eta_s(&rate, r.level_mm, s_policy.alarm_mm - 1.0f);
        if (r.wet && !log_open) { bathlog_begin(true, t); log_open = true; }   // first wet sample: a new bath
        if (log_open) bathlog_add(t, r.level_mm, temp, r.top_full, r.wet, s_policy.alarm_active);
        policy_out_t out;
        if (policy_step(&s_policy, &in, &out)) notify(&out);
        // the device itself: double tap = "I know", tilt / fall check, LED
        if (s_acc_fitted) {
            uint8_t ev = accel_events();
            // only silences an alarm that is sounding: a toddler's taps during the fill don't pre-silence it
            if ((ev & ACC_EV_DOUBLE_TAP) && policy_ack(&s_policy)) {
                status_flash(0, 255, 0, 2, 150);
                buzzer_chirp();
                ESP_LOGI(TAG, "alarm acknowledged on the device");
            }
            if (r.wet && g_ok && tilt_update(&s_tilt, g, t) && !s_policy.submerged)   // "under water" already said it
                notify_text("brim is tilted", "brim is no longer upright - it may have slipped out of its bracket. "
                            "Level readings are unreliable until it is back in place.", 4, "warning,bathtub");
        }
        // Wi-Fi stays up from "nearly full" until the alarm repeats are over (or the bath ends)
        bool keep = settings_provisioned(&s_set) && (s_policy.nearly_sent || s_policy.alarm_active) &&
                    !(s_policy.alarm_active && t - s_policy.alarm_first_s > POLICY_REPEAT_MAX_S);
        if (keep != s_keep_wifi) {
            s_keep_wifi = keep;
            ESP_LOGI(TAG, "%s", keep ? "Wi-Fi: staying connected near the full line" : "Wi-Fi: off again");
            if (!keep) net_wifi_stop();
            t_join = 0;
        }
        if (keep && !net_wifi_up() && t - t_join >= 60) {   // dropped or never joined: rejoin, at most once a minute
            t_join = t;
            net_wifi_connect(&s_set, 15000);
        }
        led_state_t led = LED_MONITOR;
        if (s_policy.alarm_active) led = s_policy.acked ? LED_OK : LED_ALARM;
        else if (!isnan(temp) && temp > s_policy.temp_limit_c) led = LED_HOT;
        else if (tilt_is_tilted(&s_tilt)) led = LED_ATTENTION;
        else if (s_policy.nearly_sent) led = LED_NEARLY;
        status_led(led);
        // "--" until there is a value: the rate needs ~1 min of wet samples, the temperature is read only once wet
        // (the TMP117 tab goes under before PAD1), and the battery is unknown while a computer is attached
        // fixed-width fields, so successive lines line up in columns
        char rs[24] = "--", ts[24] = "--", bs[40];
        if (in.rate_ok) snprintf(rs, sizeof(rs), "%.2f", in.rate_mm_min);
        if (!isnan(temp)) snprintf(ts, sizeof(ts), "%.2f", temp);
        if (batt >= 0) snprintf(bs, sizeof(bs), "%4d mV (%3d %%)", batt_mv, batt);
        else snprintf(bs, sizeof(bs), "%4d mV (USB)", batt_mv);
        // dry and nothing to report: one '.' per sample instead of a full line (a full line on the first dry sample
        // and once a minute, so the voltage still shows)
        if (!r.wet && t_dry != 0 && t - t_line < 60) {
            printf(".");
            fflush(stdout);
            dots++;
        } else {
            if (dots) printf("\n");
            dots = 0;
            t_line = t;
            ESP_LOGI(TAG, "level %5.1f mm | pads full %d/6 | rate %6s mm/min | temp %5s C | batt %s", r.level_mm,
                     r.top_full, rs, ts, bs);
        }

        if (!r.wet) {
            if (t_dry == 0) t_dry = t;
            if (t - t_dry > 60) {                         // drained or a splash: back to sleep
                if (dots) printf("\n");
                calibrate_dry(0.1f);
                sleep_now(wake_pad(), s_policy.active ? 15 * 60 : 6 * 3600);
            }
        } else t_dry = 0;

        bool steady = in.rate_ok && fabsf(in.rate_mm_min) < POLICY_RISING_MM_MIN && !s_policy.alarm_active;
        bool alarm_quiet = s_policy.alarm_active && !(in.rate_ok && in.rate_mm_min > POLICY_RISING_MM_MIN) &&
                           !s_policy.ref_rising;
        if (steady || alarm_quiet) {
            if (t_steady == 0) t_steady = t;
            // someone is in the bath, or the fill paused: wake when the water reaches the next pad up, and check
            // every 5 min (temperature). No touch pad above the water, or at / near the line (someone may top
            // up): check every minute
            int above = pad_above(&r);
            bool near = s_policy.alarm_active || s_policy.nearly_sent || !above;
            if (t - t_steady > 180) sleep_now(above, near ? 60 : 5 * 60);
        } else t_steady = 0;

        vTaskDelay(pdMS_TO_TICKS(300));                 // + ~1.7 s of sampling: one sample every ~2 s
    }
}

void app_main(void)
{
    // the sensor rail and I2C bus are set up and torn down around every reading (battery): each setup logs a
    // pull-up warning (the pull-ups are external, 10k on the rail) and two pin dumps. Keep real errors only
    esp_log_level_set("i2c.master", ESP_LOG_ERROR);
    esp_log_level_set("gpio", ESP_LOG_WARN);
    if (s_verbose < 0) s_verbose = CONFIG_BRIM_WIFI_VERBOSE;
    net_log_verbose(s_verbose);
    s_log_out = esp_log_set_vprintf(log_filter);
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        nvs_flash_init();
    }
    sysinfo_boot();
    settings_load(&s_set);
    power_init();
    net_init();
    sense_init();
    esp_sleep_wakeup_cause_t cause = esp_sleep_get_wakeup_cause();
    // rollback is enabled: an image that got this far (settings, power, radio, sensors up) is good, keep it
    esp_ota_mark_app_valid_cancel_rollback();
    ESP_LOGI(TAG, "wake cause %d, on charger %d, provisioned %d", cause, power_on_charger(), settings_provisioned(&s_set));

    if (usb_serial_jtag_is_connected()) bench_console_start();
    char ota_from[32], ota_to[32];
    if (net_ota_note(ota_from, ota_to, sizeof(ota_from))) {      // this boot follows a firmware upload
        if (!strcmp(sysinfo_version(), ota_to)) ESP_LOGW(TAG, "firmware updated: %s -> %s", ota_from, ota_to);
        else ESP_LOGE(TAG, "firmware update to %s failed its start-up check: went back to %s", ota_to,
                      sysinfo_version());
        // bench: reopen the page so the browser that uploaded can confirm (on the charger it reopens anyway)
        if (usb_serial_jtag_is_connected() && settings_provisioned(&s_set) && s_set.wifi_ok && !power_on_charger()) {
            printf("web: reopening the settings page for 3 min so the browser can confirm the update\n");
            web_open(3);
        }
    }
    if (!s_fdc_probed) {                                  // which board variant is this?
        s_fdc_fitted = fdc_present();
        s_fdc_probed = true;
        ESP_LOGI(TAG, "FDC1004 %s, wake pad %d", s_fdc_fitted ? "fitted" : "not fitted", wake_pad());
    }
    if (!s_acc_probed) {
        s_acc_fitted = accel_present();
        s_acc_probed = true;
        ESP_LOGI(TAG, "LIS2DW12 %s", s_acc_fitted ? "fitted" : "not answering");
    }
    if (!s_cal.valid && store_load("cal", &s_cal, sizeof(s_cal))) s_cal_saved = s_cal;     // power was lost
    if (!s_fdc.valid && store_load("fdccal", &s_fdc, sizeof(s_fdc))) s_fdc_saved = s_fdc;
    if (!s_cal.valid) calibrate_dry(1);                   // first power-up ever: assume dry
    net_set_fdc_fitted(s_fdc_fitted);
    // first boot after setup (or new Wi-Fi details): prove they work before relying on them
    if (s_set.ssid[0] && s_set.topic[0] && !s_set.wifi_ok) {
        status_led(LED_SETUP);
        if (net_wifi_connect(&s_set, 20000)) {
            s_set.wifi_ok = true;
            settings_save(&s_set);
            ntfy("brim is connected",
                     "Alerts will arrive here. Put brim in its bracket with the arrows at your full line.", 3, "bathtub", NULL);
            s_next_status = now_s() + STATUS_S;          // the first "brim OK" comes a week from now
            checkin(true);
            net_wifi_stop();
            status_flash(0, 255, 0, 2, 300);
        } else {
            net_wifi_stop();
            ESP_LOGW(TAG, "can't join '%s': back to setup", s_set.ssid);
        }
    }
    // restarted by a crash, watchdog or brown-out: report it now (later reports ride on the next check-in / alert)
    char crash_msg[8];
    if (settings_provisioned(&s_set) && s_set.wifi_ok && sysinfo_crash_unreported(crash_msg, sizeof(crash_msg))) {
        if (net_wifi_connect(&s_set, 10000)) report_crash();
        net_wifi_stop();
    }
    if (!settings_provisioned(&s_set) || !s_set.wifi_ok) {
        status_led(LED_SETUP);
        if (net_provision(&s_set, 15 * 60 * 1000)) esp_restart();
        sleep_now(wake_pad(), 0);
    }
    // moved or tapped while asleep: show the battery, then straight back to sleep unless a bath is running
    if (cause == ESP_SLEEP_WAKEUP_EXT1 && s_acc_fitted && (esp_sleep_get_ext1_wakeup_status() & (1ULL << PIN_ACC_INT))) {
        accel_events();
        int pct = batt_level();
        status_battery(pct < 0 ? 0 : pct);
        if (!power_on_charger() && !s_policy.active) sleep_now(wake_pad(), 6 * 3600);
    }
    // empty: say so once, then sleep until it is put on a charger (protects the cell, no brown-out loops).
    // Not while USB is attached: that is bench work, often on a bench supply at TP7 set anywhere near the cut-off
    if (!power_on_charger() && !usb_serial_jtag_is_connected()) {
        int mv = power_battery_mv();
        if (mv > 0 && mv < BATT_EMPTY_MV) {
            if (!s_empty_sent) {
                notify_text("brim battery empty", "brim has stopped watching baths. Put it on a Qi charger.", 4,
                            "battery,warning");
                s_empty_sent = true;
            }
            esp_sleep_enable_ext1_wakeup(1ULL << PIN_QI_DET_N, ESP_EXT1_WAKEUP_ANY_LOW);
            ESP_LOGW(TAG, "battery empty (%d mV): sleeping until charged", mv);
            esp_deep_sleep_start();
        }
    } else s_empty_sent = false;
    // due, or never armed since power-up (RTC memory was cleared): check in now
    if (!power_on_charger() && !s_policy.active && (s_next_checkin == 0 || now_s() >= s_next_checkin)) checkin(false);
    // a real placement (woken by the pad, or powered up / restarted on it), not a timer wake while it sat there
    if (power_on_charger()) charger_mode(cause != ESP_SLEEP_WAKEUP_TIMER);
    bath_mode();
}
