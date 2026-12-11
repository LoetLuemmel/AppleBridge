/* hangkill.h - the dead-man switch for a hung application (2026-12-11). The interrupt-level half is
 * mac/src/hangtask.a; this is the half that installs and configures it. */
#ifndef HANGKILL_H
#define HANGKILL_H

#include <Types.h>

/* Field offsets in the system-heap block (hangtask.a's header has the full layout). */
#define kHK_Magic     14
#define kHK_Enabled   18
#define kHK_Limit     20
#define kHK_State     22
#define kHK_Cnt       24
#define kHK_Stall     32
#define kHK_SelfA5    36
#define kHK_Fires     40
#define kHK_JReal     44
#define kHK_ClickH    48
#define kHK_ClickV    50
#define kHK_DlgWait   52
#define kHK_Max       54
#define kHK_FireTick  60
#define kHK_FireA5    64
#define kHK_Switches  68
#define kHK_PrevTick  72
#define kHK_PrevA5    76
#define kHK_Stub      80
#define kHK_MagicVal  0x484B4C33L   /* 'HKL3' */
#define kHK_MaxSecs   540           /* the limit is a word of ticks */

/* The installed block, found through the VBL queue, or NULL. */
Ptr HangKillFind(void);

/* seconds > 0: install the block if needed and arm it with that limit (observe: count, never fire);
 * seconds == 0: disarm an installed block (it stays, transparent). selfA5 is the A5 of the process
 * that must never count as hung (the daemon), 0 for none. Recomputes the Force Quit button's position
 * from the main screen. Returns the block, NULL when there is none (seconds 0 and never installed, or
 * no system heap). *err gets VInstall's result on an install. */
Ptr HangKillApply(short seconds, Boolean observe, long selfA5, OSErr *err);

#endif
