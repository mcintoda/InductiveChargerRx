#include "pattern.h"

#include <math.h>

void pat_rec_init(pat_rec_t *r, const pat_cfg_t *cfg)
{
    *r = (pat_rec_t){ .cfg = *cfg };
}

static bool finish(pat_rec_t *r, pattern_t *out)
{
    if (r->p.n)
        r->p.s[r->p.n - 1].gap_ms = 0;
    if (out)
        *out = r->p;
    bool any = r->p.n > 0;
    r->p.n = 0;
    r->recording = false;
    r->in_sq = false;
    return any;
}

bool pat_rec_update(pat_rec_t *r, bool active, float level, bool reject, uint32_t now, pattern_t *out)
{
    const pat_cfg_t *c = &r->cfg;
    uint8_t lv = (uint8_t)lroundf(fminf(fmaxf(level, 0.0f), 1.0f) * 255.0f);

    if (r->in_sq) {
        if (reject) {
            r->in_sq = false;                 /* not a squeeze: forget it */
            if (r->p.n == 0)
                r->recording = false;
        } else if (active) {
            if (lv > r->peak)
                r->peak = lv;
        } else {
            r->in_sq = false;
            uint32_t on = now - r->sq_start;
            if (on >= c->min_on_ms) {
                if (r->p.n) {
                    uint32_t gap = r->sq_start - r->last_end;
                    r->p.s[r->p.n - 1].gap_ms = (uint16_t)(gap > 65535u ? 65535u : gap);
                }
                r->p.s[r->p.n++] = (pat_sq_t){ .on_ms = (uint16_t)(on > 65535u ? 65535u : on), .level = r->peak };
                r->last_end = now;
                if (r->p.n == PAT_MAX)
                    return finish(r, out);
            } else if (r->p.n == 0) {
                r->recording = false;         /* a twitch on its own is not a pattern */
            }
        }
    } else if (active && !reject) {
        r->in_sq = true;
        r->sq_start = now;
        r->peak = lv;
        if (!r->recording) {
            r->recording = true;
            r->rec_start = now;
            r->p.n = 0;
        }
    }

    if (r->recording && !r->in_sq && r->p.n &&
        (now - r->last_end >= c->end_gap_ms || now - r->rec_start >= c->max_ms))
        return finish(r, out);
    return false;
}

size_t pat_encode(const pattern_t *p, uint8_t id, uint8_t *buf, size_t max)
{
    size_t need = 2 + 4u * p->n;
    if (p->n > PAT_MAX || need > max)
        return 0;
    buf[0] = id;
    buf[1] = p->n;
    for (int i = 0; i < p->n; i++) {
        unsigned on = (p->s[i].on_ms + 5u) / 10u, gap = (p->s[i].gap_ms + 10u) / 20u;
        uint8_t *b = buf + 2 + 4 * i;
        b[0] = (uint8_t)on;
        b[1] = (uint8_t)(on >> 8);
        b[2] = (uint8_t)(gap > 255u ? 255u : gap);
        b[3] = p->s[i].level;
    }
    return need;
}

bool pat_decode(const uint8_t *buf, size_t len, uint8_t *id, pattern_t *p)
{
    if (len < 2 || buf[1] == 0 || buf[1] > PAT_MAX || len != 2u + 4u * buf[1])
        return false;
    *id = buf[0];
    p->n = buf[1];
    for (int i = 0; i < p->n; i++) {
        const uint8_t *b = buf + 2 + 4 * i;
        p->s[i] = (pat_sq_t){ .on_ms = (uint16_t)((b[0] | b[1] << 8) * 10u), .gap_ms = (uint16_t)(b[2] * 20u),
                              .level = b[3] };
    }
    return true;
}

int pat_render(const pattern_t *p, uint32_t tick_ms, uint32_t min_gap_ms, uint8_t *out, int max)
{
    int n = 0;
    uint32_t min_gap = (min_gap_ms + tick_ms - 1) / tick_ms;
    for (int i = 0; i < p->n; i++) {
        uint32_t on = (p->s[i].on_ms + tick_ms / 2) / tick_ms, gap = (p->s[i].gap_ms + tick_ms / 2) / tick_ms;
        if (on < 1)
            on = 1;
        if (i == p->n - 1)
            gap = 5;                          /* a short silence after the last squeeze */
        else if (gap < min_gap)
            gap = min_gap;
        uint8_t lv = p->s[i].level ? p->s[i].level : 1;
        if (n + (int)(on + gap) > max)
            return -1;
        /* the plates need ~0.1 s to come back from a full squeeze: ease off over the last RAMP ticks of it,
         * so the squeeze is felt for as long as it was made (and the pause after it is felt too) */
        const uint32_t RAMP = 4;
        uint32_t ramp = on > 2 * RAMP ? RAMP : on / 2;
        for (uint32_t k = 0; k < on; k++) {
            uint32_t left = on - k;
            uint32_t v = left > ramp ? lv : (lv * (left - 1) + ramp / 2) / ramp;   /* lv ... lv/ramp, 0 */
            out[n++] = (uint8_t)(v ? v : 1);
        }
        for (uint32_t k = 0; k < gap; k++)
            out[n++] = 0;
    }
    return n;
}
