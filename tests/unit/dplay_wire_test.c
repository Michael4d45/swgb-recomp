/* Unit tests for src/runtime/dplay_wire.c:
 *
 *   wbuf/rbuf       wire framing, UTF-16 strings, truncation, and overflow safety
 *   dpw_rx          TCP stream fragmentation (1-byte, split header, multi-frame,
 *                   compaction, 128 KiB payload, 0-payload PING, malformed lengths)
 *   discovery       UDP probe / reply building, parsing, and GUID matching
 *   dpw_sync        [sync] record stability, formatting, and cross/within-log compare
 *   ports           dpw_parse_port / dpw_resolve_port (CLI > SWGB_PORT_BASE > 2300)
 *
 *   ctest --test-dir <build> --output-on-failure -R dplay_wire
 */
#include "dplay_wire.h"

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static void test_wbuf_rbuf(void) {
    wbuf w = { 0 };
    const uint16_t s1[] = { 'G', 'a', 'l', 'a', 'x', 'y', 0 };
    const uint16_t s_empty[] = { 0 };
    const uint8_t raw[5] = { 10, 20, 30, 40, 50 };

    CHECK(wb_begin(&w, T_CREATE), "wb_begin");
    CHECK(wb_u32(&w, 0x12345678u), "wb_u32");
    CHECK(wb_str(&w, s1, 1), "wb_str present");
    CHECK(wb_str(&w, s_empty, 1), "wb_str empty");
    CHECK(wb_str(&w, s1, 0), "wb_str absent");
    CHECK(wb_put(&w, raw, sizeof raw), "wb_put raw");
    wb_end(&w);

    uint32_t frame_len = 0;
    memcpy(&frame_len, w.b, 4);
    CHECK((int)frame_len == w.n - 4, "frame length %u vs %d", (unsigned)frame_len, w.n - 4);
    CHECK(w.b[4] == T_CREATE, "frame type %u", (unsigned)w.b[4]);

    rbuf r;
    rb_init(&r, w.b + 5, (int)frame_len - 1);
    CHECK(rb_u32(&r) == 0x12345678u, "rb_u32");

    uint16_t out1[16];
    CHECK(rb_str(&r, out1, 16) == 1 && memcmp(out1, s1, sizeof s1) == 0, "rb_str s1");
    uint16_t out_empty[4];
    CHECK(rb_str(&r, out_empty, 4) == 1 && out_empty[0] == 0, "rb_str empty");
    uint16_t out_abs[4] = { 'X', 0 };
    CHECK(rb_str(&r, out_abs, 4) == 0 && out_abs[0] == 0, "rb_str absent clears buffer");
    uint8_t got[5] = { 0 };
    rb_get(&r, got, sizeof got);
    CHECK(!r.bad && r.n == 0 && memcmp(got, raw, sizeof raw) == 0, "rb_get raw (bad=%d rem=%d)", r.bad, r.n);

    /* Truncation when cap is smaller than string length still consumes the wire bytes cleanly. */
    w.n = 0;
    CHECK(wb_begin(&w, T_DATA) && wb_str(&w, s1, 1) && wb_u32(&w, 0xCAFEBABEu), "wb truncation frame");
    wb_end(&w);
    memcpy(&frame_len, w.b, 4);
    rb_init(&r, w.b + 5, (int)frame_len - 1);
    uint16_t tiny[4];
    CHECK(rb_str(&r, tiny, 4) == 1, "rb_str tiny");
    CHECK(tiny[0] == 'G' && tiny[1] == 'a' && tiny[2] == 'l' && tiny[3] == 0, "tiny string clamped");
    CHECK(rb_u32(&r) == 0xCAFEBABEu && !r.bad && r.n == 0, "trailing u32 intact after clamp");

    wb_free(&w);
}

