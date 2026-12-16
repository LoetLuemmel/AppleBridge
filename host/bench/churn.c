/*
 * churn.c — screen-churn stress source for the screenshot path (THINK C).
 *
 * Opens a window covering most of the screen and, on every WaitNextEvent
 * tick, paints a burst of random filled rectangles in random colours and a
 * line of text, so the framebuffer changes heavily and continuously. It
 * yields on every tick (the bridge daemon must keep running), writes
 * churn.txt with the frame count when done, and quits by itself after
 * CHURN_SECONDS. Meanwhile the host captures as fast as it can.
 */

#define CHURN_SECONDS 75
#define RECTS_PER_TICK 2
/* Sleep argument to WaitNextEvent. 0 = a greedy app (round 1: 4809 bursts in
 * 90 s and the background daemon never got to answer a single capture);
 * 2 ticks = the yield a well-behaved System 7 app gives (round 2). */
#define YIELD_TICKS 6L   /* round 3: moderate churn — 2 rects per tick, 6-tick sleep */

static WindowPtr gWin;
static long gFrames;
static unsigned long gSeed = 12345;

static unsigned long Rnd(void)
{
    gSeed = gSeed * 1103515245UL + 12345UL;
    return (gSeed >> 8) & 0x7FFFFFFF;
}

static void PutNumStr(short ref, long v)
{
    char buf[16]; short i = 15; long n;
    buf[i] = 0;
    do { buf[--i] = '0' + (v % 10); v /= 10; } while (v);
    n = 15 - i;
    FSWrite(ref, &n, (Ptr)(buf + i));
}

static void Burst(void)
{
    Rect r, port;
    RGBColor c;
    short k;
    Str255 s;

    port = gWin->portRect;
    for (k = 0; k < RECTS_PER_TICK; k++) {
        short w = 20 + (Rnd() % 220), h = 20 + (Rnd() % 160);
        r.left = Rnd() % (port.right - w);
        r.top  = Rnd() % (port.bottom - h);
        r.right = r.left + w; r.bottom = r.top + h;
        c.red = Rnd() & 0xFFFF; c.green = Rnd() & 0xFFFF; c.blue = Rnd() & 0xFFFF;
        RGBForeColor(&c);
        PaintRect(&r);
    }
    c.red = c.green = c.blue = 0; RGBForeColor(&c);
    MoveTo(10, port.bottom - 8);
    NumToString(gFrames, s);
    DrawString("\pchurn frame ");
    DrawString(s);
}

void main(void)
{
    Rect b;
    EventRecord ev;
    long t0, now;
    short ref;
    Str255 name = "\pchurn.txt";

    InitGraf(&thePort);
    InitFonts(); InitWindows(); InitMenus(); TEInit(); InitDialogs(0L);
    InitCursor();

    SetRect(&b, 20, 60, 980, 740);
    gWin = NewCWindow(0L, &b, "\pchurn", true, documentProc, (WindowPtr)-1L, false, 0L);
    SetPort(gWin);
    TextSize(12);

    t0 = TickCount();
    for (;;) {
        WaitNextEvent(everyEvent, &ev, YIELD_TICKS, 0L);
        if (ev.what == keyDown) break;
        if (ev.what == updateEvt) {
            /* Service the update, or it is re-posted on every call and
             * WaitNextEvent never sleeps: rounds 1-3 (2026-08-30) ran at
             * 54 frames/s whatever the sleep argument, and the background
             * daemon got no time at all. That IS a way to starve the bridge —
             * but it is a bug in the app, not the scheduler. */
            BeginUpdate((WindowPtr)ev.message);
            EndUpdate((WindowPtr)ev.message);
        }
        gFrames++;
        Burst();
        now = TickCount();
        if (now - t0 > CHURN_SECONDS * 60L) break;
    }

    FSDelete(name, 0);
    Create(name, 0, 'ttxt', 'TEXT');
    if (FSOpen(name, 0, &ref) == noErr) {
        long n = 7;
        FSWrite(ref, &n, (Ptr)"frames\t");
        PutNumStr(ref, gFrames);
        n = 7; FSWrite(ref, &n, (Ptr)"\tticks\t");
        PutNumStr(ref, TickCount() - t0);
        n = 1; FSWrite(ref, &n, (Ptr)"\r");
        FSClose(ref);
        FlushVol(0L, 0);
    }
    DisposeWindow(gWin);
}
