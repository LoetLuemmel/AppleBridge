/* hangkill.c - install and configure the dead-man switch (2026-12-11). The switch itself runs at interrupt
 * level (hangtask.a); see mac/hangkill/README.md for what it does, why, and what was measured. */
#include <Types.h>
#include <Memory.h>
#include <Retrace.h>
#include <OSUtils.h>
#include <Quickdraw.h>
#include <Menus.h>
#include <hangkill.h>

extern Ptr  HangTaskAddr(void);
extern long HangTaskSize(void);
extern long HangTaskOffs(void);

#define L(p, o)  (*(long *)((Ptr)(p) + (o)))
#define W(p, o)  (*(short *)((Ptr)(p) + (o)))
#define kJGNE    (*(long *)0x029A)
#define kVBLHead (*(long *)0x0162)      /* VBLQueue ($0160): qFlags word, then qHead */

/* The Force Quit dialog (System 7.6.1, measured on 1024x768, 2026-12-11) is 445 x 122 pixels with its frame,
 * centred, in the system's alert position: menu bar + a fifth of the space left below it. Its Force Quit
 * button's centre lies 105 pixels right of the screen's centre and 97 below the dialog's top. */
static void ClickPoint(short *h, short *v)
{
    GDHandle gd = GetMainDevice();
    Rect r;
    short mbar = GetMBarHeight();
    if (gd != NULL) r = (**gd).gdRect;
    else SetRect(&r, 0, 0, 512, 342);
    *h = (short)((r.left + r.right) / 2 + 105);
    *v = (short)(r.top + mbar + (r.bottom - r.top - mbar - 122) / 5 + 97);
}

Ptr HangKillFind(void)
{
    long q = kVBLHead;
    short guard = 0;
    while (q != 0L && (q & 1L) == 0L && guard++ < 64) {
        if (L(q, kHK_Magic) == kHK_MagicVal) return (Ptr)q;
        q = L(q, 0);                    /* qLink */
    }
    return NULL;
}

Ptr HangKillApply(short seconds, Boolean observe, long selfA5, OSErr *err)
{
    Ptr blk = HangKillFind();
    long size, offs;
    short h, v;
    VBLTask *t;

    if (err) *err = noErr;
    if (seconds < 0) seconds = 0;
    if (seconds > kHK_MaxSecs) seconds = kHK_MaxSecs;
    if (blk == NULL) {
        if (seconds == 0) return NULL;          /* nothing to switch off */
        size = HangTaskSize();
        offs = HangTaskOffs();
        if (size <= kHK_Stub || size > 2048L) return NULL;
        blk = NewPtrSysClear(size);
        if (blk == NULL) return NULL;
        BlockMove(HangTaskAddr(), blk, size);
        L(blk, kHK_Magic) = kHK_MagicVal;
        W(blk, kHK_DlgWait) = 90;               /* the dialog stands within 1.5 s */
        L(blk, kHK_JReal) = kJGNE != 0L ? kJGNE : (long)(blk + (offs >> 16));
        FlushInstructionCache();
        t = (VBLTask *)blk;
        t->qType = vType;
        t->vblAddr = (VBLUPP)(blk + (offs & 0xFFFFL));
        t->vblCount = 1;
        t->vblPhase = 0;
        if (VInstall((QElemPtr)t) != noErr) {
            if (err) *err = -1;
            DisposePtr(blk);
            return NULL;
        }
        kJGNE = (long)(blk + kHK_Stub);         /* hooked last, after the chain target is set */
    }
    ClickPoint(&h, &v);
    W(blk, kHK_Enabled) = 0;                    /* off while it is rewritten */
    W(blk, kHK_ClickH) = h;
    W(blk, kHK_ClickV) = v;
    L(blk, kHK_SelfA5) = selfA5;
    W(blk, kHK_Limit) = (short)(seconds * 60);
    W(blk, kHK_Stall) = 0;
    W(blk, kHK_Max) = 0;                        /* the longest stall since this setting */
    if (seconds > 0) W(blk, kHK_Enabled) = observe ? 2 : 1;
    return blk;
}
