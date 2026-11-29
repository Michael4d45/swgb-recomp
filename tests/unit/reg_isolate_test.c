/* src/runtime/reg_isolate.c without the game: per-folder HKCU hive seeding
 * preserves existing private values while seeding missing ones, and never
 * mutates the source key. Uses only an isolated scratch subkey under HKCU.
 *
 *   py -3 tools\test.py --level unit        (builds and runs every unit)
 */
#include "reg_isolate.h"
#include "hostprefs.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fails;
#define CHECK(c) do { if (!(c)) { printf("FAIL %s:%d: %s\n", __FILE__, __LINE__, #c); fails++; } } while (0)

static LONG set_dword(HKEY root, const char* sub, const char* name, DWORD val) {
    HKEY k = NULL;
    LONG r = RegCreateKeyExA(root, sub, 0, NULL, 0, KEY_SET_VALUE, NULL, &k, NULL);
    if (r != ERROR_SUCCESS) return r;
    r = RegSetValueExA(k, name, 0, REG_DWORD, (const BYTE*)&val, sizeof val);
    RegCloseKey(k);
    return r;
}

static LONG set_sz(HKEY root, const char* sub, const char* name, const char* val) {
    HKEY k = NULL;
    LONG r = RegCreateKeyExA(root, sub, 0, NULL, 0, KEY_SET_VALUE, NULL, &k, NULL);
    if (r != ERROR_SUCCESS) return r;
    r = RegSetValueExA(k, name, 0, REG_SZ, (const BYTE*)val, (DWORD)strlen(val) + 1);
    RegCloseKey(k);
    return r;
}

static DWORD get_dword(HKEY root, const char* sub, const char* name, DWORD fallback) {
    HKEY k = NULL;
    DWORD val = fallback, sz = sizeof val, type = 0;
    if (RegOpenKeyExA(root, sub, 0, KEY_QUERY_VALUE, &k) != ERROR_SUCCESS) return fallback;
    if (RegQueryValueExA(k, name, NULL, &type, (BYTE*)&val, &sz) != ERROR_SUCCESS || type != REG_DWORD)
        val = fallback;
    RegCloseKey(k);
    return val;
}

static int get_sz(HKEY root, const char* sub, const char* name, char* out, DWORD out_sz) {
    HKEY k = NULL;
    DWORD type = 0, sz = out_sz;
    if (RegOpenKeyExA(root, sub, 0, KEY_QUERY_VALUE, &k) != ERROR_SUCCESS) return 0;
    LONG r = RegQueryValueExA(k, name, NULL, &type, (BYTE*)out, &sz);
    RegCloseKey(k);
    return r == ERROR_SUCCESS && type == REG_SZ;
}

