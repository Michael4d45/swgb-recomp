/* dplay_wire: pure wire framing, UDP discovery, port parsing, and sync-record helpers for dplay.c. */
#ifndef SWGB_DPLAY_WIRE_H
#define SWGB_DPLAY_WIRE_H

#include <stddef.h>
#include <stdint.h>

#define DPLAY_DEFAULT_PORT  2300
#define DPLAY_PORT_SPAN     4
#define DPLAY_MAX_PORT_BASE (65535 - (DPLAY_PORT_SPAN - 1))
#define DPLAY_MAX_FRAME     (16u << 20)

#define DPLAY_PROBE_MAGIC    "SWGBDPE1"
#define DPLAY_REPLY_MAGIC    "SWGBDPS1"
#define DPLAY_PROBE_BYTES    24
#define DPLAY_FOUND_STALE_MS 2500u

#define DPLAY_SYNC_SLOTS    54
#define DPLAY_SYNC_WORDS    9

enum {
    T_HELLO = 1,
    T_WELCOME,
    T_CREATE,
    T_CREATED,
    T_PADD,
    T_PDEL,
    T_DATA,
    T_SDESC,
    T_PING,
    T_DESTROY,
    T_PEERS,
    T_REJOIN
};

typedef struct {
    uint8_t* b;
    int n;
    int cap;
} wbuf;

typedef struct {
    const uint8_t* p;
    int n;
    int bad;
} rbuf;

typedef struct {
    uint8_t* b;
    int n;
    int cap;
    int off;
} dpw_rx;

typedef struct {
    uint32_t prev[DPLAY_SYNC_SLOTS][DPLAY_SYNC_WORDS];
    uint32_t logged[DPLAY_SYNC_SLOTS][DPLAY_SYNC_WORDS];
    int64_t lines;
} dpw_sync;

int dpw_parse_port(const char* s);
int dpw_resolve_port(int cli_port, const char* env_port);

int dpw_wlen(const uint16_t* s);

int  wb_put(wbuf* w, const void* p, int n);
int  wb_u32(wbuf* w, uint32_t v);
int  wb_str(wbuf* w, const uint16_t* s, int has);
int  wb_begin(wbuf* w, int type);
void wb_end(wbuf* w);
void wb_free(wbuf* w);

void     rb_init(rbuf* r, const uint8_t* p, int n);
uint32_t rb_u32(rbuf* r);
void     rb_get(rbuf* r, void* out, int n);
int      rb_str(rbuf* r, uint16_t* out, int cap);

uint8_t* dpw_rx_reserve(dpw_rx* rx, int want);
int      dpw_rx_append(dpw_rx* rx, const uint8_t* data, int n);
int      dpw_rx_next(dpw_rx* rx, int* type_out, rbuf* payload_out, uint32_t* bad_len_out);
void     dpw_rx_compact(dpw_rx* rx);
void     dpw_rx_free(dpw_rx* rx);

void dpw_probe_build(uint8_t out[DPLAY_PROBE_BYTES], const void* app_guid16);
int  dpw_probe_parse(const uint8_t* buf, int len, void* app_guid16);
int  dpw_probe_matches(const void* probe_guid16, const void* host_guid16);
int  dpw_reply_build(wbuf* w, uint32_t tcp_port, const void* sd, int sd_bytes, const uint16_t* name);
int  dpw_reply_parse(const uint8_t* buf, int len, uint32_t* tcp_port_out,
                     void* sd_out, int sd_bytes, uint16_t* name_out, int name_cap);
int  dpw_found_should_update_addr(uint32_t prev_port, uint32_t new_port,
                                  uint32_t prev_seen_ms, uint32_t now_ms,
                                  uint32_t stale_ms);

void dpw_sync_reset(dpw_sync* st);
int  dpw_sync_step(dpw_sync* st, int slot, const uint32_t cur[DPLAY_SYNC_WORDS]);
int  dpw_sync_format(int slot, const uint32_t rec[DPLAY_SYNC_WORDS], char* out, size_t cap);
int  dpw_sync_equal(const uint32_t a[DPLAY_SYNC_WORDS], const uint32_t b[DPLAY_SYNC_WORDS], int same_player);
int  dpw_sync_first_diff(const uint32_t a[DPLAY_SYNC_WORDS], const uint32_t b[DPLAY_SYNC_WORDS], int same_player);

#endif
