/* Host tests for the pure modules: make -C test */
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "bmp280_comp.h"
#include "grip.h"
#include "pattern.h"
#include "proto.h"
#include "shaper.h"
#include "turn.h"

static int fails;
#define CHECK(c)                                                       \
    do {                                                               \
        if (!(c)) {                                                    \
            printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c);        \
            fails++;                                                   \
        }                                                              \
    } while (0)
#define NEAR(a, b, tol) CHECK(fabsf((float)(a) - (float)(b)) <= (tol))

static const float DT = 0.02f; /* 50 Hz */
static const float P0 = 101325.0f;

/* Run n samples at pressure p; return the last level. */
static float run(grip_t *g, float p, int n, bool masked)
{
    float l = 0;
    for (int i = 0; i < n; i++)
        l = grip_update(g, p, DT, masked);
    return l;
}

static void test_grip(void)
{
    grip_cfg_t c = grip_default_cfg();
    grip_t g;
    grip_init(&g, &c);

    CHECK(run(&g, P0, 100, false) == 0.0f);
    NEAR(g.baseline, P0, 0.1f);

    /* A small noise-level bump is not a squeeze. */
    CHECK(run(&g, P0 + 60, 5, false) == 0.0f);
    CHECK(!g.active);
    run(&g, P0, 200, false);

    /* A 2 kPa squeeze: active, level rises to 1 as it becomes full scale. */
    float l = run(&g, P0 + 2000, 10, false);
    CHECK(g.active);
    NEAR(l, 1.0f, 1e-4f);
    NEAR(g.range, 2000, 1);
    /* Half that, soon after: about half scale. */
    l = run(&g, P0 + 1000, 5, false);
    CHECK(l > 0.4f && l < 0.55f);
    /* Release ends it. */
    l = run(&g, P0, 2, false);
    CHECK(l == 0.0f && !g.active);

    /* Full scale relaxes toward min_range with a 30 s time constant, so a later soft squeeze
     * by a smaller hand gets bigger. */
    run(&g, P0, 50 * 300, false); /* 10 time constants */
    NEAR(g.range, c.min_range_pa, 5);
    l = run(&g, P0 + 800, 5, false);
    NEAR(l, 1.0f, 1e-3f);
    run(&g, P0, 50, false);

    /* Slow warming (+300 Pa over 60 s) never becomes a squeeze. */
    bool ever = false;
    for (int i = 0; i < 50 * 60; i++) {
        grip_update(&g, P0 + 300.0f * i / (50 * 60), DT, false);
        ever |= g.active;
    }
    CHECK(!ever);
    NEAR(g.baseline, P0 + 300, 30);

    /* A step that stays (e.g. clamped in a drawer) re-zeroes after max_squeeze_s. */
    float pb = g.baseline;
    run(&g, pb + 1500, (int)(c.max_squeeze_s / DT) + 5, false);
    CHECK(!g.active);
    NEAR(g.baseline, pb + 1500, 1);

    /* Masked: no output and the baseline is frozen even under big changes. */
    pb = g.baseline;
    CHECK(run(&g, pb + 3000, 100, true) == 0.0f);
    NEAR(g.baseline, pb, 0.01f);
    /* Unmasked with the hand still squeezing: that counts immediately. */
    CHECK(run(&g, pb + 3000, 1, false) > 0.0f);

    /* Picked up: a weak rise that stays (grip force, not a squeeze) is re-zeroed after 3 s. */
    grip_init(&g, &c);
    run(&g, P0, 50, false);
    run(&g, P0 + 3000, 10, false);        /* a firm squeeze first: full scale 3 kPa */
    run(&g, P0, 50, false);
    run(&g, P0 + 400, 50 * 2, false);      /* level ~0.11 */
    CHECK(g.active);
    run(&g, P0 + 400, 50 * 2, false);
    CHECK(!g.active);
    NEAR(g.baseline, P0 + 400, 1);

    /* Frozen (own plates moving, compensated): the baseline holds, a squeeze is still seen. */
    grip_init(&g, &c);
    run(&g, P0, 50, false);
    g.freeze = true;
    run(&g, P0 - 300, 50, false);          /* compensation overshoot below the baseline */
    NEAR(g.baseline, P0, 0.01f);
    CHECK(run(&g, P0 + 600, 3, false) > 0.0f);
    g.freeze = false;
}

static shaper_cfg_t shaper_cfg(void)
{
    return (shaper_cfg_t){ .rest_deg = 45, .full_deg = 135, .slew_dps = 600, .max_hold_s = 4, .hold_level = 0.4f,
                           .on_level = 0.03f, .cam_a_mm = 8, .cam_b_mm = 5 };
}

