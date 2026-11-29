/* src/runtime/softdd.c without the game: 1:1/clipped/scroll/colorkey blits,
 * COM surface/backbuffer/z-buffer/palette/clipper lifetimes, GDI handle cleanup,
 * and host resource failure exit code 6 diagnostics.
 *
 *   py -3 tools\test.py --level unit        (builds and runs every unit)
 */
#define WIN32_LEAN_AND_MEAN
#define CINTERFACE
#include <windows.h>
#include <ddraw.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "softdd.h"
#include "softdd_int.h"
#include "present.h"
#include "recaudio.h"

/* Stubs for present.c and recaudio.c symbols referenced by softdd.c. */
int present_fullscreen_start;
void present_paint(HWND wnd, const uint8_t* bits, int w, int h, int pitch, int bpp, const PALETTEENTRY* pal) {
    (void)wnd; (void)bits; (void)w; (void)h; (void)pitch; (void)bpp; (void)pal;
}
void present_set_fullscreen(HWND wnd, int on) { (void)wnd; (void)on; }
int present_is_fullscreen(void) { return 0; }
void present_set_client_size(HWND wnd, int w, int h) { (void)wnd; (void)w; (void)h; }
int present_due(HWND wnd) { (void)wnd; return 0; }
void present_painted(void) {}
void present_defer(HWND wnd) { (void)wnd; }
int present_dirty(void) { return 0; }
int present_damaged(void) { return 0; }
void present_disarm(HWND wnd) { (void)wnd; }
int present_headless_paint(void) { return 0; }
void present_note(int presented, int shown) { (void)presented; (void)shown; }
void present_why(int why) { (void)why; }
int present_wshot_pending(void) { return 0; }
void present_wshot_write(HWND wnd, const uint8_t* bits, int w, int h, int pitch, int bpp, const PALETTEENTRY* pal) {
    (void)wnd; (void)bits; (void)w; (void)h; (void)pitch; (void)bpp; (void)pal;
}
double recaudio_clock_ms(void) { return 0.0; }
void recaudio_start(double t0_ms, const char* mp4) { (void)t0_ms; (void)mp4; }
void recaudio_finish(long frames, int fps) { (void)frames; (void)fps; }

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static IDirectDraw* make_dd(int w, int h, int bpp) {
    void* out = NULL;
    HRESULT hr = softdd_create(&out);
    CHECK(hr == DD_OK && out != NULL, "softdd_create failed: 0x%08lX", (unsigned long)hr);
    IDirectDraw* dd = (IDirectDraw*)out;
    hr = IDirectDraw_SetDisplayMode(dd, (DWORD)w, (DWORD)h, (DWORD)bpp);
    CHECK(hr == DD_OK, "SetDisplayMode(%d,%d,%d) failed: 0x%08lX", w, h, bpp, (unsigned long)hr);
    return dd;
}

static IDirectDrawSurface* make_offscreen(IDirectDraw* dd, int w, int h, DWORD extra_caps) {
    DDSURFACEDESC d = { sizeof d };
    d.dwFlags = DDSD_CAPS | DDSD_WIDTH | DDSD_HEIGHT;
    d.ddsCaps.dwCaps = DDSCAPS_OFFSCREENPLAIN | extra_caps;
    d.dwWidth = (DWORD)w;
    d.dwHeight = (DWORD)h;
    IDirectDrawSurface* s = NULL;
    HRESULT hr = IDirectDraw_CreateSurface(dd, &d, &s, NULL);
    CHECK(hr == DD_OK && s != NULL, "CreateSurface(%dx%d) failed: 0x%08lX", w, h, (unsigned long)hr);
    return s;
}

static IDirectDrawSurface* make_primary(IDirectDraw* dd, int with_back) {
    DDSURFACEDESC d = { sizeof d };
    d.dwFlags = DDSD_CAPS | (with_back ? DDSD_BACKBUFFERCOUNT : 0);
    d.ddsCaps.dwCaps = DDSCAPS_PRIMARYSURFACE | (with_back ? (DDSCAPS_FLIP | DDSCAPS_COMPLEX) : 0);
    d.dwBackBufferCount = with_back ? 1 : 0;
    IDirectDrawSurface* s = NULL;
    HRESULT hr = IDirectDraw_CreateSurface(dd, &d, &s, NULL);
    CHECK(hr == DD_OK && s != NULL, "CreateSurface(primary) failed: 0x%08lX", (unsigned long)hr);
    return s;
}

static DWORD gdi_count(void) {
    return GetGuiResources(GetCurrentProcess(), GR_GDIOBJECTS);
}

static void surf_fill_const(IDirectDrawSurface* s, uint16_t c) {
    DDBLTFX fx = { sizeof fx };
    fx.dwFillColor = c;
    HRESULT hr = IDirectDrawSurface_Blt(s, NULL, NULL, NULL, DDBLT_COLORFILL, &fx);
    CHECK(hr == DD_OK, "COLORFILL failed: 0x%08lX", (unsigned long)hr);
}

static uint16_t surf_get_px(IDirectDrawSurface* s, int x, int y) {
    DDSURFACEDESC d = { sizeof d };
    HRESULT hr = IDirectDrawSurface_Lock(s, NULL, &d, DDLOCK_WAIT, NULL);
    CHECK(hr == DD_OK, "Lock failed");
    uint16_t v = 0;
    if (d.ddpfPixelFormat.dwRGBBitCount == 8)
        v = ((const uint8_t*)d.lpSurface)[y * d.lPitch + x];
    else
        v = ((const uint16_t*)((const uint8_t*)d.lpSurface + y * d.lPitch))[x];
    IDirectDrawSurface_Unlock(s, NULL);
    return v;
}

static void surf_put_px(IDirectDrawSurface* s, int x, int y, uint16_t v) {
    DDSURFACEDESC d = { sizeof d };
    HRESULT hr = IDirectDrawSurface_Lock(s, NULL, &d, DDLOCK_WAIT, NULL);
    CHECK(hr == DD_OK, "Lock failed");
    if (d.ddpfPixelFormat.dwRGBBitCount == 8)
        ((uint8_t*)d.lpSurface)[y * d.lPitch + x] = (uint8_t)v;
    else
        ((uint16_t*)((uint8_t*)d.lpSurface + y * d.lPitch))[x] = v;
    IDirectDrawSurface_Unlock(s, NULL);
}

static uint16_t px_pattern(int x, int y, int bpp) {
    if (bpp == 8) return (uint16_t)(1 + ((y * 19 + x * 7) % 240));
    return (uint16_t)(0x1000u + ((y * 37 + x * 13) & 0x7FFFu));
}

static void fill_pattern(IDirectDrawSurface* s, int w, int h, int bpp) {
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++)
            surf_put_px(s, x, y, px_pattern(x, y, bpp));
}

/* Snapshot pixels in row-major tightly packed uint16_t array. */
static void snapshot_read(IDirectDrawSurface* s, uint16_t* out, int w, int h) {
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++)
            out[y * w + x] = surf_get_px(s, x, y);
}

