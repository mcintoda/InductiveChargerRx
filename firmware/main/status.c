#include "status.h"

#include <math.h>

#include "board.h"
#include "driver/ledc.h"
#include "esp_log.h"
#include "esp_sleep.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"
#include "sensor_bus.h"

// RGB status LED driven straight from the ESP32-S3 (no AW2013 since 2026-11-29): LEDC PWM on GPIO26 / 18 / 47
// sinks the common-anode LED's cathodes through R33-R35 (196 R). The anode is on the switched sensor rail, so
// the rail is held while anything shows. LEDC runs on RC_FAST, which keeps the PWM going in automatic light
// sleep; a small task steps the breathing ramps (it only wakes the CPU while a ramp is running).
static const char *TAG = "status";

#define LED_HZ    1000
#define LED_RES   LEDC_TIMER_10_BIT
#define LED_MAX   1023
#define STEP_MS   20
static const int PIN[3] = {PIN_LED_R, PIN_LED_G, PIN_LED_B};
static const ledc_channel_t CH[3] = {LEDC_CHANNEL_2, LEDC_CHANNEL_3, LEDC_CHANNEL_4};
// colour balance: red runs ~6 mA peak through 196 R, green / blue ~3 mA (higher Vf); tune on the bench
static const float GAIN[3] = {0.55f, 1.0f, 1.0f};

// t_rise, t_on, t_fall, t_off in ms; t_rise == 0 and t_fall == 0 = steady
typedef struct { uint8_t r, g, b; uint16_t rise, on, fall, off; } pattern_t;

static const pattern_t PAT[] = {
    [LED_OFF] = {0},
    [LED_SETUP] = {0, 160, 255, 130, 260, 130, 520},
    [LED_CHARGING] = {255, 90, 0, 1040, 260, 1040, 520},
    [LED_CHARGED] = {0, 200, 0},
    [LED_MONITOR] = {0, 0, 60, 100, 60, 100, 3800},
    [LED_NEARLY] = {255, 180, 0, 520, 260, 520, 260},
    [LED_ALARM] = {255, 0, 0, 130, 260, 130, 260},
    [LED_HOT] = {255, 0, 200, 260, 260, 260, 260},
    [LED_ATTENTION] = {255, 80, 0, 130, 130, 130, 1040},
    [LED_OK] = {160, 160, 160},                        // soft white: silenced (green steady means charged)
};

static led_state_t s_state = LED_OFF;
static pattern_t s_pat;                                // what the task shows (status_flash overrides PAT)
static volatile bool s_quiet;
#ifndef CONFIG_BRIM_LED_BRIGHTNESS                     // build dir configured before the option existed
#define CONFIG_BRIM_LED_BRIGHTNESS 25
#endif
static volatile float s_bright = CONFIG_BRIM_LED_BRIGHTNESS / 100.f;
static bool s_rail, s_init;
static TaskHandle_t s_task;
static portMUX_TYPE s_mux = portMUX_INITIALIZER_UNLOCKED;

static void set_duty(const uint32_t d[3])
{
    for (int i = 0; i < 3; i++) {
        ledc_set_duty(LEDC_LOW_SPEED_MODE, CH[i], d[i]);
        ledc_update_duty(LEDC_LOW_SPEED_MODE, CH[i]);
    }
}

static void put(const pattern_t *p, float level)       // level 0..1 of the pattern's colour
{
    const uint8_t rgb[3] = {p->r, p->g, p->b};
    uint32_t d[3];
    for (int i = 0; i < 3; i++)
        d[i] = (uint32_t)lroundf(level * level * s_bright * GAIN[i] * rgb[i] / 255.f * LED_MAX);   // square: closer to perceived
    // under the lock, so status_quiet() can't be overtaken by a write that read s_quiet just before it changed
    taskENTER_CRITICAL(&s_mux);
    if (s_quiet) d[0] = d[1] = d[2] = 0;
    set_duty(d);
    taskEXIT_CRITICAL(&s_mux);
}

// wait up to ms, returning early (true) when the pattern changes
static bool wait(int ms) { return ulTaskNotifyTake(pdTRUE, pdMS_TO_TICKS(ms)) != 0; }

static bool ramp(const pattern_t *p, int ms, bool up)
{
    for (int t = 0; t < ms; t += STEP_MS) {
        float x = (float)t / ms;
        put(p, up ? x : 1.f - x);
        if (wait(STEP_MS)) return true;
    }
    return false;
}

