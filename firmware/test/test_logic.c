// Host unit tests for the pure firmware logic: level estimation, fill rate, notification policy.
//   make -C firmware/test
#include <math.h>
#include <stdio.h>
#include <string.h>

#include "../main/fdclevel.h"
#include "../main/level.h"
#include "../main/policy.h"
#include "../main/rate.h"
#include "../main/tilt.h"

static int fails, checks;
#define CHECK(cond, ...) do { checks++; if (!(cond)) { fails++; printf("FAIL %s:%d: ", __FILE__, __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

// --- pad model: linear over the pad with ~1 mm fringe each side (matches electrode_sim.py) ---
static const float BASE[LVL_CH] = {20000, 19500, 19800, 20200, 19900, 20100, 15000};
static const float FULL_FRAC[LVL_CH] = {0.23f, 0.32f, 0.31f, 0.33f, 0.32f, 0.31f, 0.21f};   // true wet gains

static float g_wet_scale = 1.0f;   // return-path coupling: scales every wet pad together

static float frac_model(float level, float bottom, float h)
{
    float f = (level - (bottom - 1.0f)) / (h + 2.0f);
    return f < 0 ? 0 : (f > 1 ? 1 : f);
}

static void sample(float level, float drift, float film_pad, float film_frac, uint32_t raw[LVL_CH])
{
    for (int k = 0; k < LVL_PADS; k++) {
        float f = frac_model(level, k ? k * 10.0f : 2.0f, k ? 9.0f : 7.0f);
        if (k == (int)film_pad) f = fmaxf(f, film_frac);
        raw[k] = (uint32_t)(BASE[k] * (1 + drift) + BASE[k] * FULL_FRAC[k] * f * g_wet_scale);
    }
    float fr = frac_model(level, 63.0f, 6.0f);
    raw[LVL_REF] = (uint32_t)(BASE[LVL_REF] * (1 + drift) + BASE[LVL_REF] * FULL_FRAC[LVL_REF] * fr);
}

static void test_level(void)
{
    lvl_cal_t cal;
    uint32_t raw[LVL_CH];
    sample(-10, 0, -1, 0, raw);
    lvl_cal_init(&cal, raw);

    // a first fill teaches each pad's full-wet value; a second fill is then accurate
    for (float L = -5; L <= 62; L += 0.5f) { sample(L, 0, -1, 0, raw); lvl_compute(&cal, raw); }
    float worst = 0;
    for (float L = 6.5f; L <= 58; L += 0.5f) {   // PAD1 (7 mm, from 2 mm) is half wet only from 5.5 mm (by design)
        sample(L, 0, -1, 0, raw);
        lvl_result_t r = lvl_compute(&cal, raw);
        float err = fabsf(r.level_mm - L);
        if (err > worst) worst = err;
    }
    printf("  level: worst error over 5..58 mm after one learning fill = %.2f mm\n", worst);
    CHECK(worst < 2.0f, "level error %.2f mm", worst);

    // dry: not wet, level 0
    sample(-10, 0, -1, 0, raw);
    lvl_result_t r = lvl_compute(&cal, raw);
    CHECK(!r.wet && r.level_mm == 0, "dry should read not-wet");

    // water film: pad 4 looks 45 % wet while the water is only at mid pad 2 -> must be ignored
    sample(15, 0, 3, 0.45f, raw);
    r = lvl_compute(&cal, raw);
    CHECK(fabsf(r.level_mm - 15) < 1.5f, "film on pad 4 moved the level to %.1f", r.level_mm);
    CHECK(r.frac[3] == 0, "film pad should be chained out");

    // drift: +3 % on everything (warm board), REF still dry -> compensated
    sample(25, 0.03f, -1, 0, raw);
    r = lvl_compute(&cal, raw);
    CHECK(fabsf(r.level_mm - 25) < 1.5f, "3 %% drift gave %.1f mm", r.level_mm);
    sample(-10, 0.03f, -1, 0, raw);
    r = lvl_compute(&cal, raw);
    CHECK(!r.wet, "3 %% drift alone must not read wet");

    // submerged: everything wet
    sample(80, 0, -1, 0, raw);
    r = lvl_compute(&cal, raw);
    CHECK(r.all_wet && r.ref_wet && fabsf(r.level_mm - 60) < 0.01f && r.top_full == 6, "submerged: all %d ref %d (%.2f) level %.1f top %d", r.all_wet, r.ref_wet, r.raw_frac[LVL_REF], r.level_mm, r.top_full);
    CHECK(fabsf(lvl_pad_top_mm(6) - 59) < 0.01f && fabsf(lvl_pad_top_mm(1) - 9) < 0.01f, "pad tops");
}