static void snapshot_write(IDirectDrawSurface* s, const uint16_t* in, int w, int h) {
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++)
            surf_put_px(s, x, y, in[y * w + x]);
}

/* ---- 1. 1:1, clipped, stretch, and invalid-param blits ---- */

static void test_blt_1to1_and_clip_bpp(IDirectDraw* dd, int bpp) {
    const int sw = 13, sh = 9;   /* odd dimensions test dword-aligned pitch */
    const int dw = 15, dh = 11;
    uint16_t bg = bpp == 8 ? 0xE1 : 0x5A5Au;
    IDirectDrawSurface* src = make_offscreen(dd, sw, sh, 0);
    IDirectDrawSurface* dst = make_offscreen(dd, dw, dh, 0);

    DDSURFACEDESC sd = { sizeof sd };
    CHECK(IDirectDrawSurface_Lock(src, NULL, &sd, DDLOCK_WAIT, NULL) == DD_OK, "Lock src");
    CHECK(sd.lPitch == ((sw * (bpp / 8) + 3) & ~3), "pitch %ld for %dx%d %dbpp", sd.lPitch, sw, sh, bpp);
    IDirectDrawSurface_Unlock(src, NULL);

    /* Sub-rect Lock offset check */
    RECT sub = { 3, 2, 7, 5 };
    DDSURFACEDESC dfull = { sizeof dfull }, dsub = { sizeof dsub };
    IDirectDrawSurface_Lock(src, NULL, &dfull, DDLOCK_WAIT, NULL);
    IDirectDrawSurface_Unlock(src, NULL);
    IDirectDrawSurface_Lock(src, &sub, &dsub, DDLOCK_WAIT, NULL);
    CHECK((uint8_t*)dsub.lpSurface == (uint8_t*)dfull.lpSurface + 2 * dfull.lPitch + 3 * (bpp / 8),
          "Lock subrect pointer mismatch");
    IDirectDrawSurface_Unlock(src, NULL);

    fill_pattern(src, sw, sh, bpp);

    /* 1:1 Blt with non-zero offsets */
    surf_fill_const(dst, bg);
    RECT sr = { 2, 1, 8, 6 }, dr = { 4, 3, 10, 8 };
    CHECK(IDirectDrawSurface_Blt(dst, &dr, src, &sr, 0, NULL) == DD_OK, "1:1 Blt");
    for (int y = 0; y < dh; y++) {
        for (int x = 0; x < dw; x++) {
            uint16_t got = surf_get_px(dst, x, y);
            uint16_t exp = (x >= 4 && x < 10 && y >= 3 && y < 8) ? px_pattern(x - 4 + 2, y - 3 + 1, bpp) : bg;
            CHECK(got == exp, "1:1 Blt (%dbpp) at (%d,%d): got 0x%X exp 0x%X", bpp, x, y, got, exp);
        }
    }

    /* 1:1 BltFast */
    surf_fill_const(dst, bg);
    CHECK(IDirectDrawSurface_BltFast(dst, 3, 2, src, &sr, 0) == DD_OK, "BltFast");
    for (int y = 0; y < dh; y++) {
        for (int x = 0; x < dw; x++) {
            uint16_t got = surf_get_px(dst, x, y);
            uint16_t exp = (x >= 3 && x < 9 && y >= 2 && y < 7) ? px_pattern(x - 3 + 2, y - 2 + 1, bpp) : bg;
            CHECK(got == exp, "BltFast (%dbpp) at (%d,%d): got 0x%X exp 0x%X", bpp, x, y, got, exp);
        }
    }

    /* Clipped COLORFILL */
    surf_fill_const(dst, bg);
    RECT fill_r = { -3, -2, 4, 3 };
    DDBLTFX fx = { sizeof fx };
    fx.dwFillColor = bpp == 8 ? 0x42 : 0x1234u;
    CHECK(IDirectDrawSurface_Blt(dst, &fill_r, NULL, NULL, DDBLT_COLORFILL, &fx) == DD_OK, "clipped COLORFILL");
    for (int y = 0; y < dh; y++) {
        for (int x = 0; x < dw; x++) {
            uint16_t got = surf_get_px(dst, x, y);
            uint16_t exp = (x < 4 && y < 3) ? (uint16_t)fx.dwFillColor : bg;
            CHECK(got == exp, "clipped COLORFILL (%dbpp) (%d,%d): got 0x%X exp 0x%X", bpp, x, y, got, exp);
        }
    }

    /* Clipped 1:1 blits across all four destination and source edges */
    struct { RECT dr; RECT sr; } clips[] = {
        { { -2, -1, 4, 3 },         { 1, 2, 7, 6 } },           /* dest top-left negative */
        { { dw - 3, dh - 2, dw + 3, dh + 2 }, { 0, 0, 6, 4 } }, /* dest bottom-right past edge */
        { { 2, 2, 7, 6 },           { -2, -1, 3, 3 } },         /* src top-left negative */
        { { 2, 2, 7, 6 },           { sw - 2, sh - 2, sw + 3, sh + 2 } }, /* src bottom-right past edge */
        { { -5, 0, -1, 4 },         { 0, 0, 4, 4 } },           /* completely off left */
        { { dw, dh, dw + 4, dh + 4 }, { 0, 0, 4, 4 } },         /* completely off bottom-right */
        { { 1, 1, 5, 5 },           { -4, -4, 0, 0 } },         /* src completely negative */
        { { 1, 1, 5, 5 },           { sw, sh, sw + 4, sh + 4 } } /* src completely past end */
    };
    for (size_t ci = 0; ci < sizeof clips / sizeof clips[0]; ci++) {
        surf_fill_const(dst, bg);
        CHECK(IDirectDrawSurface_Blt(dst, &clips[ci].dr, src, &clips[ci].sr, 0, NULL) == DD_OK, "clip case %zu", ci);
        int ox = clips[ci].dr.left - clips[ci].sr.left;
        int oy = clips[ci].dr.top - clips[ci].sr.top;
        for (int y = 0; y < dh; y++) {
            for (int x = 0; x < dw; x++) {
                int sx = x - ox, sy = y - oy;
                int in_d = x >= clips[ci].dr.left && x < clips[ci].dr.right && y >= clips[ci].dr.top && y < clips[ci].dr.bottom;
                int in_s = sx >= clips[ci].sr.left && sx < clips[ci].sr.right && sy >= clips[ci].sr.top && sy < clips[ci].sr.bottom
                        && sx >= 0 && sx < sw && sy >= 0 && sy < sh;
                uint16_t exp = (in_d && in_s) ? px_pattern(sx, sy, bpp) : bg;
                uint16_t got = surf_get_px(dst, x, y);
                CHECK(got == exp, "clip %zu (%dbpp) at (%d,%d): got 0x%X exp 0x%X", ci, bpp, x, y, got, exp);
            }
        }
    }

    /* Stretch Blt (nearest neighbor) including dest clipping */
    surf_fill_const(dst, bg);
    RECT ssr = { 0, 0, 4, 4 }, sdr = { -2, 1, 6, 9 };   /* 4x4 -> 8x8, left 2 columns clipped */
    CHECK(IDirectDrawSurface_Blt(dst, &sdr, src, &ssr, 0, NULL) == DD_OK, "stretch Blt");
    for (int y = 0; y < dh; y++) {
        for (int x = 0; x < dw; x++) {
            uint16_t got = surf_get_px(dst, x, y);
            uint16_t exp = bg;
            if (x >= 0 && x < 6 && y >= 1 && y < 9) {
                int sx = (x - sdr.left) * 4 / 8;
                int sy = (y - sdr.top) * 4 / 8;
                exp = px_pattern(sx, sy, bpp);
            }
            CHECK(got == exp, "stretch (%dbpp) at (%d,%d): got 0x%X exp 0x%X", bpp, x, y, got, exp);
        }
    }

    /* Invalid parameters */
    CHECK(IDirectDrawSurface_BltFast(dst, 0, 0, NULL, NULL, 0) == DDERR_INVALIDPARAMS, "BltFast NULL src");
    CHECK(IDirectDrawSurface_Blt(dst, NULL, NULL, NULL, DDBLT_COLORFILL, NULL) == DDERR_INVALIDPARAMS, "COLORFILL NULL fx");
    CHECK(IDirectDrawSurface_Blt(dst, NULL, src, NULL, DDBLT_KEYSRCOVERRIDE, NULL) == DDERR_INVALIDPARAMS, "KEYSRCOVERRIDE NULL fx");
    CHECK(IDirectDrawSurface_Lock(dst, NULL, NULL, DDLOCK_WAIT, NULL) == DDERR_INVALIDPARAMS, "Lock NULL desc");

    IDirectDrawSurface_Release(dst);
    IDirectDrawSurface_Release(src);
}

