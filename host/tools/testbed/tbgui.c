/* TBGui - the test-bed assessment's GUI probe, built ON each guest by host/tools/testbed/gui.py.
 *
 * One window with a TextEdit field and four menus (Apple, File, Edit, Test). Every input the
 * assessment sends ends up as a line in "TBGui.log" next to the application, which the host reads
 * back through the bridge:
 *     START                  launched
 *     MENU <id> <item>       any menu command, by Cmd-key or by pull-down
 *     TEXT <chars>           Test > Mark (Cmd-M): the TextEdit contents, i.e. what was typed
 *     MOUSE <h> <v>          Test > Mark: GetMouse in window coordinates, i.e. where the pointer is
 *     CLICK <h> <v>          a click in the window's content, window coordinates
 *     QUIT                   File > Quit
 * Window content at global (40,60)-(440,260), so local = global - (40,60).
 * It yields on every tick and services its update events (CLAUDE.md: an app that does not starves
 * the daemon). No StdCLib calls; numbers are formatted by hand (NumToString is not in every lib set).
 */
#include <Types.h>
#include <Memory.h>
#include <Quickdraw.h>
#include <Fonts.h>
#include <Windows.h>
#include <Menus.h>
#include <TextEdit.h>
#include <Dialogs.h>
#include <Events.h>
#include <ToolUtils.h>
#include <Processes.h>
#include <Files.h>
#include <Scrap.h>
#include <Script.h>

#ifdef TB_DEFINE_QD
QDGlobals qd;            /* Universal Interfaces 3.x runtimes do not define it (G4, 2026-12-04) */
#endif

static WindowPtr gWin;
static TEHandle gTE;
static Boolean gDone;
static FSSpec gLog;
static Boolean gLogOK;
static char gBuf[320];
static long gLen;

static void Put(const char *s)
{
    while (*s && gLen < (long)sizeof(gBuf) - 1)
        gBuf[gLen++] = *s++;
}

static void PutNum(long n)
{
    char t[12];
    int i = 0;
    if (n < 0) { Put("-"); n = -n; }
    do { t[i++] = (char)('0' + n % 10); n /= 10; } while (n && i < 11);
    while (i > 0 && gLen < (long)sizeof(gBuf) - 1)
        gBuf[gLen++] = t[--i];
}

static void LogInit(void)
{
    ProcessSerialNumber psn;
    ProcessInfoRec info;
    FSSpec app;
    OSErr e;
    psn.highLongOfPSN = 0;
    psn.lowLongOfPSN = kCurrentProcess;
    info.processInfoLength = sizeof(info);
    info.processName = nil;
    info.processAppSpec = &app;
    if (GetProcessInformation(&psn, &info) != noErr)
        return;
    e = FSMakeFSSpec(app.vRefNum, app.parID, "\pTBGui.log", &gLog);
    if (e == fnfErr)
        e = FSpCreate(&gLog, 'MPS ', 'TEXT', smSystemScript);
    gLogOK = (e == noErr);
}

static void Flush(void)
{
    short ref;
    long eof, cnt;
    char cr = '\r';
    if (gLogOK && FSpOpenDF(&gLog, fsRdWrPerm, &ref) == noErr) {
        GetEOF(ref, &eof);
        SetFPos(ref, fsFromStart, eof);
        cnt = gLen;
        FSWrite(ref, &cnt, gBuf);
        cnt = 1;
        FSWrite(ref, &cnt, &cr);
        FSClose(ref);
    }
    gLen = 0;
}

static void Mark(void)
{
    Handle h = (Handle)TEGetText(gTE);
    long n = (**gTE).teLength, i;
    Point pt;
    Put("TEXT ");
    for (i = 0; i < n && i < 200; i++) {
        char c = (*h)[i];
        if (gLen < (long)sizeof(gBuf) - 1)
            gBuf[gLen++] = (c == '\r') ? ' ' : c;
    }
    Flush();
    SetPort(gWin);
    GetMouse(&pt);
    Put("MOUSE "); PutNum(pt.h); Put(" "); PutNum(pt.v);
    Flush();
}