static void test_shaper(void)
{
    /* Cam inverse: endpoints, monotonic, and the forward lift matches. */
    NEAR(shaper_cam_inverse(0, 8, 5), 0, 1e-6f);
    NEAR(shaper_cam_inverse(1, 8, 5), 1, 1e-5f);
    float prev = -1;
    for (int i = 0; i <= 100; i++) {
        float x = i / 100.0f, f = shaper_cam_inverse(x, 8, 5);
        CHECK(f > prev);
        prev = f;
        float t = f * (float)M_PI_2;
        float h = sqrtf(25 * cosf(t) * cosf(t) + 64 * sinf(t) * sinf(t));
        NEAR((h - 5) / 3, x, 1e-4f);
    }
    NEAR(shaper_cam_inverse(0.3f, 0, 0), 0.3f, 1e-6f); /* off */

    shaper_cfg_t c = shaper_cfg();
    shaper_t s;
    shaper_init(&s, &c);
    CHECK(!shaper_busy(&s));

    /* Slew: one 20 ms tick moves at most 12 deg. */
    float a = shaper_update(&s, 1.0f, DT);
    NEAR(a, 57, 0.01f);
    CHECK(shaper_busy(&s));
    for (int i = 0; i < 20; i++)
        a = shaper_update(&s, 1.0f, DT);
    NEAR(a, 135, 0.01f);

    NEAR(shaper_lift_mm(&s), 3.0f, 0.01f);
    /* Hold limit: after 4 s it eases to 40 % over 1 s (a long hug is not dropped)... */
    for (int i = 0; i < (int)(5.5f / DT); i++)
        a = shaper_update(&s, 1.0f, DT);
    NEAR(shaper_lift_mm(&s), 0.4f * 3.0f, 0.05f);
    /* ...lets go at 12 s... */
    for (int i = 0; i < (int)(7.0f / DT); i++)
        a = shaper_update(&s, 1.0f, DT);
    NEAR(a, 45, 0.01f);
    NEAR(shaper_lift_mm(&s), 0.0f, 1e-4f);
    /* ...and works again after a release. */
    shaper_update(&s, 0.0f, DT);
    for (int i = 0; i < 20; i++)
        a = shaper_update(&s, 1.0f, DT);
    NEAR(a, 135, 0.01f);

    /* Below on_level is rest. */
    for (int i = 0; i < 20; i++)
        a = shaper_update(&s, 0.02f, DT);
    NEAR(a, 45, 0.01f);
    CHECK(!shaper_busy(&s));

    /* A gentler unit (child's) and a reversed servo both stay in range. */
    c.full_deg = 45 - 65;
    shaper_init(&s, &c);
    for (int i = 0; i < 30; i++)
        a = shaper_update(&s, 1.0f, DT);
    NEAR(a, -20, 0.01f);
    NEAR(shaper_lift_mm(&s), sqrtf(25 * cosf(1.1345f) * cosf(1.1345f) + 64 * sinf(1.1345f) * sinf(1.1345f)) - 5, 0.02f);
}

static void test_turn(void)
{
    turn_t t;
    turn_init(&t, 150);
    uint32_t now = 1000;
    turn_out_t o = turn_update(&t, false, false, false, now);
    CHECK(!o.send && !o.play && !o.mask);

    /* Local squeeze: TALK, ignoring the partner. */
    o = turn_update(&t, true, false, false, now += 20);
    CHECK(o.send && !o.play);
    o = turn_update(&t, true, true, false, now += 20);
    CHECK(o.send && !o.play);
    /* Let go: keeps sending (zeros) for the 150 ms tail, then IDLE. */
    o = turn_update(&t, false, false, false, now += 20);
    CHECK(o.send);
    o = turn_update(&t, false, false, false, now += 140);
    CHECK(o.send);
    o = turn_update(&t, false, false, false, now += 20);
    CHECK(!o.send && t.st == TURN_IDLE);

    /* Partner squeezes: LISTEN, mask the local pressure. */
    o = turn_update(&t, false, true, false, now += 20);
    CHECK(o.play && o.mask && !o.send);
    /* Local "squeeze" while listening is the plates pushing: stays LISTEN. */
    o = turn_update(&t, true, true, true, now += 20);
    CHECK(o.play && !o.send);
    /* Partner lets go but the plates are still returning: still LISTEN. */
    o = turn_update(&t, false, false, true, now += 200);
    CHECK(o.play);
    /* Plates at rest: tail, then IDLE. */
    o = turn_update(&t, false, false, false, now += 20);
    CHECK(o.play);
    o = turn_update(&t, false, false, false, now += 160);
    CHECK(t.st == TURN_IDLE && !o.mask);

    /* Tie: local wins. */
    o = turn_update(&t, true, true, false, now += 20);
    CHECK(o.send && !o.play);

    /* Clock wrap. */
    turn_init(&t, 150);
    now = 0xFFFFFFF0u;
    turn_update(&t, true, false, false, now);
    turn_update(&t, false, false, false, now += 10);
    o = turn_update(&t, false, false, false, now += 100);
    CHECK(o.send);
    o = turn_update(&t, false, false, false, now += 60);
    CHECK(!o.send);
}

