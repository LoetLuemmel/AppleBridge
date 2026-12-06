/* ptrplay - install a one-shot gesture for the virtual mouse (prototype, 2026-12-05). An MPW tool.
 *
 *     ptrplay  t,h,v,b  [t,h,v,b ...]     play the steps, one per tick: position (h,v), button b (0 up, 1 down),
 *                                         then hold t ticks; a button change posts mouseDown/mouseUp
 *     ptrplay  peek <hexaddr>             read a block's progress (idx/n/button/count) after the tool has exited
 *
 * Copies ptrtask.a's player and the script into ONE system-heap block (task record, script, code) and VInstalls
 * it; the tool exits at once and the task plays on at interrupt level, also while the front application is in a
 * tracking loop. The block is not freed (a few hundred bytes per gesture - a prototype). The instruction cache is
 * flushed after the copy: a 68030/68040 would otherwise execute stale bytes.
 */
#include <Types.h>
#include <Memory.h>
#include <Retrace.h>
#include <OSUtils.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

extern Ptr PtrTaskAddr(void);     /* ptrtask.a: the code's real address (not the jump-table entry) */
extern long PtrTaskSize(void);

#define kN      14
#define kIdx    16
#define kWait   18
#define kBtn    20
#define kSteps  22
#define kMax    64

#define W(p, off) (*(short *)((Ptr)(p) + (off)))

/* "t,h,v,b" -> four shorts; by hand, because sscanf drags in the SANE library (link Error 28 dec2num). */
static Boolean Parse(const char *s, short *t, short *h, short *v, short *b)
{
    short *out[4];
    int k;
    char *end;
    out[0] = t; out[1] = h; out[2] = v; out[3] = b;
    for (k = 0; k < 4; k++) {
        *out[k] = (short)strtol(s, &end, 10);
        if (end == s || (k < 3 && *end != ','))
            return false;
        s = end + 1;
    }
    return *end == 0;
}

int main(int argc, char *argv[])
{
    long codeLen = PtrTaskSize();
    short n = 0, i, t, h, v, b;
    Ptr blk;
    VBLTask *task;
    OSErr e;

    if (argc == 3 && strcmp(argv[1], "peek") == 0) {
        blk = (Ptr)strtoul(argv[2], nil, 16);
        printf("blk %08lX idx %d/%d wait %d btn %d count %d\n", (long)blk, W(blk, kIdx), W(blk, kN),
               W(blk, kWait), W(blk, kBtn), ((VBLTask *)blk)->vblCount);
        return 0;
    }
    if (argc < 2 || argc - 1 > kMax || codeLen <= 0 || codeLen > 400) {
        printf("usage: ptrplay t,h,v,b ...  (code %ld bytes)\n", codeLen);
        return 1;
    }
    blk = NewPtrSysClear(kSteps + (argc - 1) * 8 + codeLen);
    if (!blk) {
        printf("no system heap\n");
        return 1;
    }
    for (i = 1; i < argc; i++) {
        if (!Parse(argv[i], &t, &h, &v, &b)) {
            printf("bad step %s\n", argv[i]);
            DisposePtr(blk);
            return 1;
        }
        W(blk, kSteps + n * 8) = t;
        W(blk, kSteps + n * 8 + 2) = h;
        W(blk, kSteps + n * 8 + 4) = v;
        W(blk, kSteps + n * 8 + 6) = b ? 1 : 0;
        n++;
    }
    W(blk, kN) = n;
    BlockMove(PtrTaskAddr(), blk + kSteps + n * 8, codeLen);
    FlushInstructionCache();
    task = (VBLTask *)blk;
    task->qType = vType;
    task->vblAddr = (VBLUPP)(blk + kSteps + n * 8);
    task->vblCount = 1;
    task->vblPhase = 0;
    e = VInstall((QElemPtr)task);
    printf("blk %08lX steps %d code %ld bytes VInstall %d\n", (long)blk, n, codeLen, e);
    return 0;
}
