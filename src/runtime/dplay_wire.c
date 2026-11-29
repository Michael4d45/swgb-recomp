/*
 * dplay_wire: portable DirectPlay 4 wire framing, stream reassembly, UDP discovery,
 * port base resolution, and [sync] record stability/comparison helpers.
 */
#include "dplay_wire.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

int dpw_parse_port(const char* s) {
    if (!s || !*s) return 0;
    unsigned long v = 0;
    for (const unsigned char* p = (const unsigned char*)s; *p; p++) {
        if (*p < '0' || *p > '9') return 0;
        v = v * 10u + (unsigned long)(*p - '0');
        if (v > (unsigned long)DPLAY_MAX_PORT_BASE) return 0;
    }
    return v >= 1u ? (int)v : 0;
}

int dpw_resolve_port(int cli_port, const char* env_port) {
    if (cli_port >= 1 && cli_port <= DPLAY_MAX_PORT_BASE) return cli_port;
    int ep = dpw_parse_port(env_port);
    if (ep) return ep;
    return DPLAY_DEFAULT_PORT;
}

int dpw_wlen(const uint16_t* s) {
    if (!s) return 0;
    int n = 0;
    while (s[n]) n++;
    return n;
}

int wb_put(wbuf* w, const void* p, int n) {
    if (!w || n < 0 || (n > 0 && !p)) return 0;
    if (n > 0x7FFFFFFF - w->n) return 0;
    int need = w->n + n;
    if (need > w->cap) {
        int newcap = need > 0x3FFFFFFF ? need : need * 2 + 64;
        uint8_t* nb = (uint8_t*)realloc(w->b, (size_t)newcap);
        if (!nb) return 0;
        w->b = nb;
        w->cap = newcap;
    }
    if (n > 0) memcpy(w->b + w->n, p, (size_t)n);
    w->n += n;
    return 1;
}

int wb_u32(wbuf* w, uint32_t v) {
    return wb_put(w, &v, 4);
}

int wb_str(wbuf* w, const uint16_t* s, int has) {
    uint32_t n = has ? (uint32_t)dpw_wlen(s) : 0xFFFFFFFFu;
    if (!wb_u32(w, n)) return 0;
    if (has && n > 0) return wb_put(w, s, (int)(n * 2));
    return 1;
}

int wb_begin(wbuf* w, int type) {
    if (!w) return 0;
    w->n = 0;
    if (!wb_u32(w, 0)) return 0;
    uint8_t t = (uint8_t)type;
    return wb_put(w, &t, 1);
}

void wb_end(wbuf* w) {
    if (!w || !w->b || w->n < 4) return;
    uint32_t len = (uint32_t)(w->n - 4);
    memcpy(w->b, &len, 4);
}

void wb_free(wbuf* w) {
    if (!w) return;
    free(w->b);
    w->b = NULL;
    w->n = w->cap = 0;
}

void rb_init(rbuf* r, const uint8_t* p, int n) {
    if (!r) return;
    r->p = p;
    r->n = n >= 0 ? n : 0;
    r->bad = n < 0 ? 1 : 0;
}

uint32_t rb_u32(rbuf* r) {
    uint32_t v = 0;
    if (!r || r->bad || r->n < 4) {
        if (r) r->bad = 1;
        return 0;
    }
    memcpy(&v, r->p, 4);
    r->p += 4;
    r->n -= 4;
    return v;
}

void rb_get(rbuf* r, void* out, int n) {
    if (n < 0 || !r || r->bad || r->n < n) {
        if (r) r->bad = 1;
        if (out && n > 0) memset(out, 0, (size_t)n);
        return;
    }
    if (n > 0) {
        memcpy(out, r->p, (size_t)n);
        r->p += n;
        r->n -= n;
    }
}

int rb_str(rbuf* r, uint16_t* out, int cap) {
    if (out && cap > 0) out[0] = 0;
    uint32_t n = rb_u32(r);
    if (!r || r->bad || n == 0xFFFFFFFFu) return 0;
    /* Compare in code units before multiplying by 2 so large wire lengths cannot wrap signed int. */
    if (n > (uint32_t)(r->n / 2)) {
        r->bad = 1;
        return 0;
    }
    if (out && cap > 0) {
        int k = (int)n < cap - 1 ? (int)n : cap - 1;
        if (k > 0) memcpy(out, r->p, (size_t)k * 2);
        out[k] = 0;
    }
    r->p += (size_t)n * 2;
    r->n -= (int)(n * 2);
    return 1;
}

uint8_t* dpw_rx_reserve(dpw_rx* rx, int want) {
    if (!rx || want <= 0) return NULL;
    if (rx->off > 0 && rx->cap - rx->n < want) dpw_rx_compact(rx);
    if (want > 0x7FFFFFFF - rx->n) return NULL;
    if (rx->cap - rx->n < want) {
        int mincap = rx->n + want;
        int doubled = rx->cap <= (0x7FFFFFFF - want) / 2 ? rx->cap * 2 + want : mincap;
        int newcap = doubled > mincap ? doubled : mincap;
        uint8_t* nb = (uint8_t*)realloc(rx->b, (size_t)newcap);
        if (!nb) return NULL;
        rx->b = nb;
        rx->cap = newcap;
    }
    return rx->b + rx->n;
}

int dpw_rx_append(dpw_rx* rx, const uint8_t* data, int n) {
    if (!rx || n < 0 || (n > 0 && !data)) return 0;
    if (n == 0) return 1;
    uint8_t* dst = dpw_rx_reserve(rx, n);
    if (!dst) return 0;
    memcpy(dst, data, (size_t)n);
    rx->n += n;
    return 1;
}

