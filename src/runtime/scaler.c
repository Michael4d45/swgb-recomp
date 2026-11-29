/*
 * scaler: the game's frame -> the 0x00RRGGBB picture present.c draws, and
 * which rows of it changed since the last one.
 *
 * What it costs matters: it runs on the game thread for every shown frame,
 * up to the display's refresh (180 a second here), and the old one-pass
 * bilinear took 3 ms a frame at 1080p and 11 ms at 4K. So:
 *
 *  - Only what changed. The frame is compared with the last one, row by row
 *    (with the palette, the sizes and the filter); unchanged rows are not
 *    converted, scaled or drawn again. In game, 9 to 30 frames a second differ
 *    from the one before, and often only where the cursor moved.
 *  - Separable. Each source row is scaled across once, into a row cache;
 *    each picture row is then a copy of one cached row (the "sharp" filter
 *    keeps most rows whole) or a blend of two (SSE2, four pixels at once).
 *  - 1:1 (the game at the window's size: --res desktop fullscreen) is the
 *    converted frame itself.
 *
 * The result is bit for bit the old scaler's (tools/present_bench.c checks
 * it): the same axis tables, the same 8-bit weights and rounding.
 */
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <emmintrin.h>
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "present.h"
#include "scaler.h"

static void* grow(void* p, size_t* cap, size_t n) {
    if (*cap >= n) return p;
    free(p);
    p = malloc(n);
    *cap = p ? n : 0;
    return p;
}

/* One axis: for each destination pixel, the two source pixels and the weight
 * (0..256) of the second. The same arithmetic as the old present.c's. */
static void axis_build(scaler_axis_t* a, int dn, int sn, int mode) {
    if (a->cap < dn) {
        free(a->i0); free(a->i1); free(a->w);
        a->i0 = (int*)malloc(dn * sizeof(int)); a->i1 = (int*)malloc(dn * sizeof(int)); a->w = (int*)malloc(dn * sizeof(int));
        a->cap = a->i0 && a->i1 && a->w ? dn : 0;
        if (!a->cap) return;
    }
    a->n = dn;
    float sharp = (float)dn / sn;   /* texel edges stay one destination pixel wide */
    for (int d = 0; d < dn; d++) {
        if (mode == PRES_NEAREST || mode == PRES_INTEGER) {
            int s = (int)(((int64_t)(2 * d + 1) * sn) / (2 * (int64_t)dn));
            a->i0[d] = a->i1[d] = s < sn - 1 ? s : sn - 1;
            a->w[d] = 0;
            continue;
        }
        float sx = ((float)d + 0.5f) * sn / dn - 0.5f;
        int x0 = (int)floorf(sx);
        float fr = sx - (float)x0;
        if (x0 < 0) { x0 = 0; fr = 0; }
        int x1 = x0 + 1;
        if (x1 >= sn) { x0 = x1 = sn - 1; fr = 0; }
        if (mode == PRES_SHARP && sharp > 1.0f) {
            fr = (fr - 0.5f) * sharp + 0.5f;
            fr = fr < 0 ? 0 : fr > 1 ? 1 : fr;
        }
        a->i0[d] = x0; a->i1[d] = x1; a->w[d] = (int)(fr * 256.0f + 0.5f);
    }
}

static inline uint32_t lerp(uint32_t a, uint32_t b, uint32_t w) {   /* w 0..256 */
    uint32_t rb = (((a & 0xFF00FFu) * (256 - w) + (b & 0xFF00FFu) * w) >> 8) & 0xFF00FFu;
    uint32_t g = (((a & 0x00FF00u) * (256 - w) + (b & 0x00FF00u) * w) >> 8) & 0x00FF00u;
    return rb | g;
}

/* o = lerp(a, b, w) for n pixels, 0 < w < 256. Per channel the same as lerp():
 * (a*(256-w) + b*w) >> 8, which fits 16 bits (255*256). */