static float worst_error(lvl_cal_t *cal)
{
    uint32_t raw[LVL_CH];
    float worst = 0;
    for (float L = 12; L <= 58; L += 0.5f) {   // above PAD1: below it there is no wet pad to refer to
        sample(L, 0, -1, 0, raw);
        lvl_result_t r = lvl_compute(cal, raw);
        if (fabsf(r.level_mm - L) > worst) worst = fabsf(r.level_mm - L);
    }
    return worst;
}

static void test_return_path(void)
{
    // learn on one fill, then change the water's coupling back to the device (a person gets in,
    // different water level around the case, salts): every wet pad reads 15 % lower / higher
    for (int mode = 0; mode < 2; mode++) {
        lvl_cal_t cal; uint32_t raw[LVL_CH];
        g_wet_scale = 1.0f;
        sample(-10, 0, -1, 0, raw); lvl_cal_init(&cal, raw); cal.ratiometric = mode;
        for (float L = -5; L <= 62; L += 0.5f) { sample(L, 0, -1, 0, raw); lvl_compute(&cal, raw); }
        lvl_cal_t snap = cal;
        float e[3]; float sc[3] = {0.85f, 1.0f, 1.15f};
        for (int i = 0; i < 3; i++) { cal = snap; g_wet_scale = sc[i]; e[i] = worst_error(&cal); }
        g_wet_scale = 1.0f;
        printf("  %-12s worst error  x0.85: %5.2f mm   x1.00: %5.2f mm   x1.15: %5.2f mm\n",
               mode ? "ratiometric" : "learned-only", e[0], e[1], e[2]);
        if (mode) CHECK(e[0] < 2.0f && e[2] < 2.0f, "ratiometric should cancel a 15 %% return-path change");
    }
}

// FDC1004 model in pF: base includes the ESP32 pin / trace parasitics on the shared nets
static void fdc_sample(float level, float s, float drift, float pf[FDC_CH])
{
    const float base[FDC_CH] = {25.0f, 24.0f, 24.5f, 20.0f}, full[FDC_CH] = {4.3f, 5.8f, 5.8f, 3.9f};   // PAD1 7 mm tall
    const float bottom[FDC_CH] = {2, 40, 50, 63}, h[FDC_CH] = {7, 9, 9, 6};
    for (int i = 0; i < FDC_CH; i++) pf[i] = base[i] * (1 + drift) + full[i] * frac_model(level, bottom[i], h[i]) * s;
}

static void test_fdc(void)
{
    float sc[3] = {0.85f, 1.0f, 1.15f};
    for (int i = 0; i < 3; i++) {
        fdc_cal_t c; float pf[FDC_CH]; float worst = 0; int alarm6_at = -1;
        fdc_sample(-10, sc[i], 0, pf); fdc_cal_init(&c, pf); fdc_bath_start(&c);
        for (float L = 0; L <= 62; L += 0.5f) {
            fdc_sample(L, sc[i], 0.01f, pf);           // + 1 % common drift, compensated by REF
            fdc_result_t r = fdc_level(&c, pf);
            if (L >= 41 && L <= 58 && fabsf(r.level_mm - L) > worst) worst = fabsf(r.level_mm - L);
            if (r.top_full == 6 && alarm6_at < 0) alarm6_at = (int)(L * 10);
        }
        printf("  FDC x%.2f: worst error 41..58 mm = %.2f mm, pad-6 'full' at %.1f mm\n", sc[i], worst, alarm6_at / 10.0);
        CHECK(worst < 2.0f, "FDC level error %.2f mm at scale %.2f", worst, sc[i]);
        CHECK(alarm6_at >= 570 && alarm6_at <= 600, "FDC pad-6 alarm at %.1f mm", alarm6_at / 10.0);
    }
}

static void test_rate(void)
{
    rate_t r;
    rate_init(&r, 60);
    float v;
    CHECK(!rate_mm_per_min(&r, &v), "no rate with no samples");
    for (int i = 0; i <= 30; i++) rate_add(&r, i * 2.0f, 10 + i * 2.0f * (2.0f / 60.0f));   // 2 mm/min
    CHECK(rate_mm_per_min(&r, &v) && fabsf(v - 2.0f) < 0.05f, "rate %.2f", v);
    float eta = rate_eta_s(&r, 12, 16);
    CHECK(fabsf(eta - 120) < 5, "eta %.0f s", eta);
}