static void test_blt_1to1_and_clip(void) {
    IDirectDraw* dd = make_dd(64, 48, 8);
    test_blt_1to1_and_clip_bpp(dd, 8);
    CHECK(IDirectDraw_SetDisplayMode(dd, 64, 48, 16) == DD_OK, "SetDisplayMode 16");
    test_blt_1to1_and_clip_bpp(dd, 16);
    IDirectDraw_Release(dd);
}

/* ---- 2. Overlapping same-surface scroll blits (all directions, keyed and unkeyed) ---- */

static void ref_scroll_blit(const uint16_t* orig, uint16_t* buf, int w, int h,
                            RECT dr, RECT sr, int keyed, uint16_t lo, uint16_t hi) {
    int dw = dr.right - dr.left, dh = dr.bottom - dr.top;
    for (int y = 0; y < dh; y++) {
        for (int x = 0; x < dw; x++) {
            int tx = dr.left + x, ty = dr.top + y;
            int sx = sr.left + x, sy = sr.top + y;
            if (tx < 0 || tx >= w || ty < 0 || ty >= h || sx < 0 || sx >= w || sy < 0 || sy >= h) continue;
            uint16_t v = orig[sy * w + sx];
            if (keyed && v >= lo && v <= hi) continue;
            buf[ty * w + tx] = v;
        }
    }
}

static void test_blt_overlap_scroll_bpp(IDirectDraw* dd, int bpp) {
    const int w = 24, h = 20;
    IDirectDrawSurface* s = make_offscreen(dd, w, h, 0);
    uint16_t orig[24 * 20], exp[24 * 20], got[24 * 20];
    uint16_t key = bpp == 8 ? 0xFE : 0x7FFEu;

    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            orig[y * w + x] = ((x + y) % 5 == 0) ? key : px_pattern(x, y, bpp);
        }
    }

    DDCOLORKEY ck = { key, key };
    CHECK(IDirectDrawSurface_SetColorKey(s, DDCKEY_SRCBLT, &ck) == DD_OK, "SetColorKey");

    struct { int dx, dy; } dirs[] = {
        {  0,  3 },   /* down */
        {  0, -3 },   /* up */
        {  4,  0 },   /* right */
        { -4,  0 },   /* left */
        {  3,  2 },   /* down-right */
        { -3, -2 },   /* up-left */
        {  3, -2 },   /* up-right */
        { -3,  2 },   /* down-left */
    };

    for (int keyed = 0; keyed <= 1; keyed++) {
        for (size_t di = 0; di < sizeof dirs / sizeof dirs[0]; di++) {
            RECT sr = { 5, 4, 17, 14 };
            RECT dr = { sr.left + dirs[di].dx, sr.top + dirs[di].dy, sr.right + dirs[di].dx, sr.bottom + dirs[di].dy };
            snapshot_write(s, orig, w, h);
            memcpy(exp, orig, sizeof orig);
            ref_scroll_blit(orig, exp, w, h, dr, sr, keyed, key, key);
            HRESULT hr = IDirectDrawSurface_Blt(s, &dr, s, &sr, keyed ? DDBLT_KEYSRC : 0, NULL);
            CHECK(hr == DD_OK, "scroll Blt dir (%d,%d) keyed=%d", dirs[di].dx, dirs[di].dy, keyed);
            snapshot_read(s, got, w, h);
            for (int i = 0; i < w * h; i++) {
                if (got[i] != exp[i]) {
                    CHECK(0, "scroll (%dbpp) dx=%d dy=%d keyed=%d mismatch at (%d,%d): got 0x%X exp 0x%X",
                          bpp, dirs[di].dx, dirs[di].dy, keyed, i % w, i / w, got[i], exp[i]);
                    break;
                }
            }
        }
    }

    IDirectDrawSurface_Release(s);
}

static void test_blt_overlap_scroll(void) {
    IDirectDraw* dd = make_dd(64, 48, 8);
    test_blt_overlap_scroll_bpp(dd, 8);
    CHECK(IDirectDraw_SetDisplayMode(dd, 64, 48, 16) == DD_OK, "SetDisplayMode 16");
    test_blt_overlap_scroll_bpp(dd, 16);
    IDirectDraw_Release(dd);
}

/* ---- 3. Color-key blits ---- */