static void test_rbuf_errors(void) {
    /* Overflow attack: n = 0x80000001u would become 2 in signed (int)n * 2 without safe division. */
    uint8_t mal[8] = { 0x01, 0x00, 0x00, 0x80, 0x41, 0x00, 0x42, 0x00 };
    rbuf r;
    rb_init(&r, mal, sizeof mal);
    uint16_t out[8] = { 'Z', 0 };
    CHECK(rb_str(&r, out, 8) == 0 && r.bad && out[0] == 0, "overflow string length rejected");

    /* Truncated u32 and truncated rb_get. */
    uint8_t short_u32[3] = { 1, 2, 3 };
    rb_init(&r, short_u32, sizeof short_u32);
    CHECK(rb_u32(&r) == 0 && r.bad, "short u32 marks bad");

    uint8_t small[4] = { 1, 2, 3, 4 };
    uint8_t out_b[8];
    memset(out_b, 0xAA, sizeof out_b);
    rb_init(&r, small, sizeof small);
    rb_get(&r, out_b, 8);
    CHECK(r.bad, "short rb_get marks bad");
    int all_zero = 1;
    for (int i = 0; i < 8; i++) if (out_b[i] != 0) all_zero = 0;
    CHECK(all_zero, "short rb_get zeroes output");

    /* Negative rb_get length rejected safely. */
    rb_init(&r, small, sizeof small);
    rb_get(&r, out_b, -1);
    CHECK(r.bad, "negative rb_get rejected");
}

static void build_test_frame(wbuf* w, int type, uint32_t tag, int extra_bytes) {
    CHECK(wb_begin(w, type), "wb_begin");
    CHECK(wb_u32(w, tag), "wb_u32 tag");
    for (int i = 0; i < extra_bytes; i++) {
        uint8_t b = (uint8_t)((tag + (uint32_t)i) & 0xFFu);
        CHECK(wb_put(w, &b, 1), "wb_put byte");
    }
    wb_end(w);
}