static void DoMenu(long mr)
{
    short id = HiWord(mr), item = LoWord(mr);
    if (id == 0)
        return;
    Put("MENU "); PutNum(id); Put(" "); PutNum(item);
    Flush();
    if (id == 129 && item == 1) {
        Put("QUIT"); Flush();
        gDone = true;
    } else if (id == 130) {
        switch (item) {
        case 3: TECut(gTE); ZeroScrap(); TEToScrap(); break;
        case 4: TECopy(gTE); ZeroScrap(); TEToScrap(); break;
        case 5: TEFromScrap(); TEPaste(gTE); break;
        case 6: TEDelete(gTE); break;
        case 7: TESetSelect(0, 32767, gTE); break;
        }
    } else if (id == 131 && item == 1) {
        Mark();
    } else if (id == 131 && item == 2) {
        Put("PING"); Flush();
    }
    HiliteMenu(0);
}

static void SetUp(void)
{
    MenuHandle m;
    Rect r, tr;
    m = NewMenu(128, "\p\024"); AppendMenu(m, "\pAbout TBGui"); InsertMenu(m, 0);
    m = NewMenu(129, "\pFile"); AppendMenu(m, "\pQuit/Q"); InsertMenu(m, 0);
    m = NewMenu(130, "\pEdit"); AppendMenu(m, "\pUndo/Z;(-;Cut/X;Copy/C;Paste/V;Clear;Select All/A"); InsertMenu(m, 0);
    m = NewMenu(131, "\pTest"); AppendMenu(m, "\pMark/M;Ping"); InsertMenu(m, 0);
    DrawMenuBar();
    SetRect(&r, 40, 60, 440, 260);
    gWin = NewWindow(nil, &r, "\pTBGui", true, documentProc, (WindowPtr)-1, false, 0);
    SetPort(gWin);
    TextFont(4); TextSize(9);              /* 4 = Monaco; the constant's name differs between header sets */
    SetRect(&tr, 8, 8, 392, 192);
    gTE = TENew(&tr, &tr);
    TEActivate(gTE);
}

int main(void)
{
    EventRecord ev;
    WindowPtr w;
    short part;
    Point pt;
    InitGraf(&qd.thePort);
    InitFonts();
    InitWindows();
    InitMenus();
    TEInit();
    InitDialogs(nil);
    InitCursor();
    FlushEvents(everyEvent, 0);
    LogInit();
    SetUp();
    Put("START"); Flush();
    while (!gDone) {
        if (!WaitNextEvent(everyEvent, &ev, 6, nil)) {
            TEIdle(gTE);
            continue;
        }
        switch (ev.what) {
        case mouseDown:
            part = FindWindow(ev.where, &w);
            if (part == inMenuBar)
                DoMenu(MenuSelect(ev.where));
            else if (part == inSysWindow)
                SystemClick(&ev, w);
            else if (part == inDrag)
                DragWindow(w, ev.where, &qd.screenBits.bounds);
            else if (part == inContent && w == gWin) {
                if (w != FrontWindow())
                    SelectWindow(w);
                else {
                    pt = ev.where;
                    SetPort(gWin);
                    GlobalToLocal(&pt);
                    Put("CLICK "); PutNum(pt.h); Put(" "); PutNum(pt.v); Flush();
                    TEClick(pt, (ev.modifiers & shiftKey) != 0, gTE);
                }
            }
            break;
        case keyDown:
        case autoKey:
            if (ev.modifiers & cmdKey)
                DoMenu(MenuKey((char)(ev.message & charCodeMask)));
            else
                TEKey((char)(ev.message & charCodeMask), gTE);
            break;
        case updateEvt:
            w = (WindowPtr)ev.message;
            BeginUpdate(w);
            SetPort(w);
            EraseRect(&w->portRect);
            if (w == gWin)
                TEUpdate(&w->portRect, gTE);
            EndUpdate(w);
            break;
        case activateEvt:
            if ((WindowPtr)ev.message == gWin) {
                if (ev.modifiers & activeFlag) TEActivate(gTE); else TEDeactivate(gTE);
            }
            break;
        }
    }
    return 0;
}
