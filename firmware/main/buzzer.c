#include "buzzer.h"

#include "board.h"
#include "driver/ledc.h"
#include "esp_pm.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#define BUZ_HZ 4000                       // near a bonded 20 mm disc's resonance; tune on the bench

static esp_pm_lock_handle_t s_awake;

static void start(int hz)
{
    // automatic light sleep would float the pins mid-tone (CONFIG_PM_SLP_DISABLE_GPIO) and cut the alarm short:
    // stay awake while sounding, and keep the pins driven (low) between tones
    if (!s_awake) esp_pm_lock_create(ESP_PM_NO_LIGHT_SLEEP, 0, "buzzer", &s_awake);
    if (s_awake) esp_pm_lock_acquire(s_awake);
    gpio_sleep_sel_dis(PIN_BUZ_A);
    gpio_sleep_sel_dis(PIN_BUZ_B);
    ledc_timer_config_t t = {.speed_mode = LEDC_LOW_SPEED_MODE, .duty_resolution = LEDC_TIMER_8_BIT,
                             .timer_num = LEDC_TIMER_1, .freq_hz = hz, .clk_cfg = LEDC_USE_RC_FAST_CLK};   // = the LED's clock (one source on the S3)
    ledc_timer_config(&t);
    ledc_channel_config_t a = {.gpio_num = PIN_BUZ_A, .speed_mode = LEDC_LOW_SPEED_MODE, .channel = LEDC_CHANNEL_0,
                               .timer_sel = LEDC_TIMER_1, .duty = 128, .hpoint = 0};
    ledc_channel_config(&a);
    ledc_channel_config_t b = a;
    b.gpio_num = PIN_BUZ_B; b.channel = LEDC_CHANNEL_1; b.flags.output_invert = 1;   // antiphase: 2 x the swing
    ledc_channel_config(&b);
}

static void stop(void)
{
    ledc_stop(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_0, 0);
    ledc_stop(LEDC_LOW_SPEED_MODE, LEDC_CHANNEL_1, 0);
    gpio_set_direction(PIN_BUZ_A, GPIO_MODE_OUTPUT); gpio_set_level(PIN_BUZ_A, 0);
    gpio_set_direction(PIN_BUZ_B, GPIO_MODE_OUTPUT); gpio_set_level(PIN_BUZ_B, 0);   // no DC across the disc
    if (s_awake) esp_pm_lock_release(s_awake);
}

void buzzer_tone(int hz, int ms)
{
    start(hz);
    vTaskDelay(pdMS_TO_TICKS(ms));
    stop();
}

void buzzer_alarm(void)
{
    for (int burst = 0; burst < 3; burst++) {
        for (int i = 0; i < 3; i++) { buzzer_tone(BUZ_HZ, 120); vTaskDelay(pdMS_TO_TICKS(80)); }
        vTaskDelay(pdMS_TO_TICKS(500));
    }
}

void buzzer_chirp(void) { buzzer_tone(BUZ_HZ, 60); }