static void test_blt_colorkey_bpp(IDirectDraw* dd, int bpp) {
    const int w = 8, h = 4;
    uint16_t dst_bg = bpp == 8 ? 0xC0 : 0x3333u;
    uint16_t lo = bpp == 8 ? 10 : 0x0100u;
    uint16_t hi = bpp == 8 ? 14 : 0x0104u;
    IDirectDrawSurface* src = make_offscreen(dd, w, h, 0);
    IDirectDrawSurface* dst = make_offscreen(dd, w, h, 0);

    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++)
            surf_put_px(src, x, y, (uint16_t)(lo - 2 + x));   /* covers lo-2 .. lo+5 across hi */

    /* Single color key (no DDCKEY_COLORSPACE -> hi ignored, matches lo only) */
    DDCOLORKEY ck = { lo, hi };
    CHECK(IDirectDrawSurface_SetColorKey(src, DDCKEY_SRCBLT, &ck) == DD_OK, "SetColorKey single");
    DDCOLORKEY got_ck = { 0, 0 };
    CHECK(IDirectDrawSurface_GetColorKey(src, DDCKEY_SRCBLT, &got_ck) == DD_OK &&
          got_ck.dwColorSpaceLowValue == lo && got_ck.dwColorSpaceHighValue == lo,
          "single key hi clamped to lo");

    surf_fill_const(dst, dst_bg);
    CHECK(IDirectDrawSurface_Blt(dst, NULL, src, NULL, DDBLT_KEYSRC, NULL) == DD_OK, "Blt single key");
    for (int x = 0; x < w; x++) {
        uint16_t sv = (uint16_t)(lo - 2 + x);
        uint16_t exp = (sv == lo) ? dst_bg : sv;
        CHECK(surf_get_px(dst, x, 0) == exp, "single key (%dbpp) x=%d: got 0x%X exp 0x%X", bpp, x, surf_get_px(dst, x, 0), exp);
    }

    /* Color-space range [lo, hi] via Blt and BltFast */
    CHECK(IDirectDrawSurface_SetColorKey(src, DDCKEY_SRCBLT | DDCKEY_COLORSPACE, &ck) == DD_OK, "SetColorKey range");
    surf_fill_const(dst, dst_bg);
    CHECK(IDirectDrawSurface_BltFast(dst, 0, 0, src, NULL, DDBLTFAST_SRCCOLORKEY) == DD_OK, "BltFast range");
    for (int x = 0; x < w; x++) {
        uint16_t sv = (uint16_t)(lo - 2 + x);
        uint16_t exp = (sv >= lo && sv <= hi) ? dst_bg : sv;
        CHECK(surf_get_px(dst, x, 1) == exp, "range BltFast (%dbpp) x=%d: got 0x%X exp 0x%X", bpp, x, surf_get_px(dst, x, 1), exp);
    }

    /* DDBLT_KEYSRCOVERRIDE overrides surface's own key */
    CHECK(IDirectDrawSurface_SetColorKey(src, DDCKEY_SRCBLT, NULL) == DD_OK, "clear color key");
    CHECK(IDirectDrawSurface_GetColorKey(src, DDCKEY_SRCBLT, &got_ck) == DDERR_NOCOLORKEY, "GetColorKey cleared");
    DDBLTFX fx = { sizeof fx };
    fx.ddckSrcColorkey.dwColorSpaceLowValue = lo + 1;
    fx.ddckSrcColorkey.dwColorSpaceHighValue = lo + 2;
    surf_fill_const(dst, dst_bg);
    CHECK(IDirectDrawSurface_Blt(dst, NULL, src, NULL, DDBLT_KEYSRCOVERRIDE, &fx) == DD_OK, "KEYSRCOVERRIDE");
    for (int x = 0; x < w; x++) {
        uint16_t sv = (uint16_t)(lo - 2 + x);
        uint16_t exp = (sv >= lo + 1 && sv <= lo + 2) ? dst_bg : sv;
        CHECK(surf_get_px(dst, x, 2) == exp, "override (%dbpp) x=%d: got 0x%X exp 0x%X", bpp, x, surf_get_px(dst, x, 2), exp);
    }

    /* Creation-time DDSD_CKSRCBLT */
    DDSURFACEDESC ckd = { sizeof ckd };
    ckd.dwFlags = DDSD_CAPS | DDSD_WIDTH | DDSD_HEIGHT | DDSD_CKSRCBLT;
    ckd.ddsCaps.dwCaps = DDSCAPS_OFFSCREENPLAIN;
    ckd.dwWidth = (DWORD)w;
    ckd.dwHeight = (DWORD)h;
    ckd.ddckCKSrcBlt.dwColorSpaceLowValue = lo;
    ckd.ddckCKSrcBlt.dwColorSpaceHighValue = lo;
    IDirectDrawSurface* src2 = NULL;
    CHECK(IDirectDraw_CreateSurface(dd, &ckd, &src2, NULL) == DD_OK && src2 != NULL, "CreateSurface CKSRCBLT");
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++)
            surf_put_px(src2, x, y, (uint16_t)(lo - 2 + x));
    surf_fill_const(dst, dst_bg);
    CHECK(IDirectDrawSurface_Blt(dst, NULL, src2, NULL, DDBLT_KEYSRC, NULL) == DD_OK, "Blt create-time key");
    CHECK(surf_get_px(dst, 2, 0) == dst_bg && surf_get_px(dst, 3, 0) == lo + 1, "create-time key behavior");

    IDirectDrawSurface_Release(src2);
    IDirectDrawSurface_Release(dst);
    IDirectDrawSurface_Release(src);
}

static void test_blt_colorkey(void) {
    IDirectDraw* dd = make_dd(64, 48, 8);
    test_blt_colorkey_bpp(dd, 8);
    CHECK(IDirectDraw_SetDisplayMode(dd, 64, 48, 16) == DD_OK, "SetDisplayMode 16");
    test_blt_colorkey_bpp(dd, 16);
    IDirectDraw_Release(dd);
}

/* ---- 4. Primary + back buffer COM lifetimes & Flip ---- */

