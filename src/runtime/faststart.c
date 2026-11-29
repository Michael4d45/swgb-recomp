#include <stdio.h>
#include "faststart.h"
#include "guest_addrs.h"

int fast_start_on;
static int fast_start_hooked;

void G_SETUP_ACTION(void);

static void fast_setup_action(void) {
    uint32_t screen = g_ecx;
    if (fast_start_on && screen && g_esp) {
        uint32_t from = MEM32(g_esp + 4);
        uint32_t msg = MEM32(g_esp + 8);
        if (from && msg == 1 && from == MEM32(screen + G_SETUP_START_BTN) &&
            MEM32(screen + G_SETUP_WAIT_STING) == 0) {
            MEM32(screen + G_SETUP_WAIT_STING) = 1;
            printf("[fast-start] launch audio sting skipped\n");
        }
    }
    G_SETUP_ACTION();
}

void fast_start_init(void) {
    fast_start_hooked = fast_start_on;
}

recomp_func_t fast_start_lookup(uint32_t va) {
    if (fast_start_hooked && va == G_SETUP_ACTION_VA) return fast_setup_action;
    return NULL;
}
