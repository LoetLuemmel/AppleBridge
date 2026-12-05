/* cdmprobe - is the Cursor Device Manager present on this Mac, and does it move the pointer?
 *
 * The question it settles (2026-12-05): a "virtual mouse" for real Macs without a host pointer can be built on
 * Apple's Cursor Device Manager (CursorDevices.h, trap _CursorDeviceDispatch $AADB) - if the machine has it - or
 * else on the low-memory mouse globals the mouse driver writes. Run as an MPW tool:
 *
 *     cdmprobe            report: trap present?, the device list, the pointer position
 *     cdmprobe move       also move the pointer to (100,100) via CursorDeviceMoveTo, read it back, move it back
 *     cdmprobe lowmem     the fallback: move via MTemp/RawMouse + CrsrNew=CrsrCouple, hold the button via MBState,
 *                         read back what Button()/GetMouse see, and restore (the SE/30 has no CDM, 2026-12-05)
 *
 * Reads the pointer from low memory (RawMouse $082C, MTemp $0828) as well, so both paths are visible.
 */
#include <Types.h>
#include <Traps.h>
#include <Patches.h>
#include <Events.h>
#include <CursorDevices.h>
#include <stdio.h>
#include <string.h>

#define kCDMTrap      0xAADB
#define kUnimplTrap   0xA89F

static Point LowMem(long addr) { return *(Point *)addr; }

static void ShowPointer(const char *label)
{
    Point raw = LowMem(0x082C), mtemp = LowMem(0x0828);
    printf("%-8s RawMouse=(%d,%d) MTemp=(%d,%d) Button=%d\n", label, raw.h, raw.v, mtemp.h, mtemp.v, (int)Button());
}

static void SetLowMemPointer(Point p)
{
    *(Point *)0x0828 = p;                          /* MTemp */
    *(Point *)0x082C = p;                          /* RawMouse */
    *(char *)0x08CE = *(char *)0x08CF;             /* CrsrNew = CrsrCouple: the cursor task picks it up */
}

static void Wait(long ticks)
{
    unsigned long t = TickCount() + ticks;
    while (TickCount() < t)
        ;
}

int main(int argc, char *argv[])
{
    UniversalProcPtr cdm = NGetTrapAddress(kCDMTrap, ToolTrap);
    UniversalProcPtr unimpl = NGetTrapAddress(kUnimplTrap, ToolTrap);
    CursorDevicePtr dev = nil, first = nil;
    OSErr e;
    int n = 0;

    printf("CDM trap $AADB: %s (addr %08lX, unimpl %08lX)\n",
           cdm != unimpl ? "PRESENT" : "ABSENT", (long)cdm, (long)unimpl);
    ShowPointer("now");
    if (argc > 1 && strcmp(argv[1], "lowmem") == 0) {
        Point back = LowMem(0x082C), to;
        unsigned char mb = *(unsigned char *)0x0172;
        to.h = 100; to.v = 100;
        SetLowMemPointer(to);
        Wait(10);
        ShowPointer("moved");
        *(unsigned char *)0x0172 = 0x00;           /* MBState: $00 = down, $80 = up */
        Wait(10);
        ShowPointer("pressed");
        *(unsigned char *)0x0172 = mb;
        Wait(10);
        ShowPointer("released");
        SetLowMemPointer(back);
        Wait(10);
        ShowPointer("back");
        return 0;
    }
    if (cdm == unimpl)
        return 0;

    for (;;) {
        e = CursorDeviceNextDevice(&dev);
        if (e != noErr || dev == nil)
            break;
        if (!first)
            first = dev;
        n++;
        printf("device %d: id '%.4s' class %d buttons %d state %d cursor=%08lX",
               n, (char *)&dev->devID, dev->devClass, dev->cntButtons, dev->buttons, (long)dev->whichCursor);
        if (dev->whichCursor)
            printf(" where=(%d,%d)", dev->whichCursor->where.h, dev->whichCursor->where.v);
        printf("\n");
        if (n > 8)
            break;
    }
    printf("devices: %d (last err %d)\n", n, e);

    if (argc > 1 && strcmp(argv[1], "move") == 0 && first) {
        Point back = LowMem(0x082C);
        e = CursorDeviceMoveTo(first, 100, 100);
        printf("MoveTo(100,100) -> %d\n", e);
        Wait(10);
        ShowPointer("moved");
        e = CursorDeviceMoveTo(first, back.h, back.v);
        Wait(10);
        printf("MoveTo back -> %d\n", e);
        ShowPointer("back");
    }
    return 0;
}
