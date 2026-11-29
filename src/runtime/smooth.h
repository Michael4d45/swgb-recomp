/* --smooth: objects drawn between simulation steps (smooth.c). */
#ifndef SMOOTH_H
#define SMOOTH_H
#include <stdint.h>
#include "guest.h"

extern int smooth_on;   /* --smooth (Alt+F11 toggles at run time) */

/* After the arguments: opens SWGB_SMOOTH_LOG if it is set. */
void smooth_init(void);

/* Runtime toggle (Alt+F11): flips smooth_on, updates smooth_hooked, drops stale
 * history when re-enabling, and prints "[smooth] on" / "[smooth] off". */
int smooth_toggle(void);

/* Nonzero while the host's recomp_lookup_manual should ask smooth_lookup
 * (--smooth or SWGB_SMOOTH_LOG). On builds without site caching (Windows),
 * smooth_hooked is 0 while disabled so indirect calls pay no lookup cost; on
 * builds with RECOMP_RESOLVE_CACHE / RECOMP_ICALL_SITE_CACHE (Linux/macOS),
 * smooth_lookup stays armed so Alt+F11 can enable interpolation after sites
 * are cached, and draw() bypasses immediately when disabled. */
extern int smooth_hooked;

/* The host's recomp_lookup_manual asks here (after widescreen.c). */
recomp_func_t smooth_lookup(uint32_t va);

#endif
