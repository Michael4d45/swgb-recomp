/* src/runtime/faststart.c without the game: verify --fast-start intercepts
 * TRIBE_Screen_MP_Setup::action via G_SETUP_ACTION_VA and sets G_SETUP_WAIT_STING
 * only on an active Start Game button click (both base and Clone Campaigns). */
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "guest.h"
#include "guest_addrs.h"
#include "faststart.h"

uint32_t g_eax, g_ecx, g_edx, g_esp, g_ebx, g_esi, g_edi, g_ebp, g_cur_func;

static int fails;
#define CHECK(c, ...) do { if (!(c)) { fails++; printf("FAIL line %d: ", __LINE__); printf(__VA_ARGS__); printf("\n"); } } while (0)

static uint32_t g_screen[0xB00 / 4];
static uint32_t g_stack[16];
static int g_calls;
static uint32_t g_seen_wait_sting;

void G_SETUP_ACTION(void) {
    g_calls++;
    if (g_ecx) {
        g_seen_wait_sting = MEM32(g_ecx + G_SETUP_WAIT_STING);
        MEM32(g_ecx + G_SETUP_WAIT_STING) = 0;
    }
}

static void invoke_setup_action(recomp_func_t fn, uint32_t screen, uint32_t from, uint32_t msg) {
    uint32_t* sp = g_stack + 4;
    sp[0] = 0xDEADBEEFu;
    sp[1] = from;
    sp[2] = msg;
    g_ecx = screen;
    g_esp = (uint32_t)(uintptr_t)sp;
    fn();
}

int main(void) {
    uint32_t screen_va = (uint32_t)(uintptr_t)g_screen;
    const uint32_t start_btn = 0x12345678u;

    /* Disabled by default: nothing hooked. */
    fast_start_on = 0;
    fast_start_init();
    CHECK(fast_start_lookup(G_SETUP_ACTION_VA) == NULL, "disabled by default");

    /* Enabled: hooks only G_SETUP_ACTION_VA. */
    fast_start_on = 1;
    fast_start_init();
    recomp_func_t fn = fast_start_lookup(G_SETUP_ACTION_VA);
    CHECK(fn != NULL, "lookup finds G_SETUP_ACTION_VA");
    CHECK(fast_start_lookup(G_SETUP_ACTION_VA + 4) == NULL, "lookup ignores other VAs");

    /* Start Game click (from == START_BTN, msg == 1, wait_sting == 0) sets WAIT_STING = 1. */
    memset(g_screen, 0, sizeof g_screen);
    MEM32(screen_va + G_SETUP_START_BTN) = start_btn;
    g_calls = 0;
    g_seen_wait_sting = 99;
    invoke_setup_action(fn, screen_va, start_btn, 1);
    CHECK(g_calls == 1 && g_seen_wait_sting == 1, "sets G_SETUP_WAIT_STING on Start click");
    CHECK(MEM32(screen_va + G_SETUP_WAIT_STING) == 0, "guest clears G_SETUP_WAIT_STING");

    /* Wrong sender or wrong msg does not set G_SETUP_WAIT_STING. */
    g_seen_wait_sting = 99;
    invoke_setup_action(fn, screen_va, start_btn + 4, 1);
    CHECK(g_calls == 2 && g_seen_wait_sting == 0, "ignores non-Start button sender");

    g_seen_wait_sting = 99;
    invoke_setup_action(fn, screen_va, start_btn, 2);
    CHECK(g_calls == 3 && g_seen_wait_sting == 0, "ignores non-1 message");

    /* Runtime toggle off leaves calls unperturbed. */
    fast_start_on = 0;
    g_seen_wait_sting = 99;
    invoke_setup_action(fn, screen_va, start_btn, 1);
    CHECK(g_calls == 4 && g_seen_wait_sting == 0, "respects fast_start_on == 0");

    /* Null screen guard still delegates to guest function without crashing. */
    fast_start_on = 1;
    invoke_setup_action(fn, 0, start_btn, 1);
    CHECK(g_calls == 5, "null screen does not crash");

    puts(fails ? "FAILED" : "OK");
    return fails != 0;
}