static void blend_row(uint32_t* o, const uint32_t* a, const uint32_t* b, int n, uint32_t w) {
    int x = 0;
    __m128i wa = _mm_set1_epi16((short)(256 - w)), wb = _mm_set1_epi16((short)w), z = _mm_setzero_si128();
    __m128i keep = _mm_set1_epi32(0x00FFFFFF);
    for (; x + 4 <= n; x += 4) {
        __m128i va = _mm_loadu_si128((const __m128i*)(a + x)), vb = _mm_loadu_si128((const __m128i*)(b + x));
        __m128i lo = _mm_add_epi16(_mm_mullo_epi16(_mm_unpacklo_epi8(va, z), wa), _mm_mullo_epi16(_mm_unpacklo_epi8(vb, z), wb));
        __m128i hi = _mm_add_epi16(_mm_mullo_epi16(_mm_unpackhi_epi8(va, z), wa), _mm_mullo_epi16(_mm_unpackhi_epi8(vb, z), wb));
        __m128i r = _mm_packus_epi16(_mm_srli_epi16(lo, 8), _mm_srli_epi16(hi, 8));
        _mm_storeu_si128((__m128i*)(o + x), _mm_and_si128(r, keep));
    }
    for (; x < n; x++) o[x] = lerp(a[x], b[x], w);
}

/* One source row across: d (dw pixels) from s. */
static void scale_row(uint32_t* d, const uint32_t* s, const scaler_axis_t* ax) {
    const int* i0 = ax->i0, *i1 = ax->i1, *w = ax->w;
    for (int x = 0, n = ax->n; x < n; x++) {
        uint32_t wx = (uint32_t)w[x];
        d[x] = !wx ? s[i0[x]] : wx == 256 ? s[i1[x]] : lerp(s[i0[x]], s[i1[x]], wx);
    }
}

/* One source row of the frame -> 0x00RRGGBB. */
static void convert_row(const scaler_t* sc, const uint8_t* s, uint32_t* o, int w, int bpp) {
    if (bpp == 8) {
        const uint32_t* lut = sc->lut;
        for (int x = 0; x < w; x++) o[x] = lut[s[x]];
    } else if (bpp == 32) {
        memcpy(o, s, (size_t)w * 4);
    } else {
        for (int x = 0; x < w; x++) {
            uint32_t v = ((const uint16_t*)s)[x], r = v >> 11, g = (v >> 5) & 63, b = v & 31;
            o[x] = ((r << 3 | r >> 2) << 16) | ((g << 2 | g >> 4) << 8) | (b << 3 | b >> 2);
        }
    }
}

/* Append dirty picture row y to coalesced [y0, y1) upload bands. Small gaps
 * are merged so nearby sprites do not multiply GDI/D3D uploads; exceeding cap
 * sets *overflow so the caller collapses to [0, dh) without re-converting
 * unchanged interior rows. */
static inline void band_add(scaler_band_t* bands, int cap, int* n, int* overflow, int y) {
    if (*overflow) return;
    if (cap <= 0) { *overflow = 1; return; }
    if (*n > 0 && y - bands[*n - 1].y1 < SCALER_BAND_GAP) {
        bands[*n - 1].y1 = y + 1;
        return;
    }
    if (*n < cap) {
        bands[*n].y0 = y;
        bands[*n].y1 = y + 1;
        (*n)++;
    } else {
        *overflow = 1;
    }
}