int main(void) {
    char scratch[128], hive_key[192], missing_key[192], preset_key[192];
    static const char src_sub[] = "Software\\LucasArts Entertainment Company LLC";
    static const char game_sub[] = "Software\\LucasArts Entertainment Company LLC\\Star Wars Galactic Battlegrounds\\1.0";
    char san[MAX_PATH + 64], strbuf[128];
    HKEY root = NULL, hive = NULL;

    _snprintf(scratch, sizeof scratch - 1, "Software\\swgb-recomp\\unit-test-%lu", GetCurrentProcessId());
    scratch[sizeof scratch - 1] = 0;
    RegDeleteTreeA(HKEY_CURRENT_USER, scratch);

    /* 1. Path sanitization */
    reg_hive_subkey("A:/Games/star/games/foo-base-0", san, sizeof san);
    CHECK(strcmp(san, "Software\\swgb-recomp\\hives\\A__Games_star_games_foo-base-0") == 0);

    CHECK(RegCreateKeyExA(HKEY_CURRENT_USER, scratch, 0, NULL, 0, KEY_ALL_ACCESS, NULL, &root, NULL) == ERROR_SUCCESS);
    CHECK(set_dword(root, game_sub, "Screen Size", 1280) == ERROR_SUCCESS);
    CHECK(set_dword(root, game_sub, "Music Volume", 5600) == ERROR_SUCCESS);
    CHECK(set_sz(root, game_sub, "Default SWGB Multiplayer Service", "Local (LAN) TCP/IP Connection") == ERROR_SUCCESS);

    /* 2. Fresh hive gets all source keys and values */
    _snprintf(hive_key, sizeof hive_key - 1, "hives\\fresh");
    CHECK(reg_prepare_hive(root, hive_key, src_sub, &hive) == ERROR_SUCCESS);
    CHECK(get_dword(hive, game_sub, "Screen Size", 0) == 1280);
    CHECK(get_dword(hive, game_sub, "Music Volume", 0) == 5600);
    CHECK(get_sz(hive, game_sub, "Default SWGB Multiplayer Service", strbuf, sizeof strbuf) &&
          strcmp(strbuf, "Local (LAN) TCP/IP Connection") == 0);

    /* 3. Subsequent launches preserve modified private Screen Size even if source stays 1280,
     * while seeding newly added missing values and leaving source untouched. */
    CHECK(set_dword(hive, game_sub, "Screen Size", 800) == ERROR_SUCCESS);
    CHECK(set_dword(root, game_sub, "Sound Volume", 3100) == ERROR_SUCCESS);
    RegCloseKey(hive);
    hive = NULL;

    CHECK(reg_prepare_hive(root, hive_key, src_sub, &hive) == ERROR_SUCCESS);
    CHECK(get_dword(hive, game_sub, "Screen Size", 0) == 800);
    CHECK(get_dword(hive, game_sub, "Music Volume", 0) == 5600);
    CHECK(get_dword(hive, game_sub, "Sound Volume", 0) == 3100);
    CHECK(get_dword(root, game_sub, "Screen Size", 0) == 1280);
    RegCloseKey(hive);
    hive = NULL;

    /* 4. A pre-seeded hive (e.g. Screen Size = 800 written by ensure_game) keeps 800
     * and still inherits all other values from source on first launch. */
    _snprintf(preset_key, sizeof preset_key - 1, "hives\\preseeded");
    CHECK(set_dword(root, "hives\\preseeded\\Software\\LucasArts Entertainment Company LLC\\Star Wars Galactic Battlegrounds\\1.0",
                    "Screen Size", 800) == ERROR_SUCCESS);
    CHECK(reg_prepare_hive(root, preset_key, src_sub, &hive) == ERROR_SUCCESS);
    CHECK(get_dword(hive, game_sub, "Screen Size", 0) == 800);
    CHECK(get_dword(hive, game_sub, "Music Volume", 0) == 5600);
    CHECK(get_dword(hive, game_sub, "Sound Volume", 0) == 3100);
    CHECK(get_dword(root, game_sub, "Screen Size", 0) == 1280);
    RegCloseKey(hive);
    hive = NULL;

    /* 5. Missing source key still yields a valid empty hive */
    _snprintf(missing_key, sizeof missing_key - 1, "hives\\nosrc");
    CHECK(reg_prepare_hive(root, missing_key, "Software\\NoSuchSourceKey", &hive) == ERROR_SUCCESS);
    RegCloseKey(hive);

    /* 6. Host presentation prefs: round-trip, bounds, CLI overrides, and headless no-op */
    {
        int w = 0, h = 0;
        CHECK(host_prefs_parse_size("1280x960", &w, &h) && w == 1280 && h == 960);
        CHECK(host_prefs_parse_size("320X240", &w, &h) && w == 320 && h == 240);
        CHECK(!host_prefs_parse_size("100x600", &w, &h));
        CHECK(!host_prefs_parse_size("800x100", &w, &h));
        CHECK(!host_prefs_parse_size("9000x600", &w, &h));
        CHECK(!host_prefs_parse_size("800x600px", &w, &h));
        CHECK(!host_prefs_parse_size("-800x600", &w, &h));

        host_prefs saved = { 1, 1280, 960, 1, 2, 1, 1 };
        host_prefs loaded = { 0 };
        CHECK(host_prefs_save_key(root, "HostPrefs", 0, &saved) == 1);
        CHECK(host_prefs_load_key(root, "HostPrefs", 0, &loaded) == 1);
        CHECK(loaded.has_size && loaded.win_w == 1280 && loaded.win_h == 960);
        CHECK(loaded.has_filter && loaded.filter == 2);
        CHECK(loaded.has_fullscreen && loaded.fullscreen == 1);

        /* Headless/test run must neither read nor write prefs */
        host_prefs overwrite = { 1, 640, 480, 1, 0, 1, 0 };
        CHECK(host_prefs_save_key(root, "HostPrefs", 1, &overwrite) == 0);
        CHECK(host_prefs_save_key(root, "HostPrefsNoop", 1, &overwrite) == 0);
        CHECK(RegOpenKeyExA(root, "HostPrefsNoop", 0, KEY_READ, &hive) != ERROR_SUCCESS);
        CHECK(host_prefs_load_key(root, "HostPrefs", 1, &loaded) == 0);
        CHECK(!loaded.has_size && !loaded.has_filter && !loaded.has_fullscreen);
        CHECK(host_prefs_load_key(root, "HostPrefs", 0, &loaded) == 1);
        CHECK(loaded.win_w == 1280 && loaded.filter == 2 && loaded.fullscreen == 1);

        /* CLI overrides win over saved prefs */
        host_pref_cli cli = { 0 };
        host_prefs eff = host_prefs_resolve(&loaded, &cli, 0);
        CHECK(eff.has_size && eff.win_w == 1280 && eff.win_h == 960);
        CHECK(eff.has_filter && eff.filter == 2 && eff.has_fullscreen && eff.fullscreen == 1);

        cli.has_fullscreen = 1; cli.fullscreen = 0;   /* --windowed */
        cli.has_filter = 1; cli.filter = 3;
        eff = host_prefs_resolve(&loaded, &cli, 0);
        CHECK(eff.fullscreen == 0 && eff.filter == 3 && eff.win_w == 1280);

        cli.has_res = 1;                             /* --res drops saved window size unless --size is given */
        eff = host_prefs_resolve(&loaded, &cli, 0);
        CHECK(!eff.has_size);

        cli.has_size = 1; cli.size_w = 1600; cli.size_h = 900;
        eff = host_prefs_resolve(&loaded, &cli, 0);
        CHECK(eff.has_size && eff.win_w == 1600 && eff.win_h == 900);

        /* Disabled (headless/test): ignores persisted prefs, keeps explicit CLI flags */
        host_pref_cli empty_cli = { 0 };
        eff = host_prefs_resolve(&loaded, &empty_cli, 1);
        CHECK(!eff.has_size && !eff.has_filter && !eff.has_fullscreen);
        eff = host_prefs_resolve(&loaded, &cli, 1);
        CHECK(eff.has_size && eff.win_w == 1600 && eff.filter == 3 && eff.fullscreen == 0);

        /* Out-of-bounds registry values are rejected safely */
        CHECK(set_dword(root, "HostPrefs", "WindowWidth", 100) == ERROR_SUCCESS);
        CHECK(set_dword(root, "HostPrefs", "Filter", 99) == ERROR_SUCCESS);
        CHECK(set_dword(root, "HostPrefs", "Fullscreen", 7) == ERROR_SUCCESS);
        CHECK(host_prefs_load_key(root, "HostPrefs", 0, &loaded) == 1);
        CHECK(!loaded.has_size && !loaded.has_filter && !loaded.has_fullscreen);
    }

    RegCloseKey(root);
    RegDeleteTreeA(HKEY_CURRENT_USER, scratch);

    if (fails) return 1;
    printf("OK\n");
    return 0;
}
