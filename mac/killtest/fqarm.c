/* fqarm - arm Force Quit at interrupt level (2026-12-11). An MPW tool.
 *
 *     fqarm <delay> [confirm]
 *
 * Installs keytask.a's player in the system heap: after <delay> ticks it holds Command-Option-Escape for 4 ticks
 * (KeyMap bits + a keyDown stamped with the modifiers), then releases it. With [confirm] (ticks) it presses Return
 * that much later. The tool exits at once; the task fires even while the front application hangs and the daemon
 * gets no time. The block (task + script + code) is not freed: a test tool.
 */
#include <Types.h>
#include <Memory.h>
#include <Retrace.h>
#include <OSUtils.h>
#include <Events.h>
#include <stdio.h>
#include <stdlib.h>

extern Ptr KeyTaskAddr(void);
extern long KeyTaskSize(void);

#define kN     14
#define kSteps 20
#define W(p, off) (*(short *)((Ptr)(p) + (off)))

static short gSteps[6][5];
static short gN = 0;

static void Step(short ticks, short what, short key, short ch, short mods)
{
    gSteps[gN][0] = ticks; gSteps[gN][1] = what; gSteps[gN][2] = key; gSteps[gN][3] = ch; gSteps[gN][4] = mods;
    gN++;
}

int main(int argc, char *argv[])
{
    long codeLen = KeyTaskSize(), delay, confirm = 0;
    Ptr blk;
    VBLTask *task;
    short i, k;
    OSErr e;

    if (argc < 2 || codeLen <= 0 || codeLen > 400) {
        printf("usage: fqarm <delay ticks> [confirm ticks]  (code %ld bytes)\n", codeLen);
        return 1;
    }
    delay = strtol(argv[1], 0L, 10);
    if (argc > 2) confirm = strtol(argv[2], 0L, 10);
    Step((short)delay, 0, 0, 0, 0);
    Step(4, keyDown, 0x35, 0x1B, cmdKey | optionKey);
    Step(confirm > 0 ? (short)confirm : 0, keyUp, 0x35, 0x1B, cmdKey | optionKey);
    if (confirm > 0) {
        Step(4, keyDown, 0x24, 0x0D, 0);
        Step(0, keyUp, 0x24, 0x0D, 0);
    }
    blk = NewPtrSysClear(kSteps + gN * 10 + codeLen);
    if (!blk) { printf("no system heap\n"); return 1; }
    for (i = 0; i < gN; i++)
        for (k = 0; k < 5; k++)
            W(blk, kSteps + i * 10 + k * 2) = gSteps[i][k];
    W(blk, kN) = gN;
    BlockMove(KeyTaskAddr(), blk + kSteps + gN * 10, codeLen);
    FlushInstructionCache();
    task = (VBLTask *)blk;
    task->qType = vType;
    task->vblAddr = (VBLUPP)(blk + kSteps + gN * 10);
    task->vblCount = 1;
    task->vblPhase = 0;
    e = VInstall((QElemPtr)task);
    printf("fqarm: blk %08lX steps %d code %ld delay %ld confirm %ld VInstall %d\n",
           (long)blk, gN, codeLen, delay, confirm, e);
    return 0;
}