static void test_rx_fragmentation(void) {
    wbuf f1 = { 0 }, f2 = { 0 }, f_ping = { 0 }, f_big = { 0 };
    build_test_frame(&f1, T_DATA, 0x11223344u, 7);
    build_test_frame(&f2, T_HELLO, 0x55667788u, 19);
    CHECK(wb_begin(&f_ping, T_PING), "ping begin");
    wb_end(&f_ping);
    build_test_frame(&f_big, T_DATA, 0xDEADBEEFu, 128 * 1024);

    /* Combine f1 + f_ping + f2 into one byte stream and feed 1 byte at a time. */
    wbuf stream = { 0 };
    CHECK(wb_put(&stream, f1.b, f1.n) && wb_put(&stream, f_ping.b, f_ping.n) && wb_put(&stream, f2.b, f2.n),
          "concat stream");

    dpw_rx rx = { 0 };
    int got_types[3] = { 0 };
    uint32_t got_tags[3] = { 0 };
    int got_lens[3] = { 0 };
    int count = 0;

    for (int i = 0; i < stream.n; i++) {
        CHECK(dpw_rx_append(&rx, &stream.b[i], 1), "append 1 byte");
        int type = 0;
        rbuf p;
        uint32_t bad = 0;
        int rc;
        while ((rc = dpw_rx_next(&rx, &type, &p, &bad)) > 0) {
            CHECK(count < 3, "unexpected extra frame");
            got_types[count] = type;
            got_lens[count] = p.n;
            if (p.n >= 4) got_tags[count] = rb_u32(&p);
            count++;
        }
        CHECK(rc == 0, "no bad frame in 1-byte feed (rc=%d bad=%u)", rc, (unsigned)bad);
        dpw_rx_compact(&rx);
    }
    CHECK(count == 3 && rx.n == 0 && rx.off == 0, "1-byte feed produced 3 frames cleanly");
    CHECK(got_types[0] == T_DATA && got_tags[0] == 0x11223344u && got_lens[0] == 11, "frame 0 ok");
    CHECK(got_types[1] == T_PING && got_lens[1] == 0, "frame 1 (PING) ok");
    CHECK(got_types[2] == T_HELLO && got_tags[2] == 0x55667788u && got_lens[2] == 23, "frame 2 ok");

    /* Feed split 2 + 2 + 1 header chunks and multi-frame chunks including 128 KiB payload. */
    wbuf big_stream = { 0 };
    CHECK(wb_put(&big_stream, f_big.b, f_big.n) && wb_put(&big_stream, f1.b, f1.n), "big_stream");
    static const int chunks[] = { 2, 2, 1, 13, 4096, 17, 65536, 999999 };
    int pos = 0, ci = 0;
    count = 0;
    while (pos < big_stream.n) {
        int step = chunks[ci < (int)(sizeof chunks / sizeof chunks[0]) ? ci++ : (int)(sizeof chunks / sizeof chunks[0]) - 1];
        if (step > big_stream.n - pos) step = big_stream.n - pos;
        CHECK(dpw_rx_append(&rx, big_stream.b + pos, step), "append chunk");
        pos += step;
        int type = 0, rc;
        rbuf p;
        while ((rc = dpw_rx_next(&rx, &type, &p, NULL)) > 0) {
            if (count == 0) {
                CHECK(type == T_DATA && p.n == 4 + 128 * 1024 && rb_u32(&p) == 0xDEADBEEFu, "128 KiB frame ok");
                int bad_byte = 0;
                for (int k = 0; k < 128 * 1024; k++) {
                    if (p.p[k] != (uint8_t)((0xDEADBEEFu + (uint32_t)k) & 0xFFu)) { bad_byte = 1; break; }
                }
                CHECK(!bad_byte, "128 KiB payload bytes intact");
            } else if (count == 1) {
                CHECK(type == T_DATA && p.n == 11 && rb_u32(&p) == 0x11223344u, "trailing f1 after 128 KiB");
            }
            count++;
        }
        CHECK(rc == 0, "chunked stream rc=0");
        dpw_rx_compact(&rx);
    }
    CHECK(count == 2 && rx.n == 0, "big_stream count=%d", count);

    /* Malformed frame lengths: 0, DPLAY_MAX_FRAME + 1, 0xFFFFFFFFu. */
    static const uint32_t bad_lens[] = { 0u, DPLAY_MAX_FRAME + 1u, 0xFFFFFFFFu };
    for (int i = 0; i < 3; i++) {
        dpw_rx_free(&rx);
        uint8_t hdr[5] = { 0, 0, 0, 0, T_PING };
        memcpy(hdr, &bad_lens[i], 4);
        CHECK(dpw_rx_append(&rx, hdr, sizeof hdr), "append bad header");
        int type = 0;
        rbuf p;
        uint32_t got_bad = 0;
        CHECK(dpw_rx_next(&rx, &type, &p, &got_bad) == -1 && got_bad == bad_lens[i],
              "malformed length %u rejected (got %u)", (unsigned)bad_lens[i], (unsigned)got_bad);
    }

    /* Even 4 bytes alone with len=0 fails immediately without waiting for byte 5. */
    dpw_rx_free(&rx);
    uint8_t four_zero[4] = { 0, 0, 0, 0 };
    CHECK(dpw_rx_append(&rx, four_zero, 4), "append 4 zero bytes");
    int type = 0;
    rbuf p;
    uint32_t got_bad = 123;
    CHECK(dpw_rx_next(&rx, &type, &p, &got_bad) == -1 && got_bad == 0, "4 zero bytes rejected immediately");

    dpw_rx_free(&rx);
    wb_free(&f1);
    wb_free(&f2);
    wb_free(&f_ping);
    wb_free(&f_big);
    wb_free(&stream);
    wb_free(&big_stream);
}

