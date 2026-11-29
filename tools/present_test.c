/* The presenter's layout and mouse mapping, checked without the game:
 *   cl /nologo tools\present_test.c src\runtime\present.c src\runtime\scaler.c src\runtime\present_d3d.c /Isrc\runtime user32.lib gdi32.lib d3d11.lib dxgi.lib dxguid.lib
 *   present_test.exe        (exit 0 and "OK" when every check holds)
 * A window of each shape is made (never shown) and, for every filter, a
 * client pixel is mapped to a game pixel through the same rectangle the
 * picture is drawn into. */
#define WIN32_LEAN_AND_MEAN
#define CINTERFACE
#include <windows.h>
#include <dxgi1_2.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "present.h"
#include "present_d3d.h"

static int g_fail;
static long long g_fake_us;
static long long fake_clock_us(void) { return g_fake_us; }
static int g_sc_calls;
static UINT g_sc_last_interval = 999, g_sc_last_flags = 999;
static HRESULT g_sc_next_hr = S_OK;
static HRESULT STDMETHODCALLTYPE fake_sc_present(IDXGISwapChain1* self, UINT interval, UINT flags) {
    (void)self;
    g_sc_calls++;
    g_sc_last_interval = interval;
    g_sc_last_flags = flags;
    return g_sc_next_hr;
}
#define CHECK(c, ...) do { if (!(c)) { g_fail++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

