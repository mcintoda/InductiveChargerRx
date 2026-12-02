/* pattern: recognise a whole sequence of squeezes before it is sent (pattern mode).
 *
 * Live mode streams the squeeze level 50 times a second as it happens. Pattern mode
 * waits instead: it collects the squeezes (how long each one lasts, how strong it is,
 * and the pause after it) and decides the pattern is finished when the holder stops
 * for end_gap_ms. The whole pattern then goes over in one frame, and the partner plays
 * it back with the same rhythm. So the partner always feels a complete pattern, and a
 * pause in the middle of one never splits it.
 *
 *   squeeze   squeeze        squeeze                      (end_gap_ms of nothing)
 *   ‾‾‾‾‾|___|‾‾‾‾‾|________|‾‾‾‾‾‾‾‾‾‾|______________________________  -> pattern of 3
 *
 * A squeeze shorter than min_on_ms is a twitch, and a squeeze the caller rejects (a
 * pickup, or a weak grip held too long: see main.c) is dropped. A pattern ends early
 * at PAT_MAX squeezes or max_ms.
 *
 * Pure C, host-tested.
 */
#pragma once
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define PAT_MAX 16

typedef struct {
    uint16_t on_ms;  /* how long the squeeze lasted */
    uint16_t gap_ms; /* pause before the next squeeze (0 after the last) */
    uint8_t level;   /* strongest level during it, 0..255 */
} pat_sq_t;

typedef struct {
    uint8_t n;
    pat_sq_t s[PAT_MAX];
} pattern_t;

typedef struct {
    uint32_t end_gap_ms; /* this long with no squeeze ends the pattern */
    uint32_t min_on_ms;  /* shorter squeezes are twitches */
    uint32_t max_ms;     /* a pattern ends after this long anyway */
} pat_cfg_t;

typedef struct {
    pat_cfg_t cfg;
    pattern_t p;
    bool recording; /* a pattern has started */
    bool in_sq;     /* a squeeze is in progress */
    uint32_t rec_start, sq_start, last_end;
    uint8_t peak;
} pat_rec_t;

void pat_rec_init(pat_rec_t *r, const pat_cfg_t *cfg);

/* One sample. active = the holder is squeezing, level = how hard (0..1).
 * reject = the squeeze in progress (or ending now) is not a real one: drop it.
 * Returns true when a pattern is finished, and copies it to *out. */
bool pat_rec_update(pat_rec_t *r, bool active, float level, bool reject, uint32_t now_ms, pattern_t *out);

/* Over the radio: id (to drop repeats), count, then 4 bytes per squeeze
 * (on in 10 ms units, 16 bit; pause in 20 ms units; level). Returns the length, 0 if too small. */
size_t pat_encode(const pattern_t *p, uint8_t id, uint8_t *buf, size_t max);
bool pat_decode(const uint8_t *buf, size_t len, uint8_t *id, pattern_t *p);

/* The pattern as level frames, one per tick_ms, for the playback queue. Every pause lasts at
 * least min_gap_ms (so two squeezes are felt as two), each squeeze eases off over its last 80 ms (the
 * plates' return time), and a short silence follows the last squeeze.
 * Returns the number of frames, or -1 if it does not fit in max. */
int pat_render(const pattern_t *p, uint32_t tick_ms, uint32_t min_gap_ms, uint8_t *out, int max);