static void test_discovery(void) {
    uint8_t app_a[16] = { 1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16 };
    uint8_t app_b[16] = { 9, 9, 9, 9, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16 };
    uint8_t zero[16]  = { 0 };
    uint8_t probe[DPLAY_PROBE_BYTES];
    uint8_t got_guid[16];

    dpw_probe_build(probe, app_a);
    CHECK(memcmp(probe, DPLAY_PROBE_MAGIC, 8) == 0, "probe magic");
    CHECK(dpw_probe_parse(probe, sizeof probe, got_guid) == 1 && memcmp(got_guid, app_a, 16) == 0, "probe parse");
    CHECK(dpw_probe_matches(got_guid, app_a) == 1, "probe matches exact guid");
    CHECK(dpw_probe_matches(got_guid, app_b) == 0, "probe rejects mismatched guid");

    dpw_probe_build(probe, NULL);
    CHECK(dpw_probe_parse(probe, sizeof probe, got_guid) == 1 && memcmp(got_guid, zero, 16) == 0, "null probe -> zero guid");
    CHECK(dpw_probe_matches(got_guid, app_b) == 1, "zero guid matches any host");

    uint8_t bad_probe[DPLAY_PROBE_BYTES];
    memcpy(bad_probe, probe, sizeof bad_probe);
    bad_probe[7] = 'X';
    CHECK(dpw_probe_parse(bad_probe, sizeof bad_probe, got_guid) == 0, "bad probe magic rejected");
    CHECK(dpw_probe_parse(probe, DPLAY_PROBE_BYTES - 1, got_guid) == 0, "short probe rejected");

    /* Session reply build + parse */
    uint8_t sd_in[80];
    for (int i = 0; i < (int)sizeof sd_in; i++) sd_in[i] = (uint8_t)(i + 1);
    const uint16_t name_in[] = { 'T', 'e', 's', 't', ' ', 'L', 'A', 'N', 0 };
    wbuf reply = { 0 };
    CHECK(dpw_reply_build(&reply, 2401u, sd_in, sizeof sd_in, name_in), "reply_build");

    uint32_t port_out = 0;
    uint8_t sd_out[80] = { 0 };
    uint16_t name_out[64] = { 0 };
    CHECK(dpw_reply_parse(reply.b, reply.n, &port_out, sd_out, sizeof sd_out, name_out, 64) == 1, "reply_parse");
    CHECK(port_out == 2401u, "reply tcp port %u", (unsigned)port_out);
    CHECK(memcmp(sd_out, sd_in, sizeof sd_in) == 0, "reply sd intact");
    CHECK(memcmp(name_out, name_in, sizeof name_in) == 0, "reply name intact");

    /* Truncated reply fails cleanly */
    CHECK(dpw_reply_parse(reply.b, reply.n - 2, &port_out, sd_out, sizeof sd_out, name_out, 64) == 0,
          "truncated reply rejected");
    reply.b[0] = 'X';
    CHECK(dpw_reply_parse(reply.b, reply.n, &port_out, sd_out, sizeof sd_out, name_out, 64) == 0,
          "bad reply magic rejected");

    wb_free(&reply);
}

static void test_sync(void) {
    dpw_sync st;
    dpw_sync_reset(&st);

    uint32_t zeros[DPLAY_SYNC_WORDS] = { 0 };
    CHECK(dpw_sync_step(&st, 0, zeros) == 0, "zero record ignored");
    CHECK(dpw_sync_step(&st, 0, zeros) == 0 && st.lines == 0, "two zero records still ignored");

    uint32_t rec1[DPLAY_SYNC_WORDS] = { 1, 0x1167u, 10, 0x1167u, 0x0A51D3CAu, 0x00009882u, 0, 0x00060015u, 0x00005A41u };
    /* First observation is only stored in prev, not yet steady. */
    CHECK(dpw_sync_step(&st, 3, rec1) == 0 && st.lines == 0, "first sample not emitted");
    /* Second identical observation becomes steady and emits. */
    CHECK(dpw_sync_step(&st, 3, rec1) == 1 && st.lines == 1, "second identical sample emitted");
    /* Third identical observation is already logged -> suppressed. */
    CHECK(dpw_sync_step(&st, 3, rec1) == 0 && st.lines == 1, "duplicate sample suppressed");

    /* Updated record must also appear twice before emitting. */
    uint32_t rec2[DPLAY_SYNC_WORDS] = { 1, 0x2200u, 50, 0x2200u, 0x11111111u, 0x22222222u, 0, 0x00060015u, 0x00005A42u };
    CHECK(dpw_sync_step(&st, 3, rec2) == 0 && st.lines == 1, "single changed sample not emitted");
    CHECK(dpw_sync_step(&st, 3, rec2) == 1 && st.lines == 2, "two steady changed samples emitted");

    /* Slot isolation & out-of-range guard. */
    CHECK(dpw_sync_step(&st, 4, rec1) == 0, "slot 4 independent of slot 3");
    CHECK(dpw_sync_step(&st, 4, rec1) == 1 && st.lines == 3, "slot 4 emits on second sample");
    CHECK(dpw_sync_step(&st, -1, rec1) == 0 && dpw_sync_step(&st, DPLAY_SYNC_SLOTS, rec1) == 0,
          "out-of-range slots ignored");

    char line[160];
    dpw_sync_format(3, rec1, line, sizeof line);
    CHECK(strcmp(line, "[sync]  3: 00000001 00001167 0000000A 00001167 0A51D3CA 00009882 00000000 00060015 00005A41") == 0,
          "sync format: %s", line);

    /* Cross-log (same_player=1) and within-log (same_player=0) comparison */
    uint32_t p2[DPLAY_SYNC_WORDS];
    memcpy(p2, rec1, sizeof p2);
    p2[0] = 2; /* different player index, identical turn/time/checksums */
    CHECK(dpw_sync_equal(rec1, rec1, 1) == 1 && dpw_sync_first_diff(rec1, rec1, 1) == -1, "cross-log equal");
    CHECK(dpw_sync_equal(rec1, p2, 1) == 0 && dpw_sync_first_diff(rec1, p2, 1) == 0, "cross-log detects word 0");
    CHECK(dpw_sync_equal(rec1, p2, 0) == 1 && dpw_sync_first_diff(rec1, p2, 0) == -1, "within-log ignores word 0");

    uint32_t desync[DPLAY_SYNC_WORDS];
    memcpy(desync, p2, sizeof desync);
    desync[8] ^= 1u;
    CHECK(dpw_sync_equal(rec1, desync, 0) == 0 && dpw_sync_first_diff(rec1, desync, 0) == 8,
          "within-log detects word 8 diff");
}