static void test_proto(void)
{
    uint32_t id = sq_pair_id("our-secret");
    CHECK(id == sq_pair_id("our-secret"));
    CHECK(id != sq_pair_id("our-secreT"));
    CHECK(sq_pair_id("") == 2166136261u);
    CHECK(sq_pair_id("a") == 0xe40c292cu); /* FNV-1a reference value */

    uint8_t b[SQ_PKT_MAX];
    sq_msg_t m = { .type = SQ_LEVEL, .seq = 0xBEEF, .level = 200, .flags = SQ_FLAG_CHARGING }, r;
    CHECK(sq_pack(b, id, &m) == SQ_PKT_LEN);
    CHECK(sq_unpack(b, SQ_PKT_LEN, id, &r));
    CHECK(r.type == SQ_LEVEL && r.seq == 0xBEEF && r.level == 200 && r.flags == SQ_FLAG_CHARGING);

    CHECK(!sq_unpack(b, SQ_PKT_LEN, id + 1, &r)); /* another pair */
    CHECK(!sq_unpack(b, SQ_PKT_LEN - 1, id, &r)); /* short */
    CHECK(!sq_unpack(b, SQ_PKT_LEN + 4, id, &r)); /* a LEVEL frame never carries a payload */
    uint8_t x[SQ_PKT_LEN];
    memcpy(x, b, sizeof x);
    x[0] = 'X';
    CHECK(!sq_unpack(x, sizeof x, id, &r));
    memcpy(x, b, sizeof x);
    x[2] = 2;
    CHECK(!sq_unpack(x, sizeof x, id, &r)); /* future version */
    memcpy(x, b, sizeof x);
    x[3] = 0;
    CHECK(!sq_unpack(x, sizeof x, id, &r));
    x[3] = 6;
    CHECK(!sq_unpack(x, sizeof x, id, &r)); /* PATTERN without its payload */
    x[3] = 7;
    CHECK(!sq_unpack(x, sizeof x, id, &r)); /* unknown type */

    /* a PATTERN frame round trip */
    sq_msg_t pm = { .type = SQ_PATTERN, .seq = 7, .len = 6, .data = { 9, 1, 50, 0, 10, 200 } };
    size_t pn = sq_pack(b, id, &pm);
    CHECK(pn == SQ_PKT_LEN + 6);
    CHECK(sq_unpack(b, pn, id, &r) && r.type == SQ_PATTERN && r.len == 6 && r.data[0] == 9 && r.data[5] == 200);

    CHECK(sq_seq_accept(11, 10));
    CHECK(!sq_seq_accept(10, 10)); /* duplicate */
    CHECK(!sq_seq_accept(9, 10));  /* late */
    CHECK(sq_seq_accept(2, 0xFFFE)); /* wrap */
    CHECK(sq_seq_accept(5, 5000));   /* partner restarted */
}

/* Bosch BMP280 datasheet section 3.12 worked example: 25.08 degC, 100653.27 Pa (double). */
static void test_bmp280(void)
{
    const uint8_t raw[24] = { 0x70, 0x6B, 0x43, 0x67, 0x18, 0xFC, 0x7D, 0x8E, 0x43, 0xD6, 0xD0, 0x0B, 0x27, 0x0B,
                              0x8C, 0x00, 0xF9, 0xFF, 0x8C, 0x3C, 0xF8, 0xC6, 0x70, 0x17 };
    bmp280_calib_t c;
    bmp280_parse_calib(raw, &c);
    CHECK(c.t1 == 27504 && c.t2 == 26435 && c.t3 == -1000 && c.p1 == 36477 && c.p2 == -10685 && c.p3 == 3024 &&
          c.p4 == 2855 && c.p5 == 140 && c.p6 == -7 && c.p7 == 15500 && c.p8 == -14600 && c.p9 == 6000);
    double t;
    double p = bmp280_compensate(&c, 415148, 519888, &t);
    NEAR(t, 25.08, 0.01);
    NEAR(p, 100653.27, 0.05);
}