static void task(void *arg)
{
    (void)arg;
    for (;;) {
        taskENTER_CRITICAL(&s_mux); pattern_t p = s_pat; taskEXIT_CRITICAL(&s_mux);
        if (!(p.r || p.g || p.b)) { put(&p, 0); wait(portMAX_DELAY); continue; }
        if (!p.rise && !p.fall) { put(&p, 1); wait(portMAX_DELAY); continue; }
        if (ramp(&p, p.rise, true)) continue;
        put(&p, 1); if (wait(p.on)) continue;
        if (ramp(&p, p.fall, false)) continue;
        put(&p, 0); wait(p.off);
    }
}

static void init(void)
{
    if (s_init) return;
    s_init = true;
    // RC_FAST is the only LEDC clock that survives light sleep; the buzzer's timer uses it too (one global
    // slow-clock source on the S3)
    esp_sleep_pd_config(ESP_PD_DOMAIN_RC_FAST, ESP_PD_OPTION_ON);
    ledc_timer_config_t t = {.speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LED_RES,
                             .timer_num = LEDC_TIMER_2, .freq_hz = LED_HZ, .clk_cfg = LEDC_USE_RC_FAST_CLK};
    if (ledc_timer_config(&t) != ESP_OK) ESP_LOGW(TAG, "LED timer");
    for (int i = 0; i < 3; i++) {
        ledc_channel_config_t c = {.gpio_num = PIN[i], .speed_mode = LEDC_LOW_SPEED_MODE, .channel = CH[i],
                                   .timer_sel = LEDC_TIMER_2, .duty = 0, .hpoint = 0,
                                   .flags.output_invert = 1};     // the pin sinks: low = lit
        ledc_channel_config(&c);
        gpio_sleep_sel_dis(PIN[i]);                    // keep driving through automatic light sleep (else it floats: dark)
    }
    xTaskCreate(task, "led", 2048, NULL, 3, &s_task);
}

static void show(const pattern_t *p)
{
    i2c_master_bus_handle_t bus;
    bool on = p->r || p->g || p->b;
    init();
    if (on && !s_rail) s_rail = sensor_bus_acquire(&bus) == ESP_OK;   // the LED anode is on the sensor rail
    taskENTER_CRITICAL(&s_mux); s_pat = *p; taskEXIT_CRITICAL(&s_mux);
    xTaskNotifyGive(s_task);
    if (!on && s_rail) {
        vTaskDelay(pdMS_TO_TICKS(STEP_MS + 5));       // let the task drive the cathodes dark first
        sensor_bus_release(); s_rail = false;
    }
}

void status_led(led_state_t s)
{
    if (s == s_state) return;
    s_state = s;
    show(&PAT[s]);
}

void status_rgb(int r, int g, int b)
{
    pattern_t p = {.r = (uint8_t)r, .g = (uint8_t)g, .b = (uint8_t)b};
    s_state = (led_state_t)-1;                         // not a named state: the next status_led() always applies
    show(&p);
}

void status_brightness(int pct)
{
    s_bright = (pct < 1 ? 1 : pct > 100 ? 100 : pct) / 100.f;
    if (s_task) xTaskNotifyGive(s_task);               // redraw the current pattern at the new level
}

int status_brightness_get(void) { return (int)lroundf(s_bright * 100.f); }

void status_flash(int r, int g, int b, int n, int ms)
{
    pattern_t on = {.r = (uint8_t)r, .g = (uint8_t)g, .b = (uint8_t)b}, off = {0};
    led_state_t keep = s_state;
    for (int i = 0; i < n; i++) {
        show(&on); vTaskDelay(pdMS_TO_TICKS(ms));
        show(&off); vTaskDelay(pdMS_TO_TICKS(ms));
    }
    s_state = LED_OFF;
    status_led(keep);
}

void status_battery(int pct)
{
    if (pct > 50) status_flash(0, 200, 0, 1, 1000);
    else if (pct > 20) status_flash(255, 180, 0, 1, 1000);
    else status_flash(255, 0, 0, 1, 1000);
}

void status_quiet(bool quiet)
{
    if (!s_init) return;
    if (quiet) {                                       // dark now, from the caller (the conversion starts next)
        static const uint32_t zero[3] = {0, 0, 0};
        taskENTER_CRITICAL(&s_mux);
        s_quiet = true;
        set_duty(zero);
        taskEXIT_CRITICAL(&s_mux);
    } else {
        s_quiet = false;
        xTaskNotifyGive(s_task);                       // the task restores the pattern
    }
}