static void test_ports(void) {
    CHECK(dpw_parse_port(NULL) == 0, "null port");
    CHECK(dpw_parse_port("") == 0, "empty port");
    CHECK(dpw_parse_port("0") == 0, "port 0 rejected");
    CHECK(dpw_parse_port("-1") == 0, "negative port rejected");
    CHECK(dpw_parse_port("2300x") == 0, "trailing garbage rejected");
    CHECK(dpw_parse_port(" 2300") == 0, "leading space rejected");
    CHECK(dpw_parse_port("65533") == 0, "port > DPLAY_MAX_PORT_BASE rejected");
    CHECK(dpw_parse_port("999999999999") == 0, "overflow port rejected");
    CHECK(dpw_parse_port("1") == 1, "port 1 accepted");
    CHECK(dpw_parse_port("2300") == 2300, "port 2300 accepted");
    CHECK(dpw_parse_port("65532") == DPLAY_MAX_PORT_BASE, "max port accepted");

    CHECK(dpw_resolve_port(0, NULL) == DPLAY_DEFAULT_PORT, "default 2300");
    CHECK(dpw_resolve_port(0, "") == DPLAY_DEFAULT_PORT, "empty env -> 2300");
    CHECK(dpw_resolve_port(0, "bad") == DPLAY_DEFAULT_PORT, "invalid env -> 2300");
    CHECK(dpw_resolve_port(0, "65533") == DPLAY_DEFAULT_PORT, "out-of-range env -> 2300");
    CHECK(dpw_resolve_port(0, "2450") == 2450, "SWGB_PORT_BASE used");
    CHECK(dpw_resolve_port(2500, "2450") == 2500, "CLI port overrides SWGB_PORT_BASE");
    CHECK(dpw_resolve_port(65533, "2450") == 2450, "invalid CLI falls back to valid env");
}

static void test_found_migration_addr(void) {
    CHECK(!dpw_found_should_update_addr(2340, 2340, 1000, 1050, DPLAY_FOUND_STALE_MS),
          "same port rapid multi-NIC reply keeps first address");
    CHECK(!dpw_found_should_update_addr(2340, 2340, 1000, 2000, DPLAY_FOUND_STALE_MS),
          "same port 1s poll keeps first address");
    CHECK(dpw_found_should_update_addr(2340, 51234, 1000, 1010, DPLAY_FOUND_STALE_MS),
          "migrated host port updates address immediately");
    CHECK(dpw_found_should_update_addr(2340, 2340, 1000, 3500, DPLAY_FOUND_STALE_MS),
          "stale entry updates address even on same port");
    CHECK(dpw_found_should_update_addr(2340, 2340, 0xFFFFFF00u, 2500u, DPLAY_FOUND_STALE_MS),
          "tick wraparound handles staleness");
}

int main(void) {
    test_wbuf_rbuf();
    test_rbuf_errors();
    test_rx_fragmentation();
    test_discovery();
    test_sync();
    test_ports();
    test_found_migration_addr();
    if (fails) {
        printf("%d FAILED\n", fails);
        return 1;
    }
    printf("OK\n");
    return 0;
}
