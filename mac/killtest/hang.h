/* hang.h - test apps for ending a hung process (2026-12-11).
 * One window that names the app, three seconds of normal WaitNextEvent (so a launch over the bridge returns),
 * then the hang of its kind:
 *   MODE 0  Normal   - never hangs; the control case (yields for ever, Cmd-Q quits)
 *   MODE 1  HangOSE  - polls OSEventAvail(mDownMask) without yielding, like Visual Architect's polygon tool
 *   MODE 2  HangSpin - a bare loop that calls no trap at all
 */
#include <Types.h>
#include <Quickdraw.h>
#include <Fonts.h>
#include <Windows.h>
#include <Menus.h>
#include <TextEdit.h>
#include <Dialogs.h>
#include <Events.h>
#include <OSUtils.h>
#include <ToolUtils.h>

QDGlobals qd;

static void Draw(WindowPtr w, ConstStr255Param what)
{
    Rect r;
    SetPort(w);
    r = w->portRect;
    EraseRect(&r);
    MoveTo(20, 40);
    DrawString(what);
}

int main(void)
{
    WindowPtr   w;
    Rect        r;
    EventRecord ev;
    long        until;
    volatile long spin = 0;

    InitGraf(&qd.thePort);
    InitFonts();
    InitWindows();
    InitMenus();
    TEInit();
    InitDialogs(0L);
    InitCursor();
    SetRect(&r, 300, 420, 620, 500);
    w = NewWindow(0L, &r, NAME, true, documentProc, (WindowPtr)-1L, false, 0L);
    Draw(w, "\pRunning normally for 3 s");
    until = TickCount() + 180;
    for (;;) {
        if (WaitNextEvent(everyEvent, &ev, 10, 0L)) {
            if (ev.what == updateEvt) { BeginUpdate(w); Draw(w, "\pRunning"); EndUpdate(w); }
            if (ev.what == keyDown && (ev.modifiers & cmdKey) && (ev.message & charCodeMask) == 'q') return 0;
        }
        if (MODE != 0 && TickCount() > until) break;
    }
    Draw(w, MODE == 1 ? "\pHANGING: OSEventAvail loop, no yield" : "\pHANGING: bare loop, no trap");
    if (MODE == 1) {
        for (;;) (void)OSEventAvail(mDownMask, &ev);
    } else {
        for (;;) spin++;
    }
    return 0;
}