int main(void) {
    static const int sizes[][2] = { { 800, 600 }, { 1200, 700 }, { 640, 480 }, { 1920, 1080 }, { 700, 1000 }, { 801, 601 }, { 2560, 1440 } };
    static const int games[][2] = { { 800, 600 }, { 1024, 768 }, { 1280, 1024 } };
    HWND w = CreateWindowExA(0, "STATIC", "t", WS_POPUP, 0, 0, 100, 100, NULL, NULL, NULL, NULL);
    for (int g = 0; g < 3; g++)
        for (int s = 0; s < 7; s++)
            for (int m = 0; m < PRES_MODES; m++) {
                int gw = games[g][0], gh = games[g][1], cw = sizes[s][0], ch = sizes[s][1];
                RECT r;
                present_layout(m, cw, ch, gw, gh, &r);
                int rw = r.right - r.left, rh = r.bottom - r.top;
                CHECK(r.left >= 0 && r.top >= 0 && r.right <= cw && r.bottom <= ch, "%d: %dx%d in %dx%d: outside", m, gw, gh, cw, ch);
                CHECK(abs(r.left - (cw - r.right)) <= 1 && abs(r.top - (ch - r.bottom)) <= 1, "%d: %dx%d in %dx%d: not centred", m, gw, gh, cw, ch);
                CHECK(rw == cw || rh == ch || (m == PRES_INTEGER), "%d: %dx%d in %dx%d: touches no side", m, gw, gh, cw, ch);
                CHECK(abs(rw * gh - rh * gw) <= gw + gh, "%d: %dx%d in %dx%d: aspect %dx%d", m, gw, gh, cw, ch, rw, rh);
                if (m == PRES_INTEGER && cw >= gw && ch >= gh)
                    CHECK(rw % gw == 0 && rh % gh == 0, "integer: %dx%d in %dx%d: %dx%d is not a multiple", gw, gh, cw, ch, rw, rh);

                /* the mouse, through a real window of that client size */
                RECT wr = { 0, 0, cw, ch };
                AdjustWindowRect(&wr, WS_POPUP, FALSE);
                SetWindowPos(w, NULL, 0, 0, wr.right - wr.left, wr.bottom - wr.top, SWP_NOMOVE | SWP_NOZORDER);
                present_filter = m;
                /* a picture smaller than the frame covers several game pixels per client pixel: the edges are within that many */
                int tx = gw / rw, ty = gh / rh;
                POINT p = { r.left, r.top };
                present_to_game(w, gw, gh, &p);
                CHECK(p.x <= tx && p.y <= ty, "mode %d top-left of the picture -> %ld,%ld", m, p.x, p.y);
                p.x = r.right - 1; p.y = r.bottom - 1;
                present_to_game(w, gw, gh, &p);
                CHECK(p.x >= gw - 1 - tx && p.y >= gh - 1 - ty && p.x < gw && p.y < gh, "mode %d bottom-right (%d,%d) -> %ld,%ld (want %d,%d)", m, (int)r.right - 1, (int)r.bottom - 1, p.x, p.y, gw - 1, gh - 1);
                p.x = -50; p.y = ch + 50;   /* in a bar, off the window: the nearest edge */
                present_to_game(w, gw, gh, &p);
                CHECK(p.x <= tx && p.y >= gh - 1 - ty, "mode %d outside -> %ld,%ld", m, p.x, p.y);
                /* monotonic across the picture: every game pixel is reached, in order */
                int last = -1, ok = 1;
                for (int x = r.left; x < r.right; x++) {
                    POINT q = { x, r.top };
                    present_to_game(w, gw, gh, &q);
                    if (q.x < last || q.x >= gw) ok = 0;
                    last = q.x;
                }
                CHECK(ok, "mode %d: x not monotonic", m);
                /* the picture's centre is the game's centre (within a pixel) */
                p.x = (r.left + r.right) / 2; p.y = (r.top + r.bottom) / 2;
                present_to_game(w, gw, gh, &p);
                CHECK(abs(p.x - gw / 2) <= 1 && abs(p.y - gh / 2) <= 1, "mode %d centre -> %ld,%ld", m, p.x, p.y);
            }
    /* pacing: presents at 210 a second against a 180 Hz display show about 180 a second
     * (an interval-since-the-last rule showed every other one: 105), and 60 a second show all 60.
     * The game's presents are not evenly spaced: the jittered cases put each one up to 45% of a
     * spacing early or late (a rule that took only presents on or just before the slot lost one
     * slot in eight on a real 180 Hz display at 185 presents a second).
     * Two seconds of presents on a simulated clock: the wall clock made this check fail
     * whenever the machine was busy (the loop descheduled, its presents bunched up). */
    {
        static const int rates[][4] = { { 210, 180, 170, 0 }, { 185, 180, 170, 0 }, { 175, 180, 170, 0 }, { 60, 180, 58, 0 },
                                        { 1000, 180, 170, 0 }, { 400, 60, 56, 0 }, { 900, 600, 560, 0 },
                                        /* jittered: 164, 171 and 179 shown on this clock and seed; at 185 a second some
                                         * slots get no present at all, so 185 can't reach 180 */
                                        { 185, 180, 160, 45 }, { 210, 180, 165, 45 }, { 300, 180, 170, 45 } };
        for (int i = 0; i < (int)(sizeof rates / sizeof rates[0]); i++) {
            int shown = 0, n = 0;
            unsigned seed = 12345;
            double due = 0;
            present_test_clock_us = fake_clock_us;
            long long base = g_fake_us + 1000000;   /* a second on from the last case: a new beat */
            g_fake_us = base;
            present_refresh = rates[i][1];
            present_invalidate(NULL);   /* learn the rate again */
            present_painted();
            while (due < 2.0) {   /* each present at its own time */
                g_fake_us = base + (long long)(due * 1e6);
                n++;
                seed = seed * 1103515245u + 12345u;
                double j = rates[i][3] / 100.0 * (((seed >> 8) & 0xFFFF) / 32768.0 - 1.0);   /* -jitter..+jitter */
                if (present_due(NULL)) { shown++; present_painted(); }
                double next = (n + j) / rates[i][0];
                due = next > due ? next : due;   /* a late one can't come before the one before it */
            }
            present_test_clock_us = NULL;
            printf("  pacing: %d presents/s%s at %d Hz -> %d shown/s\n", rates[i][0], rates[i][3] ? " (jittered)" : "", rates[i][1], shown / 2);
            CHECK(shown / 2 >= rates[i][2] && shown / 2 <= rates[i][1] + 2, "%d presents/s%s at %d Hz: %d shown/s (want >= %d)",
                  rates[i][0], rates[i][3] ? " (jittered)" : "", rates[i][1], shown / 2, rates[i][2]);
        }
    }
    /* Direct3D 11 --vsync swap-interval selection (present_d3d.c) */
    {
        IDXGISwapChain1Vtbl vtbl;
        IDXGISwapChain1 fake_sc;
        memset(&vtbl, 0, sizeof vtbl);
        vtbl.Present = fake_sc_present;
        fake_sc.lpVtbl = &vtbl;

        CHECK(present_d3d_vsync == 0 && present_d3d_sync_interval() == 0u, "default sync interval %u (want 0)", present_d3d_sync_interval());
        g_sc_calls = 0; g_sc_next_hr = S_OK;
        CHECK(present_d3d_present(&fake_sc) == S_OK, "present off failed");
        CHECK(g_sc_calls == 1 && g_sc_last_interval == 0u && g_sc_last_flags == 0u,
              "present off: calls=%d interval=%u flags=%u", g_sc_calls, g_sc_last_interval, g_sc_last_flags);

        present_d3d_vsync = 1;
        CHECK(present_d3d_sync_interval() == 1u, "--vsync sync interval %u (want 1)", present_d3d_sync_interval());
        CHECK(present_d3d_present(&fake_sc) == S_OK, "present vsync failed");
        CHECK(g_sc_calls == 2 && g_sc_last_interval == 1u && g_sc_last_flags == 0u,
              "present vsync: calls=%d interval=%u flags=%u", g_sc_calls, g_sc_last_interval, g_sc_last_flags);

        present_d3d_vsync = 3;   /* any nonzero normalizes to 1 */
        CHECK(present_d3d_sync_interval() == 1u, "nonzero vsync interval %u (want 1)", present_d3d_sync_interval());

        g_sc_next_hr = DXGI_ERROR_DEVICE_RESET;
        CHECK(present_d3d_present(&fake_sc) == (long)DXGI_ERROR_DEVICE_RESET, "present error passthrough failed");
        CHECK(present_d3d_present(NULL) == (long)E_INVALIDARG, "present NULL failed");

        present_d3d_vsync = 0;
        CHECK(present_d3d_sync_interval() == 0u, "vsync restored off: %u", present_d3d_sync_interval());
    }
    printf(g_fail ? "%d FAILED\n" : "OK\n", g_fail);
    return g_fail != 0;
}