static void test_lifetime_backbuffer(void) {
    IDirectDraw* dd = make_dd(32, 24, 8);

    /* Warm up GDI so any one-time subsystem objects are already accounted for. */
    {
        IDirectDrawSurface* w = make_offscreen(dd, 4, 4, 0);
        HDC dc = NULL;
        CHECK(IDirectDrawSurface_GetDC(w, &dc) == DD_OK && dc != NULL, "warmup GetDC");
        IDirectDrawSurface_ReleaseDC(w, dc);
        IDirectDrawSurface_Release(w);
    }
    DWORD base_gdi = gdi_count();

    /* Case A: front released before attached back buffer */
    {
        IDirectDrawSurface* primary = make_primary(dd, 1);
        DDSCAPS caps = { DDSCAPS_BACKBUFFER };
        IDirectDrawSurface* back = NULL;
        CHECK(IDirectDrawSurface_GetAttachedSurface(primary, &caps, &back) == DD_OK && back != NULL, "GetAttachedSurface back");
        CHECK(softdd_surf(back)->refs == 2, "back refs expected 2, got %ld", softdd_surf(back)->refs);
        surf_fill_const(back, 0x37);

        HDC pdc = NULL, bdc = NULL;
        CHECK(IDirectDrawSurface_GetDC(primary, &pdc) == DD_OK && pdc != NULL, "primary GetDC");
        IDirectDrawSurface_ReleaseDC(primary, pdc);
        CHECK(IDirectDrawSurface_GetDC(back, &bdc) == DD_OK && bdc != NULL, "back GetDC");
        IDirectDrawSurface_ReleaseDC(back, bdc);
        CHECK(gdi_count() > base_gdi, "GDI objects should increase while surfaces live");

        ULONG r = IDirectDrawSurface_Release(primary);
        CHECK(r == 0, "primary Release expected 0, got %lu", r);
        CHECK(softdd_dd()->primary == NULL, "g_dd->primary cleared");

        /* Back buffer must still be alive and usable after front was released */
        CHECK(softdd_surf(back)->refs == 1, "back refs after primary Release expected 1, got %ld", softdd_surf(back)->refs);
        BITMAP bm;
        CHECK(GetObjectA(softdd_surf(back)->hbm, sizeof bm, &bm) == sizeof bm, "back HBITMAP still valid");
        CHECK(surf_get_px(back, 5, 5) == 0x37, "back sentinel pixel intact after primary Release");
        surf_fill_const(back, 0x48);
        CHECK(surf_get_px(back, 5, 5) == 0x48, "back writable after primary Release");

        r = IDirectDrawSurface_Release(back);
        CHECK(r == 0, "back Release expected 0, got %lu", r);
        CHECK(gdi_count() == base_gdi, "GDI leak after front-before-back: base=%lu now=%lu", base_gdi, gdi_count());
    }

    /* Case B: back buffer released before front */
    {
        IDirectDrawSurface* primary = make_primary(dd, 1);
        DDSCAPS caps = { DDSCAPS_BACKBUFFER };
        IDirectDrawSurface* back = NULL;
        CHECK(IDirectDrawSurface_GetAttachedSurface(primary, &caps, &back) == DD_OK, "GetAttachedSurface back B");
        HDC pdc = NULL, bdc = NULL;
        IDirectDrawSurface_GetDC(primary, &pdc);
        IDirectDrawSurface_ReleaseDC(primary, pdc);
        IDirectDrawSurface_GetDC(back, &bdc);
        IDirectDrawSurface_ReleaseDC(back, bdc);

        ULONG r = IDirectDrawSurface_Release(back);
        CHECK(r == 1, "back Release before primary expected 1, got %lu", r);
        BITMAP bm;
        CHECK(GetObjectA(softdd_surf(primary)->back->hbm, sizeof bm, &bm) == sizeof bm, "back HBITMAP stays valid for primary");

        r = IDirectDrawSurface_Release(primary);
        CHECK(r == 0, "primary Release B expected 0, got %lu", r);
        CHECK(softdd_dd()->primary == NULL, "g_dd->primary cleared B");
        CHECK(gdi_count() == base_gdi, "GDI leak after back-before-front: base=%lu now=%lu", base_gdi, gdi_count());
    }

    /* Case C: Flip swaps front/back memory and releases cleanly when no external back ref stays */
    {
        IDirectDrawSurface* primary = make_primary(dd, 1);
        DDSCAPS caps = { DDSCAPS_BACKBUFFER };
        IDirectDrawSurface* back = NULL;
        IDirectDrawSurface_GetAttachedSurface(primary, &caps, &back);
        surf_fill_const(primary, 0x11);
        surf_fill_const(back, 0x22);
        IDirectDrawSurface_Release(back);   /* refs -> 1, owned only by primary */
        CHECK(IDirectDrawSurface_Flip(primary, NULL, 0) == DD_OK, "Flip");
        CHECK(surf_get_px(primary, 0, 0) == 0x22, "after Flip primary has back pixels");
        CHECK(IDirectDrawSurface_Release(primary) == 0, "primary Release C");
        CHECK(gdi_count() == base_gdi, "GDI leak after Flip: base=%lu now=%lu", base_gdi, gdi_count());
    }

    /* Case D: IDirectDrawSurface3 QI refcount */
    {
        IDirectDrawSurface* primary = make_primary(dd, 1);
        IDirectDrawSurface3* s3 = NULL;
        HRESULT hr = IDirectDrawSurface_QueryInterface(primary, &IID_IDirectDrawSurface3, (LPVOID*)&s3);
        CHECK(hr == DD_OK && s3 != NULL, "QI Surface3 failed");
        CHECK(IDirectDrawSurface_Release(primary) == 1, "v1 Release leaves v3 alive");
        CHECK(IDirectDrawSurface3_Release(s3) == 0, "v3 Release frees surface");
        CHECK(gdi_count() == base_gdi, "GDI leak after Surface3 QI: base=%lu now=%lu", base_gdi, gdi_count());
    }

    IDirectDraw_Release(dd);
}

/* ---- 5. Z-buffer COM lifetimes ---- */