static int run_bath(policy_t *p, int alarm_pad, float fill_mm_min, float stop_at_mm, float temp, int *n_alarm, int *n_nearly,
                    int *n_hot, float *t_alarm)
{
    lvl_cal_t cal; uint32_t raw[LVL_CH]; rate_t rt;
    sample(-10, 0, -1, 0, raw); lvl_cal_init(&cal, raw);
    for (float L = -5; L <= 62; L += 1) { sample(L, 0, -1, 0, raw); lvl_compute(&cal, raw); }   // learning
    rate_init(&rt, 60);
    int n = 0; *n_alarm = *n_nearly = *n_hot = 0; *t_alarm = -1;
    float level = -3;
    for (float t = 0; t < 3600; t += 2) {
        if (level < stop_at_mm) level += fill_mm_min * 2 / 60.0f;
        sample(level, 0, -1, 0, raw);
        lvl_result_t r = lvl_compute(&cal, raw);
        if (r.wet) rate_add(&rt, t, r.level_mm);
        policy_in_t in = {.now_s = t, .wet = r.wet, .all_wet = r.all_wet, .level_mm = r.level_mm,
                          .at_alarm = r.top_full >= alarm_pad, .ref_frac = r.raw_frac[LVL_REF],
                          .temp_c = temp, .battery_pct = 80};
        in.rate_ok = rate_mm_per_min(&rt, &in.rate_mm_min);
        in.eta_s = rate_eta_s(&rt, r.level_mm, p->alarm_mm - 1.0f);
        policy_out_t o;
        if (policy_step(p, &in, &o)) {
            n++;
            if (o.ev == EV_ALARM) { (*n_alarm)++; if (*t_alarm < 0) *t_alarm = t; }
            if (o.ev == EV_NEARLY_FULL) (*n_nearly)++;
            if (o.ev == EV_TOO_HOT) (*n_hot)++;
        }
    }
    return n;
}

static void test_refill(void)
{
    // alarm at the top of pad 4, silenced on the device, water still for 3 min, then a hot top-up
    policy_t p; policy_out_t o; int alarms = 0, again = 0;
    policy_init(&p, lvl_pad_top_mm(4), 38, false);
    double t0 = 1.7e9;                                   // wall-clock scale: the device's real time base
    float level = 30;
    for (int s = 0; s <= 900; s += 2) {
        float rate = s < 120 ? 10 : (s < 420 ? 0 : 10);   // fill, stop (ack + still), top up
        if (s > 0) level += rate * 2 / 60.0f;
        policy_in_t in = {.now_s = t0 + s, .wet = true, .level_mm = level, .rate_ok = s >= 60, .rate_mm_min = rate,
                          .eta_s = -1, .temp_c = 37, .battery_pct = 80};
        if (policy_step(&p, &in, &o) && o.ev == EV_ALARM) {
            alarms++;
            if (!strcmp(o.title, "BATH FILLING AGAIN")) again++;
        }
        if (s == 130) policy_ack(&p);                   // double-tap right after the first alarm
    }
    printf("  refill: %d alarm(s), %d 'filling again'\n", alarms, again);
    CHECK(again == 1, "top-up after a silenced alarm: %d 'filling again' alerts", again);
    // wall-clock time base keeps 1 s resolution (a float of ~1.7e9 s would step in 128 s)
    CHECK(p.alarm_first_s - t0 >= 420 && p.alarm_first_s - t0 < 420 + POLICY_REFILL_STILL_S + 120, "re-arm time %.0f", p.alarm_first_s - t0);
}

static void test_cool(void)
{
    policy_t p; policy_out_t o; int n = 0;
    policy_init(&p, lvl_pad_top_mm(6), 38, false);
    policy_set_cool(&p, 35);
    // fill starts lukewarm (34 C) and warms: no "cooling" alert while it was never warm
    float temps[] = {34.0f, 34.5f, 36.0f, 37.5f, 37.0f, 36.0f, 35.2f, 34.8f, 34.0f, 33.0f};
    for (int i = 0; i < 10; i++) {
        policy_in_t in = {.now_s = i * 120.0f, .wet = true, .level_mm = 30, .eta_s = -1, .temp_c = temps[i], .battery_pct = 80};
        if (policy_step(&p, &in, &o) && o.ev == EV_TOO_COOL) { n++; CHECK(temps[i] < 35, "cool alert at %.1f C", temps[i]); }
    }
    printf("  cool: %d alert(s)\n", n);
    CHECK(n == 1, "cooling alert sent %d times", n);
    // off by default
    policy_init(&p, lvl_pad_top_mm(6), 38, false);
    for (int i = 0; i < 10; i++) {
        policy_in_t in = {.now_s = i * 120.0f, .wet = true, .level_mm = 30, .eta_s = -1, .temp_c = temps[i], .battery_pct = 80};
        CHECK(!(policy_step(&p, &in, &o) && o.ev == EV_TOO_COOL), "cool alert while disabled");
    }
}