int dpw_rx_next(dpw_rx* rx, int* type_out, rbuf* payload_out, uint32_t* bad_len_out) {
    if (!rx || !type_out || !payload_out) return -1;
    int avail = rx->n - rx->off;
    if (avail < 4) return 0;
    uint32_t len = 0;
    memcpy(&len, rx->b + rx->off, 4);
    if (len < 1u || len > DPLAY_MAX_FRAME) {
        if (bad_len_out) *bad_len_out = len;
        return -1;
    }
    if ((uint32_t)avail < 4u + len) return 0;
    *type_out = rx->b[rx->off + 4];
    rb_init(payload_out, rx->b + rx->off + 5, (int)(len - 1u));
    rx->off += 4 + (int)len;
    return 1;
}

void dpw_rx_compact(dpw_rx* rx) {
    if (!rx) return;
    if (rx->off > 0) {
        int rem = rx->n - rx->off;
        if (rem > 0) memmove(rx->b, rx->b + rx->off, (size_t)rem);
        rx->n = rem > 0 ? rem : 0;
        rx->off = 0;
    }
}

void dpw_rx_free(dpw_rx* rx) {
    if (!rx) return;
    free(rx->b);
    rx->b = NULL;
    rx->n = rx->cap = rx->off = 0;
}

void dpw_probe_build(uint8_t out[DPLAY_PROBE_BYTES], const void* app_guid16) {
    memcpy(out, DPLAY_PROBE_MAGIC, 8);
    if (app_guid16) memcpy(out + 8, app_guid16, 16);
    else memset(out + 8, 0, 16);
}

int dpw_probe_parse(const uint8_t* buf, int len, void* app_guid16) {
    if (!buf || len < DPLAY_PROBE_BYTES || memcmp(buf, DPLAY_PROBE_MAGIC, 8) != 0) return 0;
    if (app_guid16) memcpy(app_guid16, buf + 8, 16);
    return 1;
}

int dpw_probe_matches(const void* probe_guid16, const void* host_guid16) {
    static const uint8_t zero[16] = { 0 };
    if (!probe_guid16 || !host_guid16) return 0;
    return memcmp(probe_guid16, zero, 16) == 0 || memcmp(probe_guid16, host_guid16, 16) == 0;
}

int dpw_reply_build(wbuf* w, uint32_t tcp_port, const void* sd, int sd_bytes, const uint16_t* name) {
    if (!w || !sd || sd_bytes <= 0) return 0;
    w->n = 0;
    return wb_put(w, DPLAY_REPLY_MAGIC, 8) &&
           wb_u32(w, tcp_port) &&
           wb_put(w, sd, sd_bytes) &&
           wb_str(w, name, 1);
}

int dpw_reply_parse(const uint8_t* buf, int len, uint32_t* tcp_port_out,
                    void* sd_out, int sd_bytes, uint16_t* name_out, int name_cap) {
    if (!buf || len < 12 || memcmp(buf, DPLAY_REPLY_MAGIC, 8) != 0) return 0;
    rbuf r;
    rb_init(&r, buf + 8, len - 8);
    uint32_t port = rb_u32(&r);
    rb_get(&r, sd_out, sd_bytes);
    rb_str(&r, name_out, name_cap);
    if (r.bad) return 0;
    if (tcp_port_out) *tcp_port_out = port;
    return 1;
}

void dpw_sync_reset(dpw_sync* st) {
    if (!st) return;
    memset(st, 0, sizeof *st);
}

int dpw_sync_step(dpw_sync* st, int slot, const uint32_t cur[DPLAY_SYNC_WORDS]) {
    if (!st || !cur || slot < 0 || slot >= DPLAY_SYNC_SLOTS) return 0;
    size_t row_bytes = sizeof(uint32_t) * DPLAY_SYNC_WORDS;
    uint32_t any = 0;
    for (int k = 0; k < DPLAY_SYNC_WORDS; k++) any |= cur[k];
    int emit = any &&
               memcmp(cur, st->prev[slot], row_bytes) == 0 &&
               memcmp(cur, st->logged[slot], row_bytes) != 0;
    if (emit) {
        memcpy(st->logged[slot], cur, row_bytes);
        st->lines++;
    }
    memcpy(st->prev[slot], cur, row_bytes);
    return emit;
}

int dpw_sync_format(int slot, const uint32_t rec[DPLAY_SYNC_WORDS], char* out, size_t cap) {
    if (!rec || !out || cap == 0) return 0;
    return snprintf(out, cap,
                    "[sync] %2d: %08X %08X %08X %08X %08X %08X %08X %08X %08X",
                    slot, rec[0], rec[1], rec[2], rec[3], rec[4], rec[5], rec[6], rec[7], rec[8]);
}

int dpw_sync_first_diff(const uint32_t a[DPLAY_SYNC_WORDS], const uint32_t b[DPLAY_SYNC_WORDS], int same_player) {
    if (!a || !b) return 0;
    int start = same_player ? 0 : 1;
    for (int k = start; k < DPLAY_SYNC_WORDS; k++) {
        if (a[k] != b[k]) return k;
    }
    return -1;
}

int dpw_sync_equal(const uint32_t a[DPLAY_SYNC_WORDS], const uint32_t b[DPLAY_SYNC_WORDS], int same_player) {
    return dpw_sync_first_diff(a, b, same_player) < 0;
}

int dpw_found_should_update_addr(uint32_t prev_port, uint32_t new_port,
                                 uint32_t prev_seen_ms, uint32_t now_ms,
                                 uint32_t stale_ms) {
    if (prev_port != new_port) return 1;
    if (stale_ms == 0) stale_ms = DPLAY_FOUND_STALE_MS;
    return (uint32_t)(now_ms - prev_seen_ms) >= stale_ms;
}
