#ifndef SWGB_FASTSTART_H
#define SWGB_FASTSTART_H

#include <stdint.h>
#include "guest.h"

/* --fast-start: skip the ~7 s single-player skirmish launch audio sting. */
extern int fast_start_on;

void fast_start_init(void);
recomp_func_t fast_start_lookup(uint32_t va);

#endif
