/* Host presentation preferences: remembered interactive window size, scaler
 * filter, and fullscreen state in HKCU\Software\swgb-recomp\HostPrefs.
 * Tests (--headless / --keys / --watchdog) neither read nor write this key. */
#ifndef HOSTPREFS_H
#define HOSTPREFS_H

#include <windows.h>
#include <stdlib.h>
#include <limits.h>

#define HOST_PREFS_SUBKEY     "Software\\swgb-recomp\\HostPrefs"
#define HOST_PREF_MIN_W       320
#define HOST_PREF_MIN_H       240
#define HOST_PREF_MAX_DIM     8192
#define HOST_PREF_MAX_FILTER  3

typedef struct host_prefs {
    int has_size;
    int win_w;
    int win_h;
    int has_filter;
    int filter;
    int has_fullscreen;
    int fullscreen;
} host_prefs;

static __inline int host_prefs_valid_size(int w, int h) {
    return w >= HOST_PREF_MIN_W && w <= HOST_PREF_MAX_DIM &&
           h >= HOST_PREF_MIN_H && h <= HOST_PREF_MAX_DIM;
}

static __inline int host_prefs_valid_filter(int f) {
    return f >= 0 && f <= HOST_PREF_MAX_FILTER;
}

static __inline int host_prefs_parse_size(const char* s, int* out_w, int* out_h) {
    char* end = NULL;
    long w, h;
    if (!s || s[0] < '0' || s[0] > '9') return 0;
    w = strtol(s, &end, 10);
    if (!end || (*end != 'x' && *end != 'X')) return 0;
    end++;
    if (*end < '0' || *end > '9') return 0;
    h = strtol(end, &end, 10);
    if (!end || *end != '\0') return 0;
    if (w < HOST_PREF_MIN_W || w > HOST_PREF_MAX_DIM ||
        h < HOST_PREF_MIN_H || h > HOST_PREF_MAX_DIM)
        return 0;
    if (out_w) *out_w = (int)w;
    if (out_h) *out_h = (int)h;
    return 1;
}

static __inline int host_prefs_read_dword(HKEY k, const char* name, DWORD* out) {
    DWORD type = 0, val = 0, sz = sizeof val;
    if (RegQueryValueExA(k, name, NULL, &type, (BYTE*)&val, &sz) != ERROR_SUCCESS) return 0;
    if (type != REG_DWORD || sz != sizeof val) return 0;
    *out = val;
    return 1;
}

static __inline int host_prefs_load_key(HKEY root, const char* subkey, int disabled, host_prefs* out) {
    HKEY k = NULL;
    DWORD w = 0, h = 0, flt = 0, fs = 0;
    if (out) {
        out->has_size = 0; out->win_w = 0; out->win_h = 0;
        out->has_filter = 0; out->filter = 0;
        out->has_fullscreen = 0; out->fullscreen = 0;
    }
    if (disabled || !out || !subkey) return 0;
    if (RegOpenKeyExA(root, subkey, 0, KEY_READ, &k) != ERROR_SUCCESS) return 0;
    if (host_prefs_read_dword(k, "WindowWidth", &w) &&
        host_prefs_read_dword(k, "WindowHeight", &h) &&
        w <= INT_MAX && h <= INT_MAX &&
        host_prefs_valid_size((int)w, (int)h)) {
        out->has_size = 1;
        out->win_w = (int)w;
        out->win_h = (int)h;
    }
    if (host_prefs_read_dword(k, "Filter", &flt) &&
        flt <= INT_MAX && host_prefs_valid_filter((int)flt)) {
        out->has_filter = 1;
        out->filter = (int)flt;
    }
    if (host_prefs_read_dword(k, "Fullscreen", &fs) && (fs == 0 || fs == 1)) {
        out->has_fullscreen = 1;
        out->fullscreen = (int)fs;
    }
    RegCloseKey(k);
    return 1;
}

static __inline int host_prefs_save_key(HKEY root, const char* subkey, int disabled, const host_prefs* in) {
    HKEY k = NULL;
    if (disabled || !in || !subkey) return 0;
    if (RegCreateKeyExA(root, subkey, 0, NULL, 0, KEY_WRITE, NULL, &k, NULL) != ERROR_SUCCESS) return 0;
    if (in->has_size && host_prefs_valid_size(in->win_w, in->win_h)) {
        DWORD w = (DWORD)in->win_w, h = (DWORD)in->win_h;
        RegSetValueExA(k, "WindowWidth", 0, REG_DWORD, (const BYTE*)&w, sizeof w);
        RegSetValueExA(k, "WindowHeight", 0, REG_DWORD, (const BYTE*)&h, sizeof h);
    }
    if (in->has_filter && host_prefs_valid_filter(in->filter)) {
        DWORD flt = (DWORD)in->filter;
        RegSetValueExA(k, "Filter", 0, REG_DWORD, (const BYTE*)&flt, sizeof flt);
    }
    if (in->has_fullscreen) {
        DWORD fs = in->fullscreen ? 1 : 0;
        RegSetValueExA(k, "Fullscreen", 0, REG_DWORD, (const BYTE*)&fs, sizeof fs);
    }
    RegCloseKey(k);
    return 1;
}

static __inline int host_prefs_load(int disabled, host_prefs* out) {
    return host_prefs_load_key(HKEY_CURRENT_USER, HOST_PREFS_SUBKEY, disabled, out);
}

static __inline int host_prefs_save(int disabled, const host_prefs* in) {
    return host_prefs_save_key(HKEY_CURRENT_USER, HOST_PREFS_SUBKEY, disabled, in);
}

typedef struct host_pref_cli {
    int has_scale;
    int has_res;
    int has_size;
    int size_w;
    int size_h;
    int has_filter;
    int filter;
    int has_fullscreen;
    int fullscreen;   /* 1 for --fullscreen, 0 for --windowed */
} host_pref_cli;

/* Merge persisted prefs with explicit CLI flags; CLI always wins. */
static __inline host_prefs host_prefs_resolve(const host_prefs* loaded, const host_pref_cli* cli, int disabled) {
    host_prefs out;
    out.has_size = 0; out.win_w = 0; out.win_h = 0;
    out.has_filter = 0; out.filter = 0;
    out.has_fullscreen = 0; out.fullscreen = 0;
    if (!disabled && loaded) out = *loaded;
    if (!cli) return out;
    if (cli->has_size && host_prefs_valid_size(cli->size_w, cli->size_h)) {
        out.has_size = 1;
        out.win_w = cli->size_w;
        out.win_h = cli->size_h;
    } else if (cli->has_scale || cli->has_res) {
        out.has_size = 0;
        out.win_w = 0;
        out.win_h = 0;
    }
    if (cli->has_filter && host_prefs_valid_filter(cli->filter)) {
        out.has_filter = 1;
        out.filter = cli->filter;
    }
    if (cli->has_fullscreen) {
        out.has_fullscreen = 1;
        out.fullscreen = cli->fullscreen ? 1 : 0;
    }
    return out;
}

#endif