static void test_policy(void)
{
    policy_t p; int na, nn, nh; float ta;
    // normal bath: 2 mm/min, tap turned off 5 mm above the target -> one alarm + a few repeats, one "nearly"
    policy_init(&p, lvl_pad_top_mm(6), 42, false);
    run_bath(&p, 6, 2.0f, 64, 38.5f, &na, &nn, &nh, &ta);
    printf("  policy: alarms %d, nearly-full %d, too-hot %d, first alarm at %.0f s\n", na, nn, nh, ta);
    CHECK(na >= 2 && na <= 4, "alarm count %d (first + repeats while still rising)", na);
    CHECK(nn == 1, "nearly-full sent %d times", nn);
    CHECK(nh == 0, "too-hot sent at 38.5 C");
    // forgotten tap at 3 mm/min that never stops: repeats are capped at 15 min
    policy_init(&p, lvl_pad_top_mm(6), 42, false);
    run_bath(&p, 6, 3.0f, 1000, 43.0f, &na, &nn, &nh, &ta);
    CHECK(na <= 17, "alarm repeats not capped: %d", na);
    CHECK(nh == 1, "too-hot sent %d times", nh);
    // alarm at pad 3 fires earlier
    policy_init(&p, lvl_pad_top_mm(3), 42, false);
    float ta3; run_bath(&p, 3, 2.0f, 40, 38, &na, &nn, &nh, &ta3);
    CHECK(ta3 > 0 && ta3 < ta, "pad-3 alarm %.0f s should come before pad-6 alarm %.0f s", ta3, ta);
    // low battery once
    policy_init(&p, 59, 42, false);
    policy_in_t in = {.now_s = 0, .temp_c = NAN, .battery_pct = 15}; policy_out_t o;
    CHECK(policy_step(&p, &in, &o) && o.ev == EV_LOW_BATTERY, "low battery");
    in.now_s = 10;
    CHECK(!policy_step(&p, &in, &o), "low battery repeated");
}


static void test_tilt(void)
{
    tilt_t t = {0};
    float up[3] = {0.02f, -0.99f, 0.05f}, side[3] = {0.98f, -0.15f, 0.05f}, moving[3] = {0.5f, -1.6f, 0.2f};
    tilt_learn(&t, up);
    CHECK(t.ref_valid, "reference not learned");
    CHECK(!tilt_update(&t, up, 0), "upright flagged");
    CHECK(!tilt_update(&t, moving, 1), "flagged while moving");
    CHECK(!tilt_update(&t, side, 2), "flagged before the confirm time");
    CHECK(tilt_update(&t, side, 2 + TILT_CONFIRM_S), "tilted 80 deg not flagged");
    CHECK(!tilt_update(&t, side, 60), "flagged twice");
    CHECK(!tilt_update(&t, up, 61) && !tilt_is_tilted(&t), "not re-armed when upright again");
    float a = tilt_angle_deg(up, side);
    printf("  tilt: %.0f deg between upright and on its side\n", a);
}

static void test_policy_ack(void)
{
    policy_t p; int na, nn, nh; float ta;
    policy_init(&p, lvl_pad_top_mm(6), 42, false);
    run_bath(&p, 6, 3.0f, 1000, 38.0f, &na, &nn, &nh, &ta);
    int unacked = na;
    policy_init(&p, lvl_pad_top_mm(6), 42, false);
    p.acked = false;
    // acknowledge right after the first alarm: only that one is sent
    policy_in_t in = {.temp_c = 38, .battery_pct = 80, .wet = true, .rate_ok = true, .rate_mm_min = 3, .eta_s = -1};
    policy_out_t o; int n = 0;
    for (int s = 0; s < 1200; s += 2) {
        in.now_s = s; in.level_mm = fminf(60, s * 3 / 60.0f); in.at_alarm = in.level_mm >= lvl_pad_top_mm(6);
        if (policy_step(&p, &in, &o) && o.ev == EV_ALARM) { n++; policy_ack(&p); }
    }
    CHECK(n == 1 && unacked > 1, "acked: %d alarms (unacked %d)", n, unacked);
}

int main(void)
{
    printf("level\n"); test_level();
    printf("return path\n"); test_return_path();
    printf("fdc1004\n"); test_fdc();
    printf("rate\n"); test_rate();
    printf("policy\n"); test_policy(); test_policy_ack(); test_cool(); test_refill();
    printf("tilt\n"); test_tilt();
    printf("%d/%d checks passed\n", checks - fails, checks);
    return fails ? 1 : 0;
}