static void test_lifetime_zbuf(void) {
    IDirectDraw* dd = make_dd(32, 24, 8);
    DWORD base_gdi = gdi_count();

    /* Explicit AddAttachedSurface: parent before zbuf, then zbuf before parent */
    for (int order = 0; order < 2; order++) {
        IDirectDrawSurface* parent = make_offscreen(dd, 16, 16, 0);
        IDirectDrawSurface* z = make_offscreen(dd, 16, 16, DDSCAPS_ZBUFFER | DDSCAPS_VIDEOMEMORY);
        CHECK(IDirectDrawSurface_AddAttachedSurface(parent, z) == DD_OK, "AddAttachedSurface");
        CHECK(softdd_surf(z)->refs == 2, "z refs expected 2, got %ld", softdd_surf(z)->refs);
        if (order == 0) {
            CHECK(IDirectDrawSurface_Release(parent) == 0, "parent Release");
            CHECK(softdd_surf(z)->refs == 1, "z refs after parent Release expected 1, got %ld", softdd_surf(z)->refs);
            BITMAP bm;
            CHECK(GetObjectA(softdd_surf(z)->hbm, sizeof bm, &bm) == sizeof bm, "z HBITMAP alive");
            CHECK(IDirectDrawSurface_Release(z) == 0, "z Release");
        } else {
            CHECK(IDirectDrawSurface_Release(z) == 1, "z Release before parent");
            CHECK(IDirectDrawSurface_Release(parent) == 0, "parent Release after z");
        }
        CHECK(gdi_count() == base_gdi, "GDI leak in explicit zbuf order=%d: base=%lu now=%lu", order, base_gdi, gdi_count());
    }

    /* Implicit GetAttachedSurface(DDSCAPS_ZBUFFER): both orders */
    for (int order = 0; order < 2; order++) {
        IDirectDrawSurface* parent = make_offscreen(dd, 16, 16, 0);
        DDSCAPS caps = { DDSCAPS_ZBUFFER };
        IDirectDrawSurface* z = NULL;
        CHECK(IDirectDrawSurface_GetAttachedSurface(parent, &caps, &z) == DD_OK && z != NULL, "GetAttachedSurface zbuf");
        CHECK(softdd_surf(z)->refs == 2, "implicit z refs expected 2, got %ld", softdd_surf(z)->refs);
        if (order == 0) {
            CHECK(IDirectDrawSurface_Release(parent) == 0, "parent Release implicit");
            CHECK(softdd_surf(z)->refs == 1, "implicit z refs after parent");
            CHECK(IDirectDrawSurface_Release(z) == 0, "z Release implicit");
        } else {
            CHECK(IDirectDrawSurface_Release(z) == 1, "z Release implicit first");
            CHECK(IDirectDrawSurface_Release(parent) == 0, "parent Release implicit second");
        }
        CHECK(gdi_count() == base_gdi, "GDI leak in implicit zbuf order=%d: base=%lu now=%lu", order, base_gdi, gdi_count());
    }

    /* Re-attaching a second z-buffer must release the first, and self-reattach must not free */
    {
        IDirectDrawSurface* parent = make_offscreen(dd, 16, 16, 0);
        IDirectDrawSurface* z1 = make_offscreen(dd, 16, 16, DDSCAPS_ZBUFFER | DDSCAPS_VIDEOMEMORY);
        CHECK(IDirectDrawSurface_AddAttachedSurface(parent, z1) == DD_OK, "attach z1");
        CHECK(IDirectDrawSurface_Release(z1) == 1, "drop caller ref to z1");
        DWORD gdi_one = gdi_count();

        IDirectDrawSurface* z2 = make_offscreen(dd, 16, 16, DDSCAPS_ZBUFFER | DDSCAPS_VIDEOMEMORY);
        CHECK(IDirectDrawSurface_AddAttachedSurface(parent, z2) == DD_OK, "replace with z2");
        CHECK(IDirectDrawSurface_Release(z2) == 1, "drop caller ref to z2");
        CHECK(gdi_count() == gdi_one, "replaced z1 leaked GDI objects: expected=%lu now=%lu", gdi_one, gdi_count());

        /* Self-reattach when refs == 1 must keep z2 alive */
        CHECK(IDirectDrawSurface_AddAttachedSurface(parent, z2) == DD_OK, "self-reattach z2");
        CHECK(softdd_surf(z2)->refs == 1, "z2 refs after self-reattach+replace expected 1, got %ld", softdd_surf(z2)->refs);
        CHECK(IDirectDrawSurface_Release(parent) == 0, "parent Release after replace");
        CHECK(gdi_count() == base_gdi, "GDI leak after zbuf replace: base=%lu now=%lu", base_gdi, gdi_count());
    }

    /* Full primary -> back -> zbuf chain in both release orders */
    for (int order = 0; order < 2; order++) {
        IDirectDrawSurface* primary = make_primary(dd, 1);
        DDSCAPS back_caps = { DDSCAPS_BACKBUFFER };
        DDSCAPS z_caps = { DDSCAPS_ZBUFFER };
        IDirectDrawSurface *back = NULL, *z = NULL;
        CHECK(IDirectDrawSurface_GetAttachedSurface(primary, &back_caps, &back) == DD_OK, "chain back");
        CHECK(IDirectDrawSurface_GetAttachedSurface(back, &z_caps, &z) == DD_OK, "chain z");
        if (order == 0) {
            CHECK(IDirectDrawSurface_Release(primary) == 0, "chain primary first");
            CHECK(IDirectDrawSurface_Release(back) == 0, "chain back second");
            CHECK(IDirectDrawSurface_Release(z) == 0, "chain z third");
        } else {
            CHECK(IDirectDrawSurface_Release(z) == 1, "chain z first");
            CHECK(IDirectDrawSurface_Release(back) == 1, "chain back second");
            CHECK(IDirectDrawSurface_Release(primary) == 0, "chain primary third");
        }
        CHECK(gdi_count() == base_gdi, "GDI leak in primary->back->zbuf order=%d: base=%lu now=%lu", order, base_gdi, gdi_count());
    }

    IDirectDraw_Release(dd);
}

/* ---- 6. Palette & Clipper COM lifetimes + GDI DIB sync ---- */

typedef struct {
    IDirectDrawPaletteVtbl* lpVtbl;
    LONG refs;
    int destroyed;
} MockPal;

static HRESULT WINAPI mp_QI(IDirectDrawPalette* t, REFIID r, LPVOID* o) { (void)t; (void)r; *o = NULL; return E_NOINTERFACE; }
static ULONG WINAPI mp_AddRef(IDirectDrawPalette* t) { return ++((MockPal*)t)->refs; }
static ULONG WINAPI mp_Release(IDirectDrawPalette* t) {
    MockPal* m = (MockPal*)t;
    LONG n = --m->refs;
    if (n == 0) m->destroyed++;
    return (ULONG)n;
}
static HRESULT WINAPI mp_GetCaps(IDirectDrawPalette* t, LPDWORD c) { (void)t; (void)c; return DD_OK; }
static HRESULT WINAPI mp_GetEntries(IDirectDrawPalette* t, DWORD f, DWORD b, DWORD n, LPPALETTEENTRY e) {
    (void)t; (void)f; (void)b; (void)n; (void)e; return DD_OK;
}
static HRESULT WINAPI mp_Init(IDirectDrawPalette* t, LPDIRECTDRAW d, DWORD f, LPPALETTEENTRY e) {
    (void)t; (void)d; (void)f; (void)e; return DDERR_ALREADYINITIALIZED;
}
static HRESULT WINAPI mp_SetEntries(IDirectDrawPalette* t, DWORD f, DWORD b, DWORD n, LPPALETTEENTRY e) {
    (void)t; (void)f; (void)b; (void)n; (void)e; return DD_OK;
}
static IDirectDrawPaletteVtbl mock_pal_vt = { mp_QI, mp_AddRef, mp_Release, mp_GetCaps, mp_GetEntries, mp_Init, mp_SetEntries };

typedef struct {
    IDirectDrawClipperVtbl* lpVtbl;
    LONG refs;
    int destroyed;
} MockClip;

static HRESULT WINAPI mc_QI(IDirectDrawClipper* t, REFIID r, LPVOID* o) { (void)t; (void)r; *o = NULL; return E_NOINTERFACE; }
static ULONG WINAPI mc_AddRef(IDirectDrawClipper* t) { return ++((MockClip*)t)->refs; }
static ULONG WINAPI mc_Release(IDirectDrawClipper* t) {
    MockClip* m = (MockClip*)t;
    LONG n = --m->refs;
    if (n == 0) m->destroyed++;
    return (ULONG)n;
}
static HRESULT WINAPI mc_GetClipList(IDirectDrawClipper* t, LPRECT r, LPRGNDATA d, LPDWORD n) { (void)t; (void)r; (void)d; (void)n; return DDERR_UNSUPPORTED; }
static HRESULT WINAPI mc_GetHWnd(IDirectDrawClipper* t, HWND* w) { (void)t; (void)w; return DD_OK; }
static HRESULT WINAPI mc_Init(IDirectDrawClipper* t, LPDIRECTDRAW d, DWORD f) { (void)t; (void)d; (void)f; return DDERR_ALREADYINITIALIZED; }
static HRESULT WINAPI mc_IsChanged(IDirectDrawClipper* t, BOOL* b) { (void)t; (void)b; return DD_OK; }
static HRESULT WINAPI mc_SetClipList(IDirectDrawClipper* t, LPRGNDATA d, DWORD f) { (void)t; (void)d; (void)f; return DD_OK; }
static HRESULT WINAPI mc_SetHWnd(IDirectDrawClipper* t, DWORD f, HWND w) { (void)t; (void)f; (void)w; return DD_OK; }
static IDirectDrawClipperVtbl mock_clip_vt = { mc_QI, mc_AddRef, mc_Release, mc_GetClipList, mc_GetHWnd, mc_Init, mc_IsChanged, mc_SetClipList, mc_SetHWnd };