int scaler_run(scaler_t* sc, const uint8_t* bits, int w, int h, int pitch, int bpp, const PALETTEENTRY* pal,
               int dw, int dh, int mode, int force, scaler_band_t* bands, int max_bands, int* nbands) {
    if (nbands) *nbands = 0;
    if ((bpp != 8 && bpp != 16 && bpp != 32) || w <= 0 || h <= 0 || dw <= 0 || dh <= 0) return 0;
    size_t row = (size_t)w * (bpp / 8);
    int fresh = force || w != sc->w || h != sc->h || bpp != sc->bpp || dw != sc->dw || dh != sc->dh || mode != sc->mode;

    /* the palette: a new one is a new picture */
    uint32_t lut[256];
    if (bpp == 8) {
        for (int i = 0; i < 256; i++)
            lut[i] = pal ? ((uint32_t)pal[i].peRed << 16) | ((uint32_t)pal[i].peGreen << 8) | pal[i].peBlue
                         : (uint32_t)i * 0x010101u;
        if (memcmp(lut, sc->lut, sizeof lut)) { memcpy(sc->lut, lut, sizeof lut); fresh = 1; }
    }
    if (fresh) {
        sc->src = (uint32_t*)grow(sc->src, &sc->src_cap, (size_t)w * h * 4);
        sc->prev = (uint8_t*)grow(sc->prev, &sc->prev_cap, row * h);
        if (!sc->src || !sc->prev) { sc->w = 0; return 0; }
        sc->w = w; sc->h = h; sc->bpp = bpp; sc->dw = dw; sc->dh = dh; sc->mode = mode;
        sc->one = dw == w && dh == h;
        if (!sc->one) {
            axis_build(&sc->ax, dw, w, mode);
            axis_build(&sc->ay, dh, h, mode);
            sc->dirty = (uint8_t*)grow(sc->dirty, &sc->dirty_cap, (size_t)h);
            sc->rows = (uint32_t*)grow(sc->rows, &sc->rows_cap, (size_t)dw * h * 4);
            sc->img = (uint32_t*)grow(sc->img, &sc->img_cap, (size_t)dw * dh * 4);
            if (!sc->ax.cap || !sc->ay.cap || !sc->dirty || !sc->rows || !sc->img) { sc->w = 0; return 0; }
        }
    }

    int cap = bands && max_bands > 0 ? max_bands : 0;
    if (fresh) {
        for (int y = 0; y < h; y++) {
            const uint8_t* s = bits + (size_t)y * pitch;
            uint32_t* o = sc->src + (size_t)y * w;
            memcpy(sc->prev + (size_t)y * row, s, row);
            convert_row(sc, s, o, w, bpp);
            if (!sc->one) scale_row(sc->rows + (size_t)y * dw, o, &sc->ax);
        }
        if (!sc->one) {
            for (int y = 0; y < dh; y++) {
                uint32_t wy = (uint32_t)sc->ay.w[y];
                const uint32_t* r0 = sc->rows + (size_t)sc->ay.i0[y] * dw;
                const uint32_t* r1 = sc->rows + (size_t)sc->ay.i1[y] * dw;
                uint32_t* o = sc->img + (size_t)y * dw;
                if (!wy) memcpy(o, r0, (size_t)dw * 4);
                else if (wy == 256) memcpy(o, r1, (size_t)dw * 4);
                else blend_row(o, r0, r1, dw, wy);
            }
        }
        if (cap) { bands[0].y0 = 0; bands[0].y1 = dh; }
        if (nbands) *nbands = 1;
        return 1;
    }

    /* Convert each changed row immediately while it is still hot in cache from
     * memcmp; unchanged interior rows are never converted, scaled or uploaded. */
    int n = 0, overflow = 0;
    if (sc->one) {
        for (int y = 0; y < h; y++) {
            const uint8_t* s = bits + (size_t)y * pitch;
            uint8_t* p = sc->prev + (size_t)y * row;
            if (!memcmp(s, p, row)) continue;
            memcpy(p, s, row);
            convert_row(sc, s, sc->src + (size_t)y * w, w, bpp);
            band_add(bands, cap, &n, &overflow, y);
        }
        if (overflow) {
            if (cap) { bands[0].y0 = 0; bands[0].y1 = dh; }
            n = 1;
        }
        if (nbands) *nbands = n;
        return 1;
    }

    int any = 0;
    memset(sc->dirty, 0, (size_t)h);
    for (int y = 0; y < h; y++) {
        const uint8_t* s = bits + (size_t)y * pitch;
        uint8_t* p = sc->prev + (size_t)y * row;
        if (!memcmp(s, p, row)) continue;
        memcpy(p, s, row);
        uint32_t* o = sc->src + (size_t)y * w;
        convert_row(sc, s, o, w, bpp);
        scale_row(sc->rows + (size_t)y * dw, o, &sc->ax);
        sc->dirty[y] = 1;
        any = 1;
    }
    if (!any) return 1;   /* nothing new */

    /* Down: only picture rows whose vertical filter taps touch a changed source row. */
    for (int y = 0; y < dh; y++) {
        int i0 = sc->ay.i0[y], i1 = sc->ay.i1[y];
        uint32_t wy = (uint32_t)sc->ay.w[y];
        int hit = !wy ? sc->dirty[i0] : wy == 256 ? sc->dirty[i1] : (sc->dirty[i0] | sc->dirty[i1]);
        if (!hit) continue;
        const uint32_t* r0 = sc->rows + (size_t)i0 * dw;
        const uint32_t* r1 = sc->rows + (size_t)i1 * dw;
        uint32_t* o = sc->img + (size_t)y * dw;
        if (!wy) memcpy(o, r0, (size_t)dw * 4);
        else if (wy == 256) memcpy(o, r1, (size_t)dw * 4);
        else blend_row(o, r0, r1, dw, wy);
        band_add(bands, cap, &n, &overflow, y);
    }
    if (overflow) {
        if (cap) { bands[0].y0 = 0; bands[0].y1 = dh; }
        n = 1;
    }
    if (nbands) *nbands = n;
    return 1;
}

const uint32_t* scaler_picture(const scaler_t* sc) { return sc->one ? sc->src : sc->img; }