/* feed the recogniser a squeeze plan: {start_ms, dur_ms} at 20 ms ticks, level 0.8 */
static int run_plan(pat_rec_t *r, const int (*plan)[2], int n, int until_ms, pattern_t *out, int *done_at)
{
    int got = 0;
    for (int t = 0; t <= until_ms; t += 20) {
        bool on = false;
        for (int i = 0; i < n; i++)
            on |= t >= plan[i][0] && t < plan[i][0] + plan[i][1];
        if (pat_rec_update(r, on, 0.8f, false, (uint32_t)t, out)) {
            got++;
            *done_at = t;
        }
    }
    return got;
}

static void test_pattern(void)
{
    pat_cfg_t cfg = { .end_gap_ms = 1200, .min_on_ms = 60, .max_ms = 15000 };
    pat_rec_t r;
    pattern_t p;
    int at = 0;

    /* short, short, long: one pattern, sent 1.2 s after the last squeeze ends */
    static const int ssl[][2] = { { 1000, 300 }, { 1600, 300 }, { 2200, 800 } };
    pat_rec_init(&r, &cfg);
    CHECK(run_plan(&r, ssl, 3, 6000, &p, &at) == 1);
    CHECK(p.n == 3 && at == 3000 + 1200);
    CHECK(p.s[0].on_ms == 300 && p.s[0].gap_ms == 300 && p.s[2].on_ms == 800 && p.s[2].gap_ms == 0);
    CHECK(p.s[1].level == 204);

    /* a pause shorter than end_gap keeps the pattern together; a longer one splits it */
    static const int two[][2] = { { 0, 200 }, { 1300, 200 }, { 4000, 200 } };
    pat_rec_init(&r, &cfg);
    CHECK(run_plan(&r, two, 3, 8000, &p, &at) == 2);
    CHECK(p.n == 1 && at == 4200 + 1200);

    /* a 40 ms twitch is not a squeeze, and on its own not a pattern */
    static const int tw[][2] = { { 0, 40 } };
    pat_rec_init(&r, &cfg);
    CHECK(run_plan(&r, tw, 1, 3000, &p, &at) == 0 && !r.recording);

    /* a rejected squeeze (a pickup) is dropped, the rest of the pattern stays */
    pat_rec_init(&r, &cfg);
    pattern_t q;
    bool done = false;
    for (int t = 0; t <= 5000 && !done; t += 20) {
        bool on = (t >= 0 && t < 300) || (t >= 600 && t < 2000);
        bool reject = t == 2000;   /* the second one ends as "not real" */
        done = pat_rec_update(&r, on, 0.5f, reject, (uint32_t)t, &q);
    }
    CHECK(done && q.n == 1 && q.s[0].on_ms == 300);

    /* encode / decode / render */
    uint8_t buf[SQ_MAX_DATA], id;
    size_t n = pat_encode(&q, 42, buf, sizeof buf);
    pattern_t d;
    CHECK(n == 6 && pat_decode(buf, n, &id, &d) && id == 42 && d.n == 1);
    pattern_t full = { .n = PAT_MAX };
    for (int i = 0; i < PAT_MAX; i++)
        full.s[i] = (pat_sq_t){ .on_ms = 250, .gap_ms = 40, .level = 128 };
    n = pat_encode(&full, 1, buf, sizeof buf);
    CHECK(n == 2 + 4 * PAT_MAX && n <= SQ_MAX_DATA);
    CHECK(pat_decode(buf, n, &id, &d) && d.n == PAT_MAX && d.s[3].on_ms == 250 && d.s[3].gap_ms == 40);
    CHECK(!pat_decode(buf, n - 1, &id, &d));
    uint8_t fr[2000];
    pattern_t two_sq = { .n = 2, .s = { { 200, 40, 255 }, { 100, 0, 100 } } };
    int nf = pat_render(&two_sq, 20, 120, fr, sizeof fr);
    CHECK(nf == 10 + 6 + 5 + 5);   /* 200 ms on, the 40 ms pause stretched to 120 ms, 100 ms on, tail */
    CHECK(fr[0] == 255 && fr[5] == 255 && fr[6] < 255 && fr[9] > 0 && fr[9] < 100 && fr[10] == 0 && fr[15] == 0 && fr[16] == 100 && fr[25] == 0);
    CHECK(pat_render(&two_sq, 20, 120, fr, 10) == -1);
}

int main(void)
{
    test_bmp280();
    test_grip();
    test_shaper();
    test_turn();
    test_proto();
    test_pattern();
    if (fails) {
        printf("%d check(s) failed\n", fails);
        return 1;
    }
    printf("all tests passed\n");
    return 0;
}