static void test_lifetime_palette_and_clipper(void) {
    IDirectDraw* dd = make_dd(32, 24, 8);
    DWORD base_gdi = gdi_count();

    /* Mock palette: surface released before caller releases palette */
    {
        MockPal p = { &mock_pal_vt, 1, 0 };
        IDirectDrawSurface* s = make_offscreen(dd, 8, 8, 0);
        IDirectDrawPalette* got = NULL;
        CHECK(IDirectDrawSurface_GetPalette(s, &got) == DDERR_NOPALETTEATTACHED, "no palette initially");
        CHECK(IDirectDrawSurface_SetPalette(s, (LPDIRECTDRAWPALETTE)&p) == DD_OK, "SetPalette");
        CHECK(p.refs == 2 && p.destroyed == 0, "pal refs expected 2, got %ld", p.refs);
        CHECK(IDirectDrawSurface_GetPalette(s, &got) == DD_OK && got == (LPDIRECTDRAWPALETTE)&p, "GetPalette");
        CHECK(p.refs == 3, "GetPalette should AddRef: got %ld", p.refs);
        IDirectDrawPalette_Release(got);
        CHECK(p.refs == 2, "after GetPalette Release: got %ld", p.refs);

        CHECK(IDirectDrawSurface_Release(s) == 0, "surface Release releases its pal ref");
        CHECK(p.refs == 1 && p.destroyed == 0, "pal still alive for caller: refs=%ld destroyed=%d", p.refs, p.destroyed);
        IDirectDrawPalette_Release((LPDIRECTDRAWPALETTE)&p);
        CHECK(p.refs == 0 && p.destroyed == 1, "pal destroyed on final Release");
    }

    /* Mock palette: caller releases palette before surface, plus self-reattach/replace/detach */
    {
        MockPal p1 = { &mock_pal_vt, 1, 0 };
        MockPal p2 = { &mock_pal_vt, 1, 0 };
        IDirectDrawSurface* s = make_offscreen(dd, 8, 8, 0);
        CHECK(IDirectDrawSurface_SetPalette(s, (LPDIRECTDRAWPALETTE)&p1) == DD_OK, "SetPalette p1");
        CHECK(IDirectDrawSurface_SetPalette(s, (LPDIRECTDRAWPALETTE)&p1) == DD_OK, "SetPalette p1 again");
        CHECK(p1.refs == 2 && p1.destroyed == 0, "self-SetPalette refs=%ld destroyed=%d", p1.refs, p1.destroyed);

        IDirectDrawPalette_Release((LPDIRECTDRAWPALETTE)&p1);
        CHECK(p1.refs == 1 && p1.destroyed == 0, "p1 stays alive while attached to surface");

        CHECK(IDirectDrawSurface_SetPalette(s, (LPDIRECTDRAWPALETTE)&p2) == DD_OK, "replace p1 with p2");
        CHECK(p1.refs == 0 && p1.destroyed == 1, "p1 destroyed on replace");
        CHECK(p2.refs == 2 && p2.destroyed == 0, "p2 refs=%ld", p2.refs);

        CHECK(IDirectDrawSurface_SetPalette(s, NULL) == DD_OK, "detach p2");
        CHECK(p2.refs == 1 && p2.destroyed == 0, "p2 detached");
        IDirectDrawPalette_Release((LPDIRECTDRAWPALETTE)&p2);
        CHECK(p2.destroyed == 1, "p2 destroyed on caller Release");
        IDirectDrawSurface_Release(s);
    }

    /* Real CreatePalette + SetEntries/GetEntries bounds + GDI DIB color table sync */
    {
        PALETTEENTRY entries[256];
        for (int i = 0; i < 256; i++) {
            entries[i].peRed = (BYTE)i;
            entries[i].peGreen = (BYTE)(255 - i);
            entries[i].peBlue = (BYTE)((i * 3) & 0xFF);
            entries[i].peFlags = 0;
        }
        IDirectDrawPalette* pal = NULL;
        CHECK(IDirectDraw_CreatePalette(dd, DDPCAPS_8BIT, entries, &pal, NULL) == DD_OK && pal != NULL, "CreatePalette");

        PALETTEENTRY tmp[10];
        CHECK(IDirectDrawPalette_GetEntries(pal, 0, 250, 10, tmp) == DDERR_INVALIDPARAMS, "GetEntries out of bounds");
        CHECK(IDirectDrawPalette_SetEntries(pal, 0, 250, 10, tmp) == DDERR_INVALIDPARAMS, "SetEntries out of bounds");
        CHECK(IDirectDrawPalette_GetEntries(pal, 0, 0, 1, NULL) == DDERR_INVALIDPARAMS, "GetEntries NULL");

        IDirectDrawSurface* s = make_offscreen(dd, 8, 8, 0);
        CHECK(IDirectDrawSurface_SetPalette(s, pal) == DD_OK, "SetPalette real");
        HDC dc = NULL;
        CHECK(IDirectDrawSurface_GetDC(s, &dc) == DD_OK && dc != NULL, "GetDC with palette");
        RGBQUAD q[256];
        CHECK(GetDIBColorTable(dc, 0, 256, q) == 256, "GetDIBColorTable");
        CHECK(q[17].rgbRed == 17 && q[17].rgbGreen == 238 && q[17].rgbBlue == 51,
              "DIB color table entry 17 mismatch: %u,%u,%u", q[17].rgbRed, q[17].rgbGreen, q[17].rgbBlue);
        IDirectDrawSurface_ReleaseDC(s, dc);

        /* Release palette first, then surface */
        CHECK(IDirectDrawPalette_Release(pal) == 1, "real pal Release before surface");
        CHECK(IDirectDrawSurface_Release(s) == 0, "surface Release frees real pal");
    }

    /* Mock clipper lifetimes in both orders + GetClipper AddRef */
    {
        MockClip c1 = { &mock_clip_vt, 1, 0 };
        MockClip c2 = { &mock_clip_vt, 1, 0 };
        IDirectDrawSurface* s = make_offscreen(dd, 8, 8, 0);
        IDirectDrawClipper* got = NULL;
        CHECK(IDirectDrawSurface_GetClipper(s, &got) == DDERR_NOCLIPPERATTACHED, "no clipper initially");
        CHECK(IDirectDrawSurface_SetClipper(s, (LPDIRECTDRAWCLIPPER)&c1) == DD_OK, "SetClipper c1");
        CHECK(IDirectDrawSurface_GetClipper(s, &got) == DD_OK && got == (LPDIRECTDRAWCLIPPER)&c1, "GetClipper");
        CHECK(c1.refs == 3, "GetClipper AddRef: %ld", c1.refs);
        IDirectDrawClipper_Release(got);
        IDirectDrawClipper_Release((LPDIRECTDRAWCLIPPER)&c1);
        CHECK(c1.refs == 1 && c1.destroyed == 0, "c1 alive while attached");

        CHECK(IDirectDrawSurface_SetClipper(s, (LPDIRECTDRAWCLIPPER)&c2) == DD_OK, "replace c1 with c2");
        CHECK(c1.destroyed == 1 && c2.refs == 2, "c1 freed on replace, c2 refs=%ld", c2.refs);
        CHECK(IDirectDrawSurface_Release(s) == 0, "surface Release releases c2");
        CHECK(c2.refs == 1 && c2.destroyed == 0, "c2 stays alive for caller");
        IDirectDrawClipper_Release((LPDIRECTDRAWCLIPPER)&c2);
        CHECK(c2.destroyed == 1, "c2 freed on final Release");
    }

    CHECK(gdi_count() == base_gdi, "GDI leak after palette/clipper tests: base=%lu now=%lu", base_gdi, gdi_count());
    IDirectDraw_Release(dd);
}

