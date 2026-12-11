/* hkarm - install or adjust the dead-man switch from an MPW tool (2026-12-11), for tests. The daemon does the
 * same itself from HANGKILL= (HangKillApply in mac/src/hangkill.c).
 *
 *     hkarm <seconds>     arm: Force Quit after <seconds> during which the machine stopped multitasking
 *     hkarm -<seconds>    observe only: count stalls (the longest at +54), never fire
 *     hkarm 0             disarm (the block stays installed, transparent)
 *
 * Prints the block's address for mac_mem_read. The tool's own A5 is not passed: it exits at once.
 */
#include <Types.h>
#include <stdio.h>
#include <stdlib.h>
#include <hangkill.h>

int main(int argc, char *argv[])
{
    long secs;
    Boolean observe = false;
    OSErr e = 0;
    Ptr blk;

    if (argc < 2) { printf("usage: hkarm <seconds> | -<seconds> | 0\n"); return 1; }
    secs = strtol(argv[1], 0L, 10);
    if (secs < 0) { observe = true; secs = -secs; }
    if (secs > kHK_MaxSecs) secs = kHK_MaxSecs;
    blk = HangKillApply((short)secs, observe, 0L, &e);
    if (blk == NULL) { printf("hkarm: no block (err %d)\n", e); return 1; }
    printf("hkarm: blk %08lX enabled %d limit %ds click %d,%d fires %ld\n", (long)blk,
           *(short *)(blk + kHK_Enabled), *(short *)(blk + kHK_Limit) / 60,
           *(short *)(blk + kHK_ClickH), *(short *)(blk + kHK_ClickV), *(long *)(blk + kHK_Fires));
    return 0;
}