/* ---- 7. Exit code 6 & diagnostics on CreateDIBSection / popen failure ---- */

static int run_child_dib_fail(void) {
    IDirectDraw* dd = make_dd(800, 600, 8);
    DDSURFACEDESC d = { sizeof d };
    d.dwFlags = DDSD_CAPS | DDSD_WIDTH | DDSD_HEIGHT;
    d.ddsCaps.dwCaps = DDSCAPS_OFFSCREENPLAIN;
    d.dwWidth = 0;
    d.dwHeight = 0;
    IDirectDrawSurface* s = NULL;
    IDirectDraw_CreateSurface(dd, &d, &s, NULL);
    return 99;   /* unreachable: surf_new must exit(6) */
}

static void test_resource_exit_code_6(void) {
    char self[MAX_PATH], cmd[2 * MAX_PATH], out[8192];
    GetModuleFileNameA(NULL, self, MAX_PATH);
    _snprintf(cmd, sizeof cmd, "\"\"%s\" --fail-dib 2>&1\"", self);
    FILE* p = _popen(cmd, "r");
    CHECK(p != NULL, "_popen child --fail-dib");
    if (!p) return;
    size_t n = fread(out, 1, sizeof out - 1, p);
    out[n] = 0;
    int rc = _pclose(p);
    CHECK(rc == 6, "expected exit code 6 on CreateDIBSection failure, got %d\noutput:\n%s", rc, out);
    CHECK(strstr(out, "[softdd] CreateDIBSection 0x0") != NULL, "missing CreateDIBSection 0x0 message:\n%s", out);
    CHECK(strstr(out, "failed") != NULL, "missing 'failed' in log:\n%s", out);
    CHECK(strstr(out, "err=") != NULL, "missing err= in log:\n%s", out);
    CHECK(strstr(out, "gdi=") != NULL, "missing gdi= in log:\n%s", out);
    CHECK(strstr(out, "user=") != NULL, "missing user= in log:\n%s", out);
}

static DWORD g_fake_hz;
static DWORD fake_query_hz(HWND hwnd) { (void)hwnd; return g_fake_hz; }

static void test_monitor_frequency(void) {
    printf("monitor_frequency...\n");
    void* out = NULL;
    IDirectDraw* dd = NULL;
    IDirectDraw2* dd2 = NULL;
    DWORD hz = 0, hz2 = 0;
    CHECK(softdd_create(&out) == DD_OK && out != NULL, "softdd_create failed");
    dd = (IDirectDraw*)out;
    CHECK(IDirectDraw_QueryInterface(dd, &IID_IDirectDraw2, (void**)&dd2) == DD_OK && dd2 != NULL, "QI DD2 failed");

    CHECK(IDirectDraw_GetMonitorFrequency(dd, NULL) == DDERR_INVALIDPARAMS, "NULL pointer did not return DDERR_INVALIDPARAMS");

    /* Headless mode always reports 60 even when OS/hook reports something else. */
    softdd_headless = 1;
    softdd_test_query_hz = fake_query_hz;
    g_fake_hz = 144;
    CHECK(IDirectDraw_GetMonitorFrequency(dd, &hz) == DD_OK && hz == 60, "headless expected 60, got %lu", (unsigned long)hz);

    /* Non-headless uses injected or OS query, falling back to 60 for out-of-range values. */
    softdd_headless = 0;
    CHECK(IDirectDraw_GetMonitorFrequency(dd, &hz) == DD_OK && hz == 144, "hook expected 144, got %lu", (unsigned long)hz);
    CHECK(IDirectDraw2_GetMonitorFrequency(dd2, &hz2) == DD_OK && hz2 == 144, "DD2 expected 144, got %lu", (unsigned long)hz2);

    g_fake_hz = 75;
    CHECK(IDirectDraw_GetMonitorFrequency(dd, &hz) == DD_OK && hz == 75, "hook expected 75, got %lu", (unsigned long)hz);

    const DWORD bad[] = { 0, 1, 10, 2000 };
    for (size_t i = 0; i < sizeof bad / sizeof bad[0]; i++) {
        g_fake_hz = bad[i];
        hz = 0;
        CHECK(IDirectDraw_GetMonitorFrequency(dd, &hz) == DD_OK && hz == 60,
              "bad hz %lu fallback expected 60, got %lu", (unsigned long)bad[i], (unsigned long)hz);
    }

    softdd_test_query_hz = NULL;
    CHECK(IDirectDraw_GetMonitorFrequency(dd, &hz) == DD_OK, "OS query GetMonitorFrequency failed");
    CHECK(hz >= 24 && hz <= 1000, "OS hz %lu out of range", (unsigned long)hz);
    CHECK(IDirectDraw2_GetMonitorFrequency(dd2, &hz2) == DD_OK && hz2 == hz,
          "DD2 OS hz %lu != DD1 %lu", (unsigned long)hz2, (unsigned long)hz);

    softdd_headless = 1;
    IDirectDraw2_Release(dd2);
    IDirectDraw_Release(dd);
}

int main(int argc, char** argv) {
    softdd_headless = 1;
    if (argc > 1 && !strcmp(argv[1], "--fail-dib")) return run_child_dib_fail();

    test_blt_1to1_and_clip();
    test_blt_overlap_scroll();
    test_blt_colorkey();
    test_lifetime_backbuffer();
    test_lifetime_zbuf();
    test_lifetime_palette_and_clipper();
    test_monitor_frequency();
    test_resource_exit_code_6();

    printf(fails ? "%d FAILED\n" : "OK\n", fails);
    return fails != 0;
}
