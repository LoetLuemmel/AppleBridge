/*
 * AppleBridge - Main Daemon (Client Mode) with RX/TX LEDs
 * Connects OUT to host server
 */

#include <applebridge.h>
#include <mystring.h>
#include <Quickdraw.h>
#include <Palettes.h>
#include <Fonts.h>
#include <Windows.h>
#include <Controls.h>
#include <Events.h>
#include <Menus.h>
#include <TextEdit.h>
#include <Icons.h>         /* PlotIconID: the welcome window shows our own icon */
#include <Scrap.h>
#include <Dialogs.h>
#include <StandardFile.h>
#include <Files.h>
#include <Resources.h>
#include <Devices.h>
#include <LowMem.h>
#include <Processes.h>
#include <ToolUtils.h>
#include <Aliases.h>
#include <AppleEvents.h>
#include <Balloons.h>      /* HMGetHelpMenuHandle: our item in the system Help menu */
#include <Notification.h>  /* NMInstall: NOTIFY, e.g. "a new AppleBridge is available" (0.8d61) */
#include <Gestalt.h>
#include <Shutdown.h>
#include <OSUtils.h>
#include <Timer.h>
#include <Retrace.h>     /* VInstall/VRemove: the virtual mouse (PTRPLAY, 0.8d67) */
#include <Patches.h>
#include <Traps.h>
#include <prefs.h>
#include <hangkill.h>   /* the dead-man switch for a hung application (HANGKILL=, 2026-12-11) */
#include <auth.h>

QDGlobals qd;

/* Control Manager part codes / scrollbar procID — this SDK's <Controls.h> does
 * not export them; the values are standard and stable. */
#ifndef scrollBarProc
#define scrollBarProc 16
#endif
#ifndef inUpButton
#define inUpButton    20
#endif
#ifndef inDownButton
#define inDownButton  21
#endif
#ifndef inPageUp
#define inPageUp      22
#endif
#ifndef inPageDown
#define inPageDown    23
#endif
#ifndef inThumb
#define inThumb      129
#endif

/* Loaded from "AppleBridge Prefs" at startup (host IP + chain-launch list).
 * File-scope (not on main's stack) since AppPrefs is ~2 KB. */
static AppPrefs gPrefs;

/* The install folder (HOME=, ends in ':'), for files the daemon writes itself
 * (TREE/D). Empty on a legacy setup. */
const char *DaemonHome(void) { return gPrefs.home; }

/* TSFRONT= (command.c): bring ToolServer to the front for a command. */
Boolean ToolServerFront(void) { return gPrefs.tsFront != 0; }

/* The port this daemon dials: TCPPORT= from the prefs, else BRIDGE_PORT. One port per guest lets n guests
 * share the hub's one address (D-028). */
static unsigned short BridgePort(void)
{
    return (gPrefs.tcpPort > 0) ? (unsigned short)gPrefs.tcpPort : (unsigned short)BRIDGE_PORT;
}

/* Per-connection auth state (protocol v0.2, see docs/PROTOCOL_v0.2.md). Auth is
 * opt-in: it engages only when THIS session's HELLO carried a host nonce AND we
 * hold a TOKEN=. gAuthed gates command flow — true (open) unless auth is needed
 * and AUTH2 has not yet proven the host. Reset on every (re)connect. */
static Boolean gNeedAuth = false;   /* this session negotiated auth */
static Boolean gAuthed   = true;    /* command flow permitted */
static char    gDaemonNonceHex[17] = "";  /* nonce we handed the host; AUTH2 proves over it */

/* Menu IDs */
#define APPLE_MENU_ID   128
#define FILE_MENU_ID    129
#define EDIT_MENU_ID    130
#define VIEW_MENU_ID    131    /* the console's switches (2026-11-24; were under Edit) */

/* Monaco's well-known fixed font ID (not in this older Fonts.h). Monospace, so
 * command/response columns line up in the monitor log. */
#define kLogFontID      4

/* Menu items */
#define ABOUT_ITEM      1
#define CLOSE_ITEM      1      /* File: Close (Cmd-W) hides the console. There is NO Quit:
                                * quitting tears down Open Transport and can take the host's
                                * emulator with it, and the daemon is meant to run on. */
/* Edit is the standard System 7 menu - Undo(1), -(2), Cut(3), Copy(4),
 * Paste(5), Clear(6) - in that order because a desk accessory is handed its
 * edit commands by POSITION (SystemEdit takes item-1). Only Copy acts on the
 * console; the rest stay dimmed for it and serve a DA in front. */
#define COPY_ITEM       4
/* View: the console's switches, a menu of their own as System 7 has it. */
#define DETAILS_ITEM    1      /* Show details - the Apple Event trace */
#define PING_ITEM       2      /* Ping - the liveness polls (PING/STAT/PROCLIST/Q) */
#define CONSOLE_ITEM    3      /* Console - show/hide the Verbose window */
#define NIGHT_ITEM      4      /* Night mode - CONSOLE=dark, saved in "AppleBridge Window" */

/* Declared here, not beside the definitions: HandleMenuCommand calls them ~900
 * lines earlier, and MPW C takes an undeclared call as `int f()` — so the real
 * definition then collides with a phantom the compiler invented. The error names
 * the DEFINITION, which is 900 lines from the cause. */
static void    SetMonitorVisible(Boolean show);
static Boolean MonitorVisible(void);

static Boolean gRunning = true;
/* The on-demand "Mitlesen" live-traffic monitor window. The daemon is faceless;
 * this window only exists between a Mitlesen pick (LED click) and its close. All
 * the drawing functions are no-ops while it is NULL, so the daemon stays
 * invisible until asked. It is resizable; close != quit (DisposeWindow, the loop
 * keeps running). */
static WindowPtr gStatusWindow = NULL;

/* One-shot post-install greeting. Shown on the first boot after an install and
 * never again; the installer leaves an "AppleBridge Welcome" marker beside the
 * binaries and this window's appearance consumes it.
 *
 * A plain window, deliberately NOT an alert. A modal blocks the daemon's event
 * loop, so the BRIDGE would be down for as long as the dialog sat on screen --
 * unbounded, since it waits for a human. This just draws and can be ignored.
 *
 * What it says is the other half of the design: it does not offer to remove the
 * kit volume, it TELLS the reader to drag it to the Trash. Unmounting
 * programmatically returns -47 (the Finder holds the volume's desktop database
 * open, the same reason AFPUNMOUNT fails on a share), and closing the window
 * achieves nothing because the Finder reopens it on every mount -- measured by
 * closing it by hand, restarting, and watching it come back. Put Away is the
 * gesture that always works, so the window names it. */
static WindowPtr  gWelcomeWindow = NULL;
static ControlHandle gWelcomeOK = NULL;     /* the window's one button */
static Boolean   gWelcomeChecked = false;   /* the marker is looked for once */
static void DrawWelcome(void);
static void ShowWelcomeIfFresh(void);
static void CloseWelcome(void);
static void WelcomeClick(Point where);
static Boolean WelcomeKey(char c);
static Boolean gMenuInstalled = false;   /* minimal Apple menu, installed lazily */
#define MON_MIN_W 240
#define MON_MIN_H 140
/* Scrolling log as a ring buffer of the last LOG_LINES lines, redrawn whole on
 * each message (robust: always in-window, survives redraws). Small 9pt font.
 * The window reflows to its live size, showing the last lines that fit. */
/* Keep LOG_LINES*LOG_W (gLog) + the same-size gTEBuf comfortably under the 32 KB
 * A5 near-data limit: SC compiles with the near data model (the Link's -model far
 * is code-only), so total globals over 32 KB corrupt A5 addressing and crash on
 * launch. 60*160*2 = ~19 KB of log buffers leaves headroom; 120 did not. */
#define LOG_LINES 60
#define LOG_W     160
/* Max command-output lines echoed to the Verbose console per command. The
 * rolling log keeps only the last LOG_LINES, but cap the work so a multi-MB
 * Catenate can't spend forever line-splitting into a 60-line buffer. */
#define CONSOLE_MAX_LINES 120
static char  gLog[LOG_LINES][LOG_W];
/* Per-line kind: 0 = primary ("> command" + its output), 1 = detail (the AE
 * trace), 2 = command (bold), 3 = liveness poll (PING/STAT heartbeat and the
 * hub watchdogs' PROCLIST, every few seconds). All are always stored; the
 * monitor collapses kind 1 unless View > Show details and kind 3 unless View > Ping. */
static unsigned char gLogKind[LOG_LINES];
static Boolean gShowDetails = false;   /* collapsed by default (clean log) */
static Boolean gShowPing    = false;   /* polls hidden by default (2026-11-23) */
/* Is ring line idx hidden by the current toggles? */
#define LOG_HIDDEN(idx) ((!gShowDetails && gLogKind[idx] == 1) || \
                         (!gShowPing    && gLogKind[idx] == 3))
static short gLogHead = 0;   /* next slot to write */
static short gLogN    = 0;   /* lines currently stored */
/* The body is a real TextEdit field so the user can mouse-select and copy log
 * text to the clipboard. It mirrors the ring (rebuilt from it on each dirty
 * sync). NULL while the window is closed. gTEBuf is the off-stack scratch the
 * ring is flattened into for TESetText (LOG_LINES*LOG_W ~ under TE's 32 KB cap). */
static TEHandle gLogTE = NULL;
static ControlHandle gScroll = NULL;   /* vertical scrollbar for the log */
static short gLogFont = kLogFontID;     /* the log's font and size: FONT= (2026-11-22) */
static short gLogSize = 9;
static short gLineHeight = 11;          /* log line height; a STYLED TERec reports
                                        * lineHeight as -1, so we keep our own. */
static char     gTEBuf[LOG_LINES * LOG_W];
static short    gLogAdded = 0;     /* lines AddLogLine stored since the last sync */
static Boolean  gLogFull = true;   /* structural change: rebuild the TE wholesale */
static short    gTELines = 0;      /* lines currently in the TE (fast path's count) */
static Boolean gLogDirty = false;  /* redraw the body from ShowAlive's good
                                    * context (drawing from ProcessRequest, right
                                    * after an OT receive, doesn't render) */
static long gTickCounter = 0;

/* Address of the menu-bar LED's activity cell, from Gestalt 'ABrg' (the
 * AppleBridgeMenuLED INIT); NULL if that extension isn't installed. We stamp
 * TickCount() here on each RX so the menu-bar LED flashes on traffic. */
static long *gMenuLED = NULL;
/* &gMonReq, the second long in the shared 'ABrg' block (gMenuLED+1). The MenuLED
 * INIT bumps it when the user picks "Mitlesen" on the menu-bar LED; we poll it
 * and open the monitor window. NULL if the INIT isn't installed. */
static long *gMonReqCell = NULL;
static long  gMonReqSeen = 0;
static long gStartTick = 0;   /* daemon launch tick (for Alive uptime) */
static MenuHandle gAppleMenu;
static MenuHandle gFileMenu;
static MenuHandle gEditMenu;
static MenuHandle gViewMenu;
static short      gHelpItem = 0;   /* "AppleBridge Help" in the system Help menu, 0 = none */
static void ShowAppHelp(void);

/* JSF: the SFGetFile dlgHook redirects the journal to a dialog item's real
 * GUEST-global center, so we never guess coordinates. gSFBlk is the journal
 * state block to steer; gSFItem is the SFGetFile item to target (1=Open,3=Cancel). */
static long  *gSFBlk = NULL;
static short  gSFItem = 3;

/* RX/TX Activity tracking */
static long gLastRX = 0;     /* Tick count of last receive */
static long gLastTX = 0;     /* Tick count of last transmit */
static long gRXCount = 0;    /* Total commands received */
static long gTXCount = 0;    /* Total responses sent */
static long gErrCount = 0;   /* Total error responses (STATUS != 0) */
static long gLastLat = 0;    /* Last REAL command's RX->TX latency, in ticks */
static Boolean gLastWasReal = false;  /* was the last request a real command (not a
                                       * PING/STAT heartbeat)? gates the latency capture
                                       * so ~0-tick heartbeats don't clobber gLastLat. */
static char gLastErr[48] = "";        /* short tag of the most recent error (for id) */
static long gLastErrTick = 0;          /* TickCount of it: the footer shows it for 10 min only */
static long gRxBytes = 0;              /* request bytes received (ProcessRequest) */
extern long gABTxBytes;                /* reply bytes sent (transport.c, ABSend) */

/* 0.8d66: the traffic counters, published for other apps (the Bridge Status
 * dashboard) through Gestalt 'ABst'. The block and the 20-byte selector function
 * in front of it live in the SYSTEM heap, so a reader never follows a pointer
 * into a dead daemon's partition: after a quit the block stays, frozen, and its
 * heartbeat stops moving -- that is how a reader tells "stopped". A relaunch
 * finds the selector already registered and reuses the block. Version 1 layout;
 * fields are only ever appended, `size` says how many are there. */
typedef struct ABStatsBlock {
    long  magic;          /* 'ABst' */
    short version;        /* 1 */
    short size;           /* sizeof(ABStatsBlock) */
    long  heartbeat;      /* TickCount() of the last publish (main loop, ~8x/s) */
    long  startTick;      /* the daemon's launch tick */
    long  rx;             /* commands received (heartbeats included) */
    long  tx;             /* replies sent */
    long  err;            /* error replies */
    long  bytesIn;        /* request bytes */
    long  bytesOut;       /* reply bytes */
    long  lastLatTicks;   /* last real command's RX->TX, ticks */
} ABStatsBlock;
static ABStatsBlock *gStats = NULL;

/* Route B: the installed global _MenuSelect patch block (system heap, layout in
 * mac/journal/mspatch.a). 0 = not installed. The RESIDENT daemon installs it so
 * it persists (ToolServer reverts trap patches an MPW tool makes on exit). */
static Ptr gMSPatch = 0L;

/* The virtual mouse (0.8d67): ptrtask.a's gesture player, copied once into ONE system-heap block that every
 * PTRPLAY reuses -- task record, script, code. System heap, because a VBL task whose code lies in an application
 * partition stops running while that application is switched out, and the daemon is a background app. */
extern Ptr  PtrTaskAddr(void);      /* ptrtask.a: the code's real address (in C, &PtrTask is the jump-table entry) */
extern long PtrTaskSize(void);
#define kPtrN       14
#define kPtrIdx     16
#define kPtrWait    18
#define kPtrBtn     20
#define kPtrSteps   22
#define kPtrMax     64
#define PTRW(off)   (*(short *)(gPtrBlk + (off)))
static Ptr gPtrBlk = 0L;

/* Current activity shown on the top bar next to the green "Active" LED
 * (the command/verb being processed). */
static char gActivity[256] = "ready";

/* LED flash duration in ticks (~0.66 seconds, long enough to be seen) */
#define LED_FLASH_DURATION  40

/* Footer telemetry line (defined after the StatDec/StatStr number helpers it
 * uses; called from ShowAlive above them). */
static void DrawTelemetry(void);
static void DrawInputLine(void);

/*
 * HOST IP - Change this to your host's IP address!
 */
#define DEFAULT_HOST_IP "192.168.1.100"

/* ---- The console's NeXT-style chrome (0.8d52) -------------------------------
 * Four grays, bevels (light top-left / dark bottom-right = raised, the reverse =
 * sunken), a raised activity strip, the scroller on the LEFT with both arrows
 * together at the bottom, a sunken text area and a footer of sunken fields.
 * CONSOLE= picks the text area: classic (white) or dark. On a 1-bit screen (an
 * SE/30) the panels stay white and only the scroller track and the meter use a
 * gray pattern - text over a dithered gray is not readable at 9 pt. */
#define kStripH  24        /* activity strip */
#define kFootH   22        /* footer */
#define kInH     16        /* the command line above the footer (2026-11-24) */
#define kSbW     16        /* scroller width */
#define kChromeFont 3      /* Geneva: present on every System 7 */

enum { kShBlack = 0, kShDark, kShLight, kShWhite };
static Boolean gMono = false;     /* set in OpenMonitor: no Color QuickDraw or a 1-bit screen */
static Boolean ScreenIsMono(void);

/* CHROME=system7 (2026-12-01): the classic Macintosh frame instead of the NeXT
 * one. It is the 1-bit palette on purpose - black, white and the 50 % gray
 * pattern of a System 7 scroll-bar track - on any screen, with 1-pixel black
 * frames instead of bevels and the scroll bars where a Macintosh window has
 * them (right and bottom, an arrow at each end, a square thumb). Everything
 * the console draws goes through the few routines below and the *Parts/
 * ConsoleRects geometry, which the click hit-testing reads too, so the switch
 * lives there and nowhere else. */
#define kClassic  (gPrefs.chrome == 1)
#define kFlat     (gMono || kClassic)      /* black, white and one gray pattern */

static void PenShade(short s)
{
    static RGBColor k[4] = { {0, 0, 0}, {0x5555, 0x5555, 0x5555},
                             {0xAAAA, 0xAAAA, 0xAAAA}, {0xFFFF, 0xFFFF, 0xFFFF} };
    if (kFlat) RGBForeColor(s <= kShDark ? &k[kShBlack] : &k[kShWhite]);
    else       RGBForeColor(&k[s]);
}

static void Shade(const Rect *r, short s)
{
    if (kFlat && s == kShDark) {                  /* the one gray a 1-bit screen keeps */
        RGBColor b = { 0, 0, 0 }, w = { 0xFFFF, 0xFFFF, 0xFFFF }, saveBk;
        /* the pattern's white dots are the BACK colour: white, not whatever the
         * port has - in night mode that was the console's near-black, and the
         * System 7 scroll-bar track came out black (2026-12-01) */
        GetBackColor(&saveBk);
        RGBForeColor(&b);
        RGBBackColor(&w);
        FillRect(r, &qd.gray);
        RGBBackColor(&saveBk);
    } else {
        PenShade(s);
        PaintRect(r);
    }
    PenShade(kShBlack);
}

static void Bevel(const Rect *r, Boolean raised)
{
    short l = r->left, tp = r->top, rr = r->right - 1, b = r->bottom - 1;
    if (kClassic) {                               /* System 7: a plain black frame */
        PenShade(kShBlack);
        FrameRect(r);
        return;
    }
    PenShade(raised ? kShWhite : kShDark);
    MoveTo(l, b); LineTo(l, tp); LineTo(rr, tp);
    PenShade(raised ? kShBlack : kShWhite);
    MoveTo(l, b); LineTo(rr, b); LineTo(rr, tp);
    PenShade(kShBlack);
}

/* Text-area colours for CONSOLE=classic|dark: background, output, commands. */
static void ConsoleColors(RGBColor *bg, RGBColor *out, RGBColor *cmd)
{
    Boolean dark = (gPrefs.console == 1);
    bg->red = bg->green = bg->blue = dark ? (gMono ? 0x0000 : 0x1010) : 0xFFFF;
    /* without bold, commands and output differ by brightness alone - so far apart */
    out->red = out->green = out->blue = dark ? (gMono ? 0xFFFF : 0xA0A0) : (gMono ? 0x0000 : 0x5555);
    cmd->red = cmd->green = cmd->blue = dark ? 0xFFFF : 0x0000;
}

static void ConsoleBack(void)
{
    RGBColor bg, o, c;
    ConsoleColors(&bg, &o, &c);
    RGBBackColor(&bg);
}

/* The four areas of the window, from its current size. */
static void ConsoleRects(Rect *strip, Rect *track, Rect *frame, Rect *foot)
{
    short w = gStatusWindow->portRect.right - gStatusWindow->portRect.left;
    short h = gStatusWindow->portRect.bottom - gStatusWindow->portRect.top;
    SetRect(strip, 0, 0, w, kStripH);
    SetRect(foot,  0, (short)(h - kFootH), (short)(w - 15), h);   /* stops before the size box */
    if (kClassic) {
        /* System 7: the vertical scroll bar on the RIGHT edge, overlapping the
         * window frame by a pixel as a Macintosh scroll bar does, from the
         * strip's bottom line down to the horizontal one; the text runs to the
         * left edge with no frame of its own - the scroll bars bound it. */
        short inTop = (short)(h - kFootH - kInH - 1);           /* InputRect's top */
        SetRect(track, (short)(w - 15), (short)(kStripH - 1), (short)(w + 1), (short)(inTop - 14));
        SetRect(frame, 0, kStripH, (short)(w - 15), (short)(inTop - 15));
        return;
    }
    SetRect(track, 4, kStripH + 4, 4 + kSbW, (short)(h - kFootH - kInH - 4));
    /* the frame stops above the horizontal scroller (2026-11-23), which stops
     * above the command line (2026-11-24) */
    SetRect(frame, 4 + kSbW + 4, kStripH + 4, (short)(w - 4),
            (short)(h - kFootH - kInH - 4 - kSbW - 3));
}

/* The command line: one sunken row between the horizontal scroller and the footer. */
static void InputRect(Rect *r)
{
    short w = gStatusWindow->portRect.right - gStatusWindow->portRect.left;
    short h = gStatusWindow->portRect.bottom - gStatusWindow->portRect.top;
    if (kClassic)                 /* edge to edge, its frame shared with the scroll bar's */
        SetRect(r, -1, (short)(h - kFootH - kInH - 1), (short)(w + 1), (short)(h - kFootH));
    else
        SetRect(r, 4, (short)(h - kFootH - kInH - 1), (short)(w - 4), (short)(h - kFootH - 2));
}

/* The night-mode button at the right end of the top strip (2026-11-22). */
static void NightButtonRect(Rect *r)
{
    Rect strip, tr, fr, ft;
    ConsoleRects(&strip, &tr, &fr, &ft);
    SetRect(r, (short)(strip.right - 25), 4, (short)(strip.right - 7), (short)(strip.bottom - 4));
}

/* A half moon on a NeXT button: raised in classic, pressed in when night mode is on. */
static void DrawNightButton(void)
{
    Rect r, moon;
    Boolean on = (gPrefs.console == 1);
    NightButtonRect(&r);
    Shade(&r, on ? kShDark : kShLight);
    SetRect(&moon, (short)(r.left + 4), (short)(r.top + 3), (short)(r.left + 14), (short)(r.top + 13));
    PenShade(on ? kShWhite : kShBlack);
    PaintOval(&moon);
    OffsetRect(&moon, 3, -2);                     /* carve the crescent with the button face */
    PenShade(on ? kShDark : kShLight);
    PaintOval(&moon);
    Bevel(&r, !on);
    PenShade(kShBlack);
}

/* Paint the text area's well (inside the sunken frame) in the console background. */
static void ClearTextArea(void)
{
    Rect s, tr, fr, ft;
    ConsoleRects(&s, &tr, &fr, &ft);
    if (!kClassic) InsetRect(&fr, 2, 2);    /* inside the NeXT bevel; System 7 has none */
    ConsoleBack();
    EraseRect(&fr);
}

/*
 * Activity strip: a raised panel with a sunken LED well (black while data moves,
 * dark gray when idle) and the current activity on one line.
 */
static Boolean gChromeForce = true;   /* DrawConsole: repaint strip and footer in full */
static Boolean gInUpdate = false;     /* inside BeginUpdate: draw, but do not record what was
                                       * drawn - only the invalid part reaches the screen, so the
                                       * caches must keep describing what is on screen elsewhere */

/* Text with its background in one pass (srcCopy), then the rest of the slot
 * filled in the panel colour - no erase-then-draw, which flickers on a real
 * screen when it happens 8x a second (Duo 230, 2026-11-22). */
static void DrawSlot(const Rect *slot, short x, short baseline, ConstStr255Param s, short fg)
{
    Rect rest;
    Point pen;
    RGBColor bg;
    PenShade(kShLight);
    GetForeColor(&bg);
    if (kFlat) { bg.red = bg.green = bg.blue = 0xFFFF; }
    RGBBackColor(&bg);
    TextMode(srcCopy);
    PenShade(fg);
    MoveTo(x, baseline);
    {
        /* never past the slot: a narrow window let "err:badreq" run into the
         * size box (operator screenshot, 2026-11-24) - cut it to fit instead */
        Str255 t;
        short  k;
        for (k = 0; k <= s[0]; k++) t[k] = s[k];
        while (t[0] > 0 && x + StringWidth(t) > slot->right) t[0]--;
        DrawString(t);
        pen.h = (short)(x + StringWidth(t));
    }
    rest = *slot;
    if (pen.h > rest.left) rest.left = pen.h;
    if (rest.right > rest.left) EraseRect(&rest);   /* in the panel colour: no visible flash */
    {
        Rect lead = *slot;
        lead.right = x;
        if (lead.right > lead.left) EraseRect(&lead);
    }
    TextMode(srcOr);
    PenShade(kShBlack);
}

/*
 * Activity strip: a raised panel with a sunken LED well (black while data moves,
 * dark gray when idle) and the current activity on one line. The panel is
 * painted only on a full update; LED and text only when they change.
 */
void DrawLEDs(void)
{
    static Boolean lastActive = 2;
    static char    lastAct[256];
    Rect strip, track, frame, foot, led, slot;
    Str255 pstr;
    short i;
    long now;
    Boolean active, full;

    if (gStatusWindow == NULL) return;

    SetPort(gStatusWindow);
    PenNormal();
    ConsoleRects(&strip, &track, &frame, &foot);
    now = TickCount();
    active = (now - gLastRX < LED_FLASH_DURATION) ||
             (now - gLastTX < LED_FLASH_DURATION);
    full = gChromeForce;
    if (!full && active == lastActive && strcmp(lastAct, gActivity) == 0) return;

    TextFont(kChromeFont);
    TextSize(9);
    if (full) {
        Shade(&strip, kShLight);
        if (kClassic) {                           /* System 7: white, one line below */
            PenShade(kShBlack);
            MoveTo(strip.left, (short)(strip.bottom - 1));
            LineTo(strip.right, (short)(strip.bottom - 1));
        } else {
            Bevel(&strip, true);
        }
        SetRect(&led, 8, 5, 22, 19);
        Shade(&led, kShWhite);
        Bevel(&led, false);
        DrawNightButton();
    }
    if (full || active != lastActive) {
        SetRect(&led, 11, 8, 19, 16);
        if (active && !gMono) {
            /* green while traffic flows: black against dark gray could not be
             * told apart at a glance (operator, 2026-11-22) */
            RGBColor g;
            g.red = 0x0000; g.green = 0xC000; g.blue = 0x0000;
            RGBForeColor(&g);
            PaintRect(&led);
            ForeColor(blackColor);
        } else {
            Shade(&led, active ? kShBlack : kShDark);
        }
        SetRect(&slot, 28, 4, 70, (short)(strip.bottom - 3));
        TextFace(bold);
        DrawSlot(&slot, 30, 16, active ? "\pActive" : "\pIdle", kShBlack);
    }
    if (full || strcmp(lastAct, gActivity) != 0) {
        for (i = 0; gActivity[i] && i < 250; i++) pstr[i + 1] = gActivity[i];
        pstr[0] = (unsigned char)i;
        SetRect(&slot, 70, 4, (short)(strip.right - 30), (short)(strip.bottom - 3));   /* the night button sits right */
        TextFace(0);
        DrawSlot(&slot, 72, 16, pstr, kShDark);
    }
    if (!gInUpdate) {
        lastActive = active;
        strncpy(lastAct, gActivity, sizeof(lastAct) - 1);
        lastAct[sizeof(lastAct) - 1] = '\0';
    }
    TextFace(0);
    TextFont(0);
    TextSize(12);
    ConsoleBack();
}

/* The scroller, drawn by us: the ControlHandle only holds value and maximum
 * (it is hidden), and clicks are hit-tested geometrically in the event loop. */
static void ScrollerParts(Rect *track, Rect *up, Rect *down, Rect *area)
{
    Rect s, f, ft;
    ConsoleRects(&s, track, &f, &ft);
    if (kClassic) {               /* an arrow at each end, sharing the track's frame lines */
        SetRect(up,   track->left, track->top, track->right, (short)(track->top + 16));
        SetRect(down, track->left, (short)(track->bottom - 16), track->right, track->bottom);
        SetRect(area, (short)(track->left + 1), up->bottom, (short)(track->right - 1), down->top);
        return;
    }
    SetRect(down, (short)(track->left + 1), (short)(track->bottom - 17),
                  (short)(track->right - 1), (short)(track->bottom - 1));
    SetRect(up,   down->left, (short)(down->top - 16), down->right, down->top);
    SetRect(area, (short)(track->left + 1), (short)(track->top + 1),
                  (short)(track->right - 1), up->top);
}

static void Arrow(const Rect *b, Boolean pointUp)
{
    short cx = (short)((b->left + b->right) / 2), cy = (short)((b->top + b->bottom) / 2), i;
    PenShade(kShBlack);
    for (i = 0; i < 4; i++) {
        short y = pointUp ? (short)(cy - 2 + i) : (short)(cy + 2 - i);
        MoveTo((short)(cx - i), y);
        LineTo((short)(cx + i), y);
    }
}

/* ---- horizontal scroller (2026-11-23) -------------------------------------
 * The log no longer wraps (TE crOnly): a long line runs on to the right and
 * this scroller moves the view sideways. Same NeXT look as the vertical one;
 * both arrows at its LEFT end, so all four sit together in the corner by the
 * vertical scroller's arrows. Its range is the longest line now in the log,
 * not LOG_W, so it never scrolls into empty space. */
static short gColW  = 6;                 /* log font's character width */
static short gTextW = LOG_W * 6 + 8;     /* TE destRect width: the longest possible line */

static void HScrollerParts(Rect *track, Rect *left, Rect *right, Rect *area)
{
    Rect s, tr, f, ft;
    ConsoleRects(&s, &tr, &f, &ft);
    if (kClassic) {               /* along the bottom, left arrow left, right arrow right */
        SetRect(track, -1, f.bottom, (short)(tr.left + 1), (short)(f.bottom + 16));
        SetRect(left,  track->left, track->top, (short)(track->left + 16), track->bottom);
        SetRect(right, (short)(track->right - 16), track->top, track->right, track->bottom);
        SetRect(area,  left->right, (short)(track->top + 1), right->left, (short)(track->bottom - 1));
        return;
    }
    SetRect(track, f.left, (short)(f.bottom + 3), f.right, (short)(f.bottom + 3 + kSbW));
    SetRect(left,  (short)(track->left + 1), (short)(track->top + 1),
                   (short)(track->left + 17), (short)(track->bottom - 1));
    SetRect(right, left->right, left->top, (short)(left->right + 16), left->bottom);
    SetRect(area,  right->right, (short)(track->top + 1),
                   (short)(track->right - 1), (short)(track->bottom - 1));
}

static void ArrowH(const Rect *b, Boolean pointLeft)
{
    short cx = (short)((b->left + b->right) / 2), cy = (short)((b->top + b->bottom) / 2), i;
    PenShade(kShBlack);
    for (i = 0; i < 4; i++) {
        short x = pointLeft ? (short)(cx - 2 + i) : (short)(cx + 2 - i);
        MoveTo(x, (short)(cy - i));
        LineTo(x, (short)(cy + i));
    }
}

/* Longest line now shown, in pixels of the log font. */
static short LogContentW(void)
{
    short line, idx, k, mx = 0;
    for (line = 0; line < gLogN; line++) {
        idx = (short)((gLogHead - gLogN + line + 2 * LOG_LINES) % LOG_LINES);
        if (LOG_HIDDEN(idx)) continue;
        for (k = 0; gLog[idx][k]; k++) ;
        if (k > mx) mx = k;
    }
    return (short)(mx * gColW + 8);
}

static short LogHPos(void)
{
    short v;
    if (gLogTE == NULL) return 0;
    v = (short)((**gLogTE).viewRect.left - (**gLogTE).destRect.left);
    return (v < 0) ? 0 : v;
}

static short LogHMax(void)
{
    short m;
    if (gLogTE == NULL) return 0;
    m = (short)(LogContentW() - ((**gLogTE).viewRect.right - (**gLogTE).viewRect.left));
    return (m < 0) ? 0 : m;
}

/* System 7 scroll arrows: hollow, with a stem, in a framed white box. The
 * shape is drawn as one outline (OpenPoly/FramePoly would need a handle per
 * draw); `dir` 0 up, 1 down, 2 left, 3 right. */
static void ClassicArrow(const Rect *b, short dir)
{
    static const signed char px[8] = { 0, 5, 2, 2, -2, -2, -5, 0 };   /* up-arrow outline */
    static const signed char py[8] = { -5, 0, 0, 4, 4, 0, 0, -5 };
    short cx = (short)((b->left + b->right) / 2), cy = (short)((b->top + b->bottom) / 2 - 1), i;
    Rect  in = *b;
    PenShade(kShWhite);
    InsetRect(&in, 1, 1);
    PaintRect(&in);
    PenShade(kShBlack);
    FrameRect(b);
    for (i = 0; i < 8; i++) {
        short x = px[i], y = py[i], h, v;
        switch (dir) {
            case 1:  h = x;  v = -y; break;          /* down  */
            case 2:  h = y;  v = x;  break;          /* left  */
            case 3:  h = -y; v = x;  break;          /* right */
            default: h = x;  v = y;  break;          /* up    */
        }
        if (dir >= 2) { h = (short)(h + cx); v = (short)(v + cy + 1); }
        else          { h = (short)(h + cx - 1); v = (short)(v + cy); }
        if (i == 0) MoveTo(h, v); else LineTo(h, v);
    }
}

/* A System 7 scroll bar's track and thumb. `area` is the part between the
 * arrows; the thumb is the classic fixed square, placed by value/max. Nothing
 * to scroll shows the track white and empty, as a Macintosh does. */
static void ClassicTrack(const Rect *track, const Rect *area, Boolean vertical, short v, short mx)
{
    Rect knob;
    PenShade(kShBlack);
    FrameRect(track);
    if (mx <= 0) {
        PenShade(kShWhite);
        PaintRect(area);
        PenShade(kShBlack);
        return;
    }
    Shade(area, kShDark);                         /* the 50 % gray pattern */
    knob = *area;
    if (vertical) {
        short span = (short)(area->bottom - area->top + 2 - 16);
        knob.left = track->left; knob.right = track->right;
        knob.top = (short)(area->top - 1 + ((span > 0) ? ((long)span * v) / mx : 0));
        knob.bottom = (short)(knob.top + 16);
    } else {
        short span = (short)(area->right - area->left + 2 - 16);
        knob.top = track->top; knob.bottom = track->bottom;
        knob.left = (short)(area->left - 1 + ((span > 0) ? ((long)span * v) / mx : 0));
        knob.right = (short)(knob.left + 16);
    }
    PenShade(kShWhite);
    PaintRect(&knob);
    PenShade(kShBlack);
    FrameRect(&knob);
}

static void DrawHScroller(void)
{
    Rect track, lA, rA, area, knob;
    short mx, v, vis, kw, span;

    if (gStatusWindow == NULL || gLogTE == NULL) return;
    SetPort(gStatusWindow);
    HScrollerParts(&track, &lA, &rA, &area);
    vis  = (short)((**gLogTE).viewRect.right - (**gLogTE).viewRect.left);
    mx   = LogHMax();
    v    = LogHPos();
    if (v > mx) v = mx;
    if (kClassic) {
        ClassicTrack(&track, &area, false, v, mx);
        ClassicArrow(&lA, 2);
        ClassicArrow(&rA, 3);
        ConsoleBack();
        return;
    }
    Shade(&track, kShDark);
    Bevel(&track, false);
    Shade(&lA, kShLight); Bevel(&lA, true); ArrowH(&lA, true);
    Shade(&rA, kShLight); Bevel(&rA, true); ArrowH(&rA, false);
    span = (short)(area.right - area.left);
    kw = (mx <= 0) ? span : (short)(((long)span * vis) / (vis + mx));
    if (kw < 14) kw = 14;
    if (kw > span) kw = span;
    knob = area;
    knob.left  = (short)(area.left + ((mx <= 0) ? 0 : ((long)(span - kw) * v) / mx));
    knob.right = (short)(knob.left + kw);
    Shade(&knob, kShLight);
    Bevel(&knob, true);
    PenShade(kShDark);
    MoveTo((short)((knob.left + knob.right) / 2), (short)(knob.top + 3));
    LineTo((short)((knob.left + knob.right) / 2), (short)(knob.bottom - 4));
    PenShade(kShBlack);
    ConsoleBack();
}

static void DrawScroller(void)
{
    Rect track, up, down, area, knob;
    short mx, v, vis, kh, span;

    if (gStatusWindow == NULL || gScroll == NULL) return;
    SetPort(gStatusWindow);
    ScrollerParts(&track, &up, &down, &area);
    if (!kClassic) {
        Shade(&track, kShDark);
        Bevel(&track, false);
        Shade(&up, kShLight);   Bevel(&up, true);   Arrow(&up, true);
        Shade(&down, kShLight); Bevel(&down, true); Arrow(&down, false);
    }

    /* From the TE itself - what is on screen - not from the hidden control: on
     * the Duo the knob sat at the top while the view showed the newest lines. */
    vis = (gLogTE != NULL) ? (short)(((**gLogTE).viewRect.bottom - (**gLogTE).viewRect.top) / gLineHeight) : 1;
    if (vis < 1) vis = 1;
    mx = (gLogTE != NULL) ? (short)((**gLogTE).nLines - vis) : 0;
    if (mx < 0) mx = 0;
    v  = (gLogTE != NULL) ? (short)(((**gLogTE).viewRect.top - (**gLogTE).destRect.top) / gLineHeight) : 0;
    if (v < 0) v = 0;
    if (v > mx) v = mx;
    span = (short)(area.bottom - area.top);
    kh = (mx <= 0) ? span : (short)(((long)span * vis) / (vis + mx));
    if (kh < 14) kh = 14;
    if (kh > span) kh = span;
    if (kClassic) {
        ClassicTrack(&track, &area, true, v, mx);
        ClassicArrow(&up, 0);
        ClassicArrow(&down, 1);
        ConsoleBack();
        DrawHScroller();
        return;
    }
    knob = area;
    knob.top    = (short)(area.top + ((mx <= 0) ? 0 : ((long)(span - kh) * v) / mx));
    knob.bottom = (short)(knob.top + kh);
    Shade(&knob, kShLight);
    Bevel(&knob, true);
    PenShade(kShDark);
    MoveTo((short)(knob.left + 3), (short)((knob.top + knob.bottom) / 2));
    LineTo((short)(knob.right - 4), (short)((knob.top + knob.bottom) / 2));
    PenShade(kShBlack);
    ConsoleBack();
    DrawHScroller();                     /* the two always change together */
}

/*
 * Set the current activity shown on the top bar. Strips the "COMMAND:<len>\n"
 * wire header so the real MPW command shows (verbs like SCREENSHOT/LAUNCH: are
 * passed through), and stops at the first line end. Redraws the bar.
 * (Classic-Mac C: '\r' is byte 0x0A, '\n' is 0x0D — both line ends are caught.)
 */
void SetActivity(const char *msg)
{
    short i;
    const char *p = msg;

    if (msg[0]=='C' && msg[1]=='O' && msg[2]=='M' && msg[3]=='M' &&
        msg[4]=='A' && msg[5]=='N' && msg[6]=='D' && msg[7]==':') {
        p = msg + 8;
        while (*p && *p != '\r' && *p != '\n') p++;   /* skip past <len> */
        if (*p) p++;                                  /* skip the separator */
    }

    for (i = 0; p[i] && i < (short)sizeof(gActivity) - 1; i++) {
        if (p[i] == '\r' || p[i] == '\n') break;
        gActivity[i] = p[i];
    }
    gActivity[i] = '\0';
    if (i == 0) { gActivity[0] = 'i'; gActivity[1] = 'd'; gActivity[2] = 'l';
                  gActivity[3] = 'e'; gActivity[4] = '\0'; }
    /* No drawing here: this runs inside command processing, where drawing does
     * not reliably reach the screen (see SyncLogTE). The strip remembers what it
     * drew, so a paint lost here was never repeated - it showed "CON" of
     * "CONNECTED ..." for good (0.8d52). ShowAlive redraws within 8 ticks. */
}

/* The log body's rectangle in the window's local coords: full width, between the
 * top activity bar (18px) and the Alive line + grow box (16px). Reflows with the
 * window. Inset 2px so text doesn't touch the frame. */
void MonitorBodyRect(Rect *r)
{
    Rect s, tr, ft;
    ConsoleRects(&s, &tr, r, &ft);
    InsetRect(r, 5, 4);          /* the TE text, inside the frame's 2 px bevel + margin */
}

/* Scroll the log so display line `topLine` sits at the top of the view. */
static void ScrollLogTo(short topLine)
{
    short curTop, delta;
    if (gLogTE == NULL) return;
    curTop = (short)(((**gLogTE).viewRect.top - (**gLogTE).destRect.top) / gLineHeight);
    delta = (short)((curTop - topLine) * gLineHeight);
    ConsoleBack();
    if (delta != 0) TEScroll(0, delta, gLogTE);
}

/* Max scrollbar value = number of lines that don't fit in the view. */
static short LogMaxScroll(void)
{
    short vis, n;
    if (gLogTE == NULL) return 0;
    vis = (short)(((**gLogTE).viewRect.bottom - (**gLogTE).viewRect.top) / gLineHeight);
    n = (**gLogTE).nLines;
    return (n - vis < 0) ? 0 : (short)(n - vis);
}

/* Holding the mouse on the scroller (2026-11-23). A click used to move one line
 * and holding did nothing more. The repeat is NOT a StillDown loop in the click
 * handler: that would keep ProcessRequest from running for as long as the
 * button is held, the starvation a held-open menu causes (the link drops after
 * ~30 s). Instead the click arms gScrollHold and ServiceScrollHold, called from
 * CheckUserAbort on every main-loop pass (<= 2 ticks), does the repeat while
 * Button() stays down — so the bridge keeps being served in between.
 *   +1/-1: an arrow, one line per kScrollRepeat ticks after kScrollDelay
 *   2:     the track, the view follows the pointer (drag)
 *   +3/-3, 4: the same on the horizontal scroller (2 characters a step) */
#define kScrollDelay  18                 /* ~0.3 s before the repeat starts */
#define kScrollRepeat 3                  /* then ~20 lines/s */
static short gScrollHold = 0;
static long  gScrollNext = 0;

/* Where the view really is (from the TE, as DrawScroller reads it). */
static short LogScrollPos(void)
{
    short v, mx = LogMaxScroll();
    if (gLogTE == NULL) return 0;
    v = (short)(((**gLogTE).viewRect.top - (**gLogTE).destRect.top) / gLineHeight);
    if (v < 0) v = 0;
    if (v > mx) v = mx;
    return v;
}

static void ScrollLogSet(short v)
{
    short mx = LogMaxScroll();
    if (v < 0) v = 0;
    if (v > mx) v = mx;
    if (gScroll != NULL) { SetControlMaximum(gScroll, mx); SetControlValue(gScroll, v); }
    ScrollLogTo(v);
    DrawScroller();
}

/* Track hit at local point pt -> the line that belongs at the top. */
static short ScrollTrackValue(Point pt)
{
    Rect sbR, upR, downR, areaR;
    short trackH, trackY;
    ScrollerParts(&sbR, &upR, &downR, &areaR);
    trackH = (short)(areaR.bottom - areaR.top);
    trackY = (short)(pt.v - areaR.top);
    if (trackY < 0) trackY = 0;
    if (trackY > trackH) trackY = trackH;
    return (trackH > 0) ? (short)(((long)trackY * LogMaxScroll()) / trackH) : 0;
}

static void ScrollLogHSet(short px)
{
    short mx = LogHMax(), cur = LogHPos();
    if (px > mx) px = mx;
    if (px < 0) px = 0;
    ConsoleBack();
    if (px != cur) TEScroll((short)(cur - px), 0, gLogTE);
    DrawHScroller();
}

static short HScrollTrackValue(Point pt)
{
    Rect tr, lA, rA, area;
    short w, x;
    HScrollerParts(&tr, &lA, &rA, &area);
    w = (short)(area.right - area.left);
    x = (short)(pt.h - area.left);
    if (x < 0) x = 0;
    if (x > w) x = w;
    return (w > 0) ? (short)(((long)x * LogHMax()) / w) : 0;
}

/* The TE's rectangles from the window: view = the body, dest = as wide as the
 * longest possible line, so crOnly text never wraps. Back to the left edge. */
static void SetLogTERects(void)
{
    Rect body, dest;
    if (gLogTE == NULL) return;
    MonitorBodyRect(&body);
    dest = body;
    dest.right = (short)(body.left + gTextW);
    (**gLogTE).viewRect = body;
    (**gLogTE).destRect = dest;
    gLogDirty = gLogFull = true;
}

/* The log font's character width (the port's font is restored after). */
static void MeasureLogCol(void)
{
    short f = qd.thePort->txFont, z = qd.thePort->txSize;
    TextFont(gLogFont);
    TextSize(gLogSize);
    gColW = CharWidth('M');
    if (gColW < 1) gColW = 6;
    gTextW = (short)(LOG_W * gColW + 8);
    TextFont(f);
    TextSize(z);
}

static void ServiceScrollHold(void)
{
    GrafPtr save;
    if (gScrollHold == 0) return;
    if (gStatusWindow == NULL || gLogTE == NULL || !Button()) { gScrollHold = 0; return; }
    GetPort(&save);
    SetPort(gStatusWindow);
    if (gScrollHold == 2 || gScrollHold == 4) {
        Point pt;
        GetMouse(&pt);                       /* local to gStatusWindow */
        if (gScrollHold == 2) {
            if (ScrollTrackValue(pt) != LogScrollPos()) ScrollLogSet(ScrollTrackValue(pt));
        } else if (HScrollTrackValue(pt) != LogHPos()) {
            ScrollLogHSet(HScrollTrackValue(pt));
        }
    } else if (TickCount() >= gScrollNext) {
        if (gScrollHold == 1 || gScrollHold == -1)
            ScrollLogSet((short)(LogScrollPos() + gScrollHold));
        else                                 /* +-3: two characters a step */
            ScrollLogHSet((short)(LogHPos() + (gScrollHold / 3) * 2 * gColW));
        gScrollNext = TickCount() + kScrollRepeat;
    }
    SetPort(save);
}

/* Flatten the ring into the TextEdit field so its text mirrors the log, then
 * pin the view to the bottom (newest visible). Rebuilding wholesale resets any
 * in-progress mouse selection, but only fires on NEW traffic (gLogDirty) — while
 * the bridge is idle (the usual time you read/copy a result) the selection is
 * stable. */
static void SyncLogTEFull(void)
{
    short line, idx, k;
    long n = 0;
    long cmdS[LOG_LINES], cmdE[LOG_LINES];        /* char ranges of command lines */
    short nCmd = 0;
    Boolean wasAtBottom;

    if (gLogTE == NULL) return;

    /* If the user has scrolled up to read history, DON'T yank them to the bottom
     * on new traffic; only auto-follow when they're already at the end. */
    wasAtBottom = (gScroll == NULL) ||
                  (GetControlValue(gScroll) >= GetControlMaximum(gScroll));

    gTELines = 0;
    for (line = 0; line < gLogN; line++) {
        long lineStart;
        idx = (gLogHead - gLogN + line + 2 * LOG_LINES) % LOG_LINES;
        if (LOG_HIDDEN(idx)) continue;          /* collapsed detail / hidden poll */
        lineStart = n;
        for (k = 0; gLog[idx][k] && k < LOG_W - 1; k++) gTEBuf[n++] = gLog[idx][k];
        if (gLogKind[idx] == 2 && nCmd < LOG_LINES) {       /* a command line -> bold */
            cmdS[nCmd] = lineStart; cmdE[nCmd] = n; nCmd++;
        }
        gTELines++;
        gTEBuf[n++] = '\n';                       /* TE line break: MPW C '\n' is
                                                   * 0x0D (CR), the char TextEdit
                                                   * breaks on; '\r' is 0x0A (LF),
                                                   * which TE draws as a box glyph. */
    }
    TESetText(gTEBuf, n, gLogTE);

    /* Style: everything plain in the output colour, then each command line bold
     * in the command colour (CONSOLE=classic|dark). */
    {
        TextStyle ts;
        RGBColor  bg, outC, cmdC;
        short c;
        ConsoleColors(&bg, &outC, &cmdC);
        ts.tsFace = 0;
        ts.tsColor = outC;
        ts.tsFont = gLogFont;
        ts.tsSize = gLogSize;
        TESetSelect(0, n, gLogTE);
        TESetStyle(doFont + doSize + doFace + doColor, &ts, false, gLogTE);
        ts.tsFace = 0;          /* commands by brightness, not bold: Monaco 9 bold smears */
        ts.tsColor = cmdC;
        for (c = 0; c < nCmd; c++) {
            TESetSelect(cmdS[c], cmdE[c], gLogTE);
            TESetStyle(doFace + doColor, &ts, false, gLogTE);
        }
        /* TESetText laid the text out in the PORT's font - after the strip was
         * drawn that is Chicago 12, 16 px a line - and TESetStyle without a
         * redraw does not lay it out again: the log stood 16 px apart after a
         * night-mode switch (2026-11-22). Recompute the line breaks/heights. */
        TECalText(gLogTE);
    }

    /* Match the scrollbar to the new line count, then either follow the bottom
     * (TESelView) or restore the user's scrolled-up position. */
    {
        short mx = LogMaxScroll();
        if (gScroll != NULL) SetControlMaximum(gScroll, mx);
        if (wasAtBottom) {
            TESetSelect(n, n, gLogTE);
            TESelView(gLogTE);
            if (gScroll != NULL) SetControlValue(gScroll, mx);
        } else if (gScroll != NULL) {
            ScrollLogTo(GetControlValue(gScroll));
        }
    }

    /* TESetText updates the record but does NOT redraw — repaint the body here
     * (we run from ShowAlive's render-safe context). Without this only the very
     * first line (drawn via OpenMonitor's InvalRect) would ever appear. */
    {
        Rect body;
        MonitorBodyRect(&body);
        ClearTextArea();
        TEUpdate(&body, gLogTE);
    }
    DrawScroller();
}

/* Append ONE ring line to the end of the TE in its own style, in one call.
 * TEStyleInsert carries the style with the text, so nothing is restyled and
 * TextEdit redraws only the new line. */
static void TEAppendLine(const char *s, Boolean isCommand)
{
    TextStyle    ts;
    short        lh, asc, k;
    long         end;
    StScrpHandle st;
    char         buf[LOG_W + 1];

    for (k = 0; s[k] && k < LOG_W - 1; k++) buf[k] = s[k];
    buf[k++] = '\n';                              /* TE line break (0x0D in MPW C) */
    end = (**gLogTE).teLength;
    TEGetStyle(0, &ts, &lh, &asc, gLogTE);        /* the field's font, size, colour */
    st = (StScrpHandle)NewHandle(sizeof(StScrpRec));
    if (st == NULL) return;
    (**st).scrpNStyles = 1;
    (**st).scrpStyleTab[0].scrpStartChar = 0;
    (**st).scrpStyleTab[0].scrpHeight    = lh;
    (**st).scrpStyleTab[0].scrpAscent    = asc;
    (**st).scrpStyleTab[0].scrpFont      = ts.tsFont;
    (**st).scrpStyleTab[0].scrpFace      = 0;   /* no synthetic bold: Monaco 9 smears (2026-11-22) */
    (**st).scrpStyleTab[0].scrpSize      = ts.tsSize;
    {
        RGBColor bg, outC, cmdC;
        ConsoleColors(&bg, &outC, &cmdC);
        (**st).scrpStyleTab[0].scrpColor = isCommand ? cmdC : outC;
    }
    TESetSelect(end, end, gLogTE);
    TEStyleInsert(buf, (long)k, st, gLogTE);
    DisposeHandle((Handle)st);
    gTELines++;
}

/* Remove the oldest line from the top of the TE. */
static void TEDropFirstLine(void)
{
    long  n = (**gLogTE).teLength, i;
    char *p;
    HLock((**gLogTE).hText);
    p = *(**gLogTE).hText;
    for (i = 0; i < n && p[i] != '\n'; i++) ;
    HUnlock((**gLogTE).hText);
    TESetSelect(0, (i < n) ? i + 1 : n, gLogTE);
    TEDelete(gLogTE);
    gTELines--;
}

/* Bring the TE in step with the ring after new traffic.
 *
 * It used to rebuild the whole field every time (SyncLogTEFull): set all 60
 * ring lines again, restyle the whole text and then each command line with its
 * own TESetStyle, and repaint the body. On a PowerBook Duo 230 (33 MHz, a
 * 1152x870 screen) that grew with the ring's fill to 3.3 s per command, and to
 * 7.8 s per LISTDIR in a long walk; with the console hidden the same command
 * stayed at 1.0 s (2026-11-22). Now only the new lines are appended in their
 * own style and the oldest dropped; a wholesale rebuild remains for structural
 * changes (open, show, resize, details on/off) and for a burst larger than the
 * field. */
void SyncLogTE(void)
{
    short   j, idx, add;
    Boolean wasAtBottom;

    if (gLogTE == NULL) return;
    add = gLogAdded;
    if (gLogFull || add > LOG_LINES / 2 || gTELines == 0) {
        SyncLogTEFull();
        gLogFull = false;
        gLogAdded = 0;
        return;
    }
    wasAtBottom = (gScroll == NULL) ||
                  (GetControlValue(gScroll) >= GetControlMaximum(gScroll));
    ConsoleBack();                                 /* TE draws on the port's background */
    for (j = add - 1; j >= 0; j--) {               /* oldest new line first */
        idx = (short)((gLogHead - 1 - j + 2 * LOG_LINES) % LOG_LINES);
        if (LOG_HIDDEN(idx)) continue;              /* collapsed detail / hidden poll */
        TEAppendLine(gLog[idx], (Boolean)(gLogKind[idx] == 2));
    }
    while (gTELines > LOG_LINES) TEDropFirstLine();
    gLogAdded = 0;

    {
        short mx = LogMaxScroll();
        if (gScroll != NULL) SetControlMaximum(gScroll, mx);
        if (wasAtBottom) {
            long n = (**gLogTE).teLength;
            TESetSelect(n, n, gLogTE);
            TESelView(gLogTE);
            if (gScroll != NULL) SetControlValue(gScroll, mx);
        } else if (gScroll != NULL) {
            ScrollLogTo(GetControlValue(gScroll));
        }
    }
    DrawScroller();
}

/* Redraw the log body. With the TE field present (window open) this is a
 * TEUpdate; the old ring-DrawString path is kept only as a guard. */
void RedrawLog(void)
{
    Rect body;

    if (gStatusWindow == NULL || gLogTE == NULL) return;
    SetPort(gStatusWindow);
    MonitorBodyRect(&body);
    ClearTextArea();
    TEUpdate(&body, gLogTE);
}

/* The whole window: gray ground, strip, sunken text frame, log, scroller, footer. */
static void DrawConsole(void)
{
    Rect strip, track, frame, foot, inner;
    if (gStatusWindow == NULL) return;
    SetPort(gStatusWindow);
    PenNormal();
    Shade(&gStatusWindow->portRect, kShLight);
    gChromeForce = true;
    DrawLEDs();
    ConsoleRects(&strip, &track, &frame, &foot);
    if (!kClassic) {                     /* System 7: the scroll bars bound the text */
        Bevel(&frame, false);
        inner = frame; InsetRect(&inner, 1, 1);
        Bevel(&inner, false);
    }
    RedrawLog();
    DrawScroller();
    DrawTelemetry();
    DrawInputLine();
    gChromeForce = false;
    {
        /* The size box, only here - on a real update, drawn as a NeXT button
         * of our own: DrawGrowIcon erased it to a WHITE square whenever the
         * window was inactive - a bright spot in the gray frame (C2,
         * 2026-11-22). Same look active or not; the footer stops 15 px short,
         * so no footer redraw touches it. */
        short w = gStatusWindow->portRect.right - gStatusWindow->portRect.left;
        short h = gStatusWindow->portRect.bottom - gStatusWindow->portRect.top;
        Rect grow, big, small;
        SetRect(&grow, (short)(w - 15), (short)(h - 15), w, h);
        Shade(&grow, kShLight);
        Bevel(&grow, true);
        SetRect(&big,   (short)(w - 10), (short)(h - 10), (short)(w - 3), (short)(h - 3));
        SetRect(&small, (short)(w - 12), (short)(h - 12), (short)(w - 6), (short)(h - 6));
        PenShade(kShDark);
        FrameRect(&big);
        Shade(&small, kShLight);
        PenShade(kShDark);
        FrameRect(&small);
        PenShade(kShBlack);
    }
}

/* Copy the current selection to the clipboard so it can be pasted into any app.
 * An empty selection means "copy everything" — a quick grab of the whole log. */
void DoCopyLog(void)
{
    if (gLogTE == NULL) return;
    if ((**gLogTE).selStart == (**gLogTE).selEnd) {
        TESetSelect(0, (**gLogTE).teLength, gLogTE);
    }
    TECopy(gLogTE);
    ZeroScrap();
    TEToScrap();
}

/* A poll line (kind 3) that repeats one of the trailing poll lines counts up
 * in place - "PING (x50)" - instead of taking a new slot. The ring holds only
 * LOG_LINES, and hidden polls took slots like visible lines, so an idle
 * console slowly lost a printed table to heartbeats nobody could see
 * (2026-11-24). Looks back over the run of poll lines at the end of the ring
 * (at most 4: PING, STAT and PROCLIST/Q interleave). True = counted. */
static Boolean LogRepeat(const char *msg)
{
    short j, idx, n, d;
    char *line;
    unsigned long cnt;

    for (j = 0; j < 4 && j < gLogN; j++) {
        idx  = (short)((gLogHead - 1 - j + LOG_LINES) % LOG_LINES);
        if (gLogKind[idx] != 3) return false;      /* the run of polls ended */
        line = gLog[idx];
        for (n = 0; msg[n] && msg[n] == line[n]; n++) ;
        if (msg[n] != '\0' || n > LOG_W - 16) continue;
        cnt = 1;
        if (line[n] == ' ' && line[n + 1] == '(' && line[n + 2] == 'x') {
            cnt = 0;
            for (d = n + 3; line[d] >= '0' && line[d] <= '9'; d++)
                cnt = cnt * 10 + (unsigned long)(line[d] - '0');
        } else if (line[n] != '\0') continue;    /* a longer, different line */
        if (cnt < 999999UL) cnt++;
        d = n;
        line[d++] = ' '; line[d++] = '('; line[d++] = 'x';
        ColNum(line, &d, cnt, 1, ')');
        line[d] = '\0';
        if (gShowPing) gLogDirty = gLogFull = true;   /* visible: redraw it */
        return true;
    }
    return false;
}

/* Append one log line of the given kind (0=primary, 1=detail, 2=command,
 * 3=liveness poll) to the ring. */
static void AddLogLine(const char *msg, short kind)
{
    short k;
    if (gStatusWindow == NULL) return;
    if (kind == 3 && LogRepeat(msg)) return;

    for (k = 0; msg[k] && k < LOG_W - 1; k++) gLog[gLogHead][k] = msg[k];
    gLog[gLogHead][k] = '\0';
    gLogKind[gLogHead] = (unsigned char)kind;
    gLogHead = (short)((gLogHead + 1) % LOG_LINES);
    if (gLogN < LOG_LINES) gLogN++;

    if (gLogAdded < 32000) gLogAdded++;
    gLogDirty = true;   /* ShowAlive redraws the body from a context that renders */
}

/* Primary line (command + output): always shown. */
void StatusMessage(const char *msg) { AddLogLine(msg, 0); }

/* Detail line (AE trace): stored always, hidden when details are collapsed.
 * Called from command.c's Trace(). */
void StatusDetail(const char *msg) { AddLogLine(msg, 1); }

/* Dump the mounted volumes to the Verbose console — the same figures DISKINFO
 * reports (PBHGetVInfoSync, no ToolServer), but on screen. Called when "Show
 * details" is switched on, so the menu item actually surfaces something, and
 * after every DISKINFO, so the console shows what the host was told (before
 * 2026-11-23 it logged only the word "DISKINFO"). Each line is
 * a padded table: name, free K, total K, vRefNum. free == 0 marks a read-only CD.
 * Lines are kind-0 so they stay visible regardless of the details flag.
 * only: a Pascal volume name (no colon) to print just that one; NULL = all. */
static void ShowVolumeDetails(ConstStr255Param only)
{
    HParamBlockRec pb;
    Str63          nm;
    short          i, k, len, p;
    unsigned long  blk, total, freeb;
    char           line[LOG_W];

    StatusMessage("--- Mounted volumes ---");
    StatusMessage("Volume                      Free     Total   Ref");
    for (i = 1; ; i++) {
        for (k = 0; k < (short)sizeof(pb); k++) ((char *)&pb)[k] = 0;
        pb.volumeParam.ioNamePtr  = nm;
        pb.volumeParam.ioVRefNum  = 0;
        pb.volumeParam.ioVolIndex = i;        /* walk every mounted volume */
        if (PBHGetVInfoSync(&pb) != noErr) break;   /* past the last one */
        if (only != NULL && !EqualString(nm, only, false, true)) continue;

        blk   = (unsigned long)pb.volumeParam.ioVAlBlkSiz;
        total = (unsigned long)((unsigned short)pb.volumeParam.ioVNmAlBlks) * blk;
        freeb = (unsigned long)((unsigned short)pb.volumeParam.ioVFrBlk) * blk;

        /* a table in the fixed-width log font (2026-11-24): name cut at 23 */
        p = 0;
        len = nm[0];
        for (k = 0; k < len && k < 23; k++) line[p++] = (char)nm[k + 1];
        ColPad(line, &p, 24);
        ColNum(line, &p, freeb / 1024UL, 7, 'K');
        ColNum(line, &p, total / 1024UL, 9, 'K');
        ColNum(line, &p, (unsigned long)(-pb.volumeParam.ioVRefNum), 6, 0);
        line[p]   = '\0';
        StatusMessage(line);
    }
}

/* DISKINFO[:<vol>] -> the same volumes in the console. Its own function, not
 * inline in ProcessRequest: that frame sits at the 68K 32 KB edge, and the
 * Str63 here would count against it (docs/OPERATING_NOTES.md, 2026-08-30). */
static void ShowDiskInfoRequest(const char *request)
{
    Str63 vn;
    short a = (short)strlen(PROTO_DISKINFO), n = 0;
    if (request[a] == ':') a++;
    while (request[a] && request[a] != ':' && request[a] != '\r' &&
           request[a] != '\n' && n < 63)
        vn[++n] = (unsigned char)request[a++];
    vn[0] = (unsigned char)n;
    ShowVolumeDetails(n > 0 ? vn : NULL);
}

/* Show alive indicator with LEDs */
/* Periodic monitor-window refresh (kept the name for its call sites): flashes
 * the LEDs and syncs the log TE. The old "Alive: <uptime>" footer was removed —
 * the live log and mac_status already convey liveness. */
/* Register Gestalt 'ABst' -> &block (see ABStatsBlock). The selector function is
 * 68K code copied into the system heap in front of the block (a C function in the
 * daemon's partition would dangle after a quit):
 *     LEA     block(PC),A0      41FA 0012   (block starts 20 bytes in)
 *     MOVEA.L 4(SP),A1          226F 0004   response (long *)
 *     MOVE.L  A0,(A1)           2288
 *     MOVEA.L (SP)+,A0          205F        return address
 *     ADDQ.L  #8,SP             508F        pop selector + response (Pascal)
 *     CLR.W   (SP)              4257        result = noErr
 *     JMP     (A0)              4ED0
 *     NOP                       4E71        pad to 20 bytes
 * The same convention as the MenuLED INIT's ABGestaltProc (mac/menuled). BlockMove
 * flushes the instruction cache. Failure anywhere leaves gStats NULL: no counters
 * published, nothing else changes. */
static void InstallStatsGestalt(void)
{
    static const unsigned short kStub[10] = {
        0x41FA, 0x0012, 0x226F, 0x0004, 0x2288,
        0x205F, 0x508F, 0x4257, 0x4ED0, 0x4E71
    };
    long resp;
    Ptr p;

    if (Gestalt('ABst', &resp) == noErr) {          /* an earlier run registered it */
        gStats = (ABStatsBlock *) resp;
        if (gStats->magic != 'ABst' || gStats->version != 1) gStats = NULL;
        return;
    }
    p = NewPtrSysClear(sizeof(kStub) + sizeof(ABStatsBlock));
    if (p == NULL) return;
    BlockMove((Ptr) kStub, p, sizeof(kStub));
    gStats = (ABStatsBlock *) (p + sizeof(kStub));
    gStats->magic   = 'ABst';
    gStats->version = 1;
    gStats->size    = sizeof(ABStatsBlock);
    if (NewGestalt('ABst', (SelectorFunctionUPP) p) != noErr) {
        DisposePtr(p);
        gStats = NULL;
    }
}

/* Copy the counters into the published block; called from the main loops. */
static void PublishStats(void)
{
    if (gStats == NULL) return;
    gStats->startTick    = gStartTick;
    gStats->rx           = gRXCount;
    gStats->tx           = gTXCount;
    gStats->err          = gErrCount;
    gStats->bytesIn      = gRxBytes;
    gStats->bytesOut     = gABTxBytes;
    gStats->lastLatTicks = gLastLat;
    gStats->heartbeat    = TickCount();
}

void ShowAlive(void)
{
    long ticks;

    if (gStatusWindow == NULL) return;

    SetPort(gStatusWindow);

    /* Refresh ~8x/sec so the LED flash is caught and reverts promptly */
    ticks = TickCount();
    if (ticks - gTickCounter < 8) return;
    gTickCounter = ticks;

    DrawLEDs();       /* top bar (activity + RX/TX LEDs) */
    DrawTelemetry();  /* footer strip (RX/TX/ERR counters + last latency) */

    /* Sync the TE field from the ring if new lines arrived (from this good
     * context — TESetText draws, which doesn't render in the OT-receive path). */
    if (gLogDirty) { SyncLogTE(); gLogDirty = false; }
}

/* Switch the console between classic (0) and night mode (1): tick the menu,
 * repaint in the new colours, and - for a choice made in the menu - keep it as
 * CONSOLE= in the shared prefs (SaveWinPrefs touches only WIN= and CONSOLE=). */
static short gPrefsConsoleSeen = 0;   /* CONSOLE= in the shared prefs as last read */
static short gPrefsHangSeen = -1;      /* HANGKILL= as last applied; -1 = not yet */
static long  gSelfA5 = 0L;             /* the daemon's own A5: the switch never counts it as hung */
static short gPrefsChromeSeen = 0;    /* CHROME= likewise */
static char  gPrefsFontSeen[PREFS_NAME_LEN];  /* FONT= as last read, name ... */
static short gPrefsFontSizeSeen = 0;          /* ... and size */

/* FONT= -> gLogFont/gLogSize and the matching line height. A name the Font
 * Manager does not know (GetFNum answers 0, the system font) keeps Monaco. */
static void ResolveLogFont(void)
{
    short id = kLogFontID, k;
    if (gPrefs.font[0]) {
        Str255 pn;
        for (k = 0; gPrefs.font[k] && k < 254; k++) pn[k + 1] = gPrefs.font[k];
        pn[0] = (unsigned char)k;
        GetFNum(pn, &id);
        if (id == 0) id = kLogFontID;
    }
    gLogFont = id;
    gLogSize = (gPrefs.fontSize > 0) ? gPrefs.fontSize : 9;
    if (gStatusWindow != NULL) {
        GrafPtr  save;
        short    f, s;
        FontInfo fi;
        GetPort(&save);
        SetPort(gStatusWindow);
        f = gStatusWindow->txFont; s = gStatusWindow->txSize;
        TextFont(gLogFont); TextSize(gLogSize);
        GetFontInfo(&fi);
        gLineHeight = fi.ascent + fi.descent + fi.leading;
        if (gLineHeight < 1) gLineHeight = 11;
        TextFont(f); TextSize(s);
        SetPort(save);
    }
}

/* Switch the log font live: the next full sync restyles every line. */
static void ApplyLogFont(void)
{
    ResolveLogFont();
    if (gStatusWindow != NULL) {
        SetPort(gStatusWindow);
        MeasureLogCol();                 /* the H scroller's unit follows the font */
        SetLogTERects();
        InvalRect(&gStatusWindow->portRect);
        gLogDirty = gLogFull = true;
    }
}

/* CHROME= changed: new geometry as well as new colours, so the TE's rects are
 * recomputed and the whole window repainted. The daemon never writes CHROME=;
 * AppleBridgeConfig does. */
static void SetConsoleChrome(short v)
{
    gPrefs.chrome = v;
    if (gStatusWindow != NULL) {
        SetPort(gStatusWindow);
        SetLogTERects();
        InvalRect(&gStatusWindow->portRect);
        gLogDirty = gLogFull = true;
    }
}

static void SetConsoleTheme(short v, Boolean save)
{
    gPrefs.console = v;
    if (gViewMenu != NULL) CheckItem(gViewMenu, NIGHT_ITEM, v == 1);
    if (gStatusWindow != NULL) {
        SetPort(gStatusWindow);
        InvalRect(&gStatusWindow->portRect);
        gLogDirty = gLogFull = true;
    }
    if (save) (void)SaveWinPrefs(&gPrefs);
}

/* About-box logo: PICT 128 (the AppleBridge suspension-bridge icon) with data
 * packets animated across the deck -- the "bridge" analog of MacNetScan's radar
 * sweep. The static base is repainted each beat so the packets leave no trail. */
#define rABLogoPICT    128
#define AB_NPKT          3
#define AB_PHASES       24
#define AB_STEP_TICKS    4

static void DrawABLogo(const Rect *logo, short phase)
{
    PicHandle pic;
    short w   = logo->right  - logo->left;
    short hh  = logo->bottom - logo->top;
    short x0  = logo->left + (short)((long)w  * 25 / 100);   /* deck span left  */
    short x1  = logo->left + (short)((long)w  * 74 / 100);   /* deck span right */
    short y   = logo->top  + (short)((long)hh * 60 / 100);   /* just above deck */
    short span = x1 - x0;
    short sz  = (short)((long)w * 7 / 100);
    short i, px, off;
    RGBColor green  = { 0x0000, 0xC000, 0x3000 };
    RGBColor orange = { 0xF000, 0x9000, 0x0000 };
    Rect r;
    if (sz < 3) sz = 3;

    pic = GetPicture(rABLogoPICT);
    if (pic) DrawPicture(pic, logo);            /* repaint base each beat */
    for (i = 0; i < AB_NPKT; i++) {
        off = (short)(((long)span * ((phase + i * AB_PHASES / AB_NPKT) % AB_PHASES)) / AB_PHASES);
        px  = x0 + off;
        RGBForeColor((i & 1) ? &orange : &green);
        SetRect(&r, px, (short)(y - sz / 2), (short)(px + sz), (short)(y + sz / 2));
        PaintRect(&r);
    }
    ForeColor(blackColor);
}

/*
 * INTERRUPT-driven journaling watchdog. While the journal is armed, a modal loop
 * that stops polling the journal (e.g. StandardGetFile on a missed click) spins at
 * 100% CPU and no in-driver safety can fire -- but the Time Manager runs at
 * INTERRUPT time regardless, so this task zeroes JournalFlag ($08DE) after a delay,
 * unfreezing the guest. DisarmTMProc references only a fixed low-mem address (no A5,
 * no globals) so it is safe to run at interrupt time.
 */
static TMTask gDisarmTask;
static Boolean gDisarmActive = false;

static void DisarmTMProc(void)
{
    *(volatile short *)0x08DEL = 0;     /* JournalFlag = 0 (disarm) */
}

/* Prime the watchdog to disarm journaling in <ms> milliseconds. Call BEFORE arming. */
static void ArmJournalWatchdog(long ms)
{
    gDisarmTask.tmAddr     = (TimerUPP)DisarmTMProc;
    gDisarmTask.tmWakeUp   = 0;
    gDisarmTask.tmReserved = 0;
    InsTime((QElemPtr)&gDisarmTask);
    PrimeTime((QElemPtr)&gDisarmTask, ms);
    gDisarmActive = true;
}

/* Cancel/remove the watchdog after the armed section completes (safe if it fired). */
static void CancelJournalWatchdog(void)
{
    if (gDisarmActive) {
        RmvTime((QElemPtr)&gDisarmTask);
        gDisarmActive = false;
    }
}

/*
 * SFGetFile dlgHook (JSF): each call, read the target item's rect from the LIVE
 * dialog, convert to global, and point the journal's target at that button's
 * centre -- so the driver clicks the real button wherever SFGetFile placed it.
 * No coordinate guessing. Returns the item unchanged (does not itself dismiss).
 */
pascal short SFCoordHook(short item, DialogPtr dlg)
{
    if (gSFBlk != NULL && dlg != NULL) {
        short   itype;
        Handle  ihandle;
        Rect    r;
        GrafPtr save;
        Point   c;
        GetPort(&save);
        SetPort((GrafPtr)dlg);
        GetDialogItem(dlg, gSFItem, &itype, &ihandle, &r);
        c.v = (short)((r.top + r.bottom) / 2);
        c.h = (short)((r.left + r.right) / 2);
        LocalToGlobal(&c);
        SetPort(save);
        gSFBlk[0] = ((long)c.v << 16) | ((long)c.h & 0xFFFF);
    }
    return item;
}

/* True iff the main screen is 1-bit monochrome (or there is no Color QuickDraw
 * at all). The color About box uses RGBForeColor + a colour PICT in a basic
 * GrafPort, which faults on a real 1-bit device (e.g. a Macintosh SE/30), so we
 * pick a plain black-and-white About there instead. */
static Boolean ScreenIsMono(void)
{
    long         qd;
    GDHandle     gd;
    PixMapHandle pm;

    if (Gestalt(gestaltQuickdrawVersion, &qd) != noErr || qd < gestalt8BitQD)
        return true;                        /* no Color QuickDraw -> monochrome */
    gd = GetMainDevice();
    if (gd == NULL) return true;
    pm = (**gd).gdPMap;
    if (pm == NULL) return true;
    return (Boolean)((**pm).pixelSize <= 1);
}

/* This build's short version ("0.8d52"), from its OWN 'vers' 1 resource - the
 * About box said "v0.7.0", hard-coded, for months, so it could never answer
 * "is the new build running?" (2026-11-22). Empty if the resource is missing. */
static void AppVersion(char *out, short max)
{
    short   save = CurResFile(), k, n;
    Handle  h;
    out[0] = '\0';
    UseResFile(LMGetCurApRefNum());
    h = Get1Resource('vers', 1);
    UseResFile(save);
    if (h == NULL || GetHandleSize(h) < 8) return;
    n = (short)(unsigned char)(*h)[6];
    for (k = 0; k < n && k < max - 1; k++) out[k] = (*h)[7 + k];
    out[k] = '\0';
}

/* "AppleBridge 0.8d52" as a Pascal string for the About boxes. */
static void AboutTitle(Str255 s)
{
    char v[32];
    const char *base = "AppleBridge ";
    short i = 0, k;
    AppVersion(v, sizeof(v));
    for (k = 0; base[k]; k++) s[++i] = base[k];
    for (k = 0; v[k]; k++) s[++i] = v[k];
    s[0] = (unsigned char)i;
}

/*
 * The About box is MODELESS (0.8d63). It used to run its own click-to-close
 * loop, and for as long as it was open nothing read the bridge socket: commands
 * queued, heartbeats stopped, and mac_screenshot timed out on the very screen it
 * was asked to show (2026-12-03). Now ShowAboutBox only opens the window and
 * returns; AboutService(), called from the main event pump like TreeService(),
 * advances the animation when a frame is due; the update event redraws it; a
 * click in it or a key while it is front closes it. Three looks, one life cycle:
 * the GIF animation on a colour screen, the drawn bridge logo when the GIF
 * resources are missing, and a static box on a 1-bit screen.
 */
#define AB_ABOUT_NONE   0
#define AB_ABOUT_MONO   1
#define AB_ABOUT_LOGO   2
#define AB_ABOUT_GIF    3

static WindowPtr gAboutWindow = NULL;
static short     gAboutKind   = AB_ABOUT_NONE;
static long      gAboutNext   = 0;      /* TickCount at which the next frame is due */
static short     gAboutFrame  = 0;      /* GIF: next delta to apply; logo: phase */
static Rect      gAboutLogo;
static PaletteHandle gAboutPalette = NULL;
static Boolean   gAboutFresh  = false;  /* opened, nothing on screen yet: paint it all on the next pass */

static void AboutTextMono(void)
{
    MoveTo(148, 46); TextSize(14); TextFace(bold);
    { Str255 ttl; AboutTitle(ttl); DrawString(ttl); }
    MoveTo(148, 70); TextSize(10); TextFace(0);
    DrawString("\pBuilt by Pit with Love");
    MoveTo(148, 86);
    DrawString("\pfor 68K and Claude");
    MoveTo(148, 110); TextFace(italic);
    DrawString("\p\"Connecting classic Mac to the future\"");
    MoveTo(148, 134); TextFace(bold);
    DrawString("\pMonochrome Edition");
    MoveTo(148, 158); TextFace(0);
    DrawString("\pClick to close...");
}

/* Plain monochrome About box: text + a hand-drawn 1-bit suspension bridge, all
 * basic (1-bit-safe) QuickDraw -- no RGBForeColor, no colour PICT, no animation. */
static void DrawMonoBridge(void)
{
    FrameRect(&gAboutLogo);                        /* logo frame */
    MoveTo(52, 108); LineTo(52, 46);               /* left tower  */
    MoveTo(100,108); LineTo(100,46);               /* right tower */
    MoveTo(28, 96);  LineTo(124, 96);              /* deck        */
    MoveTo(28, 96);  LineTo(52, 46);               /* main cable  */
    LineTo(100,46);  LineTo(124,96);
}

static void AboutTextLogo(void)
{
    MoveTo(130, 30); TextSize(14); TextFace(bold);
    { Str255 ttl; AboutTitle(ttl); DrawString(ttl); }
    MoveTo(130, 55); TextSize(10); TextFace(0);
    DrawString("\pBuilt by Pit with Love");
    MoveTo(130, 75);
    DrawString("\pfor 68K and Claude");
    MoveTo(130, 100); TextFace(italic);
    DrawString("\p\"Connecting classic Mac to the future\"");
    MoveTo(130, 122); TextFace(bold);
    DrawString("\pActive + Console Edition");
    MoveTo(130, 145); TextFace(0);
    DrawString("\pClick to close...");
}

/* Native playback of GIF-derived background + screen patches, 60 Hz timing. */
#define AB_GIF_ID 2010
#define AB_GIF_MAX 250

typedef struct {
    short count, w, h, left, top, right, bottom, format;
} ABGifInfo;

typedef struct {
    ABGifInfo info;
    CTabHandle clut;
    Ptr pixels;
    PixMap pm;
    short delay[AB_GIF_MAX];
} ABGif;

static Boolean ABReadPacked(ResType type, short id, Ptr pixels, short w, short h)
{
    Handle data;
    Ptr src, dst;
    short row;
    data = GetResource(type, id);
    if (data == NULL) return false;
    HLock(data);
    src = *data;
    dst = pixels;
    for (row = 0; row < h; row++) UnpackBits(&src, &dst, w);
    HUnlock(data);
    ReleaseResource(data);
    return true;
}

static void ABGifDispose(ABGif *gif)
{
    if (gif->pixels != NULL) DisposePtr(gif->pixels);
    if (gif->clut != NULL) ReleaseResource((Handle)gif->clut);
    gif->pixels = NULL;
    gif->clut = NULL;
}

static Boolean ABGifLoad(ABGif *gif)
{
    Handle data;
    short n;
    gif->pixels = NULL;
    gif->clut = NULL;
    data = GetResource('ABin', AB_GIF_ID);
    if (data == NULL) return false;
    if (GetHandleSize(data) < sizeof(ABGifInfo)) {
        ReleaseResource(data);
        return false;
    }
    BlockMove(*data, &gif->info, sizeof(ABGifInfo));
    ReleaseResource(data);
    n = gif->info.count;
    if (n < 1 || n > AB_GIF_MAX || gif->info.format != 2 || gif->info.w != 192 || gif->info.h != 192 ||
        gif->info.left < 0 || gif->info.top < 0 ||
        gif->info.right > 192 || gif->info.bottom > 192 ||
        gif->info.right <= gif->info.left || gif->info.bottom <= gif->info.top ||
        ((gif->info.right - gif->info.left) & 1)) return false;
    data = GetResource('ABtm', AB_GIF_ID);
    if (data == NULL) return false;
    if (GetHandleSize(data) < (long)n * sizeof(short)) {
        ReleaseResource(data);
        return false;
    }
    BlockMove(*data, gif->delay, (long)n * sizeof(short));
    ReleaseResource(data);
    gif->clut = (CTabHandle)GetResource('clut', AB_GIF_ID);
    if (gif->clut == NULL) return false;
    HNoPurge((Handle)gif->clut);
    gif->pixels = NewPtr((long)192 * 192);
    if (gif->pixels == NULL) {
        ABGifDispose(gif);
        return false;
    }
    gif->pm.baseAddr = gif->pixels;
    gif->pm.rowBytes = (short)(192 | 0x8000);
    SetRect(&gif->pm.bounds, 0, 0, 192, 192);
    gif->pm.pmVersion = 0;
    gif->pm.packType = 0;
    gif->pm.packSize = 0;
    gif->pm.hRes = 0x00480000L;
    gif->pm.vRes = 0x00480000L;
    gif->pm.pixelType = 0;
    gif->pm.pixelSize = 8;
    gif->pm.cmpCount = 1;
    gif->pm.cmpSize = 8;
    gif->pm.planeBytes = 0;
    gif->pm.pmTable = gif->clut;
    gif->pm.pmReserved = 0;
    return true;
}

static Boolean ABGifApplyDelta(ABGif *gif, short frame)
{
    Handle data;
    Ptr src, end, packedEnd, dst;
    short count, i, row, r[4], pw;
    long length;
    Boolean ok = false;
    data = GetResource('ABfr', AB_GIF_ID + frame);
    if (data == NULL) return false;
    HLock(data);
    src = *data;
    end = src + GetHandleSize(data);
    if (end - src < 2) goto finish;
    BlockMove(src, &count, 2);
    src += 2;
    if (count < 0 || count > 576) goto finish;
    for (i = 0; i < count; i++) {
        if (end - src < 12) goto finish;
        BlockMove(src, r, 8);
        src += 8;
        BlockMove(src, &length, 4);
        src += 4;
        if (length < 0 || end - src < length || r[0] < 0 || r[1] < 0 ||
            r[2] > 192 || r[3] > 192 || r[2] <= r[0] || r[3] <= r[1]) goto finish;
        pw = r[2] - r[0];
        packedEnd = src + length;
        for (row = r[1]; row < r[3]; row++) {
            dst = gif->pixels + (long)row * 192 + r[0];
            UnpackBits(&src, &dst, pw);
            if (src > packedEnd) goto finish;
        }
        if (src != packedEnd) goto finish;
    }
    ok = (Boolean)(src == end);
finish:
    HUnlock(data);
    ReleaseResource(data);
    return ok;
}

static Boolean ABGifDraw(ABGif *gif, WindowPtr w, Rect *logo, short frame)
{
    if (frame == -1) {
        if (!ABReadPacked('ABbg', AB_GIF_ID, gif->pixels, 192, 192)) return false;
    } else if (frame >= 0) {
        if (!ABGifApplyDelta(gif, frame)) return false;
    }
    /* -2 redraws the current complete frame without losing delta history. */
    ForeColor(blackColor);
    BackColor(whiteColor);
    CopyBits((BitMap *)&gif->pm, (BitMap *)*(((CGrafPtr)w)->portPixMap),
             &gif->pm.bounds, logo, ditherCopy, NULL);
    return true;
}

static void ABAboutText(void)
{
    Str255 title;
    TextFont(3); /* Geneva */
    TextSize(14);
    TextFace(bold);
    MoveTo(232, 46);
    AboutTitle(title);
    DrawString(title);
    TextSize(10);
    TextFace(0);
    MoveTo(232, 76); DrawString("\pBuilt by Pit with Love");
    MoveTo(232, 94); DrawString("\pfor 68K and Claude");
    TextFace(italic);
    MoveTo(232, 128); DrawString("\p\"Connecting classic Mac");
    MoveTo(232, 144); DrawString("\pto the future\"");
    TextFace(0);
    MoveTo(232, 178); DrawString("\pActive + Console Edition");
    TextSize(9);
    MoveTo(232, 212); DrawString("\pClick to close...");
}

static ABGif gAboutGif;

/* Everything inside the box, for the first paint and for every update event.
 * The caller has set the port to gAboutWindow. */
static void AboutDrawAll(void)
{
    switch (gAboutKind) {
        case AB_ABOUT_MONO:
            DrawMonoBridge();
            AboutTextMono();
            break;
        case AB_ABOUT_LOGO:
            AboutTextLogo();
            DrawABLogo(&gAboutLogo, gAboutFrame);
            break;
        case AB_ABOUT_GIF:
            ABAboutText();
            /* -2: the current complete frame, the delta history kept */
            (void)ABGifDraw(&gAboutGif, gAboutWindow, &gAboutLogo, -2);
            break;
    }
}

static void CloseAboutBox(void)
{
    if (gAboutWindow == NULL) return;
    if (gAboutPalette != NULL) { DisposePalette(gAboutPalette); gAboutPalette = NULL; }
    DisposeWindow(gAboutWindow);
    gAboutWindow = NULL;
    if (gAboutKind == AB_ABOUT_GIF) ABGifDispose(&gAboutGif);
    gAboutKind = AB_ABOUT_NONE;
}

/* One frame when one is due; nothing otherwise. Called on every pass of the
 * main event pump, so it must stay cheap and must leave the port as it found it.
 *
 * The first pass after opening paints the whole box, from the event pump rather
 * than from inside the menu command (MenuSelect or the JABOUT journal). In the
 * first 0.8d63 build - still an item-less dialog, opened from the background -
 * what ShowAboutBox drew there was gone with no update event to restore it; only
 * the frames drawn from here were visible (measured 2026-12-03). The old box hid
 * this because its own loop repainted everything straight after opening. */
static void AboutService(void)
{
    GrafPtr saved;
    if (gAboutWindow == NULL) return;
    if (gAboutFresh) {
        GetPort(&saved);
        SetPort(gAboutWindow);
        if (gAboutKind == AB_ABOUT_GIF) {
            ABAboutText();
            if (!ABGifDraw(&gAboutGif, gAboutWindow, &gAboutLogo, -1)) {  /* frame 0 in full */
                SetPort(saved);
                CloseAboutBox();
                return;
            }
        } else {
            AboutDrawAll();
        }
        ValidRect(&gAboutWindow->portRect);
        SetPort(saved);
        gAboutFresh = false;
        gAboutNext = TickCount();
        return;
    }
    if (gAboutKind == AB_ABOUT_MONO) return;
    if ((long)(TickCount() - gAboutNext) < 0) return;
    GetPort(&saved);
    SetPort(gAboutWindow);
    if (gAboutKind == AB_ABOUT_LOGO) {
        DrawABLogo(&gAboutLogo, gAboutFrame);
        gAboutFrame = (short)((gAboutFrame + 1) % AB_PHASES);
        gAboutNext = TickCount() + AB_STEP_TICKS;
    } else if (!ABGifDraw(&gAboutGif, gAboutWindow, &gAboutLogo, gAboutFrame)) {
        SetPort(saved);
        CloseAboutBox();                /* a bad frame resource: stop, don't spin */
        return;
    } else {
        gAboutNext = TickCount() + gAboutGif.delay[gAboutFrame];
        if (++gAboutFrame >= gAboutGif.info.count) gAboutFrame = 0;
    }
    SetPort(saved);
}

/* Open the About box and return at once; a second request brings it front. */
void ShowAboutBox(void)
{
    GrafPtr saved;
    Rect bounds;
    short x, y;
    WindowPtr window;

    if (gAboutWindow != NULL) { SelectWindow(gAboutWindow); return; }

    if (ScreenIsMono()) {
        gAboutKind = AB_ABOUT_MONO;
        SetRect(&bounds, 76, 84, 468, 264);         /* wider so the tagline doesn't clip; fits 512x342 */
        SetRect(&gAboutLogo, 24, 30, 128, 118);
    } else if (ABGifLoad(&gAboutGif)) {
        gAboutKind = AB_ABOUT_GIF;
        x = (qd.screenBits.bounds.right - 480) / 2;
        y = (qd.screenBits.bounds.bottom - 240) / 3;
        SetRect(&bounds, x, y, x + 480, y + 240);
        SetRect(&gAboutLogo, 20, 24, 212, 216);
    } else {
        gAboutKind = AB_ABOUT_LOGO;
        SetRect(&bounds, 90, 80, 480, 280);
        SetRect(&gAboutLogo, 20, 45, 120, 145);    /* 100x100 logo on the left */
    }

    /* A plain window, not a dialog: the box used to be NewColorDialog with a
     * NULL item list, which its own modal loop never noticed - but as a modeless
     * window it got no update event and a click on it fell through to the desktop
     * (the Finder came front instead; measured 2026-12-03). The console and the
     * welcome window are NewCWindow and take clicks. NewWindow on a 1-bit Mac,
     * which may have no Color QuickDraw. */
    if (gAboutKind == AB_ABOUT_MONO)
        window = NewWindow(NULL, &bounds, "\p", true, dBoxProc,
                           (WindowPtr)-1L, false, 0);
    else
        window = NewCWindow(NULL, &bounds, "\p", true, dBoxProc,
                            (WindowPtr)-1L, false, 0);
    if (window == NULL) {
        if (gAboutKind == AB_ABOUT_GIF) ABGifDispose(&gAboutGif);
        gAboutKind = AB_ABOUT_NONE;
        return;
    }
    gAboutWindow = window;

    GetPort(&saved);
    SetPort(gAboutWindow);
    if (gAboutKind == AB_ABOUT_GIF) {
        gAboutPalette = NewPalette(256, gAboutGif.clut, pmCourteous, 0);
        if (gAboutPalette != NULL) {
            SetPalette(gAboutWindow, gAboutPalette, true);
            ActivatePalette(gAboutWindow);
        }
    }
    SetPort(saved);
    gAboutFrame = 0;
    gAboutFresh = true;                 /* AboutService paints it on its next pass */

    /* Come to the front with it. Picked from the real Apple menu the daemon is
     * front already; opened by JABOUT/MENU while another application is front,
     * the box was drawn but lived in a background layer: no update event ever
     * reached it, and a click on it went to the front application (the Finder)
     * instead of closing it (measured 2026-12-03). SetFrontProcess is
     * asynchronous; the switch lands while the event pump yields. */
    {
        ProcessSerialNumber self;
        if (GetCurrentProcess(&self) == noErr) (void)SetFrontProcess(&self);
    }
}

/*
 * Handle menu selection
 */
void HandleMenuCommand(long menuResult)
{
    short menuID, menuItem;

    menuID = HiWord(menuResult);
    menuItem = LoWord(menuResult);

    switch (menuID) {
        case kHMHelpMenuID:
            if (gHelpItem != 0 && menuItem == gHelpItem) ShowAppHelp();
            break;

        case APPLE_MENU_ID:
            if (menuItem == ABOUT_ITEM) {
                ShowAboutBox();
            } else {
                /* Everything below the separator was added by AppendResMenu:
                 * desk accessories, control panels, whatever lives in Apple Menu
                 * Items. An application must hand those to OpenDeskAcc itself —
                 * without this the entries are drawn but picking one does
                 * NOTHING, silently (reported 2026-07-25: "with AppleBridge
                 * frontmost you cannot open a control panel"; the same trap made
                 * the Chooser unreachable from this app earlier that day). */
                Str255 daName;
                GetMenuItemText(gAppleMenu, menuItem, daName);
                if (daName[0] > 0) OpenDeskAcc(daName);
            }
            break;

        case FILE_MENU_ID:
            if (menuItem == CLOSE_ITEM) SetMonitorVisible(false);   /* back: View > Console */
            break;

        case EDIT_MENU_ID:
            if (SystemEdit((short)(menuItem - 1))) break;   /* a DA in front */
            if (menuItem == COPY_ITEM) DoCopyLog();
            break;

        case VIEW_MENU_ID:
            if (menuItem == CONSOLE_ITEM) {
                /* The way back from MONITOR:0 without a socket — and the way to
                 * get the console OUT OF THE WAY without one either. Both
                 * directions, because a user who can only hide via the control
                 * port is as stuck as one who can only show. */
                SetMonitorVisible(!MonitorVisible());
            } else if (menuItem == NIGHT_ITEM) {
                SetConsoleTheme((short)(gPrefs.console == 1 ? 0 : 1), true);
            } else if (menuItem == DETAILS_ITEM) {
                gShowDetails = !gShowDetails;
                CheckItem(gViewMenu, DETAILS_ITEM, gShowDetails);
                gLogDirty = gLogFull = true;   /* re-sync to expand/collapse detail lines */
                if (gShowDetails) ShowVolumeDetails(NULL);  /* surface the mounted volumes */
            } else if (menuItem == PING_ITEM) {
                gShowPing = !gShowPing;
                CheckItem(gViewMenu, PING_ITEM, gShowPing);
                gLogDirty = gLogFull = true;   /* re-sync to show/hide the poll lines */
            }
            break;
    }

    HiliteMenu(0);
}

/*
 * Inbound kAEQuitApplication handler. A faceless app has no window close box
 * or Quit menu, so this is how the Finder / a system shutdown stops it cleanly
 * (otherwise an invisible app could stall shutdown). Just signals the loop.
 */
static Boolean gQuitByAE = false;   /* the system (a Shut Down) asked us to quit */

static pascal OSErr HandleQuitApp(const AppleEvent *evt, AppleEvent *reply, long refcon)
{
#pragma unused(evt, reply, refcon)
    gRunning = false;
    gQuitByAE = true;
    return noErr;
}

/* A Shut Down quits the applications one by one. When we go before the
 * watchdog ('ABwd'), it sees us gone within its 3 s check, relaunches us, and
 * the launch cancels the Shut Down: the Mac simply stays on (odroid-c2,
 * 2026-11-24, reproduced 50 s after a start - a fresh console banner after the
 * Shut Down click). c2watch's clean restarts therefore fell back to hard kills
 * all day, and one left a Sad Mac. So: ask the watchdog to quit first, and do
 * not leave before it has (at most ~2 s). */
static void QuitWatchdogFirst(void)
{
    EventRecord e;
    long until;
    if (!IsAppRunning('ABwd')) return;
    StatusMessage("shutting down - asking the watchdog to quit first");
    if (QuitAppBySignature('ABwd') != noErr) return;
    until = TickCount() + 120;
    while (IsAppRunning('ABwd') && TickCount() < until)
        (void)WaitNextEvent(0, &e, 3L, NULL);          /* yield: let it go */
}

/*
 * Initialize the Toolbox for a FACELESS background service.
 *
 * v0.6.0: no status window and no menu bar — the daemon runs invisibly
 * (onlyBackground in the SIZE resource). gStatusWindow stays NULL, so every
 * drawing function (DrawLEDs / RedrawLog / StatusMessage / ShowAlive) is a
 * no-op. The debug UI now lives in the separate AppleBridgeConfig app.
 * InitGraf is still required (qd.screenBits + the screenshot path use it); the
 * other inits are harmless and kept for any transient Toolbox use.
 */
void InitApp(void)
{
    long aeAttr;

    InitGraf(&qd.thePort);
    InitFonts();
    InitWindows();
    InitMenus();
    TEInit();
    InitDialogs(NULL);
    InitCursor();

    /* Quit cleanly when the Finder / system asks (no close box exists). */
    if (Gestalt(gestaltAppleEventsAttr, &aeAttr) == noErr &&
        (aeAttr & (1L << gestaltAppleEventsPresent))) {
        AEInstallEventHandler(kCoreEventClass, kAEQuitApplication,
                              NewAEEventHandlerUPP(HandleQuitApp), 0, false);
    }
}

/*
 * Open the on-demand "Mitlesen" live-traffic monitor window (resizable). Called
 * when the menu-bar LED's "Mitlesen" item is picked (gMonReq bumped). The daemon
 * is otherwise faceless; this is its only window. A minimal Apple menu is
 * installed lazily so a foregrounded daemon has a sane menu bar — deliberately NO
 * Quit item (quitting tears down Open Transport and crashes the SDL2 host).
 */
/* Fill *r with the Verbose window's content rect: the saved bounds from prefs if
 * set AND on-screen, otherwise a default clamped to the screen so the footer
 * stays visible even on a 512x342 SE/30. */
/* A compact Mac (SE/30, Plus, Classic: 512x342) has no room for the roomy
 * default — a 480x296 console buries the entire desktop, which is exactly how it
 * looked on the SE/30 (2026-07-26). Cap the monitor there, and cap a RESTORED
 * rect too: a rect saved on a big screen, or by an earlier build, is still
 * "valid" on 342 lines and would otherwise keep covering everything. Stays well
 * above MON_MIN_W/MON_MIN_H. */
#define COMPACT_SCREEN_H 400
#define COMPACT_MON_W    440
#define COMPACT_MON_H    190

static void ClampForCompactScreen(Rect *r, const Rect *scr)
{
    if ((short)(scr->bottom - scr->top) > COMPACT_SCREEN_H) return;   /* roomy display */
    if ((short)(r->right - r->left) > COMPACT_MON_W)
        r->right = (short)(r->left + COMPACT_MON_W);
    if ((short)(r->bottom - r->top) > COMPACT_MON_H)
        r->bottom = (short)(r->top + COMPACT_MON_H);
}

static void ComputeMonitorRect(Rect *r)
{
    Rect  scr = qd.screenBits.bounds;
    short mbar = GetMBarHeight();
    short usableTop = (short)(scr.top + mbar + 22);   /* +22 so the title bar clears the menu bar */
    short w, h;

    if (gPrefs.winB > gPrefs.winT && gPrefs.winR > gPrefs.winL &&
        gPrefs.winT >= scr.top + mbar && gPrefs.winL >= scr.left &&
        gPrefs.winB <= scr.bottom && gPrefs.winR <= scr.right) {
        SetRect(r, gPrefs.winL, gPrefs.winT, gPrefs.winR, gPrefs.winB);
        /* The saved rect is the CONTENT rect; the title bar sits ABOVE it. The
         * validity test above only keeps the content below the menu bar, so a
         * window saved near the top reopens with its title bar hidden UNDER the
         * menu bar — undraggable and unclosable by hand. Push it down instead of
         * rejecting the position, keeping the user's size. (Seen 2026-07-25 as a
         * "missing title bar" after a hide/show cycle; the same trap applies to
         * the close-box reopen, so this repairs a stale prefs value too.) */
        if (r->top < usableTop) {
            short d = (short)(usableTop - r->top);
            r->top = (short)(r->top + d);
            r->bottom = (short)(r->bottom + d);
        }
        ClampForCompactScreen(r, &scr);
        return;
    }
    w = (short)(scr.right - scr.left - 8);    if (w > 480) w = 480;
    h = (short)(scr.bottom - usableTop - 4);  if (h > 360) h = 360;
    SetRect(r, (short)(scr.left + 4), usableTop,
              (short)(scr.left + 4 + w), (short)(usableTop + h));
    ClampForCompactScreen(r, &scr);
}

/* Snapshot the Verbose window's current global content rect into prefs and
 * persist it, so it reopens at the same size/place next launch. */
static void SaveMonitorBounds(void)
{
    GrafPtr save;
    Rect    pr;
    Point   tl;
    if (gStatusWindow == NULL) return;
    GetPort(&save);
    SetPort(gStatusWindow);
    pr = gStatusWindow->portRect;          /* local content rect */
    tl.v = pr.top; tl.h = pr.left;         /* (0,0) */
    LocalToGlobal(&tl);                    /* global top-left of the content */
    SetPort(save);
    gPrefs.winT = tl.v;
    gPrefs.winL = tl.h;
    gPrefs.winB = (short)(tl.v + (pr.bottom - pr.top));
    gPrefs.winR = (short)(tl.h + (pr.right - pr.left));
    SaveWinPrefs(&gPrefs);       /* only WIN=/CONSOLE= in the shared file; the rest is kept as is */
}

/* The welcome window, laid out like a System 7 alert (Human Interface
 * Guidelines, "Alert Boxes"; Macintosh Toolbox Essentials 6): the icon in the
 * upper-left corner at (10,20), the message in the system font to its right
 * from x = 74, one OK button in the lower-right corner with the bold outline
 * of the default button, a movable-modal frame without a close box. It only
 * LOOKS like an alert -- it stays modeless, because a modal dialog would stop
 * the daemon's event loop and with it the bridge (see gWelcomeWindow).
 *
 * The icon is the daemon's own family 128 (ICN#/icl8 from AppleBridge_icon.r),
 * so the window shows the same artwork as the Finder, at whatever depth the
 * screen has: PlotIconID picks icl8 on a colour screen, ICN# on an SE/30. */
#define kWelW        360
#define kWelH        200
#define kWelTextL    74
#define kWelMargin   13
/* Numeric, as config.c does: this MPW's Universal Interfaces name neither
 * pushButProc nor inButton (Appearance-era names only). Values from the
 * THINK C 7 headers: pushButProc = 0, inButton = 10. */
#define kWelPushBut  0
#define kWelInButton 10

static void WelcomeOKRect(Rect *r)
{
    SetRect(r, kWelW - kWelMargin - 58, kWelH - kWelMargin - 20,
               kWelW - kWelMargin,      kWelH - kWelMargin);
}

static void DrawWelcomeRing(void)
{
    Rect     r;
    PenState ps;

    WelcomeOKRect(&r);
    InsetRect(&r, -4, -4);
    GetPenState(&ps);
    PenSize(3, 3);
    FrameRoundRect(&r, 16, 16);
    SetPenState(&ps);
}

static void DrawWelcome(void)
{
    /* '\n', not '\r': in MPW C '\n' is 0x0D, the return TETextBox breaks on;
     * '\r' is 0x0A, which it draws as a box (seen on the 2013, 2026-12-01). */
    static const char msg[] =
        "AppleBridge is installed and running.\n\n"
        "The bridge starts by itself every time this Mac boots. "
        "Nothing else needs launching.\n\n"
        "You can put the AppleBridge Kit disk away now: drag it to the Trash.";
    GrafPtr save;
    Rect    r;

    if (gWelcomeWindow == NULL) return;
    GetPort(&save);
    SetPort(gWelcomeWindow);
    r = gWelcomeWindow->portRect;
    EraseRect(&r);

    SetRect(&r, 20, 10, 52, 42);                     /* left, top, right, bottom */
    (void)PlotIconID(&r, atNone, ttNone, 128);

    TextFont(systemFont); TextSize(12); TextFace(0);
    SetRect(&r, kWelTextL, 10, kWelW - kWelMargin, kWelH - kWelMargin - 30);
    TETextBox(msg, (long)(sizeof(msg) - 1), &r, teFlushLeft);

    DrawControls(gWelcomeWindow);
    DrawWelcomeRing();

    SetPort(save);
}

static void CloseWelcome(void)
{
    if (gWelcomeWindow == NULL) return;
    DisposeWindow(gWelcomeWindow);                   /* disposes the button too */
    gWelcomeWindow = NULL;
    gWelcomeOK = NULL;
}

/* A click in the window. Hit-tested GEOMETRICALLY and tracked by hand, like the
 * monitor's scroller: FindControl/TrackControl do not engage for this faceless
 * app's windows. The button highlights while the pointer is over it and acts
 * only when released over it -- the standard push-button behaviour. */
static void WelcomeClick(Point where)
{
    GrafPtr save;
    Rect    ok;
    Point   pt;
    Boolean in = true;

    if (gWelcomeWindow == NULL) return;
    GetPort(&save);
    SetPort(gWelcomeWindow);
    pt = where;
    GlobalToLocal(&pt);
    WelcomeOKRect(&ok);
    if (gWelcomeOK != NULL && PtInRect(pt, &ok)) {
        HiliteControl(gWelcomeOK, kWelInButton);
        while (StillDown()) {
            Boolean now;
            GetMouse(&pt);
            now = PtInRect(pt, &ok);
            if (now != in) {
                in = now;
                HiliteControl(gWelcomeOK, in ? kWelInButton : 0);
            }
        }
        HiliteControl(gWelcomeOK, 0);
        SetPort(save);
        if (in) CloseWelcome();
        return;
    }
    SetPort(save);
}

/* Return and Enter press the default button, flashing it first so the press is
 * seen (8 ticks, as the Dialog Manager does). True when the key was used. */
static Boolean WelcomeKey(char c)
{
    unsigned long dummy;

    if (gWelcomeWindow == NULL || FrontWindow() != gWelcomeWindow) return false;
    if (c != 0x0D && c != 0x03) return false;
    if (gWelcomeOK != NULL) {
        HiliteControl(gWelcomeOK, kWelInButton);
        Delay(8L, &dummy);
        HiliteControl(gWelcomeOK, 0);
    }
    CloseWelcome();
    return true;
}

/* Show the greeting if the installer left its marker, then consume the marker
 * so this is genuinely once. Consumed BEFORE the window opens: if anything
 * below fails, the user misses a greeting, which is better than meeting it on
 * every boot with no way to stop it. */
static void ShowWelcomeIfFresh(void)
{
    FSSpec      spec;
    Str255      pPath;
    Rect        r;
    short       i, n = 0;
    const char *fn = "AppleBridge Welcome";

    if (gWelcomeWindow != NULL) return;
    if (gPrefs.home[0] == '\0') return;      /* legacy setup: no known folder */

    /* Same full-path idiom the journal driver and SWAPSELF use: HOME= already
     * ends in a colon, so the leaf appends directly. */
    for (i = 0; gPrefs.home[i] && n < 254; i++) pPath[1 + n++] = gPrefs.home[i];
    for (i = 0; fn[i] && n < 254; i++)          pPath[1 + n++] = fn[i];
    pPath[0] = (unsigned char)n;

    if (FSMakeFSSpec(0, 0L, pPath, &spec) != noErr) return;   /* no marker */
    (void)FSpDelete(&spec);

    /* Centred on BOTH axes, not near the top. The daemon is a background app,
     * so this window cannot come to the front (SelectWindow does not activate
     * one) -- and the window it would sit behind is the kit's own Finder
     * window in the top-left corner, i.e. exactly the thing this text is
     * asking the reader to put away. Measured 2026-07-29: half the sentence
     * was hidden behind it. */
    SetRect(&r, 0, 0, kWelW, kWelH);
    OffsetRect(&r,
               (short)((qd.screenBits.bounds.right - kWelW) / 2),
               (short)((qd.screenBits.bounds.bottom - kWelH) / 2));
    gWelcomeWindow = NewCWindow(NULL, &r, "\pAppleBridge", true,
                                movableDBoxProc, (WindowPtr)-1L, false, 0);
    if (gWelcomeWindow != NULL) {
        Rect ok;
        WelcomeOKRect(&ok);
        gWelcomeOK = NewControl(gWelcomeWindow, &ok, "\pOK", true,
                                0, 0, 1, kWelPushBut, 0L);
        SelectWindow(gWelcomeWindow);
    }
}

void OpenMonitor(void)
{
    Rect r;

    if (gStatusWindow != NULL) {      /* already open: just bring it forward */
        SelectWindow(gStatusWindow);
        return;
    }

    ComputeMonitorRect(&r);           /* saved bounds, or a screen-fitted default */
    gStatusWindow = NewCWindow(NULL, &r, "\pAppleBridge - Verbose", true,
                               zoomDocProc, (WindowPtr)-1L, true, 0);
    if (gStatusWindow == NULL) return;

    /* Zoom box "standard state" = fill the usable screen, so a click on it on a
     * big display expands the window and toggles back to the user size. */
    {
        WStateDataHandle wsd =
            (WStateDataHandle)((WindowPeek)gStatusWindow)->dataHandle;
        if (wsd != NULL) {
            Rect  scr2 = qd.screenBits.bounds;
            short mbar2 = GetMBarHeight();
            (**wsd).userState = r;
            SetRect(&(**wsd).stdState, (short)(scr2.left + 4),
                    (short)(scr2.top + mbar2 + 22),
                    (short)(scr2.right - 4), (short)(scr2.bottom - 4));
        }
    }

    if (!gMenuInstalled) {
        gAppleMenu = NewMenu(APPLE_MENU_ID, "\p\024");
        AppendMenu(gAppleMenu, "\pAbout AppleBridge...;(-");
        AppendResMenu(gAppleMenu, 'DRVR');
        InsertMenu(gAppleMenu, 0);
        /* The standard Edit menu (Copy is the console's one edit command), and
         * View for the console's switches - their place in System 7, not Edit
         * (2026-11-24). The Command keys are unchanged. */
        gFileMenu = NewMenu(FILE_MENU_ID, "\pFile");   /* System 7 order: File, Edit, View */
        AppendMenu(gFileMenu, "\pClose/W");
        InsertMenu(gFileMenu, 0);
        gEditMenu = NewMenu(EDIT_MENU_ID, "\pEdit");
        /* Dim with DisableItem, NOT the '(' metacharacter: built as
         * "(Undo/Z;(-;(Cut/X;..." the menu opened EMPTY on C2 - right size,
         * separator drawn, no item text at all (2026-11-24, framebuffer). */
        AppendMenu(gEditMenu, "\pUndo/Z;(-;Cut/X;Copy/C;Paste/V;Clear");
        DisableItem(gEditMenu, 1); DisableItem(gEditMenu, 3);   /* dimmed for */
        DisableItem(gEditMenu, 5); DisableItem(gEditMenu, 6);   /* the console */
        InsertMenu(gEditMenu, 0);
        gViewMenu = NewMenu(VIEW_MENU_ID, "\pView");
        AppendMenu(gViewMenu, "\pShow details/D;Ping/P;Console/K;Night mode/N");
        CheckItem(gViewMenu, DETAILS_ITEM, gShowDetails);
        CheckItem(gViewMenu, PING_ITEM, gShowPing);
        CheckItem(gViewMenu, NIGHT_ITEM, gPrefs.console == 1);
        InsertMenu(gViewMenu, 0);
        /* System 7 gives an application no Help menu of its own: it appends to
         * the system's (the "?" at the right), which carries it while we are
         * in front (2026-11-24). */
        {
            MenuHandle hm = NULL;
            if (HMGetHelpMenuHandle(&hm) == noErr && hm != NULL) {
                AppendMenu(hm, "\pAppleBridge Help/?");
                gHelpItem = CountMItems(hm);
            }
        }
        DrawMenuBar();
        gMenuInstalled = true;
    }

    SelectWindow(gStatusWindow);
    SetPort(gStatusWindow);
    gMono = ScreenIsMono();           /* 1-bit or no Color QuickDraw: panels stay white */

    /* The body is a TextEdit field (monospace 9pt) so the log is mouse-
     * selectable and copyable. Monaco reads well for command/response text. */
    {
        Rect body;
        MonitorBodyRect(&body);
        ResolveLogFont();                 /* FONT= (Monaco 9 without it) */
        TextFont(gLogFont);
        TextSize(gLogSize);
        TextFace(0);                      /* default run = plain; commands get bold per-line */
        {
            FontInfo fi;
            GetFontInfo(&fi);             /* fixed line height (styled TERec reports -1) */
            gLineHeight = fi.ascent + fi.descent + fi.leading;
            if (gLineHeight < 1) gLineHeight = 11;
        }
        gColW = CharWidth('M');          /* the log font is set on the port here */
        if (gColW < 1) gColW = 6;
        gTextW = (short)(LOG_W * gColW + 8);
        {
            Rect dest = body;
            dest.right = (short)(body.left + gTextW);   /* never wrap: see crOnly */
            gLogTE = TEStyleNew(&dest, &body); /* styled record so command lines can be bold */
        }
        if (gLogTE != NULL) {
            (**gLogTE).crOnly = -1;       /* break at CR only; the H scroller pans */
            TEAutoView(true, gLogTE);     /* let TESelView scroll to the bottom */
            TEActivate(gLogTE);           /* show selection highlight */
        }
        TextSize(12);
    }

    /* Vertical scrollbar down the right edge, between the activity bar and the
     * grow box, so the log history can be scrolled back through. */
    {
        Rect sb;
        short w = gStatusWindow->portRect.right - gStatusWindow->portRect.left;
        short h = gStatusWindow->portRect.bottom - gStatusWindow->portRect.top;
        SetRect(&sb, w - 15, 19, w + 1, h - 14);
        gScroll = NewControl(gStatusWindow, &sb, "\p", false, 0, 0, 0,
                             scrollBarProc, 0);
        /* Invisible: it only holds value and maximum. The NeXT-style scroller is
         * drawn by DrawScroller, on the LEFT, and hit-tested in the event loop. */
    }

    {
        char line[64], v[32];
        AppVersion(v, sizeof(v));
        strcpy(line, "--- AppleBridge ");
        strcat(line, v);
        strcat(line, " - live bridge traffic ---");
        StatusMessage(line);
    }
    gLogDirty = gLogFull = true;
    gTickCounter = 0;                 /* force the next ShowAlive to redraw */
    InvalRect(&gStatusWindow->portRect);
}

/*
 * Poll the shared 'ABrg' block for a Mitlesen request from the menu-bar LED and
 * open (or re-foreground) the monitor window when it changes. Cheap: one deref
 * and compare. No-op when the MenuLED INIT isn't installed (gMonReqCell NULL).
 */
/* The two window events every pump must answer -- the main loop AND the short
 * pumps inside a verb (the clipboard's front round trip). An updateEvt left
 * without BeginUpdate/EndUpdate is posted again on every WaitNextEvent, so a
 * pump that swallows it never idles; the Process Manager then held the switch
 * back to the Finder for 10-12 s on the Duo 230 (2026-11-22, the first 0.8d51
 * build). */
static void ServiceWindowEvent(EventRecord *event)
{
    if (event->what == activateEvt) {
        if ((WindowPtr)event->message == gStatusWindow) {
            Boolean act = (event->modifiers & activeFlag) != 0;
            if (gLogTE != NULL) { if (act) TEActivate(gLogTE);
                                  else      TEDeactivate(gLogTE); }
            /* Keep the scrollbar always active (hilite 0) so it remains
             * clickable even while this background app's window is not the
             * system-frontmost — a deactivated control is skipped by
             * FindControl, which made clicks do nothing. */
            if (gScroll != NULL) HiliteControl(gScroll, 0);
        }
    } else if (event->what == updateEvt) {
        BeginUpdate((WindowPtr)event->message);
        /* Guarded by window. DrawLEDs/RedrawLog paint the MONITOR's
         * contents; they used to run for any update event, which was
         * harmless only while the daemon had exactly one window. The
         * welcome window made that assumption false. */
        if ((WindowPtr)event->message == gStatusWindow) {
            /* Inside BeginUpdate only the invalid part can be painted. Draw it all,
             * but leave the caches alone: the next ShowAlive then redraws exactly
             * the fields whose value differs from what is on screen - no second
             * full paint, no static part repainted. */
            gInUpdate = true;
            DrawConsole();   /* strip, text frame + log, scroller, footer, size box */
            gInUpdate = false;
        } else if ((WindowPtr)event->message == gWelcomeWindow) {
            DrawWelcome();
        } else if ((WindowPtr)event->message == gAboutWindow && !gAboutFresh) {
            GrafPtr saved;
            GetPort(&saved);
            SetPort(gAboutWindow);
            AboutDrawAll();
            SetPort(saved);
        }
        EndUpdate((WindowPtr)event->message);
    }
}

void PollMonitorRequest(void)
{
    if (gMonReqCell == NULL) return;
    if (*gMonReqCell != gMonReqSeen) {
        gMonReqSeen = *gMonReqCell;
        OpenMonitor();
    }
}

/*
 * Check for user interrupt and process events
 */
/* ---- The console's command line (2026-11-24) -------------------------------
 *
 * Somebody at the Mac (a Duo, an SE/30, a demo) can type the daemon's OWN verbs
 * into the console: click into the window, type, Return. The command runs
 * through ProcessRequest exactly as if the hub had sent it; the reply goes to
 * a local sink instead of the network (ABSend with a NULL connection, see
 * transport.c) and, where a verb does not already print to the console, is
 * shown here. First step: read-only verbs plus HELP - nothing that writes,
 * deletes, launches, mounts or restarts.
 *
 * Never nested: CheckUserAbort pumps events WHILE a hub command runs, and a
 * Return then would start a second ProcessRequest inside the first. gReqBusy
 * (set around the main loop's call and around ours) refuses it with a line. */
#define IN_MAX    200
#define LOCAL_CAP 8192L
static char    gIn[IN_MAX + 1];
static short   gInLen = 0;
static char    gInLast[IN_MAX + 1];
static Boolean gReqBusy = false;
static Ptr     gLocalOut = NULL;       /* the local sink while a typed command runs */
static long    gLocalLen = 0;
static Boolean gLocalCut = false;

Boolean ProcessRequest(ABConn *conn, char *request, long requestLen);

/* fileio.c asks, to word what it says about output that did not fit the console */
Boolean LocalCommandRunning(void) { return gLocalOut != NULL; }

/* transport.c: ABSend(NULL, ...) lands here. Outside a typed command, dropped. */
void LocalSink(const char *data, long size)
{
    long n;
    if (gLocalOut == NULL) return;
    n = LOCAL_CAP - gLocalLen;
    if (size > n) { size = n; gLocalCut = true; }
    if (size > 0) { BlockMoveData(data, gLocalOut + gLocalLen, size); gLocalLen += size; }
}

static void DrawInputLine(void)
{
    Rect    r, in;
    RGBColor bg, out, cmd;
    short   f, z, avail, start = 0;
    if (gStatusWindow == NULL) return;
    SetPort(gStatusWindow);
    InputRect(&r);
    Bevel(&r, false);
    in = r; InsetRect(&in, 1, 1);
    ConsoleColors(&bg, &out, &cmd);
    RGBBackColor(&bg);
    EraseRect(&in);
    f = gStatusWindow->txFont; z = gStatusWindow->txSize;
    TextFont(gLogFont); TextSize(gLogSize);
    RGBForeColor(&cmd);
    avail = (short)(in.right - in.left - 8 - CharWidth('>') * 3);
    while (start < gInLen && TextWidth(gIn, start, (short)(gInLen - start)) > avail) start++;
    MoveTo((short)(in.left + 3), (short)(in.bottom - 4));
    DrawString("\p> ");
    DrawText(gIn, start, (short)(gInLen - start));
    DrawChar('_');                                  /* the caret */
    TextFont(f); TextSize(z);
    PenShade(kShBlack);
    BackColor(whiteColor);
}

static void LocalHelp(void)
{
    StatusMessage("--- Commands (click here, type, Return) ---");
    StatusMessage("TREE <path>        folders, e.g. TREE MeinMac:");
    StatusMessage("TREE/F <path>      folders and files");
    StatusMessage("TREE/D <path>      also saved to TREE: (date in name)");
    StatusMessage("DISKINFO [volume]  mounted volumes, free and total");
    StatusMessage("PROCLIST           running processes");
    StatusMessage("LISTDIR <folder>   one folder, e.g. LISTDIR MeinMac:");
    StatusMessage("HELP               this list");
    StatusMessage("Up arrow: last command   Esc: clear the line");
    StatusMessage("The guide: Help menu (?) > AppleBridge Help, or Cmd-?");
}

/* Help menu > AppleBridge Help: the guide, from 'TEXT' 128 (AppleBridge_res.r),
 * into the console - a resource, so the words change without a compile. */
static void ShowAppHelp(void)
{
    Handle h;
    long   n, i, start;
    char   line[LOG_W];
    SetMonitorVisible(true);
    h = GetResource('TEXT', 128);
    if (h == NULL) { StatusMessage("AppleBridge Help: the help text is missing"); return; }
    HLock(h);
    n = GetHandleSize(h);
    for (i = 0, start = 0; i <= n; i++) {
        if (i == n || (*h)[i] == 0x0D || (*h)[i] == 0x0A) {
            long len = i - start, k;
            if (len > LOG_W - 1) len = LOG_W - 1;
            for (k = 0; k < len; k++) line[k] = (*h)[start + k];
            line[len] = '\0';
            if (i < n || len > 0) StatusMessage(line);
            start = i + 1;
        }
    }
    HUnlock(h);
    ReleaseResource(h);
}

/* One LISTDIR row (name TAB type TAB creator TAB size TAB mdat) as console
 * columns. The first version turned each tab into two spaces, so every column
 * began wherever the field before it ended, and the date was raw seconds since
 * 1904 (seen 2026-12-10). Folders show no size. A row that is not five fields is
 * left to the caller. Returns the line length, or -1. */
static short ListDirRow(const char *row, short len, char *line)
{
    short f[5], fl[5], nf = 0, k, q = 0, st = 0;
    unsigned long n = 0;
    DateTimeRec   d;
    for (k = 0; k <= len; k++) {
        if (k == len || row[k] == '\t') {
            if (nf == 5) return -1;
            f[nf] = st; fl[nf] = (short)(k - st); nf++;
            st = (short)(k + 1);
        }
    }
    if (nf != 5 || fl[0] > 31 || fl[1] != 4) return -1;
    for (k = 0; k < fl[0]; k++) line[q++] = row[f[0] + k];         /* name */
    ColPad(line, &q, 33);
    for (k = 0; k < 4; k++) line[q++] = row[f[1] + k];             /* type */
    ColPad(line, &q, 39);
    for (k = 0; k < fl[2] && k < 4; k++) line[q++] = row[f[2] + k]; /* creator, empty for a folder */
    ColPad(line, &q, 43);
    for (k = 0; k < fl[3]; k++) n = n * 10 + (unsigned long)(row[f[3] + k] - '0');
    if (row[f[1]] == 'f' && row[f[1] + 1] == 'l' && row[f[1] + 2] == 'd' && row[f[1] + 3] == 'r')
        ColPad(line, &q, 54);
    else
        ColNum(line, &q, n, 11, 0);                                 /* size, right-aligned */
    line[q++] = ' '; line[q++] = ' ';
    n = 0;
    for (k = 0; k < fl[4]; k++) n = n * 10 + (unsigned long)(row[f[4] + k] - '0');
    SecondsToDate(n, &d);                                           /* modified */
    ColNum(line, &q, (unsigned long)d.year, 4, '-');
    line[q++] = (char)('0' + d.month / 10); line[q++] = (char)('0' + d.month % 10); line[q++] = '-';
    line[q++] = (char)('0' + d.day / 10);   line[q++] = (char)('0' + d.day % 10);   line[q++] = ' ';
    line[q++] = (char)('0' + d.hour / 10);  line[q++] = (char)('0' + d.hour % 10);  line[q++] = ':';
    line[q++] = (char)('0' + d.minute / 10); line[q++] = (char)('0' + d.minute % 10);
    line[q] = '\0';
    return q;
}

/* The reply frame STATUS:n\rSTDOUT:len\r<out>\rSTDERR:len\r<err>\r\r, shown for
 * the verbs that do not print themselves (LISTDIR), and for every failure. */
static void LocalShow(Boolean printOut)
{
    char  line[LOG_W];
    long  i = 0, olen = 0, st = 0;
    short k, shown = 0;
    Boolean neg = false;
    char *b = gLocalOut;
    if (gLocalLen < 8 || strncmp(b, "STATUS:", 7) != 0) return;
    i = 7;
    if (b[i] == '-') { neg = true; i++; }
    while (i < gLocalLen && b[i] >= '0' && b[i] <= '9') st = st * 10 + (b[i++] - '0');
    if (neg) st = -st;
    while (i < gLocalLen && b[i] != ':') i++;          /* ...STDOUT: */
    i++;
    while (i < gLocalLen && b[i] >= '0' && b[i] <= '9') olen = olen * 10 + (b[i++] - '0');
    i++;                                               /* the \r after the length */
    if (st != 0) {                                     /* the error is in STDERR */
        long e = i + olen, elen = 0;
        while (e < gLocalLen && b[e] != ':') e++;
        e++;
        while (e < gLocalLen && b[e] >= '0' && b[e] <= '9') elen = elen * 10 + (b[e++] - '0');
        e++;
        strcpy(line, "error: ");
        for (k = 7; k < LOG_W - 1 && elen > 0 && e < gLocalLen; k++, e++, elen--)
            line[k] = (b[e] == '\r' || b[e] == '\n') ? ' ' : b[e];
        line[k] = '\0';
        StatusMessage(line);
        return;
    }
    if (!printOut) return;
    if (olen > 0) StatusMessage("Name                             Type  Crtr       Size  Modified");
    while (olen > 0 && i < gLocalLen) {
        long rs = i;
        k = 0;
        while (olen > 0 && i < gLocalLen && b[i] != '\r' && b[i] != '\n') {
            if (k < LOG_W - 3) {
                if (b[i] == '\t') { line[k++] = ' '; line[k++] = ' '; } else line[k++] = b[i];
            }
            i++; olen--;
        }
        if (i - rs < LOG_W - 70) {                     /* a LISTDIR row: line it up */
            char row[LOG_W];
            short rl = (short)(i - rs), j;
            for (j = 0; j < rl; j++) row[j] = b[rs + j];
            j = ListDirRow(row, rl, line + 0);
            if (j >= 0) k = j;
        }
        if (olen > 0) { i++; olen--; }                 /* the line end */
        line[k] = '\0';
        if (shown < 60) StatusMessage(line);
        shown++;
    }
    if (shown > 60) {
        strcpy(line, "... ");
        k = 4; ColNum(line, &k, (unsigned long)(shown - 60), 1, 0);
        strcpy(line + k, " more lines");
        StatusMessage(line);
    }
    if (gLocalCut) StatusMessage("... (reply longer than 8 KB, cut)");
}

static void RunLocalCommand(void)
{
    char    req[IN_MAX + 8];
    short   i, n = 0, verbEnd;
    Boolean ok, printOut, savedAuth;

    while (gInLen > 0 && gIn[gInLen - 1] == ' ') gInLen--;
    for (i = 0; i < gInLen && gIn[i] == ' '; i++) ;
    if (i >= gInLen) return;
    BlockMoveData(gIn, gInLast, gInLen); gInLast[gInLen] = '\0';
    for (; i < gInLen; i++) req[n++] = gIn[i];
    req[n] = '\0';
    /* the verb: upper case; "TREE MeinMac:" means "TREE:MeinMac:" */
    for (verbEnd = 0; verbEnd < n && req[verbEnd] != ':' && req[verbEnd] != ' '; verbEnd++)
        if (req[verbEnd] >= 'a' && req[verbEnd] <= 'z') req[verbEnd] -= 32;
    if (verbEnd < n && req[verbEnd] == ' ') {
        short j = verbEnd + 1;
        while (j < n && req[j] == ' ') j++;
        req[verbEnd] = ':';
        BlockMoveData(req + j, req + verbEnd + 1, n - j + 1);
        n = (short)(n - (j - verbEnd - 1));
    }
    /* a bare volume name ("MeinMac") means the volume: without the colon the
     * File Manager looks for a FILE of that name (CLAUDE.md, DISKINFO notes) */
    if (verbEnd < n && req[verbEnd] == ':' && verbEnd + 1 < n) {
        short c;
        for (c = (short)(verbEnd + 1); c < n && req[c] != ':'; c++) ;
        if (c == n && n < IN_MAX + 6) { req[n++] = ':'; req[n] = '\0'; }
    }
    gInLen = 0;
    DrawInputLine();

    /* TREE and LISTDIR need a place to look: say so instead of the daemon's
     * bare "Invalid command format" (operator screenshot, 2026-11-24) */
    if (((strncmp(req, "TREE", 4) == 0 && (verbEnd == 4 || req[4] == '/')) ||
         (strncmp(req, "LISTDIR", 7) == 0 && verbEnd == 7)) &&
        (verbEnd >= n - 1)) {
        AddLogLine(req, 2);
        StatusMessage(req[0] == 'T' ? "TREE needs a path - e.g. TREE MeinMac"
                                    : "LISTDIR needs a folder - e.g. LISTDIR MeinMac");
        return;
    }

    if (strncmp(req, "HELP", 4) == 0 && (verbEnd == 4)) {
        AddLogLine("HELP", 2);
        LocalHelp();
        return;
    }
    printOut = (strncmp(req, "LISTDIR", 7) == 0 && verbEnd == 7);
    if (!(strncmp(req, "TREE", 4) == 0 && (verbEnd == 4 || req[4] == '/')) &&
        !(strncmp(req, "DISKINFO", 8) == 0 && verbEnd == 8) &&
        !(strncmp(req, "PROCLIST", 8) == 0 && verbEnd == 8) && !printOut) {
        char m[LOG_W];
        AddLogLine(req, 2);
        strcpy(m, "not available here - HELP lists what is");
        StatusMessage(m);
        return;
    }
    if (gReqBusy) {                                     /* a hub command is running */
        StatusMessage("busy - a bridge command is running; Return again in a moment");
        return;
    }
    gLocalOut = NewPtr(LOCAL_CAP);
    if (gLocalOut == NULL) { StatusMessage("out of memory"); return; }
    gLocalLen = 0; gLocalCut = false;
    gReqBusy = true;
    savedAuth = gAuthed; gAuthed = true;                /* the person at the Mac needs no token */
    ok = ProcessRequest(NULL, req, (long)n);
    gAuthed = savedAuth;
    gReqBusy = false;
    LocalShow(printOut);
    DisposePtr(gLocalOut); gLocalOut = NULL;
    (void)ok;
}

/* A key for the console (the daemon is front: somebody clicked its window). */
static void ConsoleKey(char ch, short code)
{
    /* 0x0D, not '\r': MPW C swaps them ('\r' is 0x0A) - the first build ignored Return */
    if (ch == 0x0D || ch == 0x03) { RunLocalCommand(); return; }
    if (ch == 0x08) { if (gInLen > 0) gInLen--; }
    else if (ch == 0x1B) gInLen = 0;
    else if (ch == 0x1E || code == 0x7E) {             /* up arrow: the last command */
        gInLen = (short)strlen(gInLast);
        BlockMoveData(gInLast, gIn, gInLen);
    }
    else if ((unsigned char)ch >= 0x20 && ch != 0x7F && gInLen < IN_MAX) gIn[gInLen++] = ch;
    else return;
    DrawInputLine();
}

Boolean CheckUserAbort(void)
{
    EventRecord event;
    WindowPtr window;
    short part;

    /* One-shot post-install greeting, from the event pump rather than from
     * startup. By the time this runs the daemon is past its own init and
     * pumping events, so a fault here costs a window, not the boot. */
    if (!gWelcomeChecked) {
        gWelcomeChecked = true;
        ShowWelcomeIfFresh();
    }

    /* WaitNextEvent (not GetNextEvent) yields the CPU for up to 'sleep' ticks
     * per call, so the connect poll and reconnect wait IDLE instead of spinning
     * at 100% — Basilisk's idlewait then throttles host CPU and the Finder stays
     * reachable. It also delivers our window/menu events like GetNextEvent did. */
    ServiceScrollHold();   /* a held scroller arrow/track keeps scrolling */
    TreeService();         /* a TREE/D past 45 s goes on here, a few ticks a pass */
    AboutService();        /* the open About box: its next frame, when one is due */
    CrashService();        /* a new ABCore crash record -> Preferences:AppleBridge Crashes: (once a second) */
    if (WaitNextEvent(everyEvent, &event, 2L, NULL)) {
        switch (event.what) {
            case kHighLevelEvent:
                /* Faceless quit path: dispatch kAEQuitApplication -> HandleQuitApp.
                 * (The mouse/menu cases below are inert with no window/menu.) */
                AEProcessAppleEvent(&event);
                break;

            case mouseDown:
                part = FindWindow(event.where, &window);
                switch (part) {
                    case inMenuBar:
                        HandleMenuCommand(MenuSelect(event.where));
                        break;
                    case inDrag:
                        if (window == gWelcomeWindow) {
                            Rect dr;
                            SetRect(&dr, 4, 24,
                                    qd.screenBits.bounds.right - 4,
                                    qd.screenBits.bounds.bottom - 4);
                            DragWindow(window, event.where, &dr);
                            break;
                        }
                        if (window == gStatusWindow) {
                            Rect dragRect;
                            SetRect(&dragRect, 4, 24,
                                    qd.screenBits.bounds.right - 4,
                                    qd.screenBits.bounds.bottom - 4);
                            DragWindow(window, event.where, &dragRect);
                            SaveMonitorBounds();
                        }
                        break;
                    case inGoAway:
                        /* Close != quit: tear down the TE field + window, the
                         * daemon keeps running (gRunning stays true). */
                        if (window == gStatusWindow) {
                            if (TrackGoAway(window, event.where)) {
                                if (gLogTE != NULL) {
                                    TEDispose(gLogTE);
                                    gLogTE = NULL;
                                }
                                DisposeWindow(window);   /* also disposes gScroll */
                                gScroll = NULL;
                                gStatusWindow = NULL;
                            }
                        }
                        break;
                    case inGrow:
                        if (window == gStatusWindow) {
                            Rect limits;
                            long newSize;
                            SetRect(&limits, MON_MIN_W, MON_MIN_H,
                                    qd.screenBits.bounds.right,
                                    qd.screenBits.bounds.bottom);
                            newSize = GrowWindow(window, event.where, &limits);
                            if (newSize != 0) {
                                SizeWindow(window, LoWord(newSize),
                                           HiWord(newSize), true);
                                /* Move the scrollbar to the new right edge/height. */
                                if (gScroll != NULL) {
                                    short w2 = window->portRect.right -
                                               window->portRect.left;
                                    short h2 = window->portRect.bottom -
                                               window->portRect.top;
                                    MoveControl(gScroll, w2 - 15, 19);
                                    SizeControl(gScroll, 16, (h2 - 14) - 19);
                                }
                                /* Reflow the TE field to the new body; the next
                                 * ShowAlive re-wraps + re-pins to the bottom. */
                                SetLogTERects();
                                InvalRect(&window->portRect);
                                SaveMonitorBounds();
                            }
                        }
                        break;
                    case inZoomIn:
                    case inZoomOut:
                        if (window == gStatusWindow &&
                            TrackBox(window, event.where, part)) {
                            SetPort(window);
                            EraseRect(&window->portRect);
                            ZoomWindow(window, part, true);
                            if (gScroll != NULL) {
                                short w2 = window->portRect.right -
                                           window->portRect.left;
                                short h2 = window->portRect.bottom -
                                           window->portRect.top;
                                MoveControl(gScroll, w2 - 15, 19);
                                SizeControl(gScroll, 16, (h2 - 14) - 19);
                            }
                            SetLogTERects();
                            InvalRect(&window->portRect);
                            SaveMonitorBounds();
                        }
                        break;
                    case inContent:
                        /* In our window: a click brings it front (if needed) or,
                         * when already front, drives the scrollbar or starts a TE
                         * text selection. */
                        if (window == gStatusWindow) {
                            Point pt = event.where;
                            Rect sbR, upR, downR, areaR;
                            SetPort(window);
                            GlobalToLocal(&pt);
                            ScrollerParts(&sbR, &upR, &downR, &areaR);
                            {
                                Rect nb;
                                NightButtonRect(&nb);
                                if (PtInRect(pt, &nb)) {     /* the half moon: night mode */
                                    SetConsoleTheme(gPrefs.console == 1 ? 0 : 1, true);
                                    break;
                                }
                            }
                            /* Hit-test the scroller GEOMETRICALLY (not FindControl/
                             * TrackControl, which don't engage for this faceless
                             * app's window). NeXT layout: both arrows together at
                             * the bottom (±1 line), the rest of the track = a
                             * proportional jump to that spot. */
                            {
                                Rect hTr, hL, hR, hA;
                                HScrollerParts(&hTr, &hL, &hR, &hA);
                                if (gLogTE != NULL && PtInRect(pt, &hTr)) {
                                    if (PtInRect(pt, &hL)) {
                                        ScrollLogHSet((short)(LogHPos() - 2 * gColW));
                                        gScrollHold = -3;
                                        gScrollNext = TickCount() + kScrollDelay;
                                    } else if (PtInRect(pt, &hR)) {
                                        ScrollLogHSet((short)(LogHPos() + 2 * gColW));
                                        gScrollHold = 3;
                                        gScrollNext = TickCount() + kScrollDelay;
                                    } else if (PtInRect(pt, &hA)) {
                                        ScrollLogHSet(HScrollTrackValue(pt));
                                        gScrollHold = 4;
                                    }
                                    break;
                                }
                            }
                            if (gScroll != NULL && PtInRect(pt, &sbR)) {
                                /* One step now; holding repeats it from the
                                 * main loop (ServiceScrollHold). The position
                                 * comes from the TE, not the hidden control,
                                 * which can lag behind it. */
                                if (PtInRect(pt, &upR)) {
                                    ScrollLogSet((short)(LogScrollPos() - 1));
                                    gScrollHold = -1;
                                    gScrollNext = TickCount() + kScrollDelay;
                                } else if (PtInRect(pt, &downR)) {
                                    ScrollLogSet((short)(LogScrollPos() + 1));
                                    gScrollHold = 1;
                                    gScrollNext = TickCount() + kScrollDelay;
                                } else {
                                    ScrollLogSet(ScrollTrackValue(pt));
                                    gScrollHold = 2;   /* drag: follow the pointer */
                                }
                            } else if (window != FrontWindow()) {
                                SelectWindow(window);
                            } else if (gLogTE != NULL) {
                                Rect body;
                                MonitorBodyRect(&body);
                                if (PtInRect(pt, &body)) {
                                    TEClick(pt, (event.modifiers & shiftKey) != 0,
                                            gLogTE);
                                }
                            }
                        } else if (window == gWelcomeWindow) {
                            if (window != FrontWindow()) SelectWindow(window);
                            else WelcomeClick(event.where);
                        } else if (window == gAboutWindow) {
                            CloseAboutBox();             /* "Click to close..." */
                        } else {
                            SelectWindow(window);
                        }
                        break;
                }
                break;

            case keyDown:
            case autoKey:
                if (event.modifiers & cmdKey) {
                    char key = event.message & charCodeMask;
                    if (key == '.') {
                        return true;
                    }
                    HandleMenuCommand(MenuKey(key));
                } else if (gAboutWindow != NULL && FrontWindow() == gAboutWindow) {
                    CloseAboutBox();                     /* any key closes it, as before */
                } else if (WelcomeKey((char)(event.message & charCodeMask))) {
                    /* Return/Enter pressed the welcome window's OK */
                } else if (gStatusWindow != NULL && FrontWindow() == gStatusWindow) {
                    ConsoleKey((char)(event.message & charCodeMask),
                               (short)((event.message & keyCodeMask) >> 8));
                }
                break;

            case activateEvt:
            case updateEvt:
                ServiceWindowEvent(&event);
                break;
        }
    }

    return !gRunning;
}

/*
 * Launch a GUI application at a Mac path and bring it to the foreground.
 * Used by the LAUNCH: verb (ToolServer cannot foreground a GUI app).
 */
static OSErr LaunchAppAtPath(const char *macPath)
{
    Str255 pPath;
    FSSpec spec;
    LaunchParamBlockRec lpb;
    OSErr err;
    short i;
    const char *docPath = NULL;
    AEDesc appParams;
    Boolean haveParams = false;

    /* LAUNCH:<app>[<TAB><document>] (0.8d47): a document after a TAB — the
     * separator cannot be ':' in an HFS path — is handed to the application
     * as an 'odoc' Apple Event in the launch parameters, so an app whose cold
     * start is a modal Standard File picker (the THINK Project Manager) opens
     * straight onto its project. Without it the daemon could open the app but
     * never the document, and a modal front door blocks every verb after it. */
    appParams.dataHandle = NULL;

    /* C string -> Pascal string (full HFS path), stopping at the TAB */
    for (i = 0; macPath[i] && macPath[i] != '\t' && i < 255; i++) {
        pPath[i + 1] = macPath[i];
    }
    pPath[0] = i;
    if (macPath[i] == '\t' && macPath[i + 1]) docPath = macPath + i + 1;

    err = FSMakeFSSpec(0, 0, pPath, &spec);
    if (err != noErr) return err;

    /* Refuse anything that is not an application. `launchNoFileFlags` below
     * tells the Launch Manager NOT to check the file's flags, so if we do not
     * check, nobody does — and handing it a document is not merely an error:
     * on 2026-07-27 a LAUNCH of a THINK C project file ('PROJ') took the whole
     * emulator down. A verb reachable from the host must not be able to do
     * that, so the guard belongs here rather than in the caller. */
    {
        FInfo fi;
        err = FSpGetFInfo(&spec, &fi);
        if (err != noErr) return err;
        if (fi.fdType != 'APPL') return errAENotAnObjSpec;   /* -1727: not launchable */
    }

    lpb.launchBlockID = extendedBlock;
    lpb.launchEPBLength = extendedBlockLen;
    lpb.launchFileFlags = 0;
    lpb.launchControlFlags = launchContinue | launchNoFileFlags;
    lpb.launchAppSpec = &spec;
    lpb.launchAppParameters = NULL;

    if (docPath != NULL) {
        Str255 pDoc;
        FSSpec docSpec;
        ProcessSerialNumber psn;
        AEDesc target, list;
        AppleEvent ae;
        AliasHandle alias = NULL;
        OSErr aerr;

        for (i = 0; docPath[i] && docPath[i] != '\r' && docPath[i] != '\n' && i < 255; i++)
            pDoc[i + 1] = docPath[i];
        pDoc[0] = i;
        err = FSMakeFSSpec(0, 0, pDoc, &docSpec);
        if (err != noErr) return err;

        psn.highLongOfPSN = 0; psn.lowLongOfPSN = kNoProcess;
        aerr = AECreateDesc(typeProcessSerialNumber, (Ptr)&psn, sizeof(psn), &target);
        if (aerr == noErr) {
            aerr = AECreateAppleEvent(kCoreEventClass, kAEOpenDocuments, &target,
                                      kAutoGenerateReturnID, kAnyTransactionID, &ae);
            AEDisposeDesc(&target);
        }
        if (aerr == noErr) {
            aerr = AECreateList(NULL, 0, false, &list);
            if (aerr == noErr) {
                aerr = NewAliasMinimal(&docSpec, &alias);
                if (aerr == noErr) {
                    HLock((Handle)alias);
                    aerr = AEPutPtr(&list, 1, typeAlias, (Ptr)*alias, GetHandleSize((Handle)alias));
                    DisposeHandle((Handle)alias);
                }
                if (aerr == noErr) aerr = AEPutParamDesc(&ae, keyDirectObject, &list);
                AEDisposeDesc(&list);
            }
            if (aerr == noErr) aerr = AECoerceDesc(&ae, typeAppParameters, &appParams);
            AEDisposeDesc(&ae);
        }
        if (aerr != noErr) return aerr;
        HLock(appParams.dataHandle);
        lpb.launchAppParameters = (AppParametersPtr)*appParams.dataHandle;
        haveParams = true;
    }

    err = LaunchApplication(&lpb);
    if (haveParams) AEDisposeDesc(&appParams);
    return err;
}

/*
 * Trigger a clean System 7 restart via the Shutdown Manager, in-process. Used by
 * the REBOOT verb so the host can re-activate a freshly swapped daemon without a
 * manual reboot. A full OS restart is safe; only quitting the daemon while the
 * OS keeps running (QUITDAEMON) trips the host OT-teardown crash.
 *
 * History: this used to send the Finder ('MACS') a 'rest' Apple Event, but a
 * faceless background app cannot reliably make the Finder honour it — verified
 * 2026-06-29 the guest never restarted (ToolServer kept answering through a
 * REBOOT). ShutDwnStart() runs the shutdown procs then restarts the machine
 * directly, with no dependency on the Finder. It does not return if it fires.
 */
static OSErr RebootMac(void)
{
    unsigned long dummy;

    /* The REBOOT ack was already ABSend()'d by the caller; give Open Transport
     * a moment to flush it to the host before the machine restarts (otherwise the
     * host may never see that the reboot fired). ~0.5s (30 ticks). */
    SystemTask();
    Delay(30L, &dummy);

    /* NOTE: do NOT quit ToolServer first — if the restart somehow doesn't fire we
     * want the bridge still usable. ShutDwnStart tears everything down itself. */
    ShutDwnStart();          /* restarts the machine; does not return on success */
    return noErr;            /* only reached if the restart failed to fire */
}

/*
 * Trigger a clean System 7 power-off via the Shutdown Manager, in-process. Used by
 * the SHUTDOWN verb — the SAFE way to stop the guest (and, under Basilisk II, let the
 * emulator quit) WITHOUT hard-killing the host process. A hard kill leaves the guest
 * HFS volume unflushed -> a corrupted disk image; ShutDwnPower() runs the shutdown
 * procs, flushes the volumes, then powers the machine off. Unlike REBOOT, nothing
 * brings the daemon back — the machine is off. It does not return if it fires.
 */
static OSErr ShutdownMac(void)
{
    unsigned long dummy;

    /* The SHUTDOWN ack was already ABSend()'d by the caller; give Open Transport a
     * moment to flush it to the host before the machine powers off. ~0.5s (30 ticks). */
    SystemTask();
    Delay(30L, &dummy);

    ShutDwnPower();          /* powers the machine off; does not return on success */
    return noErr;            /* only reached if the power-off failed to fire */
}

/* Minimal decimal / string appenders for building the STAT verb payload
 * without sprintf or NumToString. Each returns the pointer past what it wrote. */
static char *StatDec(char *p, long v)
{
    char tmp[16];
    short n = 0;
    if (v < 0) { *p++ = '-'; v = -v; }
    if (v == 0) { *p++ = '0'; return p; }
    while (v > 0) { tmp[n++] = (char)('0' + (v % 10)); v /= 10; }
    while (n > 0) *p++ = tmp[--n];
    return p;
}
static char *StatStr(char *p, const char *s)
{
    while (*s) *p++ = *s++;
    return p;
}
static char *StatHex(char *p, unsigned long v)
{
    short i;
    for (i = 28; i >= 0; i -= 4) {
        short nyb = (short)((v >> i) & 0xF);
        *p++ = (char)(nyb < 10 ? '0' + nyb : 'A' + nyb - 10);
    }
    return p;
}

/* Route B: find the boot INIT's global MenuSelect patch by scanning the system
 * heap for its block header (word 0 = 0x601A `BRA.S Go`, word 2 = 0x4D53 'MS').
 * NGetTrapAddress can't find it -- MenuSelect is contended, so a later patch is
 * the $A93D head and ours is chained below it; the block is still resident and
 * armable. Returns the block ptr or 0. */
static Ptr FindMSPatch(void)
{
    unsigned char *p   = (unsigned char *)(*(unsigned long *)0x02A6L); /* SysZone  */
    unsigned char *end = (unsigned char *)(*(unsigned long *)0x02AAL); /* ApplZone */
    for (; p + 4 < end; p += 2) {
        if (*(unsigned short *)p == 0x601A && *(unsigned short *)(p + 2) == 0x4D53)
            return (Ptr)p;
    }
    return 0L;
}

/* Record an error: bump the counter AND remember a short identifying tag, so the
 * monitor/STAT can say WHAT failed, not just how often. Called at each error site. */
static void NoteErr(const char *tag)
{
    short i;
    gErrCount++;
    gLastErrTick = TickCount();
    for (i = 0; tag[i] && i < (short)sizeof(gLastErr) - 1; i++) gLastErr[i] = tag[i];
    gLastErr[i] = '\0';
}

/* The same, with the failing code appended: "AESEND -1712" instead of "cmd fail".
 *
 * Three verbs used to share the literal tag "cmd fail", which is the least
 * useful thing a counter can remember: the footer showed ERR 2 and the operator
 * could not tell a compile error from an Apple Event timeout from a dropped
 * ToolServer without reproducing it. The number is the part that identifies the
 * failure, so it belongs in the tag. */
static void NoteErrCode(const char *tag, long code)
{
    short i = 0, j;
    char  nb[16];
    long  n = code;
    Boolean neg = false;

    gErrCount++;
    gLastErrTick = TickCount();
    while (tag[i] && i < (short)sizeof(gLastErr) - 8) { gLastErr[i] = tag[i]; i++; }
    gLastErr[i++] = ' ';

    if (n < 0) { neg = true; n = -n; }
    j = 0;
    if (n == 0) nb[j++] = '0';
    while (n > 0) { nb[j++] = (char)('0' + (n % 10)); n /= 10; }
    if (neg) gLastErr[i++] = '-';
    while (j > 0 && i < (short)sizeof(gLastErr) - 1) gLastErr[i++] = nb[--j];
    gLastErr[i] = '\0';
}

/* "STATUS:-1 ... STDERR:<n>\r<text> <code>\r\r" — a failure reply that carries
 * the OSErr. "Launch failed" alone left the Duo's two memory failures to be
 * diagnosed by somebody double-clicking in the Finder (2026-11-21). */
static void FailResponse(char *out, const char *text, long code)
{
    char msg[80];
    char *m = msg;
    char *p = out;
    m = StatStr(m, text);
    m = StatStr(m, " ");
    m = StatDec(m, code);
    *m = '\0';
    p = StatStr(p, "STATUS:-1\rSTDOUT:0\rSTDERR:");
    p = StatDec(p, (long)(m - msg));
    *p++ = '\r';
    p = StatStr(p, msg);
    p = StatStr(p, "\r\r");
    *p = '\0';
}

/* DELETE:<path>  — one file, or an EMPTY folder (FSpDelete; a full folder is
 *                  refused with fBsyErr -47, never emptied: no recursion here).
 * MKDIR:<path>   — one folder (FSpDirCreate; an existing name is dupFNErr -48).
 * Both work without ToolServer, which a small real Mac may not have: on the Duo
 * cleaning up a full disk needed the operator's hands (2026-11-21). A trailing
 * ':' on a folder path is accepted and dropped. */
static void DoFileVerb(const char *request, char *out)
{
    Str255 pPath;
    FSSpec spec;
    OSErr  err;
    long   dirID;
    short  n, skip;
    Boolean isDelete = (strncmp(request, PROTO_DELETE, strlen(PROTO_DELETE)) == 0);

    skip = (short)strlen(isDelete ? PROTO_DELETE : PROTO_MKDIR);
    for (n = 0; request[skip + n] && request[skip + n] != '\r' &&
                request[skip + n] != '\n' && n < 254; n++)
        pPath[n + 1] = (unsigned char)request[skip + n];
    if (n > 1 && pPath[n] == ':') n--;          /* "Vol:Folder:" -> "Vol:Folder" */
    pPath[0] = (unsigned char)n;
    if (n == 0) { FailResponse(out, isDelete ? "DELETE needs a path" : "MKDIR needs a path", (long)paramErr);
                  NoteErrCode(isDelete ? "delete" : "mkdir", (long)paramErr); return; }

    err = FSMakeFSSpec(0, 0, pPath, &spec);
    if (isDelete) {
        if (err == noErr) err = FSpDelete(&spec);
        if (err == noErr) { strcpy(out, "STATUS:0\rSTDOUT:7\rDeleted\rSTDERR:0\r\r"); SetActivity("DELETE"); return; }
        FailResponse(out, "Delete failed", (long)err); NoteErrCode("delete", (long)err);
    } else {
        if (err == fnfErr) err = FSpDirCreate(&spec, 0, &dirID);
        else if (err == noErr) err = dupFNErr;   /* the name exists already */
        if (err == noErr) { strcpy(out, "STATUS:0\rSTDOUT:7\rCreated\rSTDERR:0\r\r"); SetActivity("MKDIR"); return; }
        FailResponse(out, "Mkdir failed", (long)err); NoteErrCode("mkdir", (long)err);
    }
}

/*
 * Footer telemetry: a one-line diagnostic strip drawn in the empty 15px band
 * below the log body (MonitorBodyRect reserves it) and left of the grow box —
 * so it needs no layout change. Shows the running RX / TX / error totals, the
 * last real command's round-trip latency (RX->TX) as a number AND a colour-coded
 * analog health bar, and the last error's tag. gLastLat is maintained in
 * ProcessRequest (heartbeat-gated), so this only READS it — recomputing here would
 * clobber it with the ~0-tick heartbeat latency on every 8x/sec refresh.
 * (Full application, not a code resource — divide/format/GetPen glue is fine.)
 */
static void DrawTelemetry(void)
{
    static long lastRX = -1, lastTX = -1, lastErr = -1, lastMs = -1, lastW = -1;
    static char lastTag[48], lastNet[16];
    Rect     strip, track, frame, foot, fld, meter, slot;
    Str255   s;
    char     buf[48], tag[48];
    short    w, h, i, k, x;
    long     ms, barw;
    Boolean  full;
    /* label, widest value it has to hold - fixed widths keep the layout still */
    static const char *labels[5]  = { "NET", "RX", "TX", "ERR", "LAST" };
    static const char *widest[5]  = { "Serial", "999999", "999999", "9999", "99999 ms" };

    if (gStatusWindow == NULL) return;
    SetPort(gStatusWindow);
    w = gStatusWindow->portRect.right - gStatusWindow->portRect.left;
    h = gStatusWindow->portRect.bottom - gStatusWindow->portRect.top;
    ConsoleRects(&strip, &track, &frame, &foot);
    ms = gLastLat * 1000 / 60;      /* ticks -> ms (read-only; set in ProcessRequest) */
    tag[0] = '\0';
    if (gErrCount > 0 && gLastErr[0] && TickCount() - gLastErrTick < 36000L) {
        char *b = StatStr(tag, "err:");
        b = StatStr(b, gLastErr);
        *b = '\0';
    }
    full = gChromeForce || w != lastW;
    if (!full && gRXCount == lastRX && gTXCount == lastTX && gErrCount == lastErr &&
        ms == lastMs && strcmp(tag, lastTag) == 0 && strcmp(ABTransportName(), lastNet) == 0)
        return;                                       /* nothing changed: draw nothing */

    TextFont(kChromeFont);
    TextSize(9);
    if (full) {
        Shade(&foot, kShLight);
        if (!kClassic) Bevel(&foot, true);   /* System 7: the input line's frame separates it */
    }

    x = 4;
    for (i = 0; i < 5; i++) {
        short lw, vw;
        long  val;
        Boolean changed;
        char *b = buf;
        for (k = 0; labels[i][k]; k++) s[k + 1] = labels[i][k];
        s[0] = (unsigned char)k;
        TextFace(0);
        lw = StringWidth(s);
        for (k = 0; widest[i][k]; k++) s[k + 1] = widest[i][k];
        s[0] = (unsigned char)k;
        TextFace(bold);
        vw = StringWidth(s);
        SetRect(&fld, x, (short)(h - kFootH + 3), (short)(x + lw + vw + 14), (short)(h - 3));
        if (fld.right > w - 70) break;               /* narrow window: drop what does not fit */
        if (full) {
            Bevel(&fld, false);
            for (k = 0; labels[i][k]; k++) s[k + 1] = labels[i][k];
            s[0] = (unsigned char)k;
            TextFace(0);
            PenShade(kShDark);
            MoveTo((short)(x + 5), (short)(h - 8));
            DrawString(s);
            PenShade(kShBlack);
        }
        val = (i == 1) ? gRXCount : (i == 2) ? gTXCount : (i == 3) ? gErrCount : ms;
        changed = full || (i == 0 && strcmp(ABTransportName(), lastNet) != 0) ||
                  (i == 1 && val != lastRX) || (i == 2 && val != lastTX) ||
                  (i == 3 && val != lastErr) || (i == 4 && val != lastMs);
        if (changed) {
            if (i == 0) b = StatStr(b, ABTransportName());
            else      { b = StatDec(b, val); if (i == 4) b = StatStr(b, " ms"); }
            *b = '\0';
            for (k = 0; buf[k] && k < 40; k++) s[k + 1] = buf[k];
            s[0] = (unsigned char)k;
            SetRect(&slot, (short)(x + 7 + lw), (short)(fld.top + 2), (short)(fld.right - 2), (short)(fld.bottom - 2));
            TextFace(bold);
            DrawSlot(&slot, (short)(x + 9 + lw), (short)(h - 8), s, kShBlack);
        }
        x = (short)(fld.right + 4);
    }

    /* Latency meter: dark part and light part painted side by side - no erase. */
    SetRect(&meter, x, (short)(h - kFootH + 3), (short)(x + 54), (short)(h - 3));
    if (meter.right < w - 18) {
        Rect lit, unlit;
        if (full) Bevel(&meter, false);
        barw = ms / 25;
        if (barw > 48) barw = 48;
        if (barw < 2)  barw = 2;
        SetRect(&lit,   (short)(meter.left + 3), (short)(meter.top + 4),
                        (short)(meter.left + 3 + barw), (short)(meter.bottom - 4));
        SetRect(&unlit, lit.right, lit.top, (short)(meter.right - 3), lit.bottom);
        Shade(&lit, kShDark);
        if (unlit.right > unlit.left) Shade(&unlit, gMono ? kShWhite : kShLight);
        x = (short)(meter.right + 6);
    }

    /* Last error tag, for ten minutes after it (a footer that kept "err:launch"
     * all session was read on the Duo as a CURRENT fault, 2026-11-21). */
    if (full || strcmp(tag, lastTag) != 0) {
        SetRect(&slot, x, (short)(foot.top + 3), (short)(foot.right - 3), (short)(foot.bottom - 3));
        if (slot.right > slot.left) {
            for (k = 0; tag[k] && k < 40; k++) s[k + 1] = tag[k];
            s[0] = (unsigned char)k;
            TextFace(0);
            DrawSlot(&slot, x, (short)(h - 8), s, kShBlack);
        }
    }
    TextFace(0);
    TextFont(0);
    TextSize(12);

    if (!gInUpdate) {
        lastRX = gRXCount; lastTX = gTXCount; lastErr = gErrCount; lastMs = ms; lastW = w;
        strcpy(lastTag, tag);
        strncpy(lastNet, ABTransportName(), sizeof(lastNet) - 1);
        lastNet[sizeof(lastNet) - 1] = '\0';
    }
    PenShade(kShBlack);
    ConsoleBack();
}

/* Parse exactly 8 hex digits into an OSType (4 bytes), for the AESEND verb. */
static OSType ParseHexType(const char *s)
{
    OSType v = 0;
    short k;
    for (k = 0; k < 8; k++) {
        char c = s[k];
        short d;
        if (c >= '0' && c <= '9') d = c - '0';
        else if (c >= 'a' && c <= 'f') d = c - 'a' + 10;
        else if (c >= 'A' && c <= 'F') d = c - 'A' + 10;
        else d = 0;
        v = (v << 4) | d;
    }
    return v;
}

/*
 * Process a request from the host
 */
/* Returns true if the connection is still healthy, false if a response send
 * failed partway (the wire is then desynced and the caller must reconnect). */

/* Show or hide the Verbose window. ONE path, called by the MONITOR verb and by
 * the Edit menu item — because a second copy of this sequence would drift from
 * the first, and the sequence is not obvious: see the HiliteWindow/SetWTitle
 * ordering below, which took seven attempts to get right.
 *
 * The menu item exists because MONITOR:0 was a ONE-WAY DOOR for anybody without
 * the control port (found 2026-08-05, by the operator, the hard way). HideWindow
 * hides the WINDOW, not the application, so bringing the daemon forward from the
 * Application menu brought nothing back — and a hidden console is indistinguishable
 * from a dead daemon. Now: Application menu -> AppleBridge -> Edit -> Console.
 *
 * It toggles in BOTH directions on purpose. Hiding by hand is a real need — the
 * console covers the desktop while somebody drives another program or takes a
 * screenshot — and a user who can only hide via a socket is as stuck as one who
 * can only show. */
static void SetMonitorVisible(Boolean show)
{
    if (show) {
        if (gStatusWindow == NULL) {
            OpenMonitor();                 /* was closed outright: build a new one */
        } else {
            ShowWindow(gStatusWindow);
            SelectWindow(gStatusWindow);
            /* ShowHide brings the window back but leaves its title bar
             * unpainted, so it returns blank. Two calls finish the job, in this
             * order: HiliteWindow paints the bar — with false, because a
             * background application's window is legitimately INACTIVE and
             * painting the active state left a hybrid the Window Manager never
             * completed (stripes but no text) — and SetWTitle then fills in the
             * title, which must come second or the hilite overpaints it.
             *
             * Do NOT repaint by moving the window instead: MoveWindow takes the
             * STRUCTURE origin while the port gives the CONTENT origin, so a
             * "move it back where it already is" nudge walks the window UP by a
             * title-bar height each time until the bar vanishes under the menu
             * bar. That was the actual cause of the disappearing title bar
             * (diagnosed 2026-07-25), not a missing frame. */
            HiliteWindow(gStatusWindow, false);
            SetWTitle(gStatusWindow, "\pAppleBridge - Verbose");
            SetPort(gStatusWindow);
            InvalRect(&gStatusWindow->portRect);
            gLogDirty = gLogFull = true;
            gTickCounter = 0;              /* force the next ShowAlive to redraw */
        }
    } else {
        if (gStatusWindow != NULL) HideWindow(gStatusWindow);
    }
    if (gViewMenu != NULL) CheckItem(gViewMenu, CONSOLE_ITEM, MonitorVisible());
}


/* Is the Verbose window on screen right now? Asked of the window, not of a flag
 * we keep beside it — a flag is a second copy of the truth and this file has
 * spent a day on what those cost. */
static Boolean MonitorVisible(void)
{
    return (Boolean)(gStatusWindow != NULL
                     && ((WindowPeek)gStatusWindow)->visible);
}


/*
 * MONITOR:0|1 — hide or show the Verbose console over the bridge.
 *
 * The window covers the desktop, which is exactly wrong while the guest's GUI
 * is being driven: clicking a disk icon or pulling a menu means aiming around
 * it first. Its close box already exists, but a human closing a window is no
 * help to an automated sequence.
 *
 * Hiding uses HideWindow rather than the close box's DisposeWindow: the log ring
 * and the scroll position survive, so showing it again continues the same
 * session instead of starting an empty one. If the window was closed outright
 * (or never opened), MONITOR:1 opens a fresh one.
 */
Boolean MonitorVerb(ABConn *conn, char *request, long requestLen)
{
    short         i = (short)strlen(PROTO_MONITOR);
    Boolean       show = true;
    CommandResult res;
    Handle        h;
    const char   *state;
    short         len, k;

    res.exitCode = -1;
    res.outData  = NULL;
    res.outLen   = 0;
    res.errData[0] = '\0';

    if (i < requestLen && request[i] == ':') i++;
    if (i < requestLen && (request[i] == '0' || request[i] == 'h' || request[i] == 'H'))
        show = false;

    SetMonitorVisible(show);
    state = show ? ((gStatusWindow != NULL) ? "shown" : "could not open")
                 : "hidden";


    len = (short)strlen(state);
    h = NewHandle(len + 1);
    if (h != NULL) {
        HLock(h);
        for (k = 0; k < len; k++) (*h)[k] = state[k];
        (*h)[len] = '\r';
        HUnlock(h);
    }
    res.exitCode = 0;
    res.outData  = h;
    res.outLen   = (h != NULL) ? (len + 1) : 0;
    SendCommandResult(conn, &res);
    if (h != NULL) DisposeHandle(h);
    return true;
}


/* ---- MACUITREE helpers: append to a growable Handle, always-valid ASCII JSON.
 * PtrAndHand grows the handle and copies, so the tree size is bounded only by
 * heap (dialogs are tiny). sprintf-free, like the rest of the daemon. */
static char gJHex[] = "0123456789abcdef";
static DialogPtr gTestDlg = NULL;   /* DLGTEST: an in-process DITL dialog to
                                     * validate the mac_ui_tree/DLGTREE walk. */
/* DLGSELFMODAL filter: dismiss on the FIRST pass — even a null event — so a modal
 * driven from the background daemon returns without ever waiting for an event and
 * therefore cannot spin (see the SFGetFile note below on background modals). The
 * dlgpatch head runs at trap ENTRY, before this loop, so generation still bumps. */
static pascal Boolean DlgSelfFilter(DialogPtr dp, EventRecord *ev, short *item)
{
#pragma unused(dp, ev)
    *item = 1;      /* pretend item 1 (OK) hit */
    return true;    /* true => ModalDialog returns immediately with *item */
}
static void JPut(Handle h, const char *s, long n)
{
    (void)PtrAndHand((Ptr)s, h, n);
}
static void JStr(Handle h, const char *s)
{
    JPut(h, s, (long)strlen(s));
}
static void JNum(Handle h, long v)
{
    char t[16];
    char *e = StatDec(t, v);
    JPut(h, t, (long)(e - t));
}
/* Append a Pascal string as a JSON string BODY (caller writes the quotes),
 * escaping " \ and any byte <0x20 or >=0x7F as \u00XX so the JSON stays valid
 * ASCII no matter what MacRoman the label holds. */
static void JPStr(Handle h, const unsigned char *ps)
{
    short i, len;
    unsigned char c;
    char esc[8];
    len = ps[0];
    for (i = 1; i <= len; i++) {
        c = ps[i];
        if (c == '"' || c == '\\') { esc[0] = '\\'; esc[1] = (char)c; JPut(h, esc, 2); }
        else if (c >= 0x20 && c < 0x7F) { esc[0] = (char)c; JPut(h, esc, 1); }
        else {
            esc[0] = '\\'; esc[1] = 'u'; esc[2] = '0'; esc[3] = '0';
            esc[4] = gJHex[(c >> 4) & 0x0F]; esc[5] = gJHex[c & 0x0F];
            JPut(h, esc, 6);
        }
    }
}

/* dlgpatch shared-block offsets — must match dlgpatch.a and dlgwalk.c. */
#define oDP_Real     6
#define oDP_Armed    10
#define oDP_OneShot  12
#define oDP_Up       14
#define oDP_Gen      16
#define oDP_Cnt      18
#define oDP_Trunc    20
#define oDP_Rect     22
#define oDP_Recs     30
#define DP_RECSIZE   48

/* Find the dlgpatch block by scanning the system heap for word0=$6000 (BRA.W)
 * and word@+4=$4450 ('DP') — the ModalDialog trap is contended, so like the
 * MenuSelect patch we locate our block by signature, not NGetTrapAddress.
 * (Clone of FindMSPatch.) */
/* Return the INSTALLED + ACTIVE dlgpatch block, or NULL. A trap patch has two
 * separate facts — the code is RESIDENT, and the trap POINTS AT IT — and neither
 * check sees both. Require the CONJUNCTION (see the "Presence is not
 * installation" operating note):
 *   (1) the heap scan finds a resident 'DP' block (the pristine 'DPAT' RESOURCE
 *       is =resSysHeap,resLocked, so a bare signature scan matches it too);
 *   (2) the _ModalDialog trap vector equals that block's entry (entry is at +0)
 *       — a signature-only match reports the un-hooked resource as installed;
 *   (3) its Real (+6) is non-zero AND not the block itself — an "adopted"/un-
 *       hooked copy has 0 there. (Trap-head ALONE is also wrong: ToolServer
 *       restores the trap table around every tool run, so the head reads absent
 *       over an intact patch — which is why the scan stays part of the test.) */
static Ptr FindDlgPatch(void)
{
    unsigned char *p    = (unsigned char *)(*(unsigned long *)0x02A6L); /* SysZone  */
    unsigned char *end  = (unsigned char *)(*(unsigned long *)0x02AAL); /* ApplZone */
    Ptr            trap = (Ptr)NGetTrapAddress(_ModalDialog, ToolTrap);
    unsigned long  real;
    for (; p + 10 < end; p += 2) {
        if (*(unsigned short *)p == 0x6000                 /* (1) resident 'DP'    */
            && *(unsigned short *)(p + 4) == 0x4450
            && (Ptr)p == trap                              /* (2) trap points here */
            && (real = *(unsigned long *)(p + 6)) != 0L
            && real != (unsigned long)p)                   /* (3) chained, not adopted */
            return (Ptr)p;
    }
    return 0L;
}

/* ---- P4: honest dialog_up — clear it when a dialog is CLOSED/DISPOSED --------
 * dlgpatch SETS DialogUp(+oDP_Up) on _ModalDialog entry, but nothing CLEARS it,
 * so DLGTREE kept reporting a dismissed dialog as up — a stale snapshot (caught
 * 2026-08-02: DLGTREE said dialog_up:true over an empty screen). Route B (daemon-
 * side, no boot INIT, no reboot): install tiny PIC head-patches on _CloseDialog /
 * _DisposDialog in the system heap that zero DialogUp and chain to the real trap.
 * Installed idempotently on DLGARM, restored on DLGUNINSTALL.
 *
 * REACH (measured 2026-08-03, corrected): a RUNTIME trap patch is PROCESS-LOCAL
 * here — unlike the boot-installed dlgpatch, these stubs fire ONLY in the daemon's
 * OWN process. They clear DialogUp for a dialog the DAEMON itself disposes (which
 * is why DLGSELFMODAL's own-process self-test sees dialog_up drop), but NEVER for a
 * foreign app's dialog: a cross-app dialog_up stays stale until the next walk bumps
 * generation. Do NOT read "system heap" as "global" — installation site, not heap
 * location, decides reach (OPERATING_NOTES, the trap-table note). Kept only because
 * DLGSELFMODAL needs it; this is NOT a cross-app dialog_up honesty mechanism. */
#define kCloseDialogTrap   0xA982
#define kDisposDialogTrap  0xA983
#define kCDMagic           0x43445054L   /* 'CDPT' */
#define oCD_DlgBlk    4
#define oCD_RealClose 8
#define oCD_RealDisp  12
#define oCD_CloseStub 16
#define oCD_DispStub  34
#define kCD_Size      52

/* Two PIC head-patch stubs, hand-assembled and verified byte-for-byte:
 *   CloseStub (+16):  LEA CDBase(PC),A0 ; A1=[DlgBlk] ; CLR.W oDP_Up(A1) ;
 *                     A0=[RealClose] ; JMP (A0)
 *   DispStub  (+34):  identical, chaining [RealDisp]
 * DlgBlk/RealClose/RealDisp (+4/+8/+12) are filled by the daemon after the move;
 * the code is PC-relative so it survives BlockMove into the system heap. The
 * CLR.W target 14(A1) is oDP_Up in the DPAT block. */
static const unsigned char kCDTemplate[kCD_Size] = {
    0x43,0x44,0x50,0x54, 0x00,0x00,0x00,0x00, 0x00,0x00,0x00,0x00, 0x00,0x00,0x00,0x00,
    0x41,0xFA,0xFF,0xEE, 0x22,0x68,0x00,0x04, 0x42,0x69,0x00,0x0E, 0x20,0x68,0x00,0x08, 0x4E,0xD0,
    0x41,0xFA,0xFF,0xDC, 0x22,0x68,0x00,0x04, 0x42,0x69,0x00,0x0E, 0x20,0x68,0x00,0x0C, 0x4E,0xD0
};

/* The system-heap 'CDPT' stub currently head-patching _CloseDialog, or NULL —
 * read from the LIVE trap vector, so a daemon hot-swap (SWAPSELF) that lost its
 * globals still finds the resident stub. */
static Ptr FindClosePatch(void)
{
    unsigned long ct = (unsigned long)NGetTrapAddress(kCloseDialogTrap, ToolTrap);
    if (ct != 0L && *(unsigned long *)(ct - oCD_CloseStub) == kCDMagic)
        return (Ptr)(ct - oCD_CloseStub);
    return 0L;
}

/* Install (or adopt) the close/dispose honesty patch, pointed at dlgblk. */
static Ptr InstallDlgClosePatch(Ptr dlgblk)
{
    Ptr s;
    if (dlgblk == NULL) return NULL;
    s = FindClosePatch();
    if (s != NULL) {                                    /* adopt a resident stub */
        *(unsigned long *)((char *)s + oCD_DlgBlk) = (unsigned long)dlgblk;
        return s;
    }
    s = NewPtrSys((Size)kCD_Size);
    if (s == NULL) return NULL;
    BlockMove((Ptr)kCDTemplate, s, (Size)kCD_Size);
    *(unsigned long *)((char *)s + oCD_DlgBlk)    = (unsigned long)dlgblk;
    *(unsigned long *)((char *)s + oCD_RealClose) = (unsigned long)NGetTrapAddress(kCloseDialogTrap, ToolTrap);
    *(unsigned long *)((char *)s + oCD_RealDisp)  = (unsigned long)NGetTrapAddress(kDisposDialogTrap, ToolTrap);
    NSetTrapAddress((UniversalProcPtr)((char *)s + oCD_CloseStub), kCloseDialogTrap, ToolTrap);
    NSetTrapAddress((UniversalProcPtr)((char *)s + oCD_DispStub),  kDisposDialogTrap, ToolTrap);
    return s;
}

/* ---- Counter-probe: do the _GetNextEvent/_WaitNextEvent TRAPS fire while a modal
 * alert stands? -------------------------------------------------------------------
 * The question that decides the uncaptured-dialog perception (2026-08-03): the
 * Event Manager provably RUNS during a standing alert (a background daemon got time),
 * but does the alert's loop fetch events through the A970/A860 TRAPS (patchable) or
 * through a ROM-internal path (needs a jGNE filter, which sits inside the Event
 * Manager, below the trap layer)? Arm these two counters, hold an alert up, and see
 * if they climb. A970/A860 are the HOTTEST traps in the system, so each stub is a
 * PURE counter — touch only A0 (scratch) + CCR, bump one long, chain — exactly
 * dlgpatch's pass-through shape. It ships DISARMED (Armed=0 -> transparent JMP, zero
 * cost) and is armed only for a ~2s window, so a fault costs a reboot, not data.
 * Route B: a runtime system-heap block, no boot INIT. */
#define kGNETrap    0xA970          /* _GetNextEvent  */
#define kWNETrap    0xA860          /* _WaitNextEvent */
/* 'CPR2', not 'CPRB': the layout changed (PrevA5), so a NEW daemon must not adopt
 * an OLD block via FindCounterProbe and then write PrevA5 past its end. A changed
 * magic makes that impossible instead of unlikely; the stale block simply stays in
 * the chain as a disarmed pass-through. */
#define kCPMagic    0x43505232L     /* 'CPR2' */
#define oCP_Armed    4              /* word */
#define oCP_CntGNE   8              /* long */
#define oCP_CntWNE   12             /* long */
#define oCP_RealGNE  16             /* long */
#define oCP_RealWNE  20             /* long */
#define oCP_LastA5   24             /* long: CurrentA5 of the last FOREGROUND (non-self) caller */
#define oCP_SelfA5   28             /* long: the daemon's OWN CurrentA5 (set at install) */
#define oCP_OtherCnt 32             /* long: count of non-self (foreground) armed calls */
#define oCP_PrevA5   36             /* long: the PREVIOUS DISTINCT non-self A5 (see below) */
#define oCP_GNEStub  40
#define oCP_WNEStub  90
#define oCP_jReal    140            /* long: old jGNE filter (or &jRTS if there was none) */
#define oCP_jCnt     144            /* long: jGNE armed call count */
#define oCP_jStub    148            /* the jGNE-filter counter stub (0x29A hook) */
#define oCP_jRTS     206            /* a bare RTS: so the chain never JMPs to 0 */
#define kCP_Size     208
#define kCurrentA5   0x0904L        /* low-mem: Process Manager swaps it per process */
#define kJGNEFilter  0x029AL        /* low-mem: the GetNextEvent filter ProcPtr (SINGLE slot) */

/* Two PIC head-counter stubs, hand-assembled and verified byte-for-byte. Each ARMED
 * call bumps the per-trap counter, loads CurrentA5, and — only if it is NOT the daemon's
 * own A5 (SelfA5) — bumps OtherCount and records the caller. The SELF-FILTER is essential:
 * the daemon pumps GetNextEvent/WaitNextEvent so fast that an unfiltered LastA5 is almost
 * always the daemon (measured 10/10 self).
 *
 * ---- why there are TWO recorded slots (2026-08-04) --------------------------------
 * One slot was not enough, and the reason is measured: with the daemon filtered out, a
 * SECOND, FOREIGN process still polled the traps ~59x/second (A5 107480968), while the
 * foreground app's caret blink calls about 2x/second. A single LastA5 is therefore
 * overwritten by the poller almost immediately, and the foreground's call — the whole
 * question — vanished in 0 of ~130 samples.
 *
 * The recorded closure for this was "a second self-filter: skip that process's A5 too".
 * It cannot be built as stated: the poller was first attributed to the health watchdog
 * and that attribution was REFUTED in source (watchdog.c sleeps ~60 ticks => ~1 call/s,
 * not 59), so it has no name — and its A5 is a heap address that no reboot preserves,
 * so there is no constant to compile in either.
 *
 * What is built instead needs no identity at all: a repeat of the A5 already in LastA5
 * does NOT shift. A process polling at any rate therefore occupies exactly ONE slot,
 * and the foreground's rare call parks in the other and STAYS there until a THIRD
 * distinct A5 appears. Reading LastA5 *or* PrevA5 answers "did the foreground enter this
 * trap during the window?" without knowing who the noisy neighbour is — and it names the
 * neighbour as a side effect, which is what the identification still owes.
 *
 * Per counter stub:
 *   LEA Base(PC),A0 ; TST.W Armed(A0) ; BEQ.S p ; ADDQ.L #1,Cnt(A0) ;
 *   MOVE.L ($0904).W,D0 ; CMP.L SelfA5(A0),D0 ; BEQ.S p ; ADDQ.L #1,OtherCount(A0) ;
 *   CMP.L LastA5(A0),D0 ; BEQ.S p ; MOVE.L LastA5(A0),PrevA5(A0) ; MOVE.L D0,LastA5(A0) ;
 *   p: MOVE.L Real(A0),A0 ; JMP (A0)
 * Still straight-line — no loop in the system's hottest trap — and still only D0 + A0
 * (both scratch) + CCR. Generated and label-resolved rather than typed, then verified by
 * an INDEPENDENT disassembler (capstone), because hand-computed PC-relative displacements
 * are what crashed the earlier spike. */
static const unsigned char kCPTemplate[kCP_Size] = {
    'C','P','R','2', 0x00,0x00, 0x00,0x00, 0x00,0x00,0x00,0x00,    /* magic,armed,pad,cntGNE */
    0x00,0x00,0x00,0x00, 0x00,0x00,0x00,0x00, 0x00,0x00,0x00,0x00, /* cntWNE,realGNE,realWNE */
    0x00,0x00,0x00,0x00, 0x00,0x00,0x00,0x00, 0x00,0x00,0x00,0x00, /* LastA5,SelfA5,OtherCount */
    0x00,0x00,0x00,0x00,                                           /* +36 PrevA5 */
    /* +40 GNEStub */
    0x41,0xFA,0xFF,0xD6, 0x4A,0x68,0x00,0x04, 0x67,0x22, 0x52,0xA8,0x00,0x08,
    0x20,0x38,0x09,0x04, 0xB0,0xA8,0x00,0x1C, 0x67,0x14, 0x52,0xA8,0x00,0x20,
    0xB0,0xA8,0x00,0x18, 0x67,0x0A, 0x21,0x68,0x00,0x18,0x00,0x24, 0x21,0x40,0x00,0x18,
    0x20,0x68,0x00,0x10, 0x4E,0xD0,
    /* +90 WNEStub */
    0x41,0xFA,0xFF,0xA4, 0x4A,0x68,0x00,0x04, 0x67,0x22, 0x52,0xA8,0x00,0x0C,
    0x20,0x38,0x09,0x04, 0xB0,0xA8,0x00,0x1C, 0x67,0x14, 0x52,0xA8,0x00,0x20,
    0xB0,0xA8,0x00,0x18, 0x67,0x0A, 0x21,0x68,0x00,0x18,0x00,0x24, 0x21,0x40,0x00,0x18,
    0x20,0x68,0x00,0x14, 0x4E,0xD0,
    /* +140 jReal, +144 jCnt */
    0x00,0x00,0x00,0x00, 0x00,0x00,0x00,0x00,
    /* +148 jGNE-filter counter stub. Preserves A1/D0 (the Event Manager's event ptr +
     * result). Saves D1-D2 in the ARMED branch only (the jGNE caller's scratch is an
     * assumption, not a guarantee — this is what crashed the earlier spike). Disarmed =
     * LEA/TST/BEQ/MOVE/JMP, A0-only, the system's hottest path kept minimal. Chains via
     * jReal, which is never 0 (install points it at jRTS when 0x29A had no old filter):
     *   LEA jBase(PC),A0 ; TST.W Armed(A0) ; BEQ.S .chain ;
     *   MOVEM.L D1-D2,-(SP) ; ADDQ.L #1,jCnt(A0) ; MOVE.L ($0904).W,D1 ;
     *   CMP.L SelfA5(A0),D1 ; BEQ.S .norec ; ADDQ.L #1,OtherCount(A0) ;
     *   CMP.L LastA5(A0),D1 ; BEQ.S .norec ; MOVE.L LastA5(A0),PrevA5(A0) ;
     *   MOVE.L D1,LastA5(A0) ;
     *   .norec: MOVEM.L (SP)+,D1-D2 ; .chain: MOVE.L jReal(A0),A0 ; JMP (A0) */
    0x41,0xFA,0xFF,0x6A, 0x4A,0x68,0x00,0x04, 0x67,0x2A, 0x48,0xE7,0x60,0x00,
    0x52,0xA8,0x00,0x90, 0x22,0x38,0x09,0x04, 0xB2,0xA8,0x00,0x1C, 0x67,0x14,
    0x52,0xA8,0x00,0x20, 0xB2,0xA8,0x00,0x18, 0x67,0x0A, 0x21,0x68,0x00,0x18,0x00,0x24,
    0x21,0x41,0x00,0x18, 0x4C,0xDF,0x00,0x06, 0x20,0x68,0x00,0x8C,
    0x4E,0xD0,
    /* +206 jRTS */
    0x4E,0x75
};

static Ptr FindCounterProbe(void)
{
    unsigned long gt = (unsigned long)NGetTrapAddress(kGNETrap, ToolTrap);
    if (gt != 0L && *(unsigned long *)(gt - oCP_GNEStub) == kCPMagic)
        return (Ptr)(gt - oCP_GNEStub);
    return 0L;
}

static Ptr InstallCounterProbe(void)
{
    Ptr s = FindCounterProbe();
    if (s != NULL) return s;                        /* idempotent / adopt across swap */
    s = NewPtrSys((Size)kCP_Size);
    if (s == NULL) return NULL;
    BlockMove((Ptr)kCPTemplate, s, (Size)kCP_Size);
    *(short *)((char *)s + oCP_Armed) = 0;          /* DISARMED by default */
    *(unsigned long *)((char *)s + oCP_RealGNE) = (unsigned long)NGetTrapAddress(kGNETrap, ToolTrap);
    *(unsigned long *)((char *)s + oCP_RealWNE) = (unsigned long)NGetTrapAddress(kWNETrap, ToolTrap);
    *(unsigned long *)((char *)s + oCP_SelfA5)  = *(unsigned long *)kCurrentA5;  /* the daemon's own A5 */
    *(long *)((char *)s + oCP_OtherCnt) = 0L;
    *(long *)((char *)s + oCP_PrevA5)   = 0L;   /* 0 = nothing recorded; no A5 is ever 0 */
    NSetTrapAddress((UniversalProcPtr)((char *)s + oCP_GNEStub), kGNETrap, ToolTrap);
    NSetTrapAddress((UniversalProcPtr)((char *)s + oCP_WNEStub), kWNETrap, ToolTrap);
    return s;
}

/* ---- jgnepatch: runtime jGNE ($029A) one-shot walk-on-request ---------------------
 * A SECOND trigger for the SAME DlgWalk as dlgpatch -- a BYTE-IDENTICAL copy: the
 * jgnepatch resource is linked from the very same dlgwalk.c.o. Fired from the jGNE
 * filter ($029A), which the Event Manager JSRs from inside every event fetch, so while
 * a modal STANDS the foreground app's own ModalDialog loop pumps it and this stub runs
 * in THAT app's context -- FrontWindow/the DITL valid. It captures the one case
 * _ModalDialog cannot: an ALREADY-STANDING dialog (that trap is entered once per dialog,
 * before anything can be armed). Writes dlgpatch's DP block (jDPBlock = FindDlgPatch());
 * DLGTREE reads that one block. Cross-trigger safety is a DAEMON PROTOCOL RULE -- DLGWALK
 * and DLGARM are mutually exclusive -- NOT a shared 68k flag (the 2026-08-03 owner review
 * retracted the flag when it turned out to cost a dlgpatch rebuild + reboot). Runtime only
 * (SWAPSELF, no reboot); a reboot clears $029A and the sysheap block. NOTE: dialogKind
 * means "a dialog window", not "a MODAL dialog" -- a modeless foreground dialog would also
 * be walked; no cheap modality test exists (documented, not a bug). */
#define kJGMagic      0x4A47L
#define oJG_Magic     4
#define oJG_jReal     6                /* long: old $029A filter (0 -> the stub RTSs) */
#define oJG_jArmed    10               /* word: daemon-owned gate; template ships DISARMED */
#define oJG_jOneShot  12               /* word */
#define oJG_jBusy     14               /* word: LOCAL re-entrancy guard */
#define oJG_jTries    16               /* word: armed-fire count (bounded arm) */
#define oJG_jMaxTries 18               /* word: self-disarm backstop */
#define oJG_jTargetA5 20               /* long: the process whose dialog to walk */
#define oJG_jDPBlock  24               /* long: = FindDlgPatch(); DlgWalk writes here */
#define kJG_Size      2414
#define kJG_DefTries  10000            /* ~60s at ~150 fires/s: a backstop; the client
                                        * disarms on a short timeout well before this */

static const unsigned char kJGTemplate[kJG_Size] = {
/* +   0 */ 0x60, 0x00, 0x00, 0x1A, 0x4A, 0x47, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
/* +  12 */ 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00,
/* +  24 */ 0x00, 0x00, 0x00, 0x00, 0x41, 0xFA, 0xFF, 0xE2, 0x4A, 0x68, 0x00, 0x0A,
/* +  36 */ 0x67, 0x68, 0x48, 0xE7, 0xFF, 0xFE, 0x41, 0xFA, 0xFF, 0xD4, 0x20, 0x38,
/* +  48 */ 0x09, 0x04, 0xB0, 0xA8, 0x00, 0x14, 0x66, 0x4E, 0x4A, 0x68, 0x00, 0x0E,
/* +  60 */ 0x66, 0x48, 0x52, 0x68, 0x00, 0x10, 0x30, 0x28, 0x00, 0x10, 0xB0, 0x68,
/* +  72 */ 0x00, 0x12, 0x63, 0x06, 0x42, 0x68, 0x00, 0x0A, 0x60, 0x34, 0x31, 0x7C,
/* +  84 */ 0x00, 0x01, 0x00, 0x0E, 0x2F, 0x28, 0x00, 0x18, 0x61, 0x00, 0x08, 0xD6,
/* +  96 */ 0x58, 0x8F, 0x41, 0xFA, 0xFF, 0x9C, 0x22, 0x68, 0x00, 0x18, 0x4A, 0x69,
/* + 108 */ 0x00, 0x0E, 0x67, 0x0E, 0x52, 0x69, 0x00, 0x10, 0x4A, 0x68, 0x00, 0x0C,
/* + 120 */ 0x67, 0x04, 0x42, 0x68, 0x00, 0x0A, 0x41, 0xFA, 0xFF, 0x80, 0x42, 0x68,
/* + 132 */ 0x00, 0x0E, 0x4C, 0xDF, 0x7F, 0xFF, 0x41, 0xFA, 0xFF, 0x74, 0x4A, 0xA8,
/* + 144 */ 0x00, 0x06, 0x67, 0x06, 0x20, 0x68, 0x00, 0x06, 0x4E, 0xD0, 0x4E, 0x75,
/* + 156 */ 0x4E, 0x56, 0xFE, 0xC0, 0x48, 0xE7, 0x1F, 0x38, 0x26, 0x6E, 0x00, 0x08,
/* + 168 */ 0x24, 0x4B, 0x42, 0x6A, 0x00, 0x12, 0x42, 0x6A, 0x00, 0x0E, 0x42, 0x6A,
/* + 180 */ 0x00, 0x14, 0x59, 0x4F, 0xA9, 0x24, 0x20, 0x1F, 0x28, 0x40, 0x4A, 0x80,
/* + 192 */ 0x66, 0x04, 0x4E, 0xFA, 0x02, 0x0E, 0x20, 0x0C, 0x2D, 0x40, 0xFE, 0xC0,
/* + 204 */ 0x20, 0x40, 0x30, 0x28, 0x00, 0x6C, 0x72, 0x02, 0xB0, 0x41, 0x67, 0x04,
/* + 216 */ 0x4E, 0xFA, 0x01, 0xF8, 0x20, 0x0C, 0x2D, 0x40, 0xFE, 0xC4, 0x20, 0x40,
/* + 228 */ 0x3D, 0x68, 0x00, 0xA8, 0xFF, 0xF0, 0x48, 0x6E, 0xFE, 0xC8, 0xA8, 0x74,
/* + 240 */ 0x2F, 0x2E, 0xFE, 0xC4, 0xA8, 0x73, 0x24, 0x6E, 0xFE, 0xC0, 0x4A, 0xAA,
/* + 252 */ 0x00, 0x76, 0x67, 0x1A, 0x20, 0x6A, 0x00, 0x76, 0x4A, 0x90, 0x67, 0x12,
/* + 264 */ 0x20, 0x6A, 0x00, 0x76, 0x20, 0x50, 0x54, 0x48, 0x43, 0xEE, 0xFE, 0xD4,
/* + 276 */ 0x22, 0xD8, 0x22, 0x90, 0x60, 0x0E, 0x20, 0x4C, 0x70, 0x10, 0xD1, 0xC0,
/* + 288 */ 0x43, 0xEE, 0xFE, 0xD4, 0x22, 0xD8, 0x22, 0x90, 0x24, 0x4B, 0x35, 0x6E,
/* + 300 */ 0xFE, 0xD4, 0x00, 0x16, 0x35, 0x6E, 0xFE, 0xD6, 0x00, 0x18, 0x35, 0x6E,
/* + 312 */ 0xFE, 0xD8, 0x00, 0x1A, 0x35, 0x6E, 0xFE, 0xDA, 0x00, 0x1C, 0x20, 0x6E,
/* + 324 */ 0xFE, 0xC4, 0x20, 0x28, 0x00, 0x9C, 0x2D, 0x40, 0xFF, 0xF8, 0x67, 0x12,
/* + 336 */ 0x20, 0x40, 0x4A, 0x90, 0x67, 0x0C, 0x20, 0x40, 0x20, 0x50, 0x30, 0x10,
/* + 348 */ 0x52, 0x40, 0x48, 0xC0, 0x60, 0x02, 0x70, 0x00, 0x3A, 0x00, 0x72, 0x18,
/* + 360 */ 0xB0, 0x41, 0x6F, 0x08, 0x35, 0x7C, 0x00, 0x01, 0x00, 0x14, 0x7A, 0x18,
/* + 372 */ 0x42, 0x6E, 0xFF, 0xEA, 0x20, 0x4B, 0x70, 0x1E, 0xD1, 0xC0, 0x2D, 0x48,
/* + 384 */ 0xFF, 0xF4, 0x7C, 0x01, 0x36, 0x06, 0xB6, 0x45, 0x6E, 0x00, 0x01, 0x34,
/* + 396 */ 0x2F, 0x2E, 0xFE, 0xC4, 0x3F, 0x03, 0x48, 0x6E, 0xFF, 0xE8, 0x48, 0x6E,
/* + 408 */ 0xFE, 0xE4, 0x48, 0x6E, 0xFE, 0xCC, 0xA9, 0x8D, 0x30, 0x2E, 0xFF, 0xE8,
/* + 420 */ 0x72, 0x7F, 0xC0, 0x41, 0x3E, 0x00, 0x3D, 0x6E, 0xFE, 0xCE, 0xFE, 0xDE,
/* + 432 */ 0x3D, 0x6E, 0xFE, 0xCC, 0xFE, 0xDC, 0x48, 0x6E, 0xFE, 0xDC, 0xA8, 0x70,
/* + 444 */ 0x3D, 0x6E, 0xFE, 0xD2, 0xFE, 0xE2, 0x3D, 0x6E, 0xFE, 0xD0, 0xFE, 0xE0,
/* + 456 */ 0x48, 0x6E, 0xFE, 0xE0, 0xA8, 0x70, 0x42, 0x2E, 0xFE, 0xE8, 0x0C, 0x47,
/* + 468 */ 0x00, 0x04, 0x6D, 0x18, 0x0C, 0x47, 0x00, 0x07, 0x6E, 0x12, 0x20, 0x2E,
/* + 480 */ 0xFE, 0xE4, 0x67, 0x2A, 0x2F, 0x2E, 0xFE, 0xE4, 0x48, 0x6E, 0xFE, 0xE8,
/* + 492 */ 0xA9, 0x5E, 0x60, 0x1E, 0x36, 0x07, 0x70, 0x08, 0xB6, 0x40, 0x67, 0x06,
/* + 504 */ 0x70, 0x10, 0xB6, 0x40, 0x66, 0x10, 0x20, 0x2E, 0xFE, 0xE4, 0x67, 0x0A,
/* + 516 */ 0x2F, 0x2E, 0xFE, 0xE4, 0x48, 0x6E, 0xFE, 0xE8, 0xA9, 0x90, 0x36, 0x06,
/* + 528 */ 0x24, 0x6E, 0xFF, 0xF4, 0x34, 0x83, 0x35, 0x47, 0x00, 0x02, 0x35, 0x6E,
/* + 540 */ 0xFE, 0xDC, 0x00, 0x04, 0x35, 0x6E, 0xFE, 0xDE, 0x00, 0x06, 0x35, 0x6E,
/* + 552 */ 0xFE, 0xE0, 0x00, 0x08, 0x35, 0x6E, 0xFE, 0xE2, 0x00, 0x0A, 0x30, 0x2E,
/* + 564 */ 0xFF, 0xE8, 0x48, 0xC0, 0x02, 0x80, 0x00, 0x00, 0x00, 0x80, 0x67, 0x04,
/* + 576 */ 0x70, 0x00, 0x60, 0x02, 0x70, 0x01, 0xB6, 0x6E, 0xFF, 0xF0, 0x66, 0x04,
/* + 588 */ 0x72, 0x02, 0x60, 0x02, 0x72, 0x00, 0x80, 0x41, 0x35, 0x40, 0x00, 0x0C,
/* + 600 */ 0x70, 0x00, 0x10, 0x2E, 0xFE, 0xE8, 0x3D, 0x40, 0xFF, 0xEE, 0x72, 0x1F,
/* + 612 */ 0xB0, 0x41, 0x6F, 0x06, 0x3D, 0x7C, 0x00, 0x1F, 0xFF, 0xEE, 0x20, 0x6E,
/* + 624 */ 0xFF, 0xF4, 0x31, 0x6E, 0xFF, 0xEE, 0x00, 0x0E, 0x42, 0x6E, 0xFF, 0xEC,
/* + 636 */ 0x36, 0x2E, 0xFF, 0xEC, 0xB6, 0x6E, 0xFF, 0xEE, 0x6C, 0x28, 0x38, 0x03,
/* + 648 */ 0x48, 0xC4, 0x2D, 0x44, 0xFF, 0xFC, 0x52, 0x84, 0x41, 0xEE, 0xFE, 0xE8,
/* + 660 */ 0x10, 0x30, 0x48, 0x00, 0x22, 0x2E, 0xFF, 0xFC, 0x74, 0x10, 0xD2, 0x82,
/* + 672 */ 0x20, 0x41, 0xD1, 0xEE, 0xFF, 0xF4, 0x10, 0x80, 0x52, 0x6E, 0xFF, 0xEC,
/* + 684 */ 0x60, 0xCE, 0x70, 0x30, 0xD1, 0xAE, 0xFF, 0xF4, 0x52, 0x6E, 0xFF, 0xEA,
/* + 696 */ 0x52, 0x46, 0x60, 0x00, 0xFE, 0xC8, 0x24, 0x4B, 0x35, 0x6E, 0xFF, 0xEA,
/* + 708 */ 0x00, 0x12, 0x35, 0x7C, 0x00, 0x01, 0x00, 0x0E, 0x2F, 0x2E, 0xFE, 0xC8,
/* + 720 */ 0xA8, 0x73, 0x4C, 0xDF, 0x1C, 0xF8, 0x4E, 0x5E, 0x4E, 0x75, 0x87, 0x44,
/* + 732 */ 0x6C, 0x67, 0x57, 0x61, 0x6C, 0x6B, 0x00, 0x00, 0x4E, 0x56, 0xFF, 0xE0,
/* + 744 */ 0x48, 0xE7, 0x1F, 0x38, 0x24, 0x6E, 0x00, 0x08, 0x26, 0x6E, 0x00, 0x0C,
/* + 756 */ 0x36, 0x2E, 0x00, 0x10, 0x28, 0x6E, 0x00, 0x12, 0x20, 0x4B, 0x70, 0x0E,
/* + 768 */ 0xD1, 0xC0, 0x2D, 0x48, 0xFF, 0xE0, 0x41, 0xE8, 0x08, 0x00, 0x2D, 0x48,
/* + 780 */ 0xFF, 0xE4, 0x20, 0x6E, 0xFF, 0xE0, 0x52, 0x48, 0x22, 0x6E, 0xFF, 0xE0,
/* + 792 */ 0x70, 0x00, 0x10, 0x11, 0xD1, 0xC0, 0x2D, 0x48, 0xFF, 0xE8, 0x20, 0x4B,
/* + 804 */ 0x20, 0x28, 0x00, 0x0A, 0x28, 0x00, 0xE2, 0x80, 0x28, 0x00, 0x20, 0x4C,
/* + 816 */ 0x2D, 0x68, 0x00, 0x00, 0xFF, 0xEC, 0x20, 0x6E, 0x00, 0x16, 0x3C, 0x10,
/* + 828 */ 0x7A, 0x00, 0x20, 0x6E, 0xFF, 0xE8, 0xB1, 0xEE, 0xFF, 0xE4, 0x64, 0x00,
/* + 840 */ 0x01, 0x4C, 0x4A, 0x10, 0x67, 0x00, 0x01, 0x46, 0x0C, 0x45, 0x00, 0x40,
/* + 852 */ 0x6C, 0x00, 0x01, 0x3E, 0x70, 0x00, 0x10, 0x10, 0x3E, 0x00, 0x42, 0x6E,
/* + 864 */ 0xFF, 0xF4, 0x42, 0x6E, 0xFF, 0xF6, 0x52, 0x48, 0x32, 0x00, 0x48, 0xC1,
/* + 876 */ 0xD1, 0xC1, 0x58, 0x48, 0xB1, 0xEE, 0xFF, 0xE4, 0x63, 0x0C, 0x20, 0x4A,
/* + 888 */ 0x31, 0x7C, 0x00, 0x01, 0x00, 0x14, 0x60, 0x00, 0x01, 0x14, 0x0C, 0x46,
/* + 900 */ 0x00, 0x80, 0x6D, 0x0C, 0x20, 0x4A, 0x31, 0x7C, 0x00, 0x01, 0x00, 0x14,
/* + 912 */ 0x60, 0x00, 0x01, 0x02, 0x52, 0x45, 0x30, 0x07, 0x3D, 0x40, 0xFF, 0xF0,
/* + 924 */ 0x72, 0x18, 0xB0, 0x41, 0x6F, 0x0C, 0x3D, 0x7C, 0x00, 0x18, 0xFF, 0xF0,
/* + 936 */ 0x00, 0x6E, 0x00, 0x04, 0xFF, 0xF4, 0x0C, 0x45, 0x00, 0x1F, 0x6E, 0x10,
/* + 948 */ 0x30, 0x04, 0x72, 0x01, 0xC0, 0x41, 0x67, 0x0E, 0x00, 0x6E, 0x00, 0x01,
/* + 960 */ 0xFF, 0xF4, 0x60, 0x06, 0x00, 0x6E, 0x00, 0x10, 0xFF, 0xF4, 0x0C, 0x47,
/* + 972 */ 0x00, 0x01, 0x66, 0x14, 0x20, 0x6E, 0xFF, 0xE8, 0x10, 0x28, 0x00, 0x01,
/* + 984 */ 0x72, 0x2D, 0xB0, 0x01, 0x66, 0x06, 0x00, 0x6E, 0x00, 0x02, 0xFF, 0xF4,
/* + 996 */ 0x32, 0x07, 0x48, 0xC1, 0x2D, 0x41, 0xFF, 0xF8, 0x54, 0x81, 0x20, 0x41,
/* +1008 */ 0xD1, 0xEE, 0xFF, 0xE8, 0x10, 0x10, 0x72, 0x1B, 0xB0, 0x01, 0x66, 0x24,
/* +1020 */ 0x20, 0x2E, 0xFF, 0xF8, 0x56, 0x80, 0x20, 0x40, 0xD1, 0xEE, 0xFF, 0xE8,
/* +1032 */ 0x70, 0x00, 0x10, 0x10, 0x3D, 0x40, 0xFF, 0xF6, 0x4A, 0x40, 0x6F, 0x08,
/* +1044 */ 0x00, 0x6E, 0x00, 0x20, 0xFF, 0xF4, 0x60, 0x04, 0x42, 0x6E, 0xFF, 0xF6,
/* +1056 */ 0x20, 0x6E, 0xFF, 0xEC, 0x30, 0x83, 0x31, 0x45, 0x00, 0x02, 0x31, 0x6E,
/* +1068 */ 0xFF, 0xF4, 0x00, 0x04, 0x31, 0x6E, 0xFF, 0xF0, 0x00, 0x06, 0x42, 0x6E,
/* +1080 */ 0xFF, 0xF2, 0x32, 0x2E, 0xFF, 0xF2, 0xB2, 0x6E, 0xFF, 0xF0, 0x6C, 0x26,
/* +1092 */ 0x34, 0x01, 0x48, 0xC2, 0x2D, 0x42, 0xFF, 0xFC, 0x52, 0x82, 0x20, 0x42,
/* +1104 */ 0xD1, 0xEE, 0xFF, 0xE8, 0x10, 0x10, 0x22, 0x2E, 0xFF, 0xFC, 0x50, 0x81,
/* +1116 */ 0x20, 0x41, 0xD1, 0xEE, 0xFF, 0xEC, 0x10, 0x80, 0x52, 0x6E, 0xFF, 0xF2,
/* +1128 */ 0x60, 0xD0, 0x20, 0x6E, 0xFF, 0xEC, 0x31, 0x6E, 0xFF, 0xF6, 0x00, 0x20,
/* +1140 */ 0x42, 0x68, 0x00, 0x22, 0x70, 0x24, 0xD1, 0xAE, 0xFF, 0xEC, 0x52, 0x46,
/* +1152 */ 0x20, 0x04, 0xE2, 0x80, 0x28, 0x00, 0x30, 0x07, 0x48, 0xC0, 0x5A, 0x80,
/* +1164 */ 0xD1, 0xAE, 0xFF, 0xE8, 0x60, 0x00, 0xFE, 0xAC, 0x0C, 0x45, 0x00, 0x40,
/* +1176 */ 0x6D, 0x08, 0x20, 0x4A, 0x31, 0x7C, 0x00, 0x01, 0x00, 0x14, 0x20, 0x4C,
/* +1188 */ 0x20, 0xAE, 0xFF, 0xEC, 0x20, 0x6E, 0x00, 0x16, 0x30, 0x86, 0x30, 0x05,
/* +1200 */ 0x4C, 0xDF, 0x1C, 0xF8, 0x4E, 0x5E, 0x4E, 0x75, 0x89, 0x57, 0x61, 0x6C,
/* +1212 */ 0x6B, 0x49, 0x74, 0x65, 0x6D, 0x73, 0x00, 0x00, 0x4E, 0x56, 0xFF, 0xF8,
/* +1224 */ 0x48, 0xE7, 0x1F, 0x30, 0x22, 0x6E, 0x00, 0x08, 0x34, 0x2E, 0x00, 0x0C,
/* +1236 */ 0x36, 0x2E, 0x00, 0x0E, 0x30, 0x02, 0x5C, 0x40, 0x38, 0x00, 0x7A, 0x00,
/* +1248 */ 0x0C, 0x45, 0x00, 0x0C, 0x6C, 0x00, 0x00, 0x9A, 0x30, 0x04, 0x48, 0xC0,
/* +1260 */ 0x20, 0x40, 0xD1, 0xC9, 0x20, 0x10, 0x2D, 0x40, 0xFF, 0xF8, 0x67, 0x1A,
/* +1272 */ 0x72, 0x01, 0xC0, 0x81, 0x66, 0x14, 0x0C, 0xAE, 0x00, 0x00, 0x10, 0x00,
/* +1284 */ 0xFF, 0xF8, 0x63, 0x0A, 0x0C, 0xAE, 0x0F, 0x00, 0x00, 0x00, 0xFF, 0xF8,
/* +1296 */ 0x65, 0x02, 0x60, 0x6C, 0x20, 0x6E, 0xFF, 0xF8, 0x20, 0x10, 0x2D, 0x40,
/* +1308 */ 0xFF, 0xFC, 0x67, 0x1A, 0x72, 0x01, 0xC0, 0x81, 0x66, 0x14, 0x0C, 0xAE,
/* +1320 */ 0x00, 0x00, 0x10, 0x00, 0xFF, 0xFC, 0x63, 0x0A, 0x0C, 0xAE, 0x0F, 0x00,
/* +1332 */ 0x00, 0x00, 0xFF, 0xFC, 0x65, 0x02, 0x60, 0x44, 0x24, 0x6E, 0xFF, 0xF8,
/* +1344 */ 0x20, 0x2E, 0xFF, 0xFC, 0x26, 0x40, 0x20, 0x40, 0x30, 0x10, 0xB0, 0x43,
/* +1356 */ 0x67, 0x02, 0x60, 0x28, 0x20, 0x4B, 0x30, 0x28, 0x00, 0x02, 0x3C, 0x00,
/* +1368 */ 0x3E, 0x28, 0x00, 0x04, 0x4A, 0x40, 0x6B, 0x06, 0x0C, 0x40, 0x08, 0x00,
/* +1380 */ 0x6F, 0x02, 0x60, 0x10, 0x32, 0x07, 0x6B, 0x06, 0x0C, 0x41, 0x08, 0x00,
/* +1392 */ 0x6F, 0x02, 0x60, 0x04, 0x20, 0x0B, 0x60, 0x0A, 0x5C, 0x44, 0x52, 0x45,
/* +1404 */ 0x60, 0x00, 0xFF, 0x62, 0x70, 0x00, 0x4C, 0xDF, 0x0C, 0xF8, 0x4E, 0x5E,
/* +1416 */ 0x4E, 0x75, 0x8C, 0x46, 0x69, 0x6E, 0x64, 0x48, 0x69, 0x65, 0x72, 0x4D,
/* +1428 */ 0x65, 0x6E, 0x75, 0x00, 0x00, 0x00, 0x4E, 0x56, 0xFF, 0xC0, 0x48, 0xE7,
/* +1440 */ 0x1F, 0x38, 0x28, 0x6E, 0x00, 0x08, 0x24, 0x4C, 0x42, 0x6A, 0x00, 0x12,
/* +1452 */ 0x42, 0x6A, 0x00, 0x16, 0x42, 0x6A, 0x00, 0x14, 0x42, 0x6A, 0x00, 0x1A,
/* +1464 */ 0x42, 0x6A, 0x00, 0x0E, 0x30, 0x7C, 0x0A, 0x1C, 0x20, 0x10, 0x2D, 0x40,
/* +1476 */ 0xFF, 0xC0, 0x67, 0x06, 0x20, 0x40, 0x4A, 0x90, 0x66, 0x04, 0x4E, 0xFA,
/* +1488 */ 0x03, 0x50, 0x20, 0x6E, 0xFF, 0xC0, 0x20, 0x10, 0x2D, 0x40, 0xFF, 0xC4,
/* +1500 */ 0x20, 0x40, 0x3A, 0x10, 0x30, 0x7C, 0x0B, 0xAA, 0x30, 0x10, 0x3C, 0x00,
/* +1512 */ 0x4A, 0x40, 0x6E, 0x02, 0x7C, 0x14, 0x24, 0x4C, 0x35, 0x46, 0x00, 0x18,
/* +1524 */ 0x7E, 0x00, 0x42, 0x6E, 0xFF, 0xC8, 0x70, 0x1E, 0xD5, 0xC0, 0x2D, 0x4A,
/* +1536 */ 0xFF, 0xD0, 0x20, 0x4C, 0x41, 0xE8, 0x04, 0x3E, 0x2D, 0x48, 0xFF, 0xD4,
/* +1548 */ 0x3D, 0x7C, 0x00, 0x06, 0xFF, 0xCA, 0x30, 0x2E, 0xFF, 0xCA, 0xB0, 0x45,
/* +1560 */ 0x6E, 0x00, 0x01, 0x5C, 0x0C, 0x47, 0x00, 0x18, 0x6D, 0x0C, 0x20, 0x4C,
/* +1572 */ 0x31, 0x7C, 0x00, 0x01, 0x00, 0x14, 0x60, 0x00, 0x01, 0x4A, 0x30, 0x2E,
/* +1584 */ 0xFF, 0xCA, 0x48, 0xC0, 0x20, 0x40, 0xD1, 0xEE, 0xFF, 0xC4, 0x20, 0x10,
/* +1596 */ 0x2D, 0x40, 0xFF, 0xDC, 0x67, 0x06, 0x20, 0x40, 0x4A, 0x90, 0x66, 0x04,
/* +1608 */ 0x60, 0x00, 0x01, 0x24, 0x20, 0x6E, 0xFF, 0xDC, 0x20, 0x10, 0x2D, 0x40,
/* +1620 */ 0xFF, 0xE0, 0x20, 0x40, 0x3D, 0x68, 0x00, 0x00, 0xFF, 0xE4, 0x3D, 0x68,
/* +1632 */ 0x00, 0x02, 0xFF, 0xE6, 0x3D, 0x68, 0x00, 0x04, 0xFF, 0xE8, 0x32, 0x2E,
/* +1644 */ 0xFF, 0xCA, 0x48, 0xC1, 0x22, 0x41, 0xD3, 0xEE, 0xFF, 0xC4, 0x3D, 0x69,
/* +1656 */ 0x00, 0x04, 0xFF, 0xEA, 0x70, 0x0E, 0xD1, 0xC0, 0x2D, 0x48, 0xFF, 0xF4,
/* +1668 */ 0x70, 0x00, 0x10, 0x10, 0x3D, 0x40, 0xFF, 0xEC, 0x72, 0x18, 0xB0, 0x41,
/* +1680 */ 0x6F, 0x06, 0x3D, 0x7C, 0x00, 0x18, 0xFF, 0xEC, 0x24, 0x6E, 0xFF, 0xD0,
/* +1692 */ 0x34, 0xAE, 0xFF, 0xE4, 0x35, 0x6E, 0xFF, 0xEA, 0x00, 0x02, 0x35, 0x6E,
/* +1704 */ 0xFF, 0xE6, 0x00, 0x04, 0x35, 0x6E, 0xFF, 0xE8, 0x00, 0x06, 0x35, 0x6E,
/* +1716 */ 0xFF, 0xC8, 0x00, 0x08, 0x35, 0x6E, 0xFF, 0xEC, 0x00, 0x0E, 0x42, 0x6E,
/* +1728 */ 0xFF, 0xEE, 0x36, 0x2E, 0xFF, 0xEE, 0xB6, 0x6E, 0xFF, 0xEC, 0x6C, 0x28,
/* +1740 */ 0x38, 0x03, 0x48, 0xC4, 0x2D, 0x44, 0xFF, 0xF8, 0x52, 0x84, 0x20, 0x44,
/* +1752 */ 0xD1, 0xEE, 0xFF, 0xF4, 0x10, 0x10, 0x22, 0x2E, 0xFF, 0xF8, 0x74, 0x10,
/* +1764 */ 0xD2, 0x82, 0x20, 0x41, 0xD1, 0xEE, 0xFF, 0xD0, 0x10, 0x80, 0x52, 0x6E,
/* +1776 */ 0xFF, 0xEE, 0x60, 0xCE, 0x24, 0x6E, 0xFF, 0xD0, 0x35, 0x7C, 0xFF, 0xFF,
/* +1788 */ 0x00, 0x28, 0x42, 0x6A, 0x00, 0x2A, 0x48, 0x6E, 0xFF, 0xC8, 0x48, 0x6E,
/* +1800 */ 0xFF, 0xD4, 0x3F, 0x07, 0x2F, 0x2E, 0xFF, 0xE0, 0x2F, 0x0C, 0x4E, 0xBA,
/* +1812 */ 0xFB, 0xD0, 0x4F, 0xEF, 0x00, 0x12, 0x3D, 0x40, 0xFF, 0xF0, 0x35, 0x40,
/* +1824 */ 0x00, 0x0A, 0x36, 0x2E, 0xFF, 0xE8, 0x4A, 0x43, 0x6F, 0x12, 0xE9, 0x40,
/* +1836 */ 0x48, 0xC0, 0x50, 0x80, 0x32, 0x03, 0x48, 0xC1, 0xB0, 0x81, 0x6D, 0x04,
/* +1848 */ 0x70, 0x01, 0x60, 0x02, 0x70, 0x00, 0x3D, 0x40, 0xFF, 0xF2, 0x20, 0x6E,
/* +1860 */ 0xFF, 0xE0, 0x22, 0x28, 0x00, 0x0A, 0x74, 0x01, 0xC2, 0x82, 0x67, 0x04,
/* +1872 */ 0x72, 0x01, 0x60, 0x02, 0x72, 0x00, 0x4A, 0x40, 0x67, 0x04, 0x70, 0x02,
/* +1884 */ 0x60, 0x02, 0x70, 0x00, 0x82, 0x40, 0x35, 0x41, 0x00, 0x0C, 0x70, 0x2C,
/* +1896 */ 0xD1, 0xAE, 0xFF, 0xD0, 0x52, 0x47, 0x5C, 0x6E, 0xFF, 0xCA, 0x60, 0x00,
/* +1908 */ 0xFE, 0x9E, 0x3D, 0x47, 0xFF, 0xCC, 0x3D, 0x6E, 0xFF, 0xC8, 0xFF, 0xCE,
/* +1920 */ 0x20, 0x4C, 0x41, 0xE8, 0x04, 0x3E, 0x2D, 0x48, 0xFF, 0xD8, 0x42, 0x6E,
/* +1932 */ 0xFF, 0xDC, 0x30, 0x2E, 0xFF, 0xDC, 0xB0, 0x6E, 0xFF, 0xCE, 0x6C, 0x00,
/* +1944 */ 0x01, 0x66, 0x24, 0x6E, 0xFF, 0xD8, 0x30, 0x2A, 0x00, 0x04, 0x3D, 0x40,
/* +1956 */ 0xFF, 0xDE, 0x32, 0x2A, 0x00, 0x20, 0x3D, 0x41, 0xFF, 0xE0, 0x34, 0x00,
/* +1968 */ 0x48, 0xC2, 0x70, 0x20, 0xC4, 0x80, 0x67, 0x04, 0x4A, 0x41, 0x6E, 0x04,
/* +1980 */ 0x60, 0x00, 0x01, 0x32, 0x0C, 0x47, 0x00, 0x18, 0x6D, 0x0C, 0x20, 0x4C,
/* +1992 */ 0x31, 0x7C, 0x00, 0x01, 0x00, 0x14, 0x60, 0x00, 0x01, 0x2E, 0x24, 0x6E,
/* +2004 */ 0xFF, 0xD8, 0x30, 0x12, 0x3D, 0x40, 0xFF, 0xE2, 0x32, 0x2A, 0x00, 0x02,
/* +2016 */ 0x3D, 0x41, 0xFF, 0xE4, 0x3F, 0x2E, 0xFF, 0xE0, 0x3F, 0x05, 0x2F, 0x2E,
/* +2028 */ 0xFF, 0xC4, 0x4E, 0xBA, 0xFC, 0xD4, 0x50, 0x4F, 0x2D, 0x40, 0xFF, 0xEC,
/* +2040 */ 0x24, 0x6E, 0xFF, 0xD0, 0x34, 0xAE, 0xFF, 0xE0, 0x42, 0x6A, 0x00, 0x02,
/* +2052 */ 0x35, 0x6E, 0xFF, 0xC8, 0x00, 0x08, 0x35, 0x6E, 0xFF, 0xE2, 0x00, 0x28,
/* +2064 */ 0x35, 0x6E, 0xFF, 0xE4, 0x00, 0x2A, 0x4A, 0x80, 0x66, 0x1C, 0x42, 0x6A,
/* +2076 */ 0x00, 0x04, 0x42, 0x6A, 0x00, 0x06, 0x35, 0x7C, 0xFF, 0xFF, 0x00, 0x0A,
/* +2088 */ 0x35, 0x7C, 0x00, 0x04, 0x00, 0x0C, 0x42, 0x6A, 0x00, 0x0E, 0x60, 0x00,
/* +2100 */ 0x00, 0xB4, 0x20, 0x6E, 0xFF, 0xEC, 0x70, 0x0E, 0xD1, 0xC0, 0x2D, 0x48,
/* +2112 */ 0xFF, 0xF0, 0x70, 0x00, 0x10, 0x10, 0x3D, 0x40, 0xFF, 0xEA, 0x72, 0x18,
/* +2124 */ 0xB0, 0x41, 0x6F, 0x06, 0x3D, 0x7C, 0x00, 0x18, 0xFF, 0xEA, 0x24, 0x6E,
/* +2136 */ 0xFF, 0xEC, 0x30, 0x2A, 0x00, 0x02, 0x26, 0x6E, 0xFF, 0xD0, 0x37, 0x40,
/* +2148 */ 0x00, 0x04, 0x37, 0x6A, 0x00, 0x04, 0x00, 0x06, 0x37, 0x6E, 0xFF, 0xEA,
/* +2160 */ 0x00, 0x0E, 0x42, 0x6E, 0xFF, 0xE8, 0x36, 0x2E, 0xFF, 0xE8, 0xB6, 0x6E,
/* +2172 */ 0xFF, 0xEA, 0x6C, 0x28, 0x38, 0x03, 0x48, 0xC4, 0x2D, 0x44, 0xFF, 0xFC,
/* +2184 */ 0x52, 0x84, 0x20, 0x44, 0xD1, 0xEE, 0xFF, 0xF0, 0x10, 0x10, 0x22, 0x2E,
/* +2196 */ 0xFF, 0xFC, 0x74, 0x10, 0xD2, 0x82, 0x20, 0x41, 0xD1, 0xEE, 0xFF, 0xD0,
/* +2208 */ 0x10, 0x80, 0x52, 0x6E, 0xFF, 0xE8, 0x60, 0xCE, 0x48, 0x6E, 0xFF, 0xC8,
/* +2220 */ 0x48, 0x6E, 0xFF, 0xD4, 0x3F, 0x07, 0x2F, 0x2E, 0xFF, 0xEC, 0x2F, 0x0C,
/* +2232 */ 0x4E, 0xBA, 0xFA, 0x2A, 0x4F, 0xEF, 0x00, 0x12, 0x3D, 0x40, 0xFF, 0xE6,
/* +2244 */ 0x24, 0x6E, 0xFF, 0xD0, 0x35, 0x40, 0x00, 0x0A, 0x20, 0x6E, 0xFF, 0xEC,
/* +2256 */ 0x20, 0x28, 0x00, 0x0A, 0x72, 0x01, 0xC0, 0x81, 0x67, 0x04, 0x70, 0x01,
/* +2268 */ 0x60, 0x02, 0x70, 0x00, 0x72, 0x04, 0x80, 0x41, 0x35, 0x40, 0x00, 0x0C,
/* +2280 */ 0x70, 0x2C, 0xD1, 0xAE, 0xFF, 0xD0, 0x52, 0x47, 0x52, 0x6E, 0xFF, 0xDC,
/* +2292 */ 0x70, 0x24, 0xD1, 0xAE, 0xFF, 0xD8, 0x60, 0x00, 0xFE, 0x92, 0x24, 0x4C,
/* +2304 */ 0x35, 0x6E, 0xFF, 0xCC, 0x00, 0x1A, 0x36, 0x07, 0x35, 0x43, 0x00, 0x12,
/* +2316 */ 0x35, 0x6E, 0xFF, 0xC8, 0x00, 0x16, 0x4A, 0x43, 0x6F, 0x04, 0x70, 0x01,
/* +2328 */ 0x60, 0x02, 0x70, 0x00, 0x35, 0x40, 0x00, 0x0E, 0x4C, 0xDF, 0x1C, 0xF8,
/* +2340 */ 0x4E, 0x5E, 0x4E, 0x75, 0x88, 0x4D, 0x65, 0x6E, 0x75, 0x57, 0x61, 0x6C,
/* +2352 */ 0x6B, 0x00, 0x00, 0x00, 0x4E, 0x56, 0x00, 0x00, 0x2F, 0x0B, 0x2F, 0x0A,
/* +2364 */ 0x26, 0x6E, 0x00, 0x08, 0x24, 0x4B, 0x30, 0x2A, 0x00, 0x04, 0x0C, 0x40,
/* +2376 */ 0x4D, 0x42, 0x66, 0x0A, 0x2F, 0x0A, 0x4E, 0xBA, 0xFC, 0x4A, 0x58, 0x4F,
/* +2388 */ 0x60, 0x08, 0x2F, 0x0B, 0x4E, 0xBA, 0xF7, 0x42, 0x58, 0x4F, 0x24, 0x5F,
/* +2400 */ 0x26, 0x5F, 0x4E, 0x5E, 0x4E, 0x75, 0x84, 0x57, 0x61, 0x6C, 0x6B, 0x00,
/* +2412 */ 0x00, 0x00,
};

/* Scan the system heap for the jgne block by signature (word0=$6000 BRA.W, word@+4='JG').
 * Unlike FindDlgPatch there is no boot resource to confuse it with -- the only 'JG' block
 * in the heap is one this daemon installed at runtime. */
/* Track the jgne block by a daemon GLOBAL, NOT a heap signature scan. The block
 * lives only within one daemon boot: a reboot clears both $029A and the sysheap,
 * and activating a swapped daemon REQUIRES a reboot -- so there is never an existing
 * block to adopt across instances (unlike boot-resident dlgpatch). A word0=$6000 +
 * word@+4='JG' scan is far too weak: BRA.W is a common opcode, and on a fresh boot it
 * matched the kJGTemplate CONSTANT itself -- which DLGWALK would then wire live with a
 * NULL jDPBlock and crash. The global resets on the daemon restart a reboot forces,
 * exactly when the block also vanishes; the magic recheck guards a stale pointer. */
static Ptr gJGBlk = 0L;

static Ptr FindJGProbe(void)
{
    if (gJGBlk != NULL
        && *(unsigned short *)((char *)gJGBlk + oJG_Magic) == (unsigned short)kJGMagic)
        return gJGBlk;
    return 0L;
}

static Ptr InstallJGProbe(void)        /* idempotent within a daemon lifetime */
{
    Ptr s = FindJGProbe();
    if (s != NULL) return s;
    s = NewPtrSys((Size)kJG_Size);
    if (s == NULL) return NULL;
    BlockMove((Ptr)kJGTemplate, s, (Size)kJG_Size);
    *(short *)((char *)s + oJG_jArmed) = 0;      /* DISARMED until wired + armed */
    gJGBlk = s;
    return s;
}

/* MENUWALK MB block — MenuWalk (in the rebuilt jGNE resource) writes here; MENUTREE
 * reads it. Unlike the DP block (a boot resource found by FindDlgPatch), the MB block
 * is daemon-allocated and tracked by a global. Magic 'MB' at +4 so the jGNE stub's
 * Walk() dispatcher routes to MenuWalk. Offsets +14/+16 ARE the stub's oDP_Up/oDP_Gen.
 * Layout MUST match menuwalk.c (test_dlgpatch_contract guards it). */
#define kMBMagic       0x4D42L
#define oMB_Magic      4
#define oMB_Up         14      /* = oDP_Up  : MenuWalk sets 1 on capture (stub reads) */
#define oMB_Gen        16      /* = oDP_Gen : stub bumps once per fresh capture */
#define oMB_MenuCount  18
#define oMB_Trunc      20
#define oMB_ItemCount  22
#define oMB_MBarH      24
#define oMB_BarCount   26     /* v2: wieviele der Menues MENUELEISTEN-Menues sind; der
                               * Rest sind Untermenues aus Durchgang 2. War Fuellbyte,
                               * deshalb rueckt kein bestehendes Offset. */
#define oMB_Menus      30
#define kMB_MENU_REC   44     /* v2: war 40, +4 fuer parentMenu/parentItem */
#define kMB_MAX_MENUS  24     /* v2: war 16 — Menueleiste plus ihre Untermenues */
#define oMB_Items      (oMB_Menus + kMB_MAX_MENUS * kMB_MENU_REC)   /* 1086 */
#define kMB_ITEM_REC   36     /* v2: war 32, +4 fuer submenuID/reserviert */
#define kMB_MAX_ITEMS  128
#define kMB_Size       (oMB_Items + kMB_MAX_ITEMS * kMB_ITEM_REC)   /* 5694 */

/* ITEM_REC flags (canonical, three-way contract with menuwalk.c + this MENUTREE
 * emitter + docs/MENUWALK_DESIGN.md): bit0 enabled (0 when bit4), bit1 separator,
 * bit2 text-truncated, bit3 RESERVED, bit4 enabled-UNKNOWN -> emit enabled:null. */
#define kMBI_Enabled   1
#define kMBI_Separator 2
#define kMBI_TextTrunc 4
#define kMBI_EnUnknown 16
/* MENU_REC flags: bit0 menu-enabled, bit1 item-points-valid (menuHeight matched). */
#define kMBM_Enabled   1
#define kMBM_PtsValid  2
#define kMBI_HasSub    32     /* v2: ITEM_REC bit5 — Eintrag oeffnet ein Untermenue */
#define kMBM_IsSub     4      /* v2: MENU_REC bit2 — dieser Satz IST ein Untermenue */

static Ptr gMBBlk = 0L;

static Ptr FindMBBlk(void)
{
    if (gMBBlk != NULL
        && *(unsigned short *)((char *)gMBBlk + oMB_Magic) == (unsigned short)kMBMagic)
        return gMBBlk;
    return 0L;
}

static Ptr InstallMBBlk(void)          /* idempotent within a daemon lifetime */
{
    Ptr  s = FindMBBlk();
    long i;
    if (s != NULL) return s;
    s = NewPtrSys((Size)kMB_Size);
    if (s == NULL) return NULL;
    for (i = 0; i < kMB_Size; i++) ((char *)s)[i] = 0;
    *(unsigned short *)((char *)s + oMB_Magic) = (unsigned short)kMBMagic;   /* 'MB' */
    gMBBlk = s;
    return s;
}

/* Legacy SCREENSHOT: stream the full raw pixmap (header + CLUT + pixels) — no
 * size cap; SendData chunks it over OTSnd, the host decodes it to PNG. A
 * partial send desyncs the wire, so it is reported as unhealthy. */
static Boolean ScreenshotVerb(ABConn *conn)
{
    ScreenshotData screenshot;
    Boolean ok = true;
    BridgeResult result;
    static const char kFail[] = "STATUS:-1\nSTDOUT:0\n\nSTDERR:17\nScreenshot failed\n\n";

    SetActivity("SCREENSHOT");          /* daemon activity -> top bar */
    result = CaptureScreenshot(&screenshot);
    if (result == kBridgeNoErr) {
        if (SendScreenshot(conn, &screenshot) != kBridgeNoErr) ok = false;
        CleanupScreenshot(&screenshot);
    } else {
        NoteErr("screenshot");
        if (ABSend(conn, kFail, strlen(kFail)) != noErr) ok = false;
    }
    gLastTX = TickCount();
    gTXCount++;
    return ok;
}

/* SCREENSHOT2:<x>:<y>:<w>:<h>:<flags>:<baseGen> — see CaptureScreenshot2 in
 * screenshot.c. Returns whether the link is still healthy (a partial send of
 * the payload desyncs the wire, like the legacy verb). */
extern char gShotTooBig[96];   /* screenshot.c: why the last capture was refused */

static Boolean Screenshot2Verb(ABConn *conn, const char *request)
{
    ScreenshotData screenshot;
    Boolean ok = true;
    short i = (short)strlen(PROTO_SCREENSHOT2);
    long  v[6];
    short k;
    BridgeResult result;
    static const char kFail[] = "STATUS:-1\nSTDOUT:0\n\nSTDERR:17\nScreenshot failed\n\n";

    for (k = 0; k < 6; k++) {
        v[k] = 0;
        while (request[i] >= '0' && request[i] <= '9') v[k] = v[k] * 10 + (request[i++] - '0');
        if (request[i] == ':') i++;
    }
    SetActivity("SCREENSHOT2");

    result = CaptureScreenshot2(&screenshot, (short)v[0], (short)v[1], (short)v[2], (short)v[3],
                                (short)v[4], v[5]);
    if (result == kBridgeNoErr) {
        if (SendScreenshot2(conn, &screenshot) != kBridgeNoErr) ok = false;
        CleanupScreenshot(&screenshot);
    } else if (gShotTooBig[0]) {
        /* Too large: say by how much, so the host can advise (0.8d65). The
         * frame is the kFail shape with the reason as STDERR. */
        char frame[160], *p = frame;
        NoteErr("screenshot2");
        p = StatStr(p, "STATUS:-1\nSTDOUT:0\n\nSTDERR:");
        p = StatDec(p, (long)strlen(gShotTooBig));
        p = StatStr(p, "\n");
        p = StatStr(p, gShotTooBig);
        p = StatStr(p, "\n\n");
        if (ABSend(conn, frame, p - frame) != noErr) ok = false;
    } else {
        NoteErr("screenshot2");
        if (ABSend(conn, kFail, strlen(kFail)) != noErr) ok = false;
    }
    gLastTX = TickCount();
    gTXCount++;
    return ok;
}

/* The desk scrap is per PROCESS LAYER: the Process Manager copies it between
 * processes only on a MAJOR SWITCH. A background daemon's PutScrap therefore
 * lands in the daemon's own layer and the front application never sees it --
 * measured 2026-08-30: after CLIPSET the daemon's GetScrap returned the text
 * while the front app read scrap size 0 (the "Clipboard holds no text" WebPeek
 * defect). So CLIPSET takes the front for an instant, writes, and hands it
 * back: the scrap travels with the switch away. SetFrontProcess is
 * asynchronous (see JSF above), so each leg is pumped and bounded (~2 s).
 *
 * READING has the same constraint the other way round (2026-11-22, System 7.0
 * guest on the odroid C2 and the real Duo 230 on 7.5, both with the Finder in
 * front): the daemon's own layer is EMPTY once its scrap has moved on to the
 * front app, and it never holds what the user copied in another application.
 * CLIPGET came back "" every time -- it only ever worked while the daemon
 * itself was front. So a read takes the front too: the front application's
 * scrap arrives with the major switch, is read, and the front goes back.
 * The two legs are separate functions so CLIPSET and CLIPGET share them; each
 * leg waits up to kPropWait ticks for the switch to land (b=1 in the CLIPSET
 * reply; 0: it did not land in time). Both pumps answer the window events
 * (ServiceWindowEvent): with them swallowed, the way back stalled -- on System
 * 7.0 it never landed, on the Duo it took 10-12 s; answered, 10-13 ticks on 7.0
 * (2026-11-22). Asking again does not help: it restarts a switch under way. */
static short gPropFront, gPropBack, gPropTicks;   /* diagnostics for the CLIPSET/CLIPGET reply */
static ProcessSerialNumber gPropPrev;             /* whom ScrapTakeFront took the front from */
static Boolean gPropOwed;                         /* true: ScrapGiveBack has a front to return */
static unsigned long gPropT0;                     /* TickCount at ScrapTakeFront */

#define kPropWait 120UL                           /* ticks (~2 s) each leg may take */

static Boolean ScrapTakeFront(void)
{
    ProcessSerialNumber selfPSN, frontPSN;
    Boolean same = false;
    OSErr e1;
    EventRecord ev;
    gPropFront = gPropBack = 0; gPropTicks = 0; gPropT0 = TickCount(); gPropOwed = false;
    if (GetCurrentProcess(&selfPSN) != noErr || GetFrontProcess(&gPropPrev) != noErr) { gPropFront = -1; return false; }
    SameProcess(&gPropPrev, &selfPSN, &same);
    if (same) { gPropFront = gPropBack = 2; return true; }   /* we ARE front: the scrap is already ours */
    gPropOwed = true;
    e1 = SetFrontProcess(&selfPSN);
    /* Bounded by TIME, not by iterations: with events pending WaitNextEvent
     * returns at once, and 120 iterations were gone in 6 ticks -- long before
     * the switch landed (System 7.0, 2026-11-22). */
    for (same = false; !same && TickCount() - gPropT0 < kPropWait; ) {
        if (WaitNextEvent(everyEvent, &ev, 1L, NULL)) ServiceWindowEvent(&ev);
        if (GetFrontProcess(&frontPSN) == noErr) SameProcess(&frontPSN, &selfPSN, &same);
    }
    gPropFront = same ? 1 : (e1 ? (short)e1 : 0);
    return same;
}

static Boolean ScrapGiveBack(void)
{
    ProcessSerialNumber frontPSN;
    Boolean gotBack = false;
    unsigned long t0;
    OSErr e2;
    EventRecord ev;
    if (!gPropOwed) { gPropTicks = (short)(TickCount() - gPropT0); return gPropFront == 2; }
    gPropOwed = false;
    e2 = SetFrontProcess(&gPropPrev);
    /* ONE request. Asking again restarts a switch that is still under way: on the
     * Duo (7.5) a re-ask every 30 ticks kept the Finder from ever landing inside
     * the wait (b=0 after 160 ticks), where a single request lands in ~30. */
    t0 = TickCount();
    while (!gotBack && TickCount() - t0 < kPropWait) {
        if (WaitNextEvent(everyEvent, &ev, 1L, NULL)) ServiceWindowEvent(&ev);
        if (GetFrontProcess(&frontPSN) == noErr) SameProcess(&frontPSN, &gPropPrev, &gotBack);
    }
    gPropBack = gotBack ? 1 : (e2 ? (short)e2 : 0);
    gPropTicks = (short)(TickCount() - gPropT0);
    return gotBack;
}

/* CLIPGET's read: the front application's scrap of type t ('TEXT', 'PICT', ...),
 * fetched by a round trip through the front (see above). Returns GetScrap's
 * result: >= 0 length, or a negative error (noTypeErr: no such type on it). */
static long ReadFrontScrap(Handle h, ResType t)
{
    long off = 0, n;
    (void)ScrapTakeFront();
    n = GetScrap(h, t, &off);
    (void)ScrapGiveBack();
    return n;
}

/* STAT, in its own function (0.8d50): the heap fields made its buffers larger,
 * and inside ProcessRequest that tipped the 68K 32 KB frame over the edge --
 * SC answered "Internal error compiling ProcessRequest" (2026-11-21). */
/* This daemon's build, "0.8d61", from its own 'vers' 1 (the short version
 * string), read once. STAT and HELLO report it so the host can tell whether a
 * newer release exists (0.8d61). Empty if the resource is missing. */
static const char *BuildVersion(void)
{
    static char v[16];
    static Boolean done = false;
    if (!done) {
        Handle h = GetResource('vers', 1);
        short  n = 0, k;
        done = true;
        if (h != NULL && *h != NULL) {
            n = (short)((unsigned char *)*h)[6];
            if (n > (short)sizeof(v) - 1) n = (short)sizeof(v) - 1;
            for (k = 0; k < n; k++) v[k] = (char)((unsigned char *)*h)[7 + k];
        }
        v[n] = '\0';
    }
    return v;
}

/* NOTIFY:<text> - tell the person at the Mac something, the System 7 way.
 *
 * The daemon is a background application, and the Notification Manager is how
 * one of those asks for attention: a diamond beside its name in the
 * application menu, the alert sound, and a small alert with the text. It does
 * not stop the event loop - the bridge keeps running while the alert is up -
 * and nmResp = -1 has the Notification Manager remove the request by itself
 * once the alert is dismissed. The host sends it when a newer release exists
 * (host/update_check.py), once per version and guest. The record and its string
 * must outlive the call, so both are static; a second NOTIFY replaces the
 * first. The text also goes to the console. */
static NMRec   gNote;
static Str255  gNoteStr;
static Boolean gNoteUp = false;

static Boolean NotifyVerb(ABConn *conn, char *request, long requestLen)
{
    CommandResult res;
    long   i = (long)strlen(PROTO_NOTIFY);
    short  n = 0;
    OSErr  err;
    char   line[LOG_W];
    const char *state;
    Handle h;
    short  len, k;

    while (i < requestLen && n < 250 && request[i] != '\r' && request[i] != '\n' && request[i] != '\0')
        gNoteStr[1 + n++] = (unsigned char)request[i++];
    gNoteStr[0] = (unsigned char)n;

    if (gNoteUp) (void)NMRemove(&gNote);   /* gone already if it was answered: harmless */
    gNote.qType    = nmType;
    gNote.nmMark   = 1;                    /* the diamond in the application menu */
    gNote.nmIcon   = NULL;
    gNote.nmSound  = (Handle)-1;           /* the system alert sound */
    gNote.nmStr    = (n > 0) ? (StringPtr)gNoteStr : NULL;
    gNote.nmResp   = (NMUPP)-1;            /* removed by the Notification Manager once seen */
    gNote.nmRefCon = 0;
    err = NMInstall(&gNote);
    gNoteUp = (err == noErr);

    for (k = 0; k < n && k < LOG_W - 1; k++) line[k] = (char)gNoteStr[1 + k];
    line[k] = '\0';
    StatusMessage(line);

    state = (err == noErr) ? "notified" : "NMInstall failed";
    len = (short)strlen(state);
    h = NewHandle(len + 1);
    if (h != NULL) {
        HLock(h);
        for (k = 0; k < len; k++) (*h)[k] = state[k];
        (*h)[len] = '\r';
        HUnlock(h);
    }
    res.exitCode = (err == noErr) ? 0 : -1;
    res.outData  = h;
    res.outLen   = (h != NULL) ? (len + 1) : 0;
    res.errData[0] = '\0';
    SendCommandResult(conn, &res);
    if (h != NULL) DisposeHandle(h);
    return true;
}

/* SETCLOCK:<seconds> - set the Mac's clock, without ToolServer (0.8d75).
 *
 * The Duo's PRAM had lost the time (2026-11-22): it said 2 January 1904, so every
 * file it wrote was dated 1904, and the only way to fix it over the bridge was a
 * copied MPW tool run through ToolServer. SetDateTime (OSUtils.h: OSErr, unsigned
 * long) writes the low-memory Time and the clock chip and checks the chip took it;
 * its range runs to 2040-02-06, past the System 7 control panels' 2019. The Mac
 * keeps LOCAL time and no time zone: the host sends its own local seconds since
 * 1904. "SETCLOCK:" without a number only reads the clock. Reply:
 * was=<secs>;now=<secs>[;err=<OSErr>]. Seconds since 1904 passed 2^31 in 1972, so
 * they are printed unsigned (StatDec's long would show 2026 as negative). */
static char *StatUDec(char *p, unsigned long v)
{
    char tmp[12];
    short n = 0;
    do { tmp[n++] = (char)('0' + (short)(v % 10)); v /= 10; } while (v != 0);
    while (n > 0) *p++ = tmp[--n];
    return p;
}

static Boolean SetClockVerb(ABConn *conn, char *request, long requestLen)
{
    CommandResult res;
    long   i = (long)strlen(PROTO_SETCLOCK);
    unsigned long secs = 0, was = 0, now = 0;
    short  digits = 0;
    OSErr  err = noErr;
    char   body[64];
    char  *b = body;
    Handle h;
    short  len, k;

    GetDateTime(&was);
    while (i < requestLen && request[i] >= '0' && request[i] <= '9' && digits < 10) {
        secs = secs * 10 + (unsigned long)(request[i] - '0');
        i++;
        digits++;
    }
    if (digits > 0) err = SetDateTime(secs);
    GetDateTime(&now);

    b = StatStr(b, "was=");  b = StatUDec(b, was);
    b = StatStr(b, ";now="); b = StatUDec(b, now);
    if (digits > 0) { b = StatStr(b, ";err="); b = StatDec(b, (long)err); }
    len = (short)(b - body);
    h = NewHandle(len + 1);
    if (h != NULL) {
        HLock(h);
        for (k = 0; k < len; k++) (*h)[k] = body[k];
        (*h)[len] = '\r';
        HUnlock(h);
    }
    if (digits > 0) {
        StatusMessage(err == noErr ? "clock set" : "clock NOT set");
        if (err != noErr) NoteErr("clock");
    }
    res.exitCode = (err == noErr) ? 0 : (long)err;
    res.outData  = h;
    res.outLen   = (h != NULL) ? (len + 1) : 0;
    res.errData[0] = '\0';
    SendCommandResult(conn, &res);
    if (h != NULL) DisposeHandle(h);
    return true;
}

static void StatVerb(ABConn *conn)
{
    char frame[576];
    char body[512];   /* counters + net= + heap= + build= + the install path (home=, up to 256) */
    char *b = body;
    char *f = frame;
    long now = TickCount();
    b = StatStr(b, "uptime=");      b = StatDec(b, (now - gStartTick) / 60);
    b = StatStr(b, ";rx=");         b = StatDec(b, gRXCount);
    b = StatStr(b, ";tx=");         b = StatDec(b, gTXCount);
    b = StatStr(b, ";err=");        b = StatDec(b, gErrCount);
    b = StatStr(b, ";lat=");        b = StatDec(b, gLastLat * 1000 / 60);   /* last RX->TX, ms */
    b = StatStr(b, ";lasterr=");    b = StatStr(b, gLastErr);               /* tag of most recent error */
    b = StatStr(b, ";toolserver="); b = StatDec(b, IsAppRunning('MPSX') ? 1 : 0);
    b = StatStr(b, ";net=");        b = StatStr(b, ABTransportName());
    b = StatStr(b, ";home=");       b = StatStr(b, gPrefs.home);   /* install folder; empty on legacy setups */
    /* Heap, in bytes (diet, 0.8d50): in use now, the most in use at once at the
     * big-buffer sites since launch, and how far the heap may grow. */
    b = StatStr(b, ";heapused=");   b = StatDec(b, HeapZoneSize() - FreeMem());
    b = StatStr(b, ";heappeak=");   b = StatDec(b, HeapPeak());
    b = StatStr(b, ";heaplimit=");  b = StatDec(b, HeapLimit());
    b = StatStr(b, ";build=");      b = StatStr(b, BuildVersion());   /* 0.8d61: for the update notice */
    *b = '\0';
    f = StatStr(f, "STATUS:0\rSTDOUT:");
    f = StatDec(f, (long)(b - body));
    *f++ = '\r';
    f = StatStr(f, body);
    f = StatStr(f, "\rSTDERR:0\r\r");
    SetActivity("STAT");
    ABSend(conn, frame, (long)(f - frame));
    gLastTX = TickCount();
    gTXCount++;
}

/* PTRPLAY:t,h,v,b;t,h,v,b;...  -- play a pointer gesture on the REAL pointer: one step per tick, move to (h,v),
 * set the button (b 0 up, 1 down), hold t ticks. A button change posts mouseDown/mouseUp. The player runs at
 * interrupt level, so it keeps going while the front app sits in MenuSelect, DragWindow, TrackControl or a
 * modal dialog -- what a synthetic CLICK cannot reach on a real Mac (no host mouse). Refused while a gesture
 * is still playing (PTRSTOP ends it). PTRSTAT reports progress; the host polls it until done. */
static void PtrVerb(ABConn *conn, const char *request)
{
    char body[220], frame[300];
    char *b = body, *f = frame;
    long codeLen = PtrTaskSize();
    short busy = 0;
    short verb = (request[3] == 'P') ? 'P' : (request[5] == 'A') ? 'S' : 'X';   /* PTRPLAY / PTRSTAT / PTRSTOP */
    SetActivity(verb == 'P' ? "PTRPLAY" : verb == 'S' ? "PTRSTAT" : "PTRSTOP");
    if (gPtrBlk == 0L && codeLen > 0 && codeLen <= 400) {
        gPtrBlk = NewPtrSysClear(kPtrSteps + kPtrMax * 8 + codeLen);
        if (gPtrBlk != 0L) {
            BlockMove(PtrTaskAddr(), gPtrBlk + kPtrSteps + kPtrMax * 8, codeLen);
            FlushInstructionCache();
        }
    }
    if (gPtrBlk == 0L) { b = StatStr(b, "ERR no system-heap block (code "); b = StatDec(b, codeLen); b = StatStr(b, ")"); goto ptr_reply; }
    /* The Vertical Retrace Manager counts vblCount down to 0 before each call and the player sets it back to 1
     * while it has steps left; seen from here (never inside the interrupt) it is 1 while playing, 0 when done. */
    busy = ((VBLTask *)gPtrBlk)->vblCount != 0;
    if (verb == 'X') {                                        /* PTRSTOP */
        VRemove((QElemPtr)gPtrBlk);
        ((VBLTask *)gPtrBlk)->vblCount = 0;
        if (PTRW(kPtrBtn)) {                                  /* never leave the button held */
            *(unsigned char *)0x0172 = 0x80;
            PostEvent(mouseUp, 0);
            PTRW(kPtrBtn) = 0;
            b = StatStr(b, "stopped, button released");
        } else b = StatStr(b, "stopped");
    } else if (verb == 'P') {                                 /* PTRPLAY */
        short n = 0, k, val[4], i = 8;
        if (busy) { b = StatStr(b, "ERR busy idx="); b = StatDec(b, PTRW(kPtrIdx)); b = StatStr(b, "/"); b = StatDec(b, PTRW(kPtrN)); goto ptr_reply; }
        while (request[i] && n < kPtrMax) {
            for (k = 0; k < 4; k++) {
                short neg = 0, any = 0;
                val[k] = 0;
                if (request[i] == '-') { neg = 1; i++; }
                while (request[i] >= '0' && request[i] <= '9') { val[k] = val[k] * 10 + (request[i++] - '0'); any = 1; }
                if (!any || (k < 3 && request[i] != ',')) { b = StatStr(b, "ERR bad step "); b = StatDec(b, n + 1); goto ptr_reply; }
                if (neg) val[k] = -val[k];
                if (k < 3) i++;
            }
            if (request[i] == ';') i++;
            else if (request[i] != 0 && request[i] != '\r' && request[i] != '\n') { b = StatStr(b, "ERR bad step "); b = StatDec(b, n + 1); goto ptr_reply; }
            PTRW(kPtrSteps + n * 8)     = val[0];
            PTRW(kPtrSteps + n * 8 + 2) = val[1];
            PTRW(kPtrSteps + n * 8 + 4) = val[2];
            PTRW(kPtrSteps + n * 8 + 6) = val[3] ? 1 : 0;
            n++;
            if (request[i] == '\r' || request[i] == '\n') break;
        }
        if (n == 0) { b = StatStr(b, "ERR no steps (PTRPLAY:t,h,v,b;...)"); goto ptr_reply; }
        if (request[i] && request[i] != '\r' && request[i] != '\n') { b = StatStr(b, "ERR more than 64 steps"); goto ptr_reply; }
        VRemove((QElemPtr)gPtrBlk);                           /* qErr if it already left the queue: harmless */
        {   /* the code lies after the LARGEST script (kPtrMax steps), so a new script never overwrites it */
            VBLTask *t = (VBLTask *)gPtrBlk;
            long total = 0;
            OSErr e;
            for (k = 0; k < n; k++) total += PTRW(kPtrSteps + k * 8) + 1;
            PTRW(kPtrN) = n; PTRW(kPtrIdx) = 0; PTRW(kPtrWait) = 0;
            PTRW(kPtrBtn) = (*(unsigned char *)0x0172 == 0) ? 1 : 0;   /* start from the button's real state */
            t->qType = vType;
            t->vblAddr = (VBLUPP)(gPtrBlk + kPtrSteps + kPtrMax * 8);
            t->vblCount = 1;
            t->vblPhase = 0;
            e = VInstall((QElemPtr)t);
            b = StatStr(b, e == noErr ? "playing steps=" : "ERR VInstall steps=");
            b = StatDec(b, n);
            b = StatStr(b, " ticks="); b = StatDec(b, total);
            if (e != noErr) { b = StatStr(b, " err="); b = StatDec(b, e); }
        }
    }
    if (verb == 'S')                                          /* PTRSTAT */
        b = StatStr(b, ((VBLTask *)gPtrBlk)->vblCount != 0 ? "state=playing" : "state=idle");
    b = StatStr(b, " idx=");  b = StatDec(b, PTRW(kPtrIdx));
    b = StatStr(b, "/");      b = StatDec(b, PTRW(kPtrN));
    b = StatStr(b, " btn=");  b = StatDec(b, PTRW(kPtrBtn));
    b = StatStr(b, " at=");   b = StatDec(b, *(short *)0x082E); b = StatStr(b, ","); b = StatDec(b, *(short *)0x082C);
    b = StatStr(b, " blk=");  b = StatHex(b, (unsigned long)gPtrBlk);
ptr_reply:
    *b = '\0';
    f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body)); *f++ = '\r';
    f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
    ABSend(conn, frame, (long)(f - frame));
    gLastTX = TickCount(); gTXCount++;
}

/* ---- the dead-man switch (HANGKILL=, 2026-12-11) ----------------------------------------------------------
 * A front application that stops the machine multitasking for HANGKILL= seconds is Force-Quit from interrupt
 * level (mac/src/hangtask.a, installed by mac/src/hangkill.c; measurements in mac/hangkill/README.md). Off by
 * default: an application that legitimately computes that long without yielding would be ended too. */
static void ApplyHangKill(short seconds)
{
    OSErr e = noErr;
    Ptr blk = HangKillApply(seconds, false, gSelfA5, &e);
    gPrefsHangSeen = seconds;
    if (seconds > 0 && blk == NULL) StatusMessage("HANGKILL: could not install the dead-man switch");
}

static void HangKillVerb(ABConn *conn, const char *request)
{
    char body[240], frame[320];
    char *b = body, *f = frame;
    Ptr blk;
    SetActivity("HANGKILL");
    if (request[8] == ':') {
        long v = 0; short k = 9;
        while (request[k] >= '0' && request[k] <= '9' && v < 100000L) v = v * 10 + (request[k++] - '0');
        (void)HangKillApply((short)(v > kHK_MaxSecs ? kHK_MaxSecs : v), false, gSelfA5, 0L);
    }
    blk = HangKillFind();
    if (blk == NULL) {
        b = StatStr(b, "state=absent prefs="); b = StatDec(b, gPrefs.hangKill);
    } else {
        short en = *(short *)(blk + kHK_Enabled);
        b = StatStr(b, en == 1 ? "state=armed" : en == 2 ? "state=observe" : "state=off");
        b = StatStr(b, " limit=");  b = StatDec(b, *(short *)(blk + kHK_Limit) / 60);
        b = StatStr(b, " prefs=");  b = StatDec(b, gPrefs.hangKill);
        b = StatStr(b, " phase=");  b = StatDec(b, *(short *)(blk + kHK_State));
        b = StatStr(b, " fires=");  b = StatDec(b, *(long *)(blk + kHK_Fires));
        b = StatStr(b, " last=");   b = StatDec(b, *(long *)(blk + kHK_FireTick));
        b = StatStr(b, " now=");    b = StatDec(b, TickCount());
        b = StatStr(b, " maxstall="); b = StatDec(b, *(short *)(blk + kHK_Max));
        b = StatStr(b, " click=");  b = StatDec(b, *(short *)(blk + kHK_ClickH));
        b = StatStr(b, ",");        b = StatDec(b, *(short *)(blk + kHK_ClickV));
        b = StatStr(b, " blk=");    b = StatHex(b, (unsigned long)blk);
    }
    *b = '\0';
    f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body)); *f++ = '\r';
    f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
    ABSend(conn, frame, (long)(f - frame));
    gLastTX = TickCount(); gTXCount++;
}

/* "AEDESC:53706c44:636f7265:67657464:145:1200" -> "AEDESC SplD core/getd 145 B",
 * in place (the result is never longer). Anything that does not parse is left
 * as it was: this is only the console's echo, never the command itself. */
static int HexNib(char c)
{
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static void NameAEHeader(char *vt)
{
    char out[48];        /* "AEDESC SplD core/getd " + up to 10 digits + " B" */
    char code[3][5];
    const char *p = vt + 7;          /* both prefixes are 7 characters */
    short f, k, o;
    long len = 0;

    for (f = 0; f < 3; f++) {
        for (k = 0; k < 4; k++) {
            int hi = HexNib(p[0]), lo = HexNib(p[1]);
            unsigned char ch;
            if (hi < 0 || lo < 0) return;
            ch = (unsigned char)(hi * 16 + lo);
            code[f][k] = (ch >= 32 && ch < 127) ? (char)ch : '.';
            p += 2;
        }
        code[f][4] = '\0';
        if (*p++ != ':') return;
    }
    while (*p >= '0' && *p <= '9') len = len * 10 + (*p++ - '0');
    o = 0;
    for (k = 0; k < 6; k++) out[o++] = vt[k];
    out[o++] = ' ';
    for (k = 0; k < 4; k++) out[o++] = code[0][k];
    out[o++] = ' ';
    for (k = 0; k < 4; k++) out[o++] = code[1][k];
    out[o++] = '/';
    for (k = 0; k < 4; k++) out[o++] = code[2][k];
    if (len > 0) {
        char *e = StatDec(StatStr(out + o, " "), len);
        e = StatStr(e, " B");
        *e = '\0';
    } else {
        out[o] = '\0';
    }
    strcpy(vt, out);
}

/* KEYSTAT verb, out of ProcessRequest (0.8d73): adding four fields inline made SC 8.9
 * fail with "Internal error compiling ProcessRequest" - and still leave a main.c.o, which
 * then crashed BasiliskII inside ILink (SIGSEGV, three times, 2026-12-09). New verbs go
 * into functions of their own. */
static void KeyStatVerb(ABConn *conn)
{
    short kd = 0, ku = 0, kde = 0, kue = 0, mask = 0;
    long  ticks = 0, count = 0;
    char  body[260];
    char *b = body;
    KeyProbeRead(&kd, &ku, &kde, &kue, &ticks, &count, &mask);
    b = StatStr(b, "keydownTries="); b = StatDec(b, (long)kd);
    b = StatStr(b, ";keydownErr=");  b = StatDec(b, (long)kde);
    b = StatStr(b, ";keyupTries=");  b = StatDec(b, (long)ku);
    b = StatStr(b, ";keyupErr=");    b = StatDec(b, (long)kue);
    b = StatStr(b, ";ticks=");       b = StatDec(b, ticks);
    b = StatStr(b, ";keystrokes=");  b = StatDec(b, count);
    b = StatStr(b, ";sysEvtMask=");  b = StatDec(b, (long)mask);
    b = StatStr(b, ";maskPatched="); b = StatDec(b, (long)KeyProbeMaskFix());
    b = StatStr(b, ";retryBudget=48");
    {
        short qmax = 0; long qwait = 0;
        TypeQueueRead(&qmax, &qwait);           /* the last TYPE burst (0.8d73) */
        b = StatStr(b, ";queueMax=");    b = StatDec(b, (long)qmax);
        b = StatStr(b, ";queueWaitTicks="); b = StatDec(b, qwait);
    }
    *b = '\0';
    {
        /* Framed by hand, like STAT. `sprintf` here drags _doprnt and
         * fwrite out of StdCLib and the link dies with a page of undefined
         * stdio entries — which is why this file has StatStr/StatDec at
         * all. Cost of learning that: one failed link that still left a
         * plausible 33 KB APPL behind. */
        char frame[352];
        char *f = frame;
        f = StatStr(f, "STATUS:0\rSTDOUT:");
        f = StatDec(f, (long)(b - body));
        *f++ = '\r';
        f = StatStr(f, body);
        f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
    }
    gLastTX = TickCount();
    gTXCount++;
}

/* TYPE:<text> verb, out of ProcessRequest for the same reason (0.8d73).
 * TYPES:<text> (0.8d88) types the same way; only the console line differs. */
static void TypeVerb(ABConn *conn, char *request, long requestLen)
{
    char responseBuffer[RESP_SCRATCH];
    long base = (request[4] == 'S') ? (long)strlen(PROTO_TYPES) : (long)strlen(PROTO_TYPE);
    long n = 0;
    while (request[base + n] && request[base + n] != '\r' &&
           request[base + n] != '\n' && (base + n) < requestLen) n++;
    SetActivity("TYPE");
    {
        /* The return value was DISCARDED here, and the verb answered
         * "Typed" unconditionally -- so a keystroke that never reached the
         * event queue was reported as success. Third instance of one shape
         * in two days, after QUIT's "Quit OK" for a merely-delivered event
         * and append()'s ignored False: a return value that can be ignored
         * by omission, and was. */
        OSErr tErr = InjectType(request + base, n);
        if (tErr == noErr) {
            strcpy(responseBuffer, "STATUS:0\rSTDOUT:5\rTyped\rSTDERR:0\r\r");
        } else {
            char  msg[96];
            char *m = msg;
            char *r = responseBuffer;
            if (tErr == kErrQueueStuck) {
                m = StatStr(m, "event queue stayed full for 2 s: the front application reads no keys (err ");
                m = StatDec(m, (long)tErr);
                m = StatStr(m, ")");
            } else {
                m = StatStr(m, "PostEvent refused a keystroke (err ");
                m = StatDec(m, (long)tErr);
                m = StatStr(m, ") - see KEYSTAT");
            }
            *m = '\0';
            r = StatStr(r, "STATUS:-1\rSTDOUT:0\rSTDERR:");
            r = StatDec(r, (long)(m - msg));
            *r++ = '\r';
            r = StatStr(r, msg);
            r = StatStr(r, "\r\r");
            *r = '\0';
            NoteErrCode("TYPE", (long)tErr);
        }
    }
    ABSend(conn, responseBuffer, strlen(responseBuffer));
    gLastTX = TickCount();
    gTXCount++;
}

Boolean ProcessRequest(ABConn *conn, char *request, long requestLen)
{
    char responseBuffer[RESP_SCRATCH];   /* small: fixed verb/error strings only (was 64 KB on the stack) */
    char command[MAX_COMMAND_LENGTH];
    long commandLength;
    BridgeResult result;
    CommandResult cmdResult;
    OSStatus err;

    /* Capture the just-finished command's latency (its RX->TX) before this new RX
     * overwrites gLastRX, so `lat` is right even with the monitor closed. Only for
     * REAL commands: heartbeats (PING/STAT) fire every few seconds with ~0-tick
     * round-trips and would otherwise clobber the last real command's figure.
     * (gLastTX < gLastRX = a command mid-flight, so the last value holds.) */
    if (gLastWasReal && gLastTX >= gLastRX) gLastLat = gLastTX - gLastRX;

    /* Mark RX activity */
    gLastRX = TickCount();
    gRXCount++;
    gRxBytes += requestLen;
    gLastWasReal = (strncmp(request, "PING", 4) != 0 &&
                    strncmp(request, PROTO_STAT, strlen(PROTO_STAT)) != 0);
    if (gMenuLED) *gMenuLED = gLastRX;   /* flash the menu-bar LED (if installed) */
    /* The console's LED follows from ShowAlive (render-safe), not from here. */

    request[requestLen] = '\0';

    /* --- Verbose visibility: one choke point ----------------------------
     * Echo EVERY incoming verb to the console BODY, so the whole Surface-B
     * surface (input injection, AE, clipboard, file I/O, listdir, launch,
     * reboot, ...) leaves a persistent trace -- not just the ephemeral status
     * bar, which only ever shows the LAST verb. Two carve-outs:
     *   - COMMAND (MPW/ToolServer) has its own richer "> cmd" + per-line
     *     output logging further down, so skip it here (avoid a double line).
     *   - Liveness polls fire constantly: the heartbeat (PING / STAT) and the
     *     hub watchdogs' PROCLIST/Q (every 30 s per hang/c2 watch; a plain
     *     PROCLIST is somebody asking and is shown, 2026-11-24). Log them as
     *     kind 3, which the console hides unless View > Ping is ticked -- full
     *     coverage, no flood (2026-11-23: they used to be kind 1, so turning
     *     on Show details also buried the console in heartbeats). Everything else is kind 2 (bold verb),
     *     matching COMMAND's bold-input style. Logs the first request line
     *     only (the "VERB:args" header), so payloads stay out of the log. */
    if (strncmp(request, PROTO_COMMAND, strlen(PROTO_COMMAND)) != 0) {
        char  vt[LOG_W];
        short vk;
        /* AFPMOUNT's 5th field is a password. The console keeps a scrollback,
         * so a logged password outlives the call — keep zone/server/volume and
         * mask everything from the user field on. */
        short mask = (strncmp(request, PROTO_AFPMOUNT,
                              strlen(PROTO_AFPMOUNT)) == 0) ? 3 : -1;
        short colons = 0;
        /* TYPES: carries a typed secret (a password into a dialog): keep the verb, mask all of it.
         * After the declarations: SC is C89 (a statement before one is "expression expected"). */
        if (strncmp(request, PROTO_TYPES, strlen(PROTO_TYPES)) == 0) mask = 0;
        for (vk = 0; vk < LOG_W - 5 && request[vk] &&
                     request[vk] != '\r' && request[vk] != '\n'; vk++) {
            if (mask >= 0 && request[vk] == ':' && colons++ == mask) break;
            vt[vk] = request[vk];
        }
        vt[vk] = '\0';
        if (mask >= 0 && colons > mask) strcat(vt, ":***");
        /* AESEND/AEDESC carry their codes as hex ("AEDESC:53706c44:636f7265:...");
         * name them instead: "AEDESC SplD core/getd 145 B". A viewer of the console
         * (lesson 12's videos, 2026-12-08) reads the event, not its encoding. */
        if (strncmp(vt, PROTO_AESEND, strlen(PROTO_AESEND)) == 0 ||
            strncmp(vt, PROTO_AEDESC, strlen(PROTO_AEDESC)) == 0)
            NameAEHeader(vt);
        if (strncmp(request, "PING", 4) == 0 ||
            strncmp(request, PROTO_STAT, strlen(PROTO_STAT)) == 0 ||
            strncmp(request, PROTO_PROCLIST "/Q", strlen(PROTO_PROCLIST) + 2) == 0)
            AddLogLine(vt, 3);   /* liveness poll -> hidden unless View > Ping */
        else
            AddLogLine(vt, 2);   /* verb -> bold, like COMMAND's "> ..." */
    }

    /* --- Protocol v0.2: version negotiation + auth handshake -------------
     * HELLO/AUTH2 are handled first and always pass the auth gate below (as
     * does PING, the heartbeat). A v0.1 host never sends HELLO, so a v0.2
     * daemon facing an old host never sets gNeedAuth and behaves as legacy.
     * See docs/PROTOCOL_v0.2.md. */
    if (strncmp(request, PROTO_HELLO, strlen(PROTO_HELLO)) == 0) {
        char frame[256], body[160];
        char *bp = body, *fp = frame;
        long p = (long)strlen(PROTO_HELLO);
        char hostNonce[64];
        short hn = 0;

        SetActivity("HELLO");
        /* HELLO:<ver>:<hostNonceHex> — skip the version digits, take the nonce. */
        while (request[p] >= '0' && request[p] <= '9') p++;
        if (request[p] == ':') p++;
        while (request[p] && request[p] != '\r' && request[p] != '\n' && hn < 63)
            hostNonce[hn++] = request[p++];
        hostNonce[hn] = '\0';

        /* Auth engages only when the host supplied a nonce AND we hold a token
         * (the opt-in "both sides" rule); else this is a version-only HELLO. */
        gNeedAuth = (hn > 0 && gPrefs.token[0] != '\0');
        gAuthed = !gNeedAuth;
        gDaemonNonceHex[0] = '\0';

        bp = StatStr(bp, "ABVERSION:");
        bp = StatDec(bp, AB_PROTOCOL_VERSION);
        if (gNeedAuth) {
            char proof[17];
            ABMakeNonce(gDaemonNonceHex);   /* our nonce; host proves over it via AUTH2 */
            ABDigestHex((const unsigned char *)hostNonce, (long)hn,
                        gPrefs.token, (long)strlen(gPrefs.token), proof);
            bp = StatStr(bp, ";FEAT=auth;NONCE=");
            bp = StatStr(bp, gDaemonNonceHex);
            bp = StatStr(bp, ";PROOF=");
            bp = StatStr(bp, proof);
        } else {
            bp = StatStr(bp, ";FEAT=;NONCE=;PROOF=");
        }
        if (gPrefs.name[0]) {
            /* The guest's name, so the hub can refuse a guest on another guest's port (D-028).
             * Last field: a host that predates it ignores an unknown field. */
            bp = StatStr(bp, ";NAME=");
            bp = StatStr(bp, gPrefs.name);
        }
        /* The build (0.8d61), so the host can tell this daemon a newer release
         * exists. Unknown to older hosts, which ignore the field. */
        bp = StatStr(bp, ";BUILD=");
        bp = StatStr(bp, BuildVersion());
        *bp = '\0';

        fp = StatStr(fp, "STATUS:0\rSTDOUT:");
        fp = StatDec(fp, (long)(bp - body));
        *fp++ = '\r';
        fp = StatStr(fp, body);
        fp = StatStr(fp, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(fp - frame));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* AUTH2:<hostProofHex> — the host proves it knows the token over OUR nonce. */
    if (strncmp(request, PROTO_AUTH2, strlen(PROTO_AUTH2)) == 0) {
        long p = (long)strlen(PROTO_AUTH2);
        char hostProof[64], want[17];
        short hp = 0;

        SetActivity("AUTH2");
        while (request[p] && request[p] != '\r' && request[p] != '\n' && hp < 63)
            hostProof[hp++] = request[p++];
        hostProof[hp] = '\0';

        ABDigestHex((const unsigned char *)gDaemonNonceHex,
                    (long)strlen(gDaemonNonceHex),
                    gPrefs.token, (long)strlen(gPrefs.token), want);
        if (gNeedAuth && gDaemonNonceHex[0] != '\0' && strcmp(hostProof, want) == 0) {
            gAuthed = true;
            strcpy(responseBuffer, "STATUS:0\rSTDOUT:6\rAuthOK\rSTDERR:0\r\r");
        } else {
            gAuthed = false;
            strcpy(responseBuffer, "STATUS:-1\rSTDOUT:0\rSTDERR:11\rAuth failed\r\r"); NoteErr("auth");
        }
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* Auth gate: once a session needs auth, refuse every request until AUTH2
     * succeeds — except PING (heartbeat) and the handshake verbs above, which
     * have already returned. Keeps an unauthenticated peer from driving the Mac
     * or reading files while the link stays alive for the handshake to finish. */
    if (gNeedAuth && !gAuthed && strncmp(request, "PING", 4) != 0) {
        strcpy(responseBuffer, "STATUS:-1\rSTDOUT:0\rSTDERR:17\rNot authenticated\r\r"); NoteErr("noauth");
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* SCREENSHOT2 — region + PackBits + row delta (0.8d46). Tested BEFORE the
     * legacy verb: that one is a prefix match and would swallow this request
     * and answer with the whole raw screen. The body lives in its own function
     * because ProcessRequest is already at the size where SC's 68K code
     * generator gives up ("Internal error compiling ProcessRequest",
     * CGcntrl.c line 638 — measured 2026-08-30 when the block was inline). */
    if (strncmp(request, PROTO_SCREENSHOT2, strlen(PROTO_SCREENSHOT2)) == 0)
        return Screenshot2Verb(conn, request);

    /* Legacy SCREENSHOT (whole screen, raw pixels). Also out of line: its
     * ScreenshotData local (~790 bytes) sat on ProcessRequest's frame, which
     * is at the 68K 32 KB d16(A6) edge — growing that struct by 14 bytes made
     * SC fail with the internal error above until this moved (2026-08-30). */
    if (strncmp(request, PROTO_SCREENSHOT, strlen(PROTO_SCREENSHOT)) == 0)
        return ScreenshotVerb(conn);

    /* MACUITREE: dump the live window/dialog UI tree as JSON. READ-ONLY --
     * walks the Window Manager list + the front dialog's DITL through the
     * Toolbox, so every rect is ground truth (no VLM guessing at coordinates).
     * No ToolServer, no journal / MenuSelect -- safe even under a modal. */
    if (strncmp(request, PROTO_MACUITREE, strlen(PROTO_MACUITREE)) == 0) {
        Handle        jh;
        CommandResult res;
        WindowPtr     w, fw;
        WindowPeek    wp;
        Str255        title;
        Rect          gr;
        short         widx, kind;
        Boolean       isDlg;
        SetActivity("MACUITREE");

        jh = NewHandle(0);
        if (jh == NULL) {
            strcpy(responseBuffer, "STATUS:-1\rSTDOUT:0\rSTDERR:9\rno memory\r\r");
            ABSend(conn, responseBuffer, strlen(responseBuffer));
            NoteErr("macuitree");
            gLastTX = TickCount();
            return true;
        }

        JStr(jh, "{\"windows\":[");
        widx = 0;
        for (w = FrontWindow(); w != NULL;
             w = (WindowPtr)((WindowPeek)w)->nextWindow) {
            wp = (WindowPeek)w;
            if (!wp->visible) continue;
            kind  = wp->windowKind;
            isDlg = (kind == dialogKind);
            GetWTitle(w, title);
            if (wp->contRgn != NULL && *wp->contRgn != NULL)
                gr = (**(wp->contRgn)).rgnBBox;          /* already GLOBAL */
            else
                gr = w->portRect;
            if (widx > 0) JStr(jh, ",");
            JStr(jh, "{\"index\":");    JNum(jh, (long)widx);
            JStr(jh, ",\"title\":\"");  JPStr(jh, title); JStr(jh, "\"");
            JStr(jh, ",\"kind\":");     JNum(jh, (long)kind);
            JStr(jh, ",\"dialog\":");   JStr(jh, isDlg ? "true" : "false");
            JStr(jh, ",\"rect\":[");    JNum(jh, (long)gr.top);    JStr(jh, ",");
                                        JNum(jh, (long)gr.left);   JStr(jh, ",");
                                        JNum(jh, (long)gr.bottom); JStr(jh, ",");
                                        JNum(jh, (long)gr.right);  JStr(jh, "]}");
            widx++;
        }
        JStr(jh, "]");

        fw = FrontWindow();
        if (fw != NULL && ((WindowPeek)fw)->windowKind == dialogKind) {
            DialogPtr dlg = (DialogPtr)fw;
            GrafPtr   savePort;
            short     i, nItems, itype, btype;
            Handle    ih;
            Rect      ir;
            Point     tl, br, ctr;
            Str255    itx;
            Boolean   disabled;

            GetPort(&savePort);
            SetPort((GrafPtr)dlg);
            {   /* item count from the DITL handle's first word (= count-1);
                 * same technique the dlgpatch walk uses so CountDITL — and its
                 * Interface.o glue — is avoided. DLGTEST validates it here. */
                Handle itemList = ((DialogPeek)dlg)->items;
                nItems = (itemList != NULL && *itemList != NULL)
                             ? (short)(*(short *)(*itemList) + 1) : 0;
            }
            if (nItems > 200) nItems = 200;
            GetWTitle(fw, title);
            JStr(jh, ",\"front\":{\"title\":\""); JPStr(jh, title);
            JStr(jh, "\",\"items\":[");
            for (i = 1; i <= nItems; i++) {
                GetDialogItem(dlg, i, &itype, &ih, &ir);
                btype    = itype & 0x7F;
                disabled = (itype & 0x80) != 0;          /* itemDisable bit */
                tl.h = ir.left;  tl.v = ir.top;    LocalToGlobal(&tl);
                br.h = ir.right; br.v = ir.bottom; LocalToGlobal(&br);
                ctr.h = (short)((ir.left + ir.right) / 2);
                ctr.v = (short)((ir.top + ir.bottom) / 2);
                LocalToGlobal(&ctr);
                itx[0] = 0;
                if (btype >= (ctrlItem + btnCtrl) && btype <= (ctrlItem + resCtrl)) {
                    if (ih != NULL) GetControlTitle((ControlHandle)ih, itx);
                } else if (btype == statText || btype == editText) {
                    if (ih != NULL) GetDialogItemText(ih, itx);
                }
                if (i > 1) JStr(jh, ",");
                JStr(jh, "{\"index\":");   JNum(jh, (long)i);
                JStr(jh, ",\"type\":");    JNum(jh, (long)btype);
                JStr(jh, ",\"enabled\":"); JStr(jh, disabled ? "false" : "true");
                if (i == ((DialogPeek)dlg)->aDefItem) JStr(jh, ",\"default\":true");
                JStr(jh, ",\"rect\":[");   JNum(jh, (long)tl.v); JStr(jh, ",");
                                           JNum(jh, (long)tl.h); JStr(jh, ",");
                                           JNum(jh, (long)br.v); JStr(jh, ",");
                                           JNum(jh, (long)br.h); JStr(jh, "]");
                JStr(jh, ",\"center\":["); JNum(jh, (long)ctr.h); JStr(jh, ",");
                                           JNum(jh, (long)ctr.v); JStr(jh, "]");
                JStr(jh, ",\"text\":\"");  JPStr(jh, itx); JStr(jh, "\"}");
            }
            JStr(jh, "]}");
            SetPort(savePort);
        }
        JStr(jh, "}");

        res.exitCode   = 0;
        res.outData    = jh;
        res.outLen     = GetHandleSize(jh);
        res.errData[0] = '\0';
        SendCommandResult(conn, &res);
        DisposeHandle(jh);
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* DLGTEST: put up an in-process DITL modal (DLOG 5000: OK/Cancel/text) so the
     * mac_ui_tree/DLGTREE DITL walk can be validated in the daemon's OWN context
     * before the cross-app trap patch. DLGOFF disposes it. Read-only otherwise. */
    if (strncmp(request, "DLGTEST", 7) == 0) {
        const char *stx;
        short L;
        char *f = responseBuffer;
        SetActivity("DLGTEST");
        if (gTestDlg == NULL) {
            gTestDlg = GetNewDialog(5000, NULL, (WindowPtr)-1L);
            if (gTestDlg != NULL) {
                SetPort((GrafPtr)gTestDlg);
                DrawDialog(gTestDlg);
            }
        }
        stx = (gTestDlg != NULL) ? "dialog up" : "GetNewDialog(5000) failed";
        L = (short)strlen(stx);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, stx); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }
    if (strncmp(request, "DLGOFF", 6) == 0) {
        SetActivity("DLGOFF");
        if (gTestDlg != NULL) { DisposeDialog(gTestDlg); gTestDlg = NULL; }
        strcpy(responseBuffer, "STATUS:0\rSTDOUT:3\rOff\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* DLGINSTALL: adopt the boot INIT's global dlgpatch block if present, else
     * install a copy process-locally — Get1Resource('DPAT',128) from our own
     * fork, NewPtrSys+BlockMove into the system heap, chain the real
     * _ModalDialog into +oReal, and set the trap to our block. (Mirror MSINSTALL.) */
    if (strncmp(request, "DLGINSTALL", 10) == 0) {
        Ptr blk; Handle h; Size sz; unsigned long real;
        const char *msg; short L; char *f = responseBuffer;
        SetActivity("DLGINSTALL");
        blk = FindDlgPatch();
        if (blk == NULL) {
            h = Get1Resource('DPAT', 128);
            if (h != NULL) {
                HNoPurge(h);
                LoadResource(h);
                sz  = GetHandleSize(h);
                blk = NewPtrSys(sz);
                if (blk != NULL) {
                    BlockMove(*h, blk, sz);
                    if (*(unsigned short *)((char *)blk + 4) == 0x4450) {
                        real = (unsigned long)NGetTrapAddress(_ModalDialog, ToolTrap);
                        *(unsigned long *)((char *)blk + oDP_Real) = real;
                        NSetTrapAddress((UniversalProcPtr)blk, _ModalDialog, ToolTrap);
                    } else {
                        blk = NULL;
                    }
                }
            }
        }
        msg = (blk != NULL) ? "installed" : "install failed";
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* DLGTREE: read the dlgpatch block (populated by the patch in the FRONT app's
     * context) and format it as JSON — the cross-app dialog tree with exact rects. */
    if (strncmp(request, "DLGTREE", 7) == 0) {
        Ptr blk; Handle jh; CommandResult res;
        short up, gen, cnt, trunc, i;
        SetActivity("DLGTREE");
        blk = FindDlgPatch();
        jh = NewHandle(0);
        if (jh == NULL) {
            strcpy(responseBuffer, "STATUS:-1\rSTDOUT:0\rSTDERR:9\rno memory\r\r");
            ABSend(conn, responseBuffer, strlen(responseBuffer));
            NoteErr("dlgtree"); gLastTX = TickCount();
            return true;
        }
        if (blk == NULL) {
            JStr(jh, "{\"installed\":false}");
        } else {
            short *dr = (short *)((char *)blk + oDP_Rect);
            up    = *(short *)((char *)blk + oDP_Up);
            gen   = *(short *)((char *)blk + oDP_Gen);
            cnt   = *(short *)((char *)blk + oDP_Cnt);
            trunc = *(short *)((char *)blk + oDP_Trunc);
            JStr(jh, "{\"installed\":true,\"armed\":");
            JStr(jh, (*(short *)((char *)blk + oDP_Armed)) ? "true" : "false");
            JStr(jh, ",\"close_patch\":");
            JStr(jh, FindClosePatch() ? "true" : "false");
            JStr(jh, ",\"dialog_up\":");
            JStr(jh, up ? "true" : "false");
            JStr(jh, ",\"generation\":"); JNum(jh, (long)gen);
            JStr(jh, ",\"truncated\":"); JStr(jh, trunc ? "true" : "false");
            JStr(jh, ",\"rect\":["); JNum(jh, (long)dr[0]); JStr(jh, ",");
            JNum(jh, (long)dr[1]); JStr(jh, ","); JNum(jh, (long)dr[2]); JStr(jh, ",");
            JNum(jh, (long)dr[3]); JStr(jh, "],\"items\":[");
            for (i = 0; i < cnt; i++) {
                unsigned char *rc = (unsigned char *)((char *)blk + oDP_Recs) + (long)i * DP_RECSIZE;
                short *rr = (short *)(rc + 4);
                short flags = *(short *)(rc + 12);
                short tl = *(short *)(rc + 14);
                short cx = (short)((rr[1] + rr[3]) / 2);
                short cy = (short)((rr[0] + rr[2]) / 2);
                Str255 t; short k;
                if (tl > 31) tl = 31;
                t[0] = (unsigned char)tl;
                for (k = 0; k < tl; k++) t[1 + k] = rc[16 + k];
                if (i > 0) JStr(jh, ",");
                JStr(jh, "{\"index\":");   JNum(jh, (long)*(short *)(rc + 0));
                JStr(jh, ",\"type\":");    JNum(jh, (long)*(short *)(rc + 2));
                JStr(jh, ",\"enabled\":"); JStr(jh, (flags & 1) ? "true" : "false");
                if (flags & 2) JStr(jh, ",\"default\":true");
                JStr(jh, ",\"rect\":[");   JNum(jh, (long)rr[0]); JStr(jh, ",");
                JNum(jh, (long)rr[1]); JStr(jh, ","); JNum(jh, (long)rr[2]); JStr(jh, ",");
                JNum(jh, (long)rr[3]); JStr(jh, "],\"center\":["); JNum(jh, (long)cx);
                JStr(jh, ","); JNum(jh, (long)cy); JStr(jh, "]");
                JStr(jh, ",\"text\":\""); JPStr(jh, t); JStr(jh, "\"}");
            }
            JStr(jh, "]}");
        }
        res.exitCode = 0; res.outData = jh; res.outLen = GetHandleSize(jh);
        res.errData[0] = '\0';
        SendCommandResult(conn, &res);
        DisposeHandle(jh);
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* DLGUNINSTALL: restore the real _ModalDialog IF our block is still the trap
     * head (can't safely unchain from the middle). Block left resident. */
    if (strncmp(request, "DLGUNINSTALL", 12) == 0) {
        unsigned long live; char *blk; const char *msg; short L; char *f = responseBuffer;
        SetActivity("DLGUNINSTALL");
        live = (unsigned long)NGetTrapAddress(_ModalDialog, ToolTrap);
        blk = (char *)live;
        if (*(unsigned short *)(blk + 4) == 0x4450) {
            unsigned long real = *(unsigned long *)(blk + oDP_Real);
            NSetTrapAddress((UniversalProcPtr)real, _ModalDialog, ToolTrap);
            msg = "uninstalled";
        } else {
            msg = "not-head";
        }
        {   /* P4: also unhook the close/dispose honesty patch if we are its head */
            Ptr s = FindClosePatch();
            if (s != NULL) {
                unsigned long dt = (unsigned long)NGetTrapAddress(kDisposDialogTrap, ToolTrap);
                NSetTrapAddress((UniversalProcPtr)*(unsigned long *)((char *)s + oCD_RealClose),
                                kCloseDialogTrap, ToolTrap);
                if (dt == (unsigned long)((char *)s + oCD_DispStub))
                    NSetTrapAddress((UniversalProcPtr)*(unsigned long *)((char *)s + oCD_RealDisp),
                                    kDisposDialogTrap, ToolTrap);
            }
        }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* DLGSELFMODAL: the DISCRIMINATOR (notes 18:13). Call a real ModalDialog via
     * the $A991 trap IN THE DAEMON'S OWN process (where a DLGINSTALL'd, app-local
     * patch, if it works at all, IS in force). g1>g0 => the patch head FIRES when
     * the trap dispatches — the BlockMove'd code runs — so cross-app generation:0
     * is REACH (app-installed patches are process-local, Route B; needs the boot
     * INIT), NOT a firing bug. g1==g0 => a firing bug the INIT could never fix.
     * The filter dismisses on the first pass, so this can't spin in the background. */
    if (strncmp(request, "DLGSELFMODAL", 12) == 0) {
        Ptr blk; Ptr trap; DialogPtr dp; short hit = 0, g0 = -1, g1 = -1;
        int hooked; char body[192]; char *b = body; short L; char *f = responseBuffer;
        SetActivity("DLGSELFMODAL");
        blk  = FindDlgPatch();
        trap = (Ptr)NGetTrapAddress(_ModalDialog, ToolTrap);
        hooked = (blk != NULL && trap == blk) ? 1 : 0;
        if (blk != NULL) {
            g0 = *(short *)((char *)blk + oDP_Gen);
            *(short *)((char *)blk + oDP_Armed) = 1;   /* arm — else the walk is a no-op */
        }
        dp = GetNewDialog(5000, NULL, (WindowPtr)-1L);
        if (dp != NULL) {
            SetPort((GrafPtr)dp);
            ModalDialog((ModalFilterUPP)DlgSelfFilter, &hit);  /* via $A991 -> patch if hooked here */
            DisposeDialog(dp);
        }
        blk = FindDlgPatch();
        if (blk != NULL) g1 = *(short *)((char *)blk + oDP_Gen);
        b = StatStr(b, "{\"hooked\":");  b = StatStr(b, hooked ? "true" : "false");
        b = StatStr(b, ",\"dialog\":"); b = StatStr(b, dp ? "true" : "false");
        b = StatStr(b, ",\"g0\":");     b = StatDec(b, (long)g0);
        b = StatStr(b, ",\"g1\":");     b = StatDec(b, (long)g1);
        b = StatStr(b, ",\"hit\":");    b = StatDec(b, (long)hit);
        b = StatStr(b, ",\"fired\":");  b = StatStr(b, (g1 > g0) ? "true" : "false");
        b = StatStr(b, "}");
        L = (short)(b - body);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r';
        { short k; for (k = 0; k < L; k++) *f++ = body[k]; }
        f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* DLGARM / DLGDISARM: set the dlgpatch Armed word (#182 finding 4). The patch
     * is a transparent JMP to the real trap until armed — zero cost in every app's
     * modals. The daemon arms just before it expects a dialog; OneShot makes the
     * patch walk ONE modal and self-disarm. This is mspatch.a's mechanism. */
    if (strncmp(request, "DLGARM", 6) == 0) {
        Ptr blk; const char *msg; short L; char *f = responseBuffer;
        SetActivity("DLGARM");
        { Ptr jg = FindJGProbe();          /* mutual exclusion: DLGWALK holds the DP block */
          if (jg != NULL && *(short *)((char *)jg + oJG_jArmed) != 0) {
              const char *m = "walk-armed"; short l = (short)strlen(m); char *g = responseBuffer;
              g = StatStr(g, "STATUS:0\rSTDOUT:"); g = StatDec(g, (long)l);
              *g++ = '\r'; g = StatStr(g, m); g = StatStr(g, "\rSTDERR:0\r\r");
              ABSend(conn, responseBuffer, (long)(g - responseBuffer));
              gLastTX = TickCount(); gTXCount++; return true;
          } }
        blk = FindDlgPatch();
        if (blk != NULL) {
            *(short *)((char *)blk + oDP_OneShot) = 1;   /* capture one, then disarm */
            *(short *)((char *)blk + oDP_Armed)   = 1;
            InstallDlgClosePatch(blk);                   /* P4: keep dialog_up honest */
            msg = "armed";
        } else {
            msg = "no-block";
        }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }
    if (strncmp(request, "DLGDISARM", 9) == 0) {
        Ptr blk; const char *msg; short L; char *f = responseBuffer;
        SetActivity("DLGDISARM");
        blk = FindDlgPatch();
        if (blk != NULL) { *(short *)((char *)blk + oDP_Armed) = 0; msg = "disarmed"; }
        else             { msg = "no-block"; }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* DLGWALK <targetA5> : arm the runtime jGNE one-shot walk against a STANDING
     * dialog owned by the process whose CurrentA5 == <targetA5> (the caller pins the
     * target in a quiet reference window, exactly like the jGNE-reach measurement).
     * MUTUALLY EXCLUSIVE with dlgpatch's entry walk: refused while DLGARM is armed
     * (and DLGARM is refused while this is armed) so the two writers of the DP block
     * never run at once -- the owner rule that replaced the shared 68k busy flag.
     * Installs+wires the jgne block if needed, fills jDPBlock/jTargetA5, resets jTries,
     * arms LAST (after wiring $029A). Disarm with DLGWDISARM; a reboot clears $029A.
     * The client disarms on a short timeout; jMaxTries is the in-block backstop. */
    if (strncmp(request, "DLGWALK", 7) == 0) {
        Ptr jg, dp; unsigned long targetA5 = 0L, old; const char *p; const char *msg;
        short L; char *f = responseBuffer;
        SetActivity("DLGWALK");
        for (p = request + 7; *p == ' '; p++) ;            /* skip to decimal targetA5 */
        while (*p >= '0' && *p <= '9') { targetA5 = targetA5 * 10 + (unsigned long)(*p - '0'); p++; }
        dp = FindDlgPatch();
        if (dp == NULL)                                     msg = "no-dpblock";
        else if (*(short *)((char *)dp + oDP_Armed) != 0)   msg = "entry-armed";
        else if (FindJGProbe() != NULL && *(short *)((char *)FindJGProbe() + oJG_jArmed) != 0)  msg = "walk-armed";
        else if (targetA5 == 0L)                            msg = "no-target";
        else {
            jg = InstallJGProbe();
            if (jg == NULL) msg = "no-mem";
            else {
                *(unsigned long *)((char *)jg + oJG_jTargetA5) = targetA5;
                *(unsigned long *)((char *)jg + oJG_jDPBlock)  = (unsigned long)dp;
                *(short *)((char *)jg + oJG_jOneShot)  = 1;
                *(short *)((char *)jg + oJG_jBusy)     = 0;
                *(short *)((char *)jg + oJG_jTries)    = 0;
                *(short *)((char *)jg + oJG_jMaxTries) = kJG_DefTries;
                old = *(unsigned long *)kJGNEFilter;         /* chain the old $029A */
                if (old != (unsigned long)jg)                /* not already us */
                    *(unsigned long *)((char *)jg + oJG_jReal) = old;   /* 0 -> stub RTSs */
                *(short *)((char *)jg + oJG_jArmed) = 1;      /* arm LAST, after wiring */
                *(unsigned long *)kJGNEFilter = (unsigned long)jg;      /* head = block+0 */
                msg = "walking";
            }
        }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }
    if (strncmp(request, "DLGWDISARM", 10) == 0) {
        Ptr jg; const char *msg; short L; char *f = responseBuffer;
        SetActivity("DLGWDISARM");
        jg = FindJGProbe();
        if (jg != NULL) { *(short *)((char *)jg + oJG_jArmed) = 0; msg = "disarmed"; }
        else            { msg = "no-block"; }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* MENUARM <targetA5> : arm the runtime jGNE walk against the FOREGROUND app's
     * MENU BAR (targetA5 pinned by the caller in a quiet reference window, as for
     * DLGWALK). Same shared jGNE probe as DLGWALK, but jDPBlock = the MB block, so
     * the stub's Walk() dispatcher runs MenuWalk. Mutually exclusive with dlgpatch's
     * entry walk (refused while DLGARM is armed) — the DP-block ? rule, one level up.
     * The client disarms on a short timeout (MENUWDISARM); jMaxTries is the backstop. */
    if (strncmp(request, "MENUARM", 7) == 0) {
        Ptr jg, mb, dp; unsigned long targetA5 = 0L, old; const char *p; const char *msg;
        short L; char *f = responseBuffer;
        SetActivity("MENUARM");
        for (p = request + 7; *p == ' '; p++) ;
        while (*p >= '0' && *p <= '9') { targetA5 = targetA5 * 10 + (unsigned long)(*p - '0'); p++; }
        dp = FindDlgPatch();
        if (dp != NULL && *(short *)((char *)dp + oDP_Armed) != 0)  msg = "entry-armed";
        else if (FindJGProbe() != NULL && *(short *)((char *)FindJGProbe() + oJG_jArmed) != 0)  msg = "walk-armed";
        else if (targetA5 == 0L)                                    msg = "no-target";
        else {
            mb = InstallMBBlk();
            jg = InstallJGProbe();
            if (mb == NULL || jg == NULL) msg = "no-mem";
            else {
                *(unsigned long *)((char *)jg + oJG_jTargetA5) = targetA5;
                *(unsigned long *)((char *)jg + oJG_jDPBlock)  = (unsigned long)mb;  /* MB, not DP */
                *(short *)((char *)jg + oJG_jOneShot)  = 1;
                *(short *)((char *)jg + oJG_jBusy)     = 0;
                *(short *)((char *)jg + oJG_jTries)    = 0;
                *(short *)((char *)jg + oJG_jMaxTries) = kJG_DefTries;
                old = *(unsigned long *)kJGNEFilter;
                if (old != (unsigned long)jg)
                    *(unsigned long *)((char *)jg + oJG_jReal) = old;
                *(short *)((char *)jg + oJG_jArmed) = 1;       /* arm LAST, after wiring */
                *(unsigned long *)kJGNEFilter = (unsigned long)jg;
                msg = "walking";
            }
        }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* MENUTREE : read the MB block (populated by MenuWalk in the front app's context)
     * and emit JSON — menus[] each { id, title, title_x, width, enabled, points_valid,
     * title_point:[x,y], items[] { index, text, separator, enabled(true/false/null),
     * point:[x,y] when points_valid } }. enabled is null when bit4 (item index > 31,
     * beyond enableFlags) so a bit4-unaware client never reads "disabled". Same send
     * shape as DLGTREE. */
    if (strncmp(request, "MENUTREE", 8) == 0) {
        Ptr blk, jg; Handle jh; CommandResult res;
        short mc, ic, i, j, up, gen, trunc, mbarH, bc;
        SetActivity("MENUTREE");
        blk = FindMBBlk();
        jh  = NewHandle(0);
        if (jh == NULL) {
            strcpy(responseBuffer, "STATUS:-1\rSTDOUT:0\rSTDERR:9\rno memory\r\r");
            ABSend(conn, responseBuffer, strlen(responseBuffer));
            NoteErr("menutree"); gLastTX = TickCount();
            return true;
        }
        JStr(jh, "{");
        if (blk == NULL) {
            JStr(jh, "\"installed\":false,\"armed\":false,\"up\":false,\"generation\":0,\"menus\":[]");
        } else {
            up    = *(short *)((char *)blk + oMB_Up);
            gen   = *(short *)((char *)blk + oMB_Gen);
            mc    = *(short *)((char *)blk + oMB_MenuCount);
            ic    = *(short *)((char *)blk + oMB_ItemCount);
            trunc = *(short *)((char *)blk + oMB_Trunc);
            mbarH = *(short *)((char *)blk + oMB_MBarH);
            jg    = FindJGProbe();
            JStr(jh, "\"installed\":true,\"armed\":");
            JStr(jh, (jg != NULL && *(short *)((char *)jg + oJG_jArmed) != 0
                      && *(unsigned long *)((char *)jg + oJG_jDPBlock) == (unsigned long)blk)
                     ? "true" : "false");
            JStr(jh, ",\"up\":");          JStr(jh, up ? "true" : "false");
            JStr(jh, ",\"generation\":");  JNum(jh, (long)gen);
            JStr(jh, ",\"truncated\":");   JStr(jh, trunc ? "true" : "false");
            JStr(jh, ",\"mbar_height\":"); JNum(jh, (long)mbarH);
            bc = *(short *)((char *)blk + oMB_BarCount);
            if (bc <= 0 || bc > mc) bc = mc;   /* v1-Block: alles als Leiste lesen */
            JStr(jh, ",\"menus\":[");
            for (i = 0; i < bc; i++) {         /* v2: NUR Menueleisten-Menues; Untermenues
                                                * haengen unter ihrem Eintrag, nicht hier */
                unsigned char *mrec = (unsigned char *)((char *)blk + oMB_Menus) + (long)i * kMB_MENU_REC;
                short menuID    = *(short *)(mrec + 0);
                short titleX    = *(short *)(mrec + 2);
                short titleW    = *(short *)(mrec + 4);
                short itemFirst = *(short *)(mrec + 8);
                /* MENU_REC offset 6. The walk has always written it — it uses
                 * menuHeight for the points_valid bound — and the host has
                 * always skipped it. Reading it is what makes h_sep, the true
                 * height of a SEPARATOR, derivable from a real menu instead of
                 * assumed:
                 *     menuH = 16*(n - sep) + h_sep*sep
                 * Measured 2026-08-05 after the uniform 16px model put an item
                 * ten pixels low in a menu with one separator, and the gesture
                 * landed on the wrong entry. */
                short menuH     = *(short *)(mrec + 6);
                short itemN     = *(short *)(mrec + 10);
                short mflags    = *(short *)(mrec + 12);
                short tl        = *(short *)(mrec + 14);
                /* A point INSIDE the title, not its centre — the centre is not
                 * computable from what we have.
                 *
                 * This read `titleX + titleW/2` when titleW > 24, on the belief
                 * that field 3 of MENU_REC is the title's width. It is
                 * `menuWidth` from MenuInfo: the width of the DROPPED-DOWN
                 * BODY. For TPM's File menu that gave 34 + 146/2 = 107, and
                 * Search's title starts at 108 — so a caller using title_point
                 * pulled down the NEIGHBOURING menu (found 2026-08-05 by the
                 * session that had blamed its own item arithmetic for it).
                 *
                 * The menu bar's title rectangles are not in MenuInfo at all,
                 * so the honest answer is a small fixed inset: 12 px is inside
                 * every title wide enough to be clicked, and it is exactly the
                 * branch that WORKED for that session's Project menu while the
                 * width/2 branch missed. `width` in the JSON stays what it
                 * always was — the body width — and is now named as such in the
                 * record it comes from. */
                short titleXc   = (short)(titleX + 12);
                Str255 title;   short k;
                if (tl > 24) tl = 24;
                title[0] = (unsigned char)tl;
                for (k = 0; k < tl; k++) title[1 + k] = mrec[16 + k];
                if (i > 0) JStr(jh, ",");
                JStr(jh, "{\"id\":");            JNum(jh, (long)menuID);
                JStr(jh, ",\"title\":\"");       JPStr(jh, title); JStr(jh, "\"");
                JStr(jh, ",\"title_x\":");       JNum(jh, (long)titleX);
                JStr(jh, ",\"width\":");         JNum(jh, (long)titleW);
                JStr(jh, ",\"enabled\":");       JStr(jh, (mflags & kMBM_Enabled) ? "true" : "false");
                JStr(jh, ",\"points_valid\":");  JStr(jh, (mflags & kMBM_PtsValid) ? "true" : "false");
                JStr(jh, ",\"menu_height\":");   JNum(jh, (long)menuH);
                JStr(jh, ",\"title_point\":[");  JNum(jh, (long)titleXc); JStr(jh, ",");
                JNum(jh, (long)(mbarH / 2));     JStr(jh, "]");
                JStr(jh, ",\"items\":[");
                for (j = 0; j < itemN; j++) {
                    unsigned char *irec = (unsigned char *)((char *)blk + oMB_Items)
                                          + (long)(itemFirst + j) * kMB_ITEM_REC;
                    short iIdx   = *(short *)(irec + 2);
                    short iflags = *(short *)(irec + 4);
                    short itl    = *(short *)(irec + 6);
                    /* Uniform 16px per item, separators counted as full
                     * items. That is a MODEL, not a measurement — and it is the
                     * same model that put a gesture on the wrong entry, because
                     * a separator is shorter than an item. It stays as `point`
                     * for callers that already use it; `menu_height` now travels
                     * with the menu so a caller can check the model against the
                     * real height instead of trusting it. When h_sep is measured
                     * this becomes the separator-adjusted form. */
                    short iy     = (short)(mbarH + 16 * (iIdx - 1) + 8);
                    Str255 itxt; short kk;
                    if (itl > 24) itl = 24;
                    itxt[0] = (unsigned char)itl;
                    for (kk = 0; kk < itl; kk++) itxt[1 + kk] = irec[8 + kk];
                    if (j > 0) JStr(jh, ",");
                    JStr(jh, "{\"index\":");     JNum(jh, (long)iIdx);
                    JStr(jh, ",\"text\":\"");    JPStr(jh, itxt); JStr(jh, "\"");
                    JStr(jh, ",\"separator\":"); JStr(jh, (iflags & kMBI_Separator) ? "true" : "false");
                    if (iflags & kMBI_EnUnknown) JStr(jh, ",\"enabled\":null");
                    else { JStr(jh, ",\"enabled\":"); JStr(jh, (iflags & kMBI_Enabled) ? "true" : "false"); }
                    if (iflags & kMBI_TextTrunc) JStr(jh, ",\"text_truncated\":true");
                    if (mflags & kMBM_PtsValid) {
                        JStr(jh, ",\"point\":["); JNum(jh, (long)titleXc); JStr(jh, ",");
                        JNum(jh, (long)iy);       JStr(jh, "]");
                    }
                    /* v2: hierarchischer Eintrag. Sein MENU_REC steht hinter den
                     * Leistenmenues und zeigt ueber parentMenu/parentItem hierher.
                     * itemN == -1 heisst NICHT LESBAR -> resolved:false, niemals ein
                     * leeres Untermenue: 'keine Eintraege' und 'konnte ich nicht lesen'
                     * duerfen nicht gleich aussehen. */
                    if (iflags & kMBI_HasSub) {
                        short sid = *(short *)(irec + 32);
                        short s;
                        JStr(jh, ",\"submenu\":{\"id\":"); JNum(jh, (long)sid);
                        for (s = bc; s < mc; s++) {
                            unsigned char *srec = (unsigned char *)((char *)blk + oMB_Menus)
                                                  + (long)s * kMB_MENU_REC;
                            if (*(short *)(srec + 40) != i)    continue;
                            if (*(short *)(srec + 42) != iIdx) continue;
                            {
                                short sItemN = *(short *)(srec + 10);
                                short sFirst = *(short *)(srec + 8);
                                short sFlags = *(short *)(srec + 12);
                                short q;
                                if (sItemN < 0) {
                                    JStr(jh, ",\"resolved\":false,\"items\":null");
                                } else {
                                    JStr(jh, ",\"resolved\":true,\"enabled\":");
                                    JStr(jh, (sFlags & kMBM_Enabled) ? "true" : "false");
                                    JStr(jh, ",\"items\":[");
                                    for (q = 0; q < sItemN; q++) {
                                        unsigned char *qrec = (unsigned char *)((char *)blk + oMB_Items)
                                                              + (long)(sFirst + q) * kMB_ITEM_REC;
                                        short qIdx   = *(short *)(qrec + 2);
                                        short qflags = *(short *)(qrec + 4);
                                        short qtl    = *(short *)(qrec + 6);
                                        Str255 qtxt;  short qq;
                                        if (qtl > 24) qtl = 24;
                                        qtxt[0] = (unsigned char)qtl;
                                        for (qq = 0; qq < qtl; qq++) qtxt[1 + qq] = qrec[8 + qq];
                                        if (q > 0) JStr(jh, ",");
                                        JStr(jh, "{\"index\":");     JNum(jh, (long)qIdx);
                                        JStr(jh, ",\"text\":\"");    JPStr(jh, qtxt); JStr(jh, "\"");
                                        JStr(jh, ",\"separator\":");
                                        JStr(jh, (qflags & kMBI_Separator) ? "true" : "false");
                                        if (qflags & kMBI_EnUnknown) JStr(jh, ",\"enabled\":null");
                                        else { JStr(jh, ",\"enabled\":");
                                               JStr(jh, (qflags & kMBI_Enabled) ? "true" : "false"); }
                                        if (qflags & kMBI_TextTrunc) JStr(jh, ",\"text_truncated\":true");
                                        if (qflags & kMBI_HasSub)    JStr(jh, ",\"has_submenu\":true");
                                        JStr(jh, "}");
                                    }
                                    JStr(jh, "]");
                                }
                            }
                            break;
                        }
                        JStr(jh, "}");
                    }
                    JStr(jh, "}");
                }
                JStr(jh, "]}");
            }
            JStr(jh, "]");
        }
        JStr(jh, "}");
        res.exitCode = 0; res.outData = jh; res.outLen = GetHandleSize(jh);
        res.errData[0] = '\0';
        SendCommandResult(conn, &res);
        DisposeHandle(jh);
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* MENUWDISARM : disarm the shared jGNE probe (same block DLGWDISARM disarms —
     * one probe serves both walks). Provided under its own name for verb symmetry. */
    if (strncmp(request, "MENUWDISARM", 11) == 0) {
        Ptr jg; const char *msg; short L; char *f = responseBuffer;
        SetActivity("MENUWDISARM");
        jg = FindJGProbe();
        if (jg != NULL) { *(short *)((char *)jg + oJG_jArmed) = 0; msg = "disarmed"; }
        else            { msg = "no-block"; }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* CPINSTALL / CPARM / CPDISARM / CPREAD / CPUNINSTALL: the A970/A860 counter
     * probe. Ships DISARMED; arm only for a brief measurement window. CPREAD returns
     * the per-trap counts, the A5 of the last armed caller (WHO), and the daemon's
     * own A5 (self) so a foreground A5 can be told from the daemon's own pumping. */
    if (strncmp(request, "CPINSTALL", 9) == 0) {
        Ptr s; const char *msg; short L; char *f = responseBuffer;
        SetActivity("CPINSTALL");
        s = InstallCounterProbe();
        msg = (s != NULL) ? "installed" : "install failed";
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }
    if (strncmp(request, "CPUNINSTALL", 11) == 0) {
        Ptr s; const char *msg; short L; char *f = responseBuffer;
        SetActivity("CPUNINSTALL");
        s = FindCounterProbe();
        if (s != NULL) {
            unsigned long wt = (unsigned long)NGetTrapAddress(kWNETrap, ToolTrap);
            NSetTrapAddress((UniversalProcPtr)*(unsigned long *)((char *)s + oCP_RealGNE),
                            kGNETrap, ToolTrap);      /* GNE head is ours (FindCounterProbe) */
            if (wt == (unsigned long)((char *)s + oCP_WNEStub))
                NSetTrapAddress((UniversalProcPtr)*(unsigned long *)((char *)s + oCP_RealWNE),
                                kWNETrap, ToolTrap);
            msg = "uninstalled";
        } else { msg = "no-block"; }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }
    if (strncmp(request, "CPDISARM", 8) == 0) {
        Ptr s; const char *msg; short L; char *f = responseBuffer;
        SetActivity("CPDISARM");
        s = FindCounterProbe();
        if (s != NULL) { *(short *)((char *)s + oCP_Armed) = 0; msg = "disarmed"; }
        else           { msg = "no-block"; }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }
    if (strncmp(request, "CPARM", 5) == 0) {
        Ptr s; const char *msg; short L; char *f = responseBuffer;
        SetActivity("CPARM");
        s = FindCounterProbe();
        if (s != NULL) {
            *(long *)((char *)s + oCP_CntGNE) = 0L;   /* fresh window */
            *(long *)((char *)s + oCP_CntWNE) = 0L;
            *(long *)((char *)s + oCP_LastA5) = 0L;
            *(long *)((char *)s + oCP_PrevA5) = 0L;   /* both slots, or a stale PrevA5
                                                       * from the last window would be
                                                       * read as evidence from this one */
            *(long *)((char *)s + oCP_OtherCnt) = 0L;
            *(long *)((char *)s + oCP_jCnt) = 0L;
            *(short *)((char *)s + oCP_Armed) = 1;
            msg = "armed";
        } else { msg = "no-block"; }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }
    if (strncmp(request, "CPREAD", 6) == 0) {
        /* 224, not 160: with "prev" the worst case (every long printed signed, 11 chars)
         * reaches 164 and would have run off a 160-byte stack buffer. Counted, not
         * guessed — the field was added and the buffer was NOT, at first. */
        Ptr s; char body[224]; char *b = body; short L; char *f = responseBuffer;
        SetActivity("CPREAD");
        s = FindCounterProbe();
        if (s == NULL) {
            b = StatStr(b, "{\"installed\":false}");
        } else {
            b = StatStr(b, "{\"installed\":true,\"armed\":");
            b = StatStr(b, (*(short *)((char *)s + oCP_Armed)) ? "true" : "false");
            b = StatStr(b, ",\"gne\":");  b = StatDec(b, *(long *)((char *)s + oCP_CntGNE));
            b = StatStr(b, ",\"wne\":");  b = StatDec(b, *(long *)((char *)s + oCP_CntWNE));
            b = StatStr(b, ",\"last\":");  b = StatDec(b, *(long *)((char *)s + oCP_LastA5));
            /* The second slot. "Did the target enter this trap in the window?" is
             * answered by last OR prev — a fast poller can hold only one of them. */
            b = StatStr(b, ",\"prev\":");  b = StatDec(b, *(long *)((char *)s + oCP_PrevA5));
            b = StatStr(b, ",\"other\":"); b = StatDec(b, *(long *)((char *)s + oCP_OtherCnt));
            b = StatStr(b, ",\"jcnt\":");  b = StatDec(b, *(long *)((char *)s + oCP_jCnt));
            b = StatStr(b, ",\"self\":");  b = StatDec(b, *(long *)kCurrentA5);
            b = StatStr(b, "}");
        }
        L = (short)(b - body);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r';
        { short k; for (k = 0; k < L; k++) *f++ = body[k]; }
        f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* CPJINSTALL / CPJUNINSTALL: hook the jGNE filter (0x29A) at the SAME counter block,
     * to test whether 0x29A is a per-process-swapped low-mem global (then a runtime hook is
     * daemon-local, like the trap patch) or truly global (then runtime jGNE reaches the
     * foreground). Runtime only, nothing persisted -> a reboot clears 0x29A + the sysheap. */
    if (strncmp(request, "CPJINSTALL", 10) == 0) {
        Ptr s; unsigned long old; const char *msg; short L; char *f = responseBuffer;
        SetActivity("CPJINSTALL");
        s = FindCounterProbe();
        if (s != NULL) {
            old = *(unsigned long *)kJGNEFilter;                     /* existing filter, or 0 */
            *(unsigned long *)((char *)s + oCP_jReal) =
                (old != 0L) ? old : (unsigned long)((char *)s + oCP_jRTS);  /* never 0: chain is safe */
            *(long *)((char *)s + oCP_jCnt) = 0L;
            *(unsigned long *)kJGNEFilter = (unsigned long)((char *)s + oCP_jStub);
            msg = "jhooked";
        } else { msg = "no-block"; }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }
    if (strncmp(request, "CPJUNINSTALL", 12) == 0) {
        Ptr s; unsigned long jr; const char *msg; short L; char *f = responseBuffer;
        SetActivity("CPJUNINSTALL");
        s = FindCounterProbe();
        if (s != NULL && *(unsigned long *)kJGNEFilter == (unsigned long)((char *)s + oCP_jStub)) {
            jr = *(unsigned long *)((char *)s + oCP_jReal);          /* restore the TRUE original: */
            *(unsigned long *)kJGNEFilter =
                (jr == (unsigned long)((char *)s + oCP_jRTS)) ? 0L : jr;  /* 0 if there was none */
            msg = "junhooked";
        } else if (s != NULL) { msg = "not-head"; }
        else { msg = "no-block"; }
        L = (short)strlen(msg);
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)L);
        *f++ = '\r'; f = StatStr(f, msg); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, (long)(f - responseBuffer));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* PING verb: lightweight heartbeat (sent raw, not COMMAND-wrapped) */
    if (strncmp(request, "PING", 4) == 0) {
        strcpy(responseBuffer, "STATUS:0\rSTDOUT:4\rPONG\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* QUITDAEMON verb: stop the faceless daemon over the bridge. With no window
     * or menu, this (or a system kAEQuitApplication) is how the service is
     * stopped. Ack first, then signal the main loop to exit. */
    if (strncmp(request, "QUITDAEMON", 10) == 0) {
        strcpy(responseBuffer, "STATUS:0\rSTDOUT:7\rStopped\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        gRunning = false;   /* while(gRunning) loop exits after this request */
        return true;
    }

    /* REBOOT verb: clean System 7 restart (re-activates a freshly swapped
     * daemon). Ack first, then trigger the restart; the connection then drops
     * and the watchdog brings the new daemon up after the reboot. */
    if (strncmp(request, "REBOOT", 6) == 0) {
        /* "requested", not "done": an application may still cancel the shutdown
         * (on the Duo the installer did, 2026-11-21), and then the Mac stays up
         * with the watchdog gone. Only the reconnect confirms a restart. */
        strcpy(responseBuffer, "STATUS:0\rSTDOUT:16\rReboot requested\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        SetActivity("REBOOT");
        RebootMac();
        return true;
    }

    /* SHUTDOWN verb: clean System 7 power-off via the Shutdown Manager. This is the
     * SAFE way to stop the guest / let Basilisk II quit — a hard process kill risks an
     * unclean HFS unmount and a corrupted disk image. Ack first, then power off; the
     * connection drops and, unlike REBOOT, the daemon does NOT come back (machine off). */
    if (strncmp(request, PROTO_SHUTDOWN, strlen(PROTO_SHUTDOWN)) == 0 &&
        (request[8] == '\0' || request[8] == '\r' || request[8] == '\n')) {
        strcpy(responseBuffer, "STATUS:0\rSTDOUT:8\rShutdown\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        SetActivity("SHUTDOWN");
        ShutdownMac();
        return true;
    }

    /* SWAPSELF verb: self-update. The host first stages the new binary next to
     * the daemon as "<name> new" (mac_put_file); this renames the running daemon
     * aside and renames the staged binary into its place (renaming an open file
     * is allowed, unlike overwriting it). The caller then REBOOTs so the watchdog
     * launches the now-current binary. The File Manager error code is reported on
     * failure so the host can tell "no staged binary" (fnfErr -43) from a
     * rename the OS refused. */
    if (strncmp(request, PROTO_SWAPSELF, strlen(PROTO_SWAPSELF)) == 0 &&
        (request[8] == '\0' || request[8] == '\r' || request[8] == '\n')) {
        OSErr se;
        Boolean xchg;
        SetActivity("SWAPSELF");
        se = SwapSelf(&xchg);
        if (se == noErr) {
            /* "Swapped" = contents exchanged, every alias still valid; the
             * rename fallback says so, because an alias then points at "old". */
            if (xchg) strcpy(responseBuffer, "STATUS:0\rSTDOUT:7\rSwapped\rSTDERR:0\r\r");
            else      strcpy(responseBuffer, "STATUS:0\rSTDOUT:62\rSwapped by rename - an alias to the daemon now points at 'old'\rSTDERR:0\r\r");
        } else {
            char msg[48];
            char *m = msg;
            char *p = responseBuffer;
            NoteErr("swap");
            m = StatStr(m, "swap err ");
            m = StatDec(m, (long)se);
            *m = '\0';
            p = StatStr(p, "STATUS:-1\rSTDOUT:0\rSTDERR:");
            p = StatDec(p, (long)(m - msg));
            *p++ = '\r';
            p = StatStr(p, msg);
            p = StatStr(p, "\r\r");
            *p = '\0';
        }
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* DELETE:<path> / MKDIR:<path> (0.8d49): file operations that need no
     * ToolServer. Own function: ProcessRequest sits at the 68K 32 KB frame edge. */
    if (strncmp(request, PROTO_DELETE, strlen(PROTO_DELETE)) == 0 ||
        strncmp(request, PROTO_MKDIR, strlen(PROTO_MKDIR)) == 0) {
        DoFileVerb(request, responseBuffer);
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* LAUNCH:<MacPath> verb: bring a GUI app to the foreground */
    if (strncmp(request, "LAUNCH:", 7) == 0) {
        char launchPath[MAX_COMMAND_LENGTH];
        OSErr lerr;
        short n;

        for (n = 0; request[7 + n] && request[7 + n] != '\r' &&
                    request[7 + n] != '\n' && n < MAX_COMMAND_LENGTH - 1; n++) {
            launchPath[n] = request[7 + n];
        }
        launchPath[n] = '\0';

        {
            char m[80]; short k;
            strcpy(m, "LAUNCH ");
            for (k = 0; launchPath[k] && k < 64; k++) m[7 + k] = launchPath[k];
            m[7 + k] = '\0';
            SetActivity(m);                 /* daemon activity -> top bar */
        }
        lerr = LaunchAppAtPath(launchPath);
        if (lerr == noErr) {
            strcpy(responseBuffer, "STATUS:0\rSTDOUT:8\rLaunched\rSTDERR:0\r\r");
        } else {
            FailResponse(responseBuffer, "Launch failed", (long)lerr); NoteErrCode("launch", (long)lerr);
            SetActivity("LAUNCH failed");
        }
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* QUIT:<4-char creator> verb: send a quit Apple Event to a running app so
     * the host can stop a launched build over the bridge (no manual quit). */
    if (strncmp(request, "QUIT:", 5) == 0) {
        OSType sig = 0;
        OSErr qerr;
        short i;
        char m[40];
        for (i = 0; i < 4 && request[5 + i] &&
                    request[5 + i] != '\r' && request[5 + i] != '\n'; i++) {
            sig = (sig << 8) | (unsigned char)request[5 + i];
        }
        while (i < 4) { sig = (sig << 8) | ' '; i++; }
        strcpy(m, "QUIT ");
        m[5] = (char)((sig >> 24) & 0xFF); m[6] = (char)((sig >> 16) & 0xFF);
        m[7] = (char)((sig >> 8) & 0xFF);  m[8] = (char)(sig & 0xFF);
        m[9] = '\0';
        SetActivity(m);                     /* daemon activity -> top bar */
        qerr = QuitAppBySignature(sig);
        if (qerr == noErr) {
            /* noErr from AESend(kAENoReply) means the event was DELIVERED, not
             * that anything quit. An application with no Apple Event handler at
             * all — AppleBridgeConfig is one — leaves it sitting in its queue
             * for ever, and this verb answered "Quit OK" while the app kept
             * running. Verify by the artefact instead: the process is gone.
             *
             * The wait must YIELD or it disproves itself: a target starved of
             * CPU can never process the quit, so a busy loop would report
             * "still running" every time. Same bounded, yielding shape as the
             * front-process pump above — 60 x 2 ticks is about two seconds,
             * and a guard means a target that never quits costs that and no
             * more. An app that puts up "Save changes?" stays, correctly. */
            {
                EventRecord vev;
                short       vguard;
                Boolean     vgone = false;
                for (vguard = 0; vguard < 60 && !vgone; vguard++) {
                    WaitNextEvent(everyEvent, &vev, 2L, NULL);
                    vgone = !IsAppRunning(sig);
                }
                if (vgone) {
                    strcpy(responseBuffer,
                           "STATUS:0\rSTDOUT:7\rQuit OK\rSTDERR:0\r\r");
                } else {
                    strcpy(responseBuffer,
                           "STATUS:-1\rSTDOUT:0\rSTDERR:54\rquit event sent, but the app is STILL RUNNING 2s later\r\r");
                    NoteErr("quitstuck");
                    SetActivity("QUIT still running");
                }
            }
        } else {
            strcpy(responseBuffer, "STATUS:-1\rSTDOUT:0\rSTDERR:11\rQuit failed\r\r"); NoteErr("quit");
            SetActivity("QUIT no such app");
        }
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* KEY:<charCode>:<keyCode>[:<modifiers>] verb: inject one keystroke into the
     * front app. The optional 3rd field is the Event Manager modifier mask
     * (cmdKey 256, shiftKey 512, optionKey 2048, controlKey 4096); it defaults to
     * 0, so legacy KEY:<cc>:<kc> callers are unchanged. Modifiers make Command-key
     * menu shortcuts reachable (mac_menu / modified mac_key). */
    if (strncmp(request, PROTO_KEY, strlen(PROTO_KEY)) == 0) {
        short cc = 0, kc = 0, mods = 0, i = (short)strlen(PROTO_KEY);
        while (request[i] >= '0' && request[i] <= '9') cc = cc * 10 + (request[i++] - '0');
        if (request[i] == ':') i++;
        while (request[i] >= '0' && request[i] <= '9') kc = kc * 10 + (request[i++] - '0');
        if (request[i] == ':') i++;
        while (request[i] >= '0' && request[i] <= '9') mods = mods * 10 + (request[i++] - '0');
        SetActivity("KEY");
        InjectKeyMod(cc, kc, mods);
        strcpy(responseBuffer, "STATUS:0\rSTDOUT:3\rKey\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* KEYSTAT verb: what the last keystroke actually cost, and what PostEvent
     * answered for each half of it. Built 2026-08-05 because a stopwatch said a
     * keystroke costs 1.69 s against a CLICK's 0.102 s on an idle freshly
     * booted guest, and the arithmetic that explained the gap had already
     * pointed at a wrong cause once that morning. This states facts instead:
     * attempts used, the OSErr, and SysEvtMask -- because PostEvent answers
     * evtNotEnb (1) for an event type whose bit is clear there, every time, and
     * a retry loop against that can only burn its budget. */
    if (strncmp(request, PROTO_KEYSTAT, strlen(PROTO_KEYSTAT)) == 0) {
        KeyStatVerb(conn);
        return true;
    }

    /* TYPE:<text> verb: inject a run of characters into the front app.
     * TYPES:<text> too (a password, masked in the console): one 4-byte compare here,
     * TypeVerb tells them apart - ProcessRequest sits at SC's size limit (0.8d73). */
    if (strncmp(request, PROTO_TYPE, 4) == 0) {
        TypeVerb(conn, request, requestLen);
        return true;
    }

    /* CLICK:<h>:<v>[:<count>[:<modifiers>]] verb: move the mouse and post
     * click(s) to the front app. count>1 = double/triple-click; modifiers =
     * shift/cmd-click for extend/multi-select. The two extra fields are optional,
     * so the legacy CLICK:<h>:<v> form still works (count 1, no modifiers). */
    if (strncmp(request, PROTO_CLICK, strlen(PROTO_CLICK)) == 0) {
        short h = 0, v = 0, count = 1, mods = 0, i = (short)strlen(PROTO_CLICK);
        while (request[i] >= '0' && request[i] <= '9') h = h * 10 + (request[i++] - '0');
        if (request[i] == ':') i++;
        while (request[i] >= '0' && request[i] <= '9') v = v * 10 + (request[i++] - '0');
        if (request[i] == ':') {               /* optional count */
            i++; count = 0;
            while (request[i] >= '0' && request[i] <= '9') count = count * 10 + (request[i++] - '0');
        }
        if (request[i] == ':') {               /* optional modifiers */
            i++;
            while (request[i] >= '0' && request[i] <= '9') mods = mods * 10 + (request[i++] - '0');
        }
        SetActivity("CLICK");
        InjectClickMod(h, v, count, mods);
        strcpy(responseBuffer, "STATUS:0\rSTDOUT:5\rClick\rSTDERR:0\r\r");
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* STAT verb: report daemon liveness counters (uptime, RX/TX totals, whether
     * ToolServer is running). The host merges its own connection/heartbeat view
     * and exposes the whole thing as mac_status. */
    if (strncmp(request, PROTO_STAT, strlen(PROTO_STAT)) == 0 &&
        (request[4] == '\0' || request[4] == '\r' || request[4] == '\n')) {
        StatVerb(conn);
        return true;
    }

    /* LOG verb: return the Verbose console ring as text so the host can READ the
     * log over the bridge instead of screenshotting/scrolling the (fragile)
     * monitor window. Flattens the gLog ring (oldest -> newest, CR between lines)
     * into gTEBuf and streams it STATUS/STDOUT framed. The body is read BY
     * DECLARED LENGTH on the host (it contains CR separators, so a terminator
     * read would truncate it). "LOG:<maxbytes>" returns only the last <maxbytes>.
     * Reusing gTEBuf is safe: it is only otherwise touched by SyncLogTE, which
     * runs in the same cooperative main loop and rebuilds it from scratch. */
    if (strncmp(request, "LOG", 3) == 0 &&
        (request[3] == '\0' || request[3] == '\r' || request[3] == '\n' || request[3] == ':')) {
        long n = 0, line, idx, k;
        long cap = (long)sizeof(gTEBuf);
        long maxBytes = 0;                  /* 0 => whole buffer */
        char hdr[32];
        char *h = hdr;
        SetActivity("LOG");
        if (request[3] == ':') {
            long p = 4;
            while (request[p] >= '0' && request[p] <= '9')
                maxBytes = maxBytes * 10 + (request[p++] - '0');
        }
        for (line = 0; line < gLogN; line++) {
            idx = (gLogHead - gLogN + line + 2 * LOG_LINES) % LOG_LINES;
            for (k = 0; gLog[idx][k] && k < LOG_W - 1; k++)
                if (n < cap - 1) gTEBuf[n++] = gLog[idx][k];
            if (n < cap - 1) gTEBuf[n++] = '\r';
        }
        if (maxBytes > 0 && n > maxBytes) {  /* keep only the tail */
            long start = n - maxBytes, j;
            for (j = 0; j < maxBytes; j++) gTEBuf[j] = gTEBuf[start + j];
            n = maxBytes;
        }
        h = StatStr(h, "STATUS:0\rSTDOUT:");
        h = StatDec(h, n);
        *h++ = '\r';
        ABSend(conn, hdr, (long)(h - hdr));
        if (n > 0) ABSend(conn, gTEBuf, n);
        ABSend(conn, "\rSTDERR:0\r\r", 11);
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* JGATE verb: daemon-side journaling gate (step-3 part 2). Installs the
     * journal DRVR from the daemon's OWN faceless process, arms playback, and
     * checks that Button() returns the driver's injected value -- proving the
     * Event Manager consults a driver a BACKGROUND daemon installed. Reads
     * "ABJournalDRVR" from the daemon's home folder. The armed window is a single
     * synchronous Button() with no yield; the driver also auto-disarms on the
     * first jcEvent, so playback can never stick. Diagnostic/experimental.
     *
     * It MUST hand the driver a state block, like every other journal verb. The
     * driver does not allocate: `dCtlStorage` is a pointer to a DAEMON-owned
     * block, and a nil pointer makes it a deliberate no-op (that is the guard
     * which keeps an unprepared driver from freezing a tracking loop). This verb
     * used to skip that and then read `dCtlStorage` back as if it were a call
     * counter -- the pre-PR-#69 contract. So it armed a driver that was switched
     * off, measured a field that is now an address, and reported
     * `armed=0 calls=0 FAIL` for a perfectly good driver (2026-08-01). A
     * self-test that fails on a working system is worse than none: it sends the
     * next person after the driver instead of after the test. Counters now come
     * from the block, where the driver actually keeps them. */
    if (strncmp(request, "JGATE", 5) == 0 &&
        (request[5] == '\0' || request[5] == '\r' || request[5] == '\n')) {
        static long gblk[8];           /* daemon-owned journal state block */
        Str255      pPath;
        short       resRef, drvRef = 0, jref, i, n = 0;
        OSErr       oe;
        Boolean     bIdle, bArmed;
        DCtlHandle  dh;
        char        body[208];
        char        frame[264];
        char       *b = body;
        char       *f = frame;
        const char *fn = "ABJournalDRVR";
        SetActivity("JGATE");
        for (i = 0; gPrefs.home[i] && n < 254; i++) pPath[1 + n++] = gPrefs.home[i];
        for (i = 0; fn[i] && n < 254; i++)          pPath[1 + n++] = fn[i];
        pPath[0] = (unsigned char)n;
        resRef = OpenResFile(pPath);
        oe = OpenDriver("\p.ABJournal", &drvRef);
        jref = LMGetJournalRef();
        dh = (DCtlHandle)GetDCtlEntry(drvRef);
        /* The block the driver reads and counts into. thresh must be POSITIVE:
         * jcButton reports DOWN ($FF) while poll <= thresh and UP afterwards, so
         * a zero threshold would inject the "released" answer and look exactly
         * like a driver that never ran. */
        gblk[0] = 0;                        /* itemPt: unused, no mouse scripted */
        gblk[1] = 200;                      /* thresh */
        gblk[2] = 0; gblk[3] = 0; gblk[4] = 0; gblk[5] = 0; gblk[6] = 0;
        gblk[7] = 0;                        /* mode 0 = menu */
        if (dh) (**dh).dCtlStorage = (Handle)gblk;
        bIdle = Button();
        *(volatile short *)0x08DEL = -1;    /* arm playback (JournalFlag < 0) */
        bArmed = Button();
        *(volatile short *)0x08DEL = 0;     /* disarm immediately (no yield above) */
        b = StatStr(b, "jgate resRef="); b = StatDec(b, (long)resRef);
        b = StatStr(b, " openErr=");     b = StatDec(b, (long)oe);
        b = StatStr(b, " drvRef=");      b = StatDec(b, (long)drvRef);
        b = StatStr(b, " jref=");        b = StatDec(b, (long)jref);
        b = StatStr(b, " dh=");          b = StatDec(b, dh ? 1 : 0);
        b = StatStr(b, " idle=");        b = StatDec(b, (long)(unsigned char)bIdle);
        b = StatStr(b, " armed=");       b = StatDec(b, (long)(unsigned char)bArmed);
        b = StatStr(b, " poll=");        b = StatDec(b, gblk[2]);
        b = StatStr(b, " btn=");         b = StatDec(b, gblk[4]);
        b = StatStr(b, " result=");
        /* The driver must have been CALLED (btn) and its answer must have come
         * back (armed, with the unarmed control reading idle). Reporting only the
         * value would pass on a machine where Button() happened to read down. */
        b = StatStr(b, (bArmed && !bIdle && gblk[4] > 0) ? "PASS" : "FAIL");
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:");
        f = StatDec(f, (long)(b - body));
        *f++ = '\r';
        f = StatStr(f, body);
        f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* JMENU[:<thresh>:<v>:<h>] verb: step-3 part 2b -- drive a menu tracking loop
     * via journaling. Pops a test menu and has the journal driver hold the mouse
     * over item 3 (global v,h) then feed a mouseUp after <thresh> playback calls to
     * end tracking; reports the selected (menuID,item) + per-code counts. The state
     * block is DAEMON-owned (a static here) and dCtlStorage is pointed at it -- a
     * self-allocating driver could bail on a nil block and hard-freeze the guest. */
    if (strncmp(request, "JMENU", 5) == 0 &&
        (request[5] == '\0' || request[5] == '\r' || request[5] == '\n' || request[5] == ':')) {
        static long jblk[8];           /* daemon-owned journal state block */
        Str255      pPath;
        short       resRef, ref = 0, i, n = 0;
        OSErr       oe;
        long        res, thresh = 200, iv = 160, ih = 150, p;
        MenuHandle  m;
        DCtlHandle  dh;
        char        body[240];
        char        frame[300];
        char       *b = body, *f = frame;
        const char *fn = "ABJournalDRVR";
        SetActivity("JMENU");
        if (request[5] == ':') {       /* optional JMENU:<thresh>:<v>:<h> */
            p = 6; thresh = 0;
            while (request[p] >= '0' && request[p] <= '9') thresh = thresh * 10 + (request[p++] - '0');
            if (request[p] == ':') { p++; iv = 0; while (request[p] >= '0' && request[p] <= '9') iv = iv * 10 + (request[p++] - '0'); }
            if (request[p] == ':') { p++; ih = 0; while (request[p] >= '0' && request[p] <= '9') ih = ih * 10 + (request[p++] - '0'); }
        }
        m = NewMenu(900, "\pJ");
        if (m) {
            AppendMenu(m, "\pAlpha;Beta;Gamma;Delta");
            InsertMenu(m, -1);              /* -1 = popup/hierarchical portion */
            CalcMenuSize(m);
        }
        for (i = 0; gPrefs.home[i] && n < 254; i++) pPath[1 + n++] = gPrefs.home[i];
        for (i = 0; fn[i] && n < 254; i++)          pPath[1 + n++] = fn[i];
        pPath[0] = (unsigned char)n;
        resRef = OpenResFile(pPath);
        oe = OpenDriver("\p.ABJournal", &ref);
        dh = (DCtlHandle)GetDCtlEntry(ref);
        jblk[0] = (iv << 16) | (ih & 0xFFFF);  /* itemPt (v,h) */
        jblk[1] = thresh;                      /* release after this many calls */
        jblk[2] = 0; jblk[3] = 0; jblk[4] = 0; jblk[5] = 0; jblk[6] = 0;
        jblk[7] = 0;                           /* mode 0 = menu (null -> mouseUp) */
        if (dh) (**dh).dCtlStorage = (Handle)jblk;   /* point the driver at our block */
        *(volatile short *)0x08DEL = -1;   /* arm playback */
        res = PopUpMenuSelect(m, 120, 120, 1);
        *(volatile short *)0x08DEL = 0;    /* disarm */
        b = StatStr(b, "jmenu openErr="); b = StatDec(b, (long)oe);
        b = StatStr(b, " ref=");     b = StatDec(b, (long)ref);
        b = StatStr(b, " dh=");      b = StatDec(b, dh ? 1 : 0);
        b = StatStr(b, " menuID=");  b = StatDec(b, (long)((res >> 16) & 0xFFFF));
        b = StatStr(b, " item=");    b = StatDec(b, (long)(res & 0xFFFF));
        b = StatStr(b, " thr=");     b = StatDec(b, thresh);
        b = StatStr(b, " poll=");    b = StatDec(b, jblk[2]);
        b = StatStr(b, " mouse=");   b = StatDec(b, jblk[3]);
        b = StatStr(b, " btn=");     b = StatDec(b, jblk[4]);
        b = StatStr(b, " evt=");     b = StatDec(b, jblk[5]);
        *b = '\0';
        if (m) { DeleteMenu(900); DisposeMenu(m); }
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body));
        *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* JABOUT[:<thresh>:<v>:<h>] verb: the last-mile demo -- drive the daemon's OWN
     * Apple menu on the real menu BAR via journaling (MenuSelect, not a popup) to
     * choose "About AppleBridge" (item 1), then open the About box. The current menu
     * list belongs to the calling process, so MenuSelect tracks the daemon's menus.
     * Reports the selection first, THEN opens the About box (modeless since 0.8d63;
     * before, it blocked on its own click-to-close loop with the journal disarmed). Freeze-safe (same
     * daemon-owned block + mouseUp feed + in-driver safety as JMENU). */
    if (strncmp(request, "JABOUT", 6) == 0 &&
        (request[6] == '\0' || request[6] == '\r' || request[6] == '\n' || request[6] == ':')) {
        static long ablk[8];           /* daemon-owned journal state block */
        Str255      pPath;
        short       resRef, ref = 0, i, n = 0;
        OSErr       oe;
        long        res, thresh = 200, iv = 28, ih = 40, p;
        Point       startPt;
        DCtlHandle  dh;
        char        body[220];
        char        frame[280];
        char       *b = body, *f = frame;
        const char *fn = "ABJournalDRVR";
        SetActivity("JABOUT");
        if (request[6] == ':') {       /* optional JABOUT:<thresh>:<v>:<h> */
            p = 7; thresh = 0;
            while (request[p] >= '0' && request[p] <= '9') thresh = thresh * 10 + (request[p++] - '0');
            if (request[p] == ':') { p++; iv = 0; while (request[p] >= '0' && request[p] <= '9') iv = iv * 10 + (request[p++] - '0'); }
            if (request[p] == ':') { p++; ih = 0; while (request[p] >= '0' && request[p] <= '9') ih = ih * 10 + (request[p++] - '0'); }
        }
        for (i = 0; gPrefs.home[i] && n < 254; i++) pPath[1 + n++] = gPrefs.home[i];
        for (i = 0; fn[i] && n < 254; i++)          pPath[1 + n++] = fn[i];
        pPath[0] = (unsigned char)n;
        resRef = OpenResFile(pPath);
        oe = OpenDriver("\p.ABJournal", &ref);
        dh = (DCtlHandle)GetDCtlEntry(ref);
        ablk[0] = (iv << 16) | (ih & 0xFFFF);  /* itemPt = the About item's location */
        ablk[1] = thresh;
        ablk[2] = 0; ablk[3] = 0; ablk[4] = 0; ablk[5] = 0; ablk[6] = 0;
        ablk[7] = 0;                           /* mode 0 = menu */
        if (dh) (**dh).dCtlStorage = (Handle)ablk;
        startPt.v = 10; startPt.h = 12;        /* Apple menu title in the menu bar */
        *(volatile short *)0x08DEL = -1;       /* arm playback */
        res = MenuSelect(startPt);
        *(volatile short *)0x08DEL = 0;        /* disarm before the About box opens */
        b = StatStr(b, "jabout openErr="); b = StatDec(b, (long)oe);
        b = StatStr(b, " ref=");     b = StatDec(b, (long)ref);
        b = StatStr(b, " menuID=");  b = StatDec(b, (long)((res >> 16) & 0xFFFF));
        b = StatStr(b, " item=");    b = StatDec(b, (long)(res & 0xFFFF));
        b = StatStr(b, " thr=");     b = StatDec(b, thresh);
        b = StatStr(b, " poll=");    b = StatDec(b, ablk[2]);
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body));
        *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));   /* report the selection immediately */
        gLastTX = TickCount();
        gTXCount++;
        HandleMenuCommand(res);        /* item 1 -> ShowAboutBox (modeless since 0.8d63: returns at once) */
        return true;
    }

    /* MENU:<title>:<item> verb: journal-drive the daemon's OWN menu bar BY NAME.
     * Resolves <title> to a menu (+ its title X, read as menuLeft from the live menu
     * list) and <item> to an index (numeric, or matched case-insensitively against
     * each item's text), computes the item's screen point, and drives
     * MenuSelect(titlePt) via journaling to select it -- then dispatches it
     * (HandleMenuCommand). Generalizes JABOUT (which hardcoded the Apple menu +
     * item 1). OWN menus only: MenuSelect uses the CALLING process's menu list, so
     * this cannot reach a front app (JPROBE proved a background yield never pumps the
     * journal; see docs/JOURNALING_MENU_BY_NAME.md). Freeze-safe: same daemon-owned
     * block + mouseUp feed + in-driver safety as JMENU/JABOUT (tracking self-ends on
     * the synthesized mouseUp). Item Y uses a 16px/row model (JABOUT-verified: item 1
     * centre = 28); separators before the target may skew it (report shows itemY). */
    if (strncmp(request, "MENU:", 5) == 0) {
        static long mblk[8];
        Str255      pPath, wantTitle, wantItem, itemText;
        short       resRef, ref = 0, i, n = 0, ti = 0, ii = 0, p;
        short       menuID = 0, itemIndex = 0, titleX = 0, itemY = 0, menuW = 0;
        short       numItems = 0, off, lastMenu, found = 0;
        long        res = 0, thresh = 200;
        Boolean     itemIsNum = true;
        MenuHandle  mh, mtarget = NULL;
        Handle      mbar;
        Ptr         mp, mi;
        DCtlHandle  dh;
        Point       startPt;
        char        body[260];
        char        frame[320];
        char       *b = body, *f = frame;
        const char *fn = "ABJournalDRVR";
        SetActivity("MENU");
        /* parse "MENU:<title>:<item>" (title up to ':', item to ':' / end) */
        p = 5;
        while (request[p] && request[p] != ':' && request[p] != '\r' && request[p] != '\n' && ti < 255)
            wantTitle[1 + ti++] = request[p++];
        wantTitle[0] = (unsigned char)ti;
        if (request[p] == ':') p++;
        while (request[p] && request[p] != ':' && request[p] != '\r' && request[p] != '\n' && ii < 255)
            wantItem[1 + ii++] = request[p++];
        wantItem[0] = (unsigned char)ii;
        if (ii == 0) itemIsNum = false;
        for (i = 1; i <= ii; i++) if (wantItem[i] < '0' || wantItem[i] > '9') itemIsNum = false;
        mblk[2] = 0;                                    /* poll: stays 0 unless we drive */
        /* resolve the menu by title from the LIVE menu list (header: lastMenu@0,
         * lastRight@2, mbResID@4; then 6-byte entries: MenuHandle@0, menuLeft@4).
         * READ-ONLY -- no driver / journal / MenuSelect touched during resolution. */
        mbar = GetMenuBar();
        if (mbar != NULL) {
            mp = *mbar;
            lastMenu = *(short *)mp;
            for (off = 6; off <= lastMenu && off < 6 + 6 * 40 && !found; off += 6) {
                mh = *(MenuHandle *)(mp + off);
                if (mh != NULL) {
                    mi = *(Handle)mh;                       /* MenuInfo */
                    if (EqualString((StringPtr)(mi + 14), wantTitle, false, false)) {
                        mtarget = mh;
                        menuID  = *(short *)mi;             /* menuID  @0 */
                        menuW   = *(short *)(mi + 2);       /* menuWidth @2 */
                        titleX  = *(short *)(mp + off + 4); /* menuLeft */
                        found   = 1;
                    }
                }
            }
            DisposeHandle(mbar);
        }
        /* resolve the item index (numeric, or by item text) */
        if (found && mtarget != NULL) {
            numItems = CountMItems(mtarget);
            if (itemIsNum) {
                itemIndex = 0;
                for (i = 1; i <= ii; i++) itemIndex = itemIndex * 10 + (wantItem[i] - '0');
            } else {
                short j;
                for (j = 1; j <= numItems; j++) {
                    GetMenuItemText(mtarget, j, itemText);
                    if (EqualString(itemText, wantItem, false, false)) { itemIndex = j; break; }
                }
            }
        }
        if (itemIndex > 0) itemY = 20 + 16 * (itemIndex - 1) + 8;   /* 16px rows below the 20px bar */
        /* DRIVE only a fully-resolved, IN-RANGE target. Invalid input (unknown title
         * or item) falls through here as a pure read-only no-op -- it opens no driver,
         * arms no journal, and calls no MenuSelect, so a typo can never wedge the
         * guest. For a valid target: install the driver LAZILY (OpenDriver first; only
         * OpenResFile if it is not already in the unit table -- avoids re-opening the
         * resource file on every call), save/restore the GrafPort around the modal
         * MenuSelect, and guard it with the interrupt watchdog (a hung tracking loop
         * self-recovers at interrupt time). */
        if (found && itemIndex > 0 && itemIndex <= numItems) {
            GrafPtr savePort;
            if (OpenDriver("\p.ABJournal", &ref) != noErr) {
                for (i = 0; gPrefs.home[i] && n < 254; i++) pPath[1 + n++] = gPrefs.home[i];
                for (i = 0; fn[i] && n < 254; i++)          pPath[1 + n++] = fn[i];
                pPath[0] = (unsigned char)n;
                resRef = OpenResFile(pPath);
                OpenDriver("\p.ABJournal", &ref);
            }
            dh = (DCtlHandle)GetDCtlEntry(ref);
            mblk[0] = ((long)itemY << 16) | ((long)(titleX + (menuW > 24 ? menuW / 2 : 12)) & 0xFFFF);
            mblk[1] = thresh;
            mblk[2] = 0; mblk[3] = 0; mblk[4] = 0; mblk[5] = 0; mblk[6] = 0;
            mblk[7] = 0;                                 /* mode 0 = menu */
            if (dh) (**dh).dCtlStorage = (Handle)mblk;
            startPt.v = 10; startPt.h = titleX + 4;      /* the menu title on the bar */
            GetPort(&savePort);
            ArmJournalWatchdog(3000);                    /* interrupt-disarm if MenuSelect hangs */
            *(volatile short *)0x08DEL = -1;            /* arm playback */
            res = MenuSelect(startPt);
            *(volatile short *)0x08DEL = 0;             /* disarm */
            CancelJournalWatchdog();
            SetPort(savePort);
        }
        b = StatStr(b, "menu found=");   b = StatDec(b, (long)found);
        b = StatStr(b, " menuID=");      b = StatDec(b, (long)menuID);
        b = StatStr(b, " item=");        b = StatDec(b, (long)itemIndex);
        b = StatStr(b, " nItems=");      b = StatDec(b, (long)numItems);
        b = StatStr(b, " titleX=");      b = StatDec(b, (long)titleX);
        b = StatStr(b, " itemY=");       b = StatDec(b, (long)itemY);
        b = StatStr(b, " selID=");       b = StatDec(b, (long)((res >> 16) & 0xFFFF));
        b = StatStr(b, " selItem=");     b = StatDec(b, (long)(res & 0xFFFF));
        b = StatStr(b, " poll=");        b = StatDec(b, mblk[2]);
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body));
        *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount();
        gTXCount++;
        if (res != 0) HandleMenuCommand(res);           /* perform the chosen command */
        return true;
    }

    /* ---- Route B: global _MenuSelect trap patch (foreign-app menu driving) ----
     * A head patch on _MenuSelect ($A93D) in the system heap (layout: mspatch.a,
     * offsets +2 Magic 'MS', +4 Armed, +6 OneShot, +8 Result menuID<<16|item,
     * +12 Real, +16 Calls, +20 Hits, +24 LastRes). Installed by the RESIDENT
     * daemon (ToolServer reverts a trap patch an MPW tool makes on exit). When
     * armed, the next MenuSelect in ANY context returns Result WITHOUT the
     * tracking loop, so a posted menu-bar mouseDown makes the FRONT app dispatch
     * that menu command -- no journal, no daemon self-foreground (Route A's crash
     * mechanisms). See docs/JOURNALING_MENU_BY_NAME.md. */
    if (strncmp(request, "MSINSTALL", 9) == 0) {
        Str255        pPath;
        short         resRef, i, n = 0;
        Handle        h;
        Size          sz;
        Ptr           blk;
        unsigned long real, live;
        const char   *fn = "ABMenuPatch";
        char body[220], frame[300];
        char *b = body, *f = frame;
        SetActivity("MSINSTALL");
        if (gMSPatch == 0L) {
            /* Prefer the boot INIT's GLOBAL block (found by heap scan) over
             * installing our own process-local copy -- only the INIT's patch
             * reaches a FOREIGN app's MenuSelect. */
            gMSPatch = FindMSPatch();
            if (gMSPatch != 0L) {
                b = StatStr(b, "adopted INIT patch blk="); b = StatHex(b, (unsigned long)gMSPatch);
                b = StatStr(b, " calls=");  b = StatDec(b, *(long *)((char *)gMSPatch + 16));
                b = StatStr(b, " hits=");   b = StatDec(b, *(long *)((char *)gMSPatch + 20));
                goto msinstall_reply;
            }
        }
        if (gMSPatch != 0L) {
            b = StatStr(b, "already installed blk="); b = StatHex(b, (unsigned long)gMSPatch);
            b = StatStr(b, " calls=");                b = StatDec(b, *(long *)((char *)gMSPatch + 16));
        } else {
            for (i = 0; gPrefs.home[i] && n < 254; i++) pPath[1 + n++] = gPrefs.home[i];
            for (i = 0; fn[i] && n < 254; i++)          pPath[1 + n++] = fn[i];
            pPath[0] = (unsigned char)n;
            resRef = OpenResFile(pPath);
            if (resRef == -1) { b = StatStr(b, "OpenResFile failed err="); b = StatDec(b, ResError()); }
            else {
                h = Get1Resource('MSPT', 128);
                if (h == 0L) { b = StatStr(b, "no MSPT 128 err="); b = StatDec(b, ResError()); }
                else {
                    HNoPurge(h); LoadResource(h);
                    sz  = GetHandleSize(h);
                    blk = NewPtrSys(sz);
                    if (blk == 0L) { b = StatStr(b, "NewPtrSys failed"); }
                    else {
                        BlockMove(*h, blk, sz);
                        if (*(short *)(blk + 2) != (short)0x4D53) {
                            b = StatStr(b, "magic mismatch");   /* leave block; harmless */
                        } else {
                            real = (unsigned long)NGetTrapAddress(_MenuSelect, ToolTrap);
                            *(unsigned long *)(blk + 12) = real;
                            NSetTrapAddress((UniversalProcPtr)blk, _MenuSelect, ToolTrap);
                            live = (unsigned long)NGetTrapAddress(_MenuSelect, ToolTrap);
                            gMSPatch = blk;
                            b = StatStr(b, "installed blk="); b = StatHex(b, (unsigned long)blk);
                            b = StatStr(b, " real=");         b = StatHex(b, real);
                            b = StatStr(b, (live == (unsigned long)blk) ? " head=YES" : " head=NO");
                        }
                    }
                }
                CloseResFile(resRef);
            }
        }
msinstall_reply:
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body)); *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    if (strncmp(request, "MSREAD", 6) == 0) {
        char body[220], frame[300];
        char *b = body, *f = frame;
        SetActivity("MSREAD");
        if (gMSPatch == 0L) { b = StatStr(b, "not installed"); }
        else {
            Ptr p = gMSPatch;
            unsigned long live = (unsigned long)NGetTrapAddress(_MenuSelect, ToolTrap);
            b = StatStr(b, "blk=");     b = StatHex(b, (unsigned long)p);
            b = StatStr(b, " calls=");  b = StatDec(b, *(long *)(p + 16));
            b = StatStr(b, " hits=");   b = StatDec(b, *(long *)(p + 20));
            b = StatStr(b, " armed=");  b = StatDec(b, *(short *)(p + 4));
            b = StatStr(b, " lastRes="); b = StatHex(b, *(unsigned long *)(p + 24));
            b = StatStr(b, (live == (unsigned long)p) ? " head=YES" : " head=NO");
        }
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body)); *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    if (strncmp(request, "MSDRIVE:", 8) == 0) {
        char body[220], frame[300];
        char *b = body, *f = frame;
        short menuID = 0, item = 0, p2 = 8;
        SetActivity("MSDRIVE");
        while (request[p2] >= '0' && request[p2] <= '9') menuID = menuID * 10 + (request[p2++] - '0');
        if (request[p2] == ':') p2++;
        while (request[p2] >= '0' && request[p2] <= '9') item = item * 10 + (request[p2++] - '0');
        if (gMSPatch == 0L) { b = StatStr(b, "not installed (run MSINSTALL)"); }
        else if (menuID == 0 || item == 0) { b = StatStr(b, "bad args (MSDRIVE:<menuID>:<item>)"); }
        else {
            Ptr p = gMSPatch;
            *(unsigned long *)(p + 8) = ((unsigned long)menuID << 16) | (unsigned long)item;
            *(short *)(p + 6) = 1;                       /* OneShot */
            *(short *)(p + 4) = 1;                       /* Armed */
            InjectClick(40, 10);                         /* menu-bar mouseDown -> front app MenuSelect */
            b = StatStr(b, "armed menuID="); b = StatDec(b, menuID);
            b = StatStr(b, " item=");        b = StatDec(b, item);
            b = StatStr(b, " posted menu-bar click (MSREAD for hits)");
        }
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body)); *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* HANGKILL / HANGKILL:<seconds>: the dead-man switch's state, or a limit for this session (the prefs
     * file's value comes back when HANGKILL= in it changes). */
    if (strcmp(request, "HANGKILL") == 0 || strncmp(request, "HANGKILL:", 9) == 0) {
        HangKillVerb(conn, request);
        return true;
    }

    /* PTRPLAY / PTRSTAT / PTRSTOP: the virtual mouse, in its own function (SC's code generator gave up on
     * ProcessRequest with the block inline: "Internal error compiling ProcessRequest", 2026-12-05). */
    if (strncmp(request, "PTRPLAY:", 8) == 0 || strcmp(request, "PTRSTAT") == 0 || strcmp(request, "PTRSTOP") == 0) {
        PtrVerb(conn, request);
        return true;
    }

    if (strncmp(request, "MSUNINSTALL", 11) == 0) {
        char body[220], frame[300];
        char *b = body, *f = frame;
        SetActivity("MSUNINSTALL");
        if (gMSPatch == 0L) { b = StatStr(b, "not installed"); }
        else {
            unsigned long live = (unsigned long)NGetTrapAddress(_MenuSelect, ToolTrap);
            unsigned long real = *(unsigned long *)((char *)gMSPatch + 12);
            if (live != (unsigned long)gMSPatch) {
                b = StatStr(b, "NOT head - refusing; live="); b = StatHex(b, live);
            } else {
                NSetTrapAddress((UniversalProcPtr)real, _MenuSelect, ToolTrap);
                gMSPatch = 0L;                            /* leave block resident (no dispose race) */
                b = StatStr(b, "uninstalled; $A93D restored to "); b = StatHex(b, real);
            }
        }
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body)); *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount(); gTXCount++;
        return true;
    }

    /* JSAFE verb: validate the interrupt-driven journaling watchdog IN ISOLATION,
     * safely, before pointing it at a modal call. Installs the driver (so JournalRef
     * is valid), primes the watchdog to disarm in ~1500ms, arms JournalFlag, then
     * spins reading JournalFlag + RAW low-mem Ticks ($016A, interrupt-updated -- NOT
     * TickCount(), which is itself journaled) with a 5s self-timeout. So even if the
     * watchdog fails the daemon's own spin self-recovers -- JSAFE cannot hard-hang.
     * Reports elapsed ticks: ~90 (1.5s) = watchdog FIRED (PASS); ~300 (5s) = watchdog
     * failed (daemon self-timed-out). No modal call -> nothing left open. */
    if (strncmp(request, "JSAFE", 5) == 0 &&
        (request[5] == '\0' || request[5] == '\r' || request[5] == '\n')) {
        static long tblk[8];
        Str255      pPath;
        short       resRef, ref = 0, i, n = 0, jf;
        OSErr       oe;
        long        startT, elapsed;
        DCtlHandle  dh;
        char        body[160];
        char        frame[220];
        char       *b = body, *f = frame;
        const char *fn = "ABJournalDRVR";
        SetActivity("JSAFE");
        for (i = 0; gPrefs.home[i] && n < 254; i++) pPath[1 + n++] = gPrefs.home[i];
        for (i = 0; fn[i] && n < 254; i++)          pPath[1 + n++] = fn[i];
        pPath[0] = (unsigned char)n;
        resRef = OpenResFile(pPath);
        oe = OpenDriver("\p.ABJournal", &ref);
        dh = (DCtlHandle)GetDCtlEntry(ref);
        tblk[0] = 0; tblk[1] = 999999L;     /* huge thresh: in-driver safety won't fire */
        tblk[2] = 0; tblk[3] = 0; tblk[4] = 0; tblk[5] = 0; tblk[6] = 0; tblk[7] = 0;
        if (dh) (**dh).dCtlStorage = (Handle)tblk;
        ArmJournalWatchdog(1500);           /* interrupt-disarm in ~1.5s */
        startT = *(volatile long *)0x016AL;
        *(volatile short *)0x08DEL = -1;    /* arm playback */
        while (*(volatile short *)0x08DEL != 0 &&
               (*(volatile long *)0x016AL - startT) < 300) { }   /* watchdog OR 5s */
        elapsed = *(volatile long *)0x016AL - startT;
        jf = *(volatile short *)0x08DEL;
        *(volatile short *)0x08DEL = 0;     /* ensure disarmed */
        CancelJournalWatchdog();
        b = StatStr(b, "jsafe openErr="); b = StatDec(b, (long)oe);
        b = StatStr(b, " elapsedTicks="); b = StatDec(b, elapsed);
        b = StatStr(b, " flagAtExit=");  b = StatDec(b, (long)jf);
        b = StatStr(b, " result=");
        b = StatStr(b, (elapsed < 200) ? "PASS-watchdog-fired" : "FAIL-self-timeout");
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body));
        *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* JPROBE verb: FEASIBILITY SPIKE for cross-process (front-app) menu driving.
     * The open question: with journal playback armed, does the BACKGROUND daemon's own
     * WaitNextEvent grab the injected mouseDown (so the daemon steals its own journal
     * events -> cross-process is blocked, only its OWN menus are driveable), or does the
     * event go elsewhere (a front app's event loop -> cross-process is feasible)?
     * We arm the driver to feed a menu-bar mouseDown continuously (mode 1, huge thresh so
     * it never auto-releases), then the daemon calls WaitNextEvent a few bounded times and
     * records what IT receives. Freeze-safe: interrupt watchdog (~1.5s) + a raw-Ticks
     * self-timeout (200t) + NO modal call -> nothing can stay open. Reports: is the daemon
     * itself front (selfFront); driver poll/jcEvent counts (did the ROM consult the driver);
     * how many of the daemon's own WNE calls returned an event (wneHits) and the first
     * one's what/where; and whether any was a mouseDown at our injected point (gotMD). */
    if (strncmp(request, "JPROBE", 6) == 0 &&
        (request[6] == '\0' || request[6] == '\r' || request[6] == '\n')) {
        static long pblk[8];
        Str255      pPath;
        EventRecord ev;
        ProcessSerialNumber selfPSN, frontPSN;
        Boolean     selfFront = false, gotMD = false;
        short       resRef, ref = 0, i, n = 0, wneHits = 0;
        long        firstWhat = -1, firstWhere = 0, startT;
        OSErr       oe;
        DCtlHandle  dh;
        char        body[200];
        char        frame[260];
        char       *b = body, *f = frame;
        const char *fn = "ABJournalDRVR";
        SetActivity("JPROBE");
        for (i = 0; gPrefs.home[i] && n < 254; i++) pPath[1 + n++] = gPrefs.home[i];
        for (i = 0; fn[i] && n < 254; i++)          pPath[1 + n++] = fn[i];
        pPath[0] = (unsigned char)n;
        resRef = OpenResFile(pPath);
        oe = OpenDriver("\p.ABJournal", &ref);
        dh = (DCtlHandle)GetDCtlEntry(ref);
        if (GetCurrentProcess(&selfPSN) == noErr && GetFrontProcess(&frontPSN) == noErr)
            SameProcess(&frontPSN, &selfPSN, &selfFront);
        pblk[0] = (10L << 16) | (40L & 0xFFFF);   /* itemPt = a menu-bar point (v=10,h=40) */
        pblk[1] = 999999L;                        /* huge thresh: driver keeps feeding mouseDown, never auto-mouseUp */
        pblk[2] = 0; pblk[3] = 0; pblk[4] = 0; pblk[5] = 0; pblk[6] = 0;
        pblk[7] = 1;                              /* mode 1: jcEvent -> mouseDown (pre-release) */
        if (dh) (**dh).dCtlStorage = (Handle)pblk;
        ArmJournalWatchdog(1500);
        startT = *(volatile long *)0x016AL;
        *(volatile short *)0x08DEL = -1;          /* arm playback */
        for (i = 0; i < 8 && (*(volatile short *)0x08DEL != 0) &&
                    (*(volatile long *)0x016AL - startT) < 200; i++) {
            if (WaitNextEvent(everyEvent, &ev, 2L, NULL)) {
                wneHits++;
                if (firstWhat < 0) { firstWhat = ev.what; firstWhere = ((long)ev.where.v << 16) | (ev.where.h & 0xFFFF); }
                if (ev.what == mouseDown) gotMD = true;
            }
        }
        *(volatile short *)0x08DEL = 0;           /* disarm */
        CancelJournalWatchdog();
        b = StatStr(b, "jprobe openErr="); b = StatDec(b, (long)oe);
        b = StatStr(b, " selfFront=");  b = StatDec(b, selfFront ? 1 : 0);
        b = StatStr(b, " poll=");       b = StatDec(b, pblk[2]);
        b = StatStr(b, " jcEvt=");      b = StatDec(b, pblk[5]);
        b = StatStr(b, " wneHits=");    b = StatDec(b, (long)wneHits);
        b = StatStr(b, " firstWhat=");  b = StatDec(b, firstWhat);
        b = StatStr(b, " firstV=");     b = StatDec(b, (long)((firstWhere >> 16) & 0xFFFF));
        b = StatStr(b, " firstH=");     b = StatDec(b, (long)(firstWhere & 0xFFFF));
        b = StatStr(b, " gotMD=");      b = StatDec(b, gotMD ? 1 : 0);
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body));
        *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* JSF[:<thresh>:<item>] verb: journal-drive a modal Standard File (Open) dialog
     * to click a button DETERMINISTICALLY -- the class of thing posted clicks can
     * NEVER reach. Uses SFGetFile (lets us place the dialog + install a dlgHook);
     * the hook (SFCoordHook) reads the target item's real global rect and redirects
     * the journal there, so NO coordinate guessing. item = 1 (Open) or 3 (Cancel,
     * default). Mode 1 (dialog click: mouseDown -> hold -> mouseUp). Reports
     * reply.good + the target coord the hook resolved + the chosen file. Freeze-safe;
     * keep thresh small (~200) -- a big thresh holds the journal armed for minutes. */
    if (strncmp(request, "JSF", 3) == 0 &&
        (request[3] == '\0' || request[3] == '\r' || request[3] == '\n' || request[3] == ':')) {
        static long  sblk[8];
        SFReply      reply;
        Point        where;
        Str255       pPath;
        short        resRef, ref = 0, i, n = 0, k, item = 3;
        OSErr        oe;
        long         thresh = 200, p;
        DCtlHandle   dh;
        char         body[220];
        char         frame[280];
        char        *b = body, *f = frame;
        const char  *fn = "ABJournalDRVR";
        SetActivity("JSF");
        if (request[3] == ':') {
            p = 4; thresh = 0;
            while (request[p] >= '0' && request[p] <= '9') thresh = thresh * 10 + (request[p++] - '0');
            if (request[p] == ':') { p++; item = 0; while (request[p] >= '0' && request[p] <= '9') item = item * 10 + (request[p++] - '0'); }
        }
        for (i = 0; gPrefs.home[i] && n < 254; i++) pPath[1 + n++] = gPrefs.home[i];
        for (i = 0; fn[i] && n < 254; i++)          pPath[1 + n++] = fn[i];
        pPath[0] = (unsigned char)n;
        resRef = OpenResFile(pPath);
        oe = OpenDriver("\p.ABJournal", &ref);
        dh = (DCtlHandle)GetDCtlEntry(ref);
        sblk[0] = 0;                 /* placeholder; the dlgHook redirects it to the item */
        sblk[1] = thresh;
        sblk[2] = 0; sblk[3] = 0; sblk[4] = 0; sblk[5] = 0; sblk[6] = 0;
        sblk[7] = 1;                 /* mode 1 = dialog click */
        if (dh) (**dh).dCtlStorage = (Handle)sblk;
        gSFBlk = sblk; gSFItem = item;      /* the hook steers this block to <item> */
        where.v = 90; where.h = 100;        /* dialog top-left (global) */
        reply.good = false;
        /* FOREGROUND the daemon around SFGetFile. As a background app its modal
         * ModalDialog gets NO events (they route to the front Finder), so it spins
         * at 100% forever -- a freeze the journal watchdog can't fix (it's not the
         * journal). SetFrontProcess is ASYNCHRONOUS: the layer switch only lands
         * when the current front app next yields through the Event Manager. Since
         * ModalDialog busy-loops on GetNextEvent (never WaitNextEvent) and journal
         * playback intercepts event fetch, entering the modal immediately means the
         * switch never completes -- the daemon never truly becomes front, the dialog
         * gets no events, and it spins undismissable.  So: request the switch, then
         * PUMP WaitNextEvent (yielding) until GetFrontProcess confirms we ARE front,
         * bounded to ~2 s.  Only if confirmed front do we arm the journal + open the
         * modal.  If we never become front, we BAIL before SFGetFile -- a failed
         * switch can never peg the CPU. Restore the prior front app afterwards. */
        {
            ProcessSerialNumber selfPSN, prevPSN, frontPSN;
            Boolean     haveSelf = (GetCurrentProcess(&selfPSN) == noErr);
            Boolean     havePrev = (GetFrontProcess(&prevPSN) == noErr);
            Boolean     amFront = false;
            short       guard;
            EventRecord ev;
            if (haveSelf) {
                SetFrontProcess(&selfPSN);
                for (guard = 0; guard < 60 && !amFront; guard++) {
                    Boolean same = false;
                    WaitNextEvent(everyEvent, &ev, 2L, NULL);   /* yield ~2 ticks so MultiFinder switches */
                    if (GetFrontProcess(&frontPSN) == noErr)
                        SameProcess(&frontPSN, &selfPSN, &same);
                    amFront = same;
                }
            }
            sblk[6] = amFront ? 1 : 0;           /* reported as front= in the reply */
            if (amFront) {
                ArmJournalWatchdog(3000);        /* interrupt-disarm after 3s if we still hang */
                *(volatile short *)0x08DEL = -1;
                SFGetFile(where, "\p", NULL, -1, NULL, (DlgHookUPP)SFCoordHook, &reply);
                *(volatile short *)0x08DEL = 0;
                CancelJournalWatchdog();
            }
            if (havePrev) SetFrontProcess(&prevPSN);  /* hand the front back to Finder */
        }
        gSFBlk = NULL;
        b = StatStr(b, "jsf openErr="); b = StatDec(b, (long)oe);
        b = StatStr(b, " item=");  b = StatDec(b, (long)item);
        b = StatStr(b, " front="); b = StatDec(b, sblk[6]);
        b = StatStr(b, " good=");  b = StatDec(b, reply.good ? 1 : 0);
        b = StatStr(b, " poll=");  b = StatDec(b, sblk[2]);
        b = StatStr(b, " tgtV="); b = StatDec(b, (long)((sblk[0] >> 16) & 0xFFFF));
        b = StatStr(b, " tgtH="); b = StatDec(b, (long)(sblk[0] & 0xFFFF));
        if (reply.good) {
            b = StatStr(b, " file=");
            for (k = 1; k <= reply.fName[0] && k < 40; k++) *b++ = reply.fName[k];
        }
        *b = '\0';
        f = StatStr(f, "STATUS:0\rSTDOUT:"); f = StatDec(f, (long)(b - body));
        *f++ = '\r';
        f = StatStr(f, body); f = StatStr(f, "\rSTDERR:0\r\r");
        ABSend(conn, frame, (long)(f - frame));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* AESEND verb: send an arbitrary Apple Event and harvest its reply.
     * AESEND:<targetHex8>:<classHex8>:<idHex8>:<doLen>[:<waitTicks>]\n<directObjectBytes>
     * (length-framed; the reply rides the normal command response path).
     *
     * waitTicks is OPTIONAL and new — an older host omits it and gets
     * AE_SEND_DEFAULT_TIMEOUT, which is the interactive bound, not the five
     * minutes this verb used to inherit from 'dosc'. 0 means "do not wait at
     * all" (kAENoReply): the honest choice for an event whose 'aete' declares
     * its reply 'null', and the one that cannot starve the guest. */
    /* AEDESC (0.8d69) has the same header; its payload is a descriptor tree
     * (every parameter, object specifiers included) instead of the text of a
     * direct object, and the reply comes back as a hex-encoded tree. */
    if (strncmp(request, PROTO_AESEND, strlen(PROTO_AESEND)) == 0
            || strncmp(request, PROTO_AEDESC, strlen(PROTO_AEDESC)) == 0) {
        OSType tgt, cls, eid;
        Boolean asTree = (request[2] == 'D');   /* AEDESC vs AESEND */
        long p = (long)strlen(PROTO_AESEND);    /* both prefixes are 7 characters */
        long doLen = 0, headerEnd, total;
        long waitTicks = -1;                    /* -1 = caller stated no bound */
        SetActivity(asTree ? "AEDESC" : "AESEND");
        tgt = ParseHexType(request + p); p += 8;
        if (request[p] == ':') p++;
        cls = ParseHexType(request + p); p += 8;
        if (request[p] == ':') p++;
        eid = ParseHexType(request + p); p += 8;
        if (request[p] == ':') p++;
        while (request[p] >= '0' && request[p] <= '9') doLen = doLen * 10 + (request[p++] - '0');
        if (request[p] == ':') {
            p++;
            waitTicks = 0;
            while (request[p] >= '0' && request[p] <= '9')
                waitTicks = waitTicks * 10 + (request[p++] - '0');
        }
        if (request[p] == '\n' || request[p] == '\r') p++;
        headerEnd = p;
        total = headerEnd + doLen;
        /* Top up if the direct object arrived fragmented (bounded by the buffer). */
        if (total > requestLen && total <= MAX_COMMAND_LENGTH + 256) {
            unsigned long lastProgress = TickCount();
            while (requestLen < total) {
                long chunk = 0;
                OSStatus rerr = ABRecv(conn, request + requestLen,
                                            (MAX_COMMAND_LENGTH + 256) - requestLen, &chunk);
                if (rerr == noErr && chunk > 0) { requestLen += chunk; lastProgress = TickCount(); }
                else if (rerr == kABNoData) { if (TickCount() - lastProgress > 600) break; SystemTask(); }
                else break;
            }
        }
        if (doLen > requestLen - headerEnd) doLen = requestLen - headerEnd;
        if (doLen < 0) doLen = 0;
        if (asTree)
            ExecuteDescEvent(tgt, cls, eid, request + headerEnd, doLen, waitTicks, &cmdResult);
        else
            ExecuteAppleEvent(tgt, cls, eid, request + headerEnd, doLen, waitTicks, &cmdResult);
        err = SendCommandResult(conn, &cmdResult);
        if (cmdResult.exitCode != 0) {
            if (asTree) NoteErrCode("AEDESC", cmdResult.exitCode);
            else        NoteErrCode("AESEND", cmdResult.exitCode);
        }
        gLastTX = TickCount();
        gTXCount++;
        CleanupCommandResult(&cmdResult);
        if (err != noErr) {
            SetActivity("send failed - reconnecting");
            return false;
        }
        return true;
    }

    /* CLIPGET verb: return the guest's 'TEXT' scrap (clipboard) as the reply.
     * Basilisk II mirrors this scrap with the host pasteboard, so it doubles as a
     * host<->guest text side-channel. CLIPGET:<type> (0.8d74) reads another scrap
     * type, e.g. CLIPGET:PICT - the bytes as they are; the host base64s them. */
    if (strncmp(request, PROTO_CLIPGET, strlen(PROTO_CLIPGET)) == 0 &&
        (request[7] == '\0' || request[7] == '\r' || request[7] == '\n' ||
         (request[7] == ':' && requestLen >= 12))) {
        Handle h;
        long n;
        ResType st = 'TEXT';
        if (request[7] == ':')
            st = ((ResType)(unsigned char)request[8] << 24) | ((ResType)(unsigned char)request[9] << 16) |
                 ((ResType)(unsigned char)request[10] << 8) | (ResType)(unsigned char)request[11];
        SetActivity("CLIPGET");
        cmdResult.exitCode = 0;
        cmdResult.outData = NULL;
        cmdResult.outLen = 0;
        cmdResult.errData[0] = '\0';
        h = NewHandle(0);
        if (h != NULL) {
            n = ReadFrontScrap(h, st);         /* the FRONT app's scrap: >=0 length, or negative error */
            if (n >= 0) { cmdResult.outData = h; cmdResult.outLen = n; }
            else { DisposeHandle(h); }         /* no TEXT on the scrap: empty reply */
        }
        err = SendCommandResult(conn, &cmdResult);
        if (cmdResult.exitCode != 0) NoteErrCode("CLIPGET", cmdResult.exitCode);
        gLastTX = TickCount();
        gTXCount++;
        CleanupCommandResult(&cmdResult);
        if (err != noErr) { SetActivity("send failed - reconnecting"); return false; }
        return true;
    }

    /* CLIPSET verb: replace the guest scrap. CLIPSET:<len>\n<bytes> sets 'TEXT';
     * CLIPSET:<type>:<len>\n<bytes> (0.8d74) another type, e.g. 'PICT'. The bytes
     * go into a Handle of their own, read straight from the link: the request
     * buffer holds MAX_COMMAND_LENGTH (8 KB), and a picture is larger than that -
     * so was every text over 8 KB, cut short in silence before 0.8d74. */
    if (strncmp(request, PROTO_CLIPSET, strlen(PROTO_CLIPSET)) == 0) {
        long p = (long)strlen(PROTO_CLIPSET);
        long clipLen = 0, headerEnd, have;
        ResType st = 'TEXT';
        Handle clip = NULL;
        OSErr serr;
        SetActivity("CLIPSET");
        if (requestLen >= p + 5 && request[p + 4] == ':' && !(request[p] >= '0' && request[p] <= '9')) {
            st = ((ResType)(unsigned char)request[p] << 24) | ((ResType)(unsigned char)request[p + 1] << 16) |
                 ((ResType)(unsigned char)request[p + 2] << 8) | (ResType)(unsigned char)request[p + 3];
            p += 5;
        }
        while (request[p] >= '0' && request[p] <= '9') clipLen = clipLen * 10 + (request[p++] - '0');
        if (request[p] == '\n' || request[p] == '\r') p++;
        headerEnd = p;
        if (clipLen < 0) clipLen = 0;
        clip = NewHandle(clipLen);
        if (clip == NULL) {
            /* the bytes are still on the link: read them off, or the next reply is theirs */
            long left = clipLen - (requestLen - headerEnd), chunk;
            unsigned long lastProgress = TickCount();
            while (left > 0) {
                chunk = 0;
                if (ABRecv(conn, request, left > MAX_COMMAND_LENGTH ? MAX_COMMAND_LENGTH : left, &chunk) == noErr
                    && chunk > 0) { left -= chunk; lastProgress = TickCount(); }
                else if (TickCount() - lastProgress > 600) break;
                else SystemTask();
            }
            strcpy(responseBuffer, "STATUS:-1\rSTDOUT:0\rSTDERR:26\rCLIPSET: not enough memory\r\r");
            NoteErr("clipboard");
            ABSend(conn, responseBuffer, strlen(responseBuffer));
            gLastTX = TickCount();
            gTXCount++;
            return true;
        }
        have = requestLen - headerEnd;
        if (have > clipLen) have = clipLen;
        if (have > 0) BlockMoveData(request + headerEnd, *clip, have);
        HLock(clip);
        {
            unsigned long lastProgress = TickCount();
            while (have < clipLen) {
                long chunk = 0;
                OSStatus rerr = ABRecv(conn, *clip + have, clipLen - have, &chunk);
                if (rerr == noErr && chunk > 0) { have += chunk; lastProgress = TickCount(); }
                else if (rerr == kABNoData) { if (TickCount() - lastProgress > 600) break; SystemTask(); }
                else break;
            }
        }
        if (have < clipLen) {
            /* the link stalled: a cut picture is not a picture, and a cut text is a silent loss */
            HUnlock(clip);
            DisposeHandle(clip);
            strcpy(responseBuffer, "STATUS:-1\rSTDOUT:0\rSTDERR:34\rCLIPSET: link stalled, nothing set\r\r");
            NoteErr("clipboard");
            ABSend(conn, responseBuffer, strlen(responseBuffer));
            gLastTX = TickCount();
            gTXCount++;
            return true;
        }
        /* Write AS the front process, then hand the front back: the switch away
         * carries the daemon's changed scrap to the application that returns.
         * Writing first and switching after lost the text on System 7.0 -- the
         * switch IN handed the daemon the front app's old scrap over it. */
        (void)ScrapTakeFront();
        ZeroScrap();
        serr = (OSErr)PutScrap(clipLen, st, *clip);
        (void)ScrapGiveBack();         /* always: a failed PutScrap still returns the front */
        HUnlock(clip);
        DisposeHandle(clip);
        if (serr == noErr) {
            char body[64], *b; long blen;
            /* ClipSet f=<1 ok|0 no|err> b=<1|0|err> t=<ticks> -- the two legs of the front round-trip */
            strcpy(body, "ClipSet f="); b = body + strlen(body); b = StatDec(b, (long)gPropFront);
            strcpy(b, " b="); b += 3; b = StatDec(b, (long)gPropBack);
            strcpy(b, " t="); b += 3; b = StatDec(b, (long)gPropTicks); *b = 0;
            blen = (long)strlen(body);
            strcpy(responseBuffer, "STATUS:0\rSTDOUT:"); b = responseBuffer + strlen(responseBuffer);
            b = StatDec(b, blen); *b++ = '\r'; strcpy(b, body); b += blen; strcpy(b, "\rSTDERR:0\r\r");
        }
        else {
            /* Braced 2026-11-22: unbraced, NoteErr ran after EVERY CLIPSET, so each
             * successful one counted an error and set lasterr=clipboard. */
            strcpy(responseBuffer, "STATUS:-1\rSTDOUT:0\rSTDERR:14\rPutScrap error\r\r");
            NoteErr("clipboard");
        }
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        gLastTX = TickCount();
        gTXCount++;
        return true;
    }

    /* WRITEFILE: verb: receive a file (both forks + type/creator) and stream it
     * to disk. Binary-clean, length-framed, not COMMAND-wrapped. */
    if (strncmp(request, PROTO_WRITEFILE, strlen(PROTO_WRITEFILE)) == 0) {
        Boolean ok;
        SetActivity("WRITEFILE");
        ok = WriteFileVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* READFILE/R: verb: one byte range of the resource fork (an 'aete' without the rest). */
    if (strncmp(request, PROTO_READRANGE, strlen(PROTO_READRANGE)) == 0) {
        Boolean ok;
        SetActivity("READFILE/R");
        ok = ReadRangeVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* READFILE: verb: stream a file's forks back to the host. */
    if (strncmp(request, PROTO_READFILE, strlen(PROTO_READFILE)) == 0) {
        Boolean ok;
        SetActivity("READFILE");
        ok = ReadFileVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* LISTDIR: verb: native directory listing via PBGetCatInfo (no ToolServer);
     * FIND: (0.8d86), the catalog search, shares the branch. Not a block of its
     * own because ProcessRequest is at SC's limit -- one more block and SC stops
     * with "Internal error compiling ProcessRequest" (measured again 2026-12-16). */
    if (IsListOrFindVerb(request)) {
        Boolean ok;
        ok = ListOrFindVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* TREE:/TREE/F:/TREE/U:/TREE/F/U: verb: the folder tree, walked in the
     * daemon (fileio.c). */
    if (strncmp(request, PROTO_TREE, strlen(PROTO_TREE)) == 0 ||
        strncmp(request, PROTO_TREEOPT, strlen(PROTO_TREEOPT)) == 0) {
        Boolean ok;
        SetActivity("TREE");
        ok = TreeVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* PROCLIST: verb: the running processes via GetNextProcess (no ToolServer,
     * no GUI). Checked BEFORE DISKINFO only for tidiness — the prefixes differ. */
    if (strncmp(request, PROTO_PROCLIST, strlen(PROTO_PROCLIST)) == 0) {
        Boolean ok;
        SetActivity("PROCLIST");
        ok = ProcListVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* DISKINFO: verb: volume totals via PBHGetVInfo (no ToolServer). */
    if (strncmp(request, PROTO_DISKINFO, strlen(PROTO_DISKINFO)) == 0) {
        Boolean ok;
        SetActivity("DISKINFO");
        ok = DiskInfoVerb(conn, request, requestLen);
        ShowDiskInfoRequest(request);   /* and on screen, not only to the host */
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* MEMREAD: verb: read-only RAM/ROM for the host's disassembler (legacy PoC P1). */
    if (strncmp(request, PROTO_MEMREAD, strlen(PROTO_MEMREAD)) == 0) {
        Boolean ok;
        SetActivity("MEMREAD");
        ok = MemReadVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* CORE verb: the ABCore control block, CORE:ARM:<hex> / CORE:DISARM (legacy PoC P2). Exactly CORE or CORE:...
     * TRACE:READ/TRACE:FILTER (P3) take the same branch - CoreVerb hands them on. The match is a function because
     * ProcessRequest is at SC's limit: one more block, or one more || here, and SC stops with "Internal error
     * compiling ProcessRequest" (CGcntrl.c line 638, 2026-12-10). */
    if (IsCoreVerb(request, requestLen)) {
        Boolean ok;
        SetActivity("CORE");
        ok = CoreVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* SETCLOCK: verb: set (or with no number, read) the Mac's clock (0.8d75). */
    if (strncmp(request, PROTO_SETCLOCK, strlen(PROTO_SETCLOCK)) == 0) {
        Boolean ok;
        SetActivity("SETCLOCK");
        ok = SetClockVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* NOTIFY: verb: a notice for the person at the Mac (Notification Manager). */
    if (strncmp(request, PROTO_NOTIFY, strlen(PROTO_NOTIFY)) == 0) {
        Boolean ok;
        SetActivity("NOTIFY");
        ok = NotifyVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* MONITOR: verb: hide/show the Verbose window (it covers the desktop). */
    if (strncmp(request, PROTO_MONITOR, strlen(PROTO_MONITOR)) == 0) {
        Boolean ok;
        SetActivity("MONITOR");
        ok = MonitorVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* NBPLOOK: verb: AppleTalk name lookup (no Chooser, no ToolServer). */
    if (strncmp(request, PROTO_NBPLOOK, strlen(PROTO_NBPLOOK)) == 0) {
        Boolean ok;
        SetActivity("NBPLOOK");
        ok = NbpLookupVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* AFPMOUNT/AFPUNMOUNT verbs: mount an AppleShare volume with no Chooser. */
    if (strncmp(request, PROTO_AFPMOUNT, strlen(PROTO_AFPMOUNT)) == 0) {
        Boolean ok;
        SetActivity("AFPMOUNT");     /* never the arguments: they hold a password */
        ok = AfpMountVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }
    if (strncmp(request, PROTO_AFPUNMOUNT, strlen(PROTO_AFPUNMOUNT)) == 0) {
        Boolean ok;
        SetActivity("AFPUNMOUNT");
        ok = AfpUnmountVerb(conn, request, requestLen);
        gLastTX = TickCount();
        gTXCount++;
        return ok;
    }

    /* Parse command */
    result = ParseCommand(request, command, &commandLength);
    if (result != kBridgeNoErr) {
        strcpy(responseBuffer, "STATUS:-1\nSTDOUT:0\n\nSTDERR:22\nInvalid command format\n\n"); NoteErr("badreq");
        ABSend(conn, responseBuffer, strlen(responseBuffer));
        StatusMessage("Invalid command format");

        /* Mark TX activity */
        gLastTX = TickCount();
        gTXCount++;

        return true;
    }

    /* Top bar = the command being run; console body = "> command" (input). */
    SetActivity(command);
    {
        char m[LOG_W]; short k;
        m[0] = '>'; m[1] = ' ';
        for (k = 0; command[k] && k < LOG_W - 3; k++) m[2 + k] = command[k];
        m[2 + k] = '\0';
        AddLogLine(m, 2);   /* kind 2 = command -> shown bold in the console */
    }

    /* Execute command */
    result = ExecuteCommand(command, &cmdResult);

    /* Console body = the command's output — EVERY line, so multi-line listings
     * (Files, Catenate, ...) show in full in the Verbose window, not just the
     * first line. Capped so a huge output can't flood the rolling log; the log
     * buffer itself keeps only the last LOG_LINES anyway. */
    {
        char o[LOG_W];
        short k;
        if (cmdResult.outData && cmdResult.outLen > 0) {
            char *p = *cmdResult.outData;
            long n = cmdResult.outLen;
            long j = 0;
            short emitted = 0;
            while (j < n && emitted < CONSOLE_MAX_LINES) {
                k = 0;
                while (j < n && p[j] != '\r' && p[j] != '\n' && k < LOG_W - 1)
                    o[k++] = p[j++];
                o[k] = '\0';
                StatusMessage(o);
                emitted++;
                /* skip the line terminator (and a paired CR/LF) */
                if (j < n && (p[j] == '\r' || p[j] == '\n')) {
                    char t = p[j++];
                    if (j < n && ((t == '\r' && p[j] == '\n') ||
                                  (t == '\n' && p[j] == '\r'))) j++;
                }
            }
            if (j < n) StatusMessage("... (more output not logged)");
        } else if (cmdResult.errData[0]) {
            for (k = 0; cmdResult.errData[k] && k < LOG_W - 1; k++)
                o[k] = cmdResult.errData[k];
            o[k] = '\0';
            StatusMessage(o);
        } else {
            StatusMessage("OK");
        }
    }

    /* Stream response straight from the (possibly multi-MB) result handle. */
    err = SendCommandResult(conn, &cmdResult);
    if (cmdResult.exitCode != 0) NoteErrCode("COMMAND", cmdResult.exitCode);

    /* Mark TX activity */
    gLastTX = TickCount();
    gTXCount++;

    CleanupCommandResult(&cmdResult);

    /* A partial streamed send leaves the host counting bytes that will never
     * line up — every later command would misframe. Signal the caller to drop
     * and re-establish the link instead of limping on a desynced wire. */
    if (err != noErr) {
        StatusMessage("send failed - reconnecting");
        SetActivity("send failed - reconnecting");
        return false;
    }
    return true;
}

/* Reconnection delay in ticks (30 seconds = 1800 ticks) */
#define RECONNECT_DELAY_TICKS  1800

/* Heartbeat watchdog: declare a silent, established link dead after this long
 * with no traffic in either direction. The host PINGs every ~10 s, so 30 s is
 * three missed beats — comfortably above the interval, below a human's patience.
 * (60 ticks/sec.) */
#define HEARTBEAT_WATCHDOG_TICKS  1800

/* NET= hot-swap poll interval: how often the main loop re-reads the transport
 * pref to notice a Control-Panel radio flip / prefs edit. 300 ticks = 5 s — a
 * live switch within a few seconds, at the cost of one small prefs-file read
 * every 5 s while the daemon is otherwise idle. */
#define NET_POLL_TICKS  300

/*
 * Wait for reconnection delay, checking for user abort
 * Returns true if user aborted
 */
static Boolean WaitForReconnect(void)
{
    long startTicks = TickCount();
    long elapsed;

    SetActivity("reconnecting in 30s");

    while ((elapsed = TickCount() - startTicks) < RECONNECT_DELAY_TICKS) {
        SystemTask();
        PublishStats();
        ShowAlive();

        if (CheckUserAbort()) {
            return true;
        }

        /* Update countdown every second */
        if ((elapsed % 60) == 0) {
            long remaining = (RECONNECT_DELAY_TICKS - elapsed) / 60;
            if (remaining > 0 && (elapsed % 60) == 0) {
                /* Show countdown */
            }
        }
    }

    return false;
}

/* How often the full "host missing" help block is repeated in the Verbose log
 * while the daemon keeps retrying. One cycle is ~10 s of connect timeout + 30 s
 * of backoff, so every 8th attempt is a reminder about every 5 minutes: enough
 * that someone opening the window late still learns WHY nothing is happening,
 * without burying the log in boilerplate. */
#define HOSTHINT_REPEAT_EVERY  8

/*
 * Spell out in the Verbose console that the HOST side is missing.
 *
 * The status bar has room for one short line; the log is where actual
 * instructions fit — and the console is the only feedback channel a faceless
 * daemon has when the bridge is down (the host can't be told anything: there is
 * no link to tell it over).
 *
 * We cannot distinguish "host_server.py not running" from "wrong NIC": the
 * host's stealth firewall DROPS SYNs to a closed port instead of returning a
 * RST, so both surface here as a plain timeout. So the text names the likely
 * causes in the order they are worth checking rather than over-claiming one.
 */
/* No host address configured at all — a different situation from "the host does
 * not answer", and it must read differently. There is nothing to retry and
 * nothing to diagnose on the host side: the daemon simply has not been told
 * where to dial. Saying so beats the alternative this replaced, where a seeded
 * address made the daemon connect to whichever machine happened to hold it.
 * Repeats on the same schedule as the unreachable-host hint so a console opened
 * later still shows it, without filling the log. */
static void LogNoHostIPHint(void)
{
    static long sShown = 0;

    sShown++;
    if (sShown == 1 || (sShown % HOSTHINT_REPEAT_EVERY) == 0) {
        StatusMessage("*** NO HOST ADDRESS CONFIGURED - not dialling ***");
        StatusMessage("  the daemon has not been told where the host is, and");
        StatusMessage("  will not guess: a wrong address that answers connects");
        StatusMessage("  to the wrong machine and looks perfectly healthy.");
        StatusMessage("  set it in ONE of these, then it is picked up here:");
        StatusMessage("   1. AppleBridgeConfig");
        StatusMessage("   2. IP=<host address> in 'AppleBridge Prefs'");
        StatusMessage("      (System Folder:Preferences:, NOT the install folder)");
        StatusMessage("  the host server prints the addresses it can be dialled at.");
    }
}

static void LogHostMissingHint(long attempt, OSStatus err)
{
    char line[160];
    char *p;

    if (attempt == 1 || (attempt % HOSTHINT_REPEAT_EVERY) == 0) {
        StatusMessage("*** HOST SERVER NOT REACHABLE - bridge is DOWN ***");
        if (err == kABConnectTimeout) {
            StatusMessage("  no reply: our connect was never answered");
        } else if (err == kABConnectRefused) {
            StatusMessage("  refused: something answered but rejected us");
        } else {
            StatusMessage("  the connection attempt failed");
        }
        StatusMessage("  check on the HOST, in this order:");
        StatusMessage("   1. is host_server.py running?  host/start_stack.sh");

        p = line;
        p = StatStr(p, "   2. is ");
        p = StatStr(p, gPrefs.ip);
        p = StatStr(p, " on the default-route NIC?");
        *p = '\0';
        StatusMessage(line);

        StatusMessage("   3. emulator NIC alive? quit BasiliskII FULLY + relaunch");
        StatusMessage("  no commands can run until this link comes up.");
    }

    p = line;
    p = StatStr(p, "retry ");
    p = StatDec(p, attempt);
    p = StatStr(p, ": still no host - next attempt in 30s");
    *p = '\0';
    StatusMessage(line);
}

/*
 * NET= hot-swap. Re-read the transport pref (throttled to NET_POLL_TICKS) and,
 * if it differs from what's running, tear down the active networking stack and
 * bring up the new one — so flipping the Control-Panel radio (or editing NET= in
 * the prefs file over the bridge) switches OT / MacTCP / Serial *live*, with no
 * daemon relaunch. Drops any current link and clears *connectedP so the main
 * loop re-dials on the new backend; STAT's net= then reports it automatically
 * (it reads ABActiveTransport()). Returns true if a swap happened.
 *
 * Only the transport-selecting fields are adopted from the re-read (transport +
 * serial port/baud); IP, token, apps and home are left as loaded at startup, so
 * this is a surgical transport switch and never disturbs the rest of the config.
 * Called at the top of the main loop, i.e. only between commands — never mid-send.
 */
static long gLastNetPoll = 0;   /* TickCount of the last prefs re-read (0 => poll on first pass) */

static Boolean MaybeHotSwapTransport(ABConn **connP, Boolean *connectedP)
{
    static AppPrefs np;         /* static: avoid a ~2 KB stack frame in the hot loop */
    long now = TickCount();

    if (now - gLastNetPoll < NET_POLL_TICKS) return false;
    gLastNetPoll = now;

    PrefsDefaults(&np);
    if (!LoadPrefs(&np))              return false;   /* no file / unreadable: keep running */
    /* Port and name are adopted too (D-028): they take effect at the NEXT connect and the
     * next HELLO, so a running link is never torn down for them. */
    gPrefs.tcpPort = np.tcpPort;
    strcpy(gPrefs.name, np.name);
    /* CONSOLE= is adopted when the shared file's value CHANGES, not whenever it
     * differs: a choice made in the Edit menu would otherwise be undone within
     * NET_POLL_TICKS. Whoever changed it last wins - the menu or the file. */
    if (np.console != gPrefsConsoleSeen) {
        gPrefsConsoleSeen = np.console;
        if (np.console != gPrefs.console) SetConsoleTheme(np.console, true);
    }
    /* CHROME= the same way (2026-12-01). */
    if (np.chrome != gPrefsChromeSeen) {
        gPrefsChromeSeen = np.chrome;
        if (np.chrome != gPrefs.chrome) SetConsoleChrome(np.chrome);
    }
    /* FONT= the same way: adopted when the file's value changes. */
    if (strcmp(np.font, gPrefsFontSeen) != 0 || np.fontSize != gPrefsFontSizeSeen) {
        strcpy(gPrefsFontSeen, np.font);
        gPrefsFontSizeSeen = np.fontSize;
        strcpy(gPrefs.font, np.font);
        gPrefs.fontSize = np.fontSize;
        ApplyLogFont();
    }
    /* HANGKILL= the same way: armed, re-armed with a new limit, or disarmed when the file changes. */
    if (np.hangKill != gPrefsHangSeen) { gPrefs.hangKill = np.hangKill; ApplyHangKill(np.hangKill); }
    if (np.transport == gPrefs.transport) return false;   /* NET= unchanged */

    /* NET= changed -> hot-swap the stack. */
    SetActivity("NET= changed - hot-swapping transport");
    StatusMessage("NET= changed - hot-swapping transport");

    if (*connP) { ABClose(*connP); *connP = NULL; }   /* drop the current link */
    *connectedP = false;
    ABNetShutdown();                                   /* tear down the old stack */

    gPrefs.transport   = np.transport;                 /* adopt the new selection */
    gPrefs.serialPortB = np.serialPortB;
    gPrefs.serialBaud  = np.serialBaud;

    ABSerialConfig(gPrefs.serialPortB, gPrefs.serialBaud);   /* no-op unless Serial */
    if (ABNetInit(gPrefs.transport) != noErr) {
        /* The new stack couldn't come up. ABNetInit already falls back to OT for
         * a bad MacTCP; if even that failed, leave *connectedP false and let the
         * reconnect loop keep retrying rather than exit the daemon. */
        SetActivity("hot-swap: new stack init FAILED - retrying");
    }
    return true;
}

/*
 * Length-framed receive reassembly for COMMAND requests.
 *
 * TCP is a byte stream: a "COMMAND:<len>\n<payload>" can arrive split across
 * segments (a large mac_write_file is the realistic case). The old code did a
 * single OTRcv per request, so a fragmented command was parsed short — ParseCommand
 * would strncpy past the bytes actually received. This tops the buffer up to the
 * full declared length before the command is parsed.
 *
 * Safety: it only ever APPENDS bytes; it never drops or reorders. If the header
 * is incomplete, the length is invalid, or this is a (non-length-framed) verb,
 * it returns immediately and the request is handled exactly as before. When the
 * whole request already arrived in one segment (the common case) the while-loop
 * body never runs, so there is zero behaviour change on the fast path.
 */
static void TopUpCommand(ABConn *conn, char *buf, long bufSize, long *got)
{
    const char *p;
    long declared = 0;
    long headerEnd, need;
    long hdrLen = (long)strlen(PROTO_COMMAND);
    unsigned long lastProgress;

    if (*got < hdrLen || strncmp(buf, PROTO_COMMAND, hdrLen) != 0) {
        return;   /* not a COMMAND (verbs are single-recv) */
    }

    /* Parse the declared length from "COMMAND:<digits>\n", but only if the
     * whole header has arrived; otherwise let ParseCommand reject it. */
    p = buf + hdrLen;
    while (p < buf + *got && *p >= '0' && *p <= '9') {
        declared = declared * 10 + (*p - '0');
        p++;
    }
    if (p >= buf + *got) return;                 /* header digits not all here yet */
    if (*p != '\n' && *p != '\r') return;        /* malformed header */
    headerEnd = (p - buf) + 1;                   /* first payload byte */
    if (declared <= 0 || declared >= MAX_COMMAND_LENGTH) return;

    need = headerEnd + declared;                 /* bytes for a complete request */
    if (need > bufSize) need = bufSize;

    lastProgress = TickCount();
    while (*got < need) {
        long chunk = 0;
        OSStatus rerr = ABRecv(conn, buf + *got, bufSize - *got, &chunk);
        if (rerr == noErr && chunk > 0) {
            *got += chunk;
            lastProgress = TickCount();          /* progress -> reset the stall timer */
        } else if (rerr == kABNoData) {
            if (TickCount() - lastProgress > 600) break;   /* ~10 s with no more data */
            SystemTask();                        /* yield while the rest arrives */
        } else {
            break;                               /* error: process what we have */
        }
    }
}

/*
 * Main client loop
 */
int main(void)
{
    ABConn *conn = NULL;
    OSStatus err;
    char requestBuffer[MAX_COMMAND_LENGTH + 256];
    long bytesReceived;
    unsigned long hostIP;
    Boolean connected = false;
    Boolean reqOk;
    long connectFails = 0;      /* consecutive failed dials -> drives the console hint */

    /* Initialize Mac Toolbox */
    InitApp();
    gStartTick = TickCount();   /* baseline for Alive uptime */
    InstallStatsGestalt();      /* 0.8d66: publish the counters (Gestalt 'ABst') */

    /* Show the Verbose monitor window at launch. It can be closed (its close box)
     * and reopened later from the menu-bar LED ("Mitlesen") pick. */
    OpenMonitor();

    /* Cache the menu-bar LED's activity cell: the AppleBridgeMenuLED INIT (if
     * installed) registers Gestalt 'ABrg' returning the address of a system-heap
     * long. We stamp it on each RX so the menu-bar LED flashes. No extension ->
     * Gestalt fails -> gMenuLED stays NULL -> the stamp is a no-op. */
    {
        long abResp;
        if (Gestalt('ABrg', &abResp) == noErr) {
            gMenuLED = (long *) abResp;
            /* Shared block layout: [0]=gLastTick (we stamp RX), [1]=gMonReq (the
             * INIT bumps on a Mitlesen pick). Seed 'seen' from the current value
             * so a pre-existing count doesn't pop the window at launch. */
            gMonReqCell = gMenuLED + 1;
            gMonReqSeen = *gMonReqCell;
        }
    }

    /* Load config from "AppleBridge Prefs" (host IP + chain-launch apps). The
     * compiled-in fallback IP is seeded first, so a missing/corrupt file never
     * breaks connectivity; a default file is written on first run. */
    PrefsDefaults(&gPrefs);
    /* The daemon READS the shared prefs and never writes them (0.8d49). It used
     * to write a default file when none existed — with an empty IP=, which is the
     * half-empty file a later save then completed without port and name. The
     * window position, its one own setting, has a file of its own. */
    (void)LoadPrefs(&gPrefs);
    /* 0.8d49-0.8d51 kept WIN= and CONSOLE= in a file of their own; merge it into
     * the shared file once (only those two keys are touched) and delete it. */
    if (LoadWinPrefs(&gPrefs)) {
        if (SaveWinPrefs(&gPrefs) == noErr) DropWinFile();
    }
    gPrefsConsoleSeen = gPrefs.console;
    gPrefsChromeSeen = gPrefs.chrome;
    gSelfA5 = *(long *)0x0904;          /* CurrentA5: ours, here in the daemon's own context */
    ApplyHangKill(gPrefs.hangKill);
    strcpy(gPrefsFontSeen, gPrefs.font);
    gPrefsFontSizeSeen = gPrefs.fontSize;
    /* What the last update renamed aside is not running now: remove it, so it
     * cannot be started by accident (0.8d50). */
    (void)RemoveOldBinaries();

    /* NOT here. Opening the welcome window during startup hung the guest on the
     * boot splash: Startup Items run before the desktop is up, and a daemon that
     * stops there stops the boot with it -- measured 2026-07-29, and the resource
     * maps of the hung build and the working one were identical, so it was this
     * code path and not the build. It now runs from the event pump instead, once
     * the bridge is actually serving. That is also the honest place for it: a
     * window claiming "AppleBridge is installed and running" should appear only
     * when that sentence is demonstrably true. */

    /* Chain-launch helper apps from prefs (ToolServer first, by list order) so
     * the faceless service brings up its own dependencies — the daemon needs
     * ToolServer running to return command output. Errors are non-fatal. */
    {
        short   ai;
        Boolean launched = false;
        for (ai = 0; ai < gPrefs.appCount; ai++) {
            if (LaunchAppAtPath(gPrefs.apps[ai]) == noErr) launched = true;
        }
        /* An EMPTY list is not a decision, it is the default -- PrefsDefaults
         * sets appCount = 0, so every fresh install came up without ToolServer
         * and every command that needs it failed with "no-ToolServer/MPW" until
         * somebody worked out that a line was missing from a file they had never
         * opened (found 2026-08-05, after starting it by hand twice in one
         * morning). So: if nobody has said what to launch, FIND ToolServer by
         * its creator in the Desktop Database rather than assume a path -- the
         * guests here keep it in different places, and a default path would be
         * wrong on most of them. An explicit list still wins; this only fills a
         * silence. */
        if (gPrefs.appCount == 0 && !IsAppRunning('MPSX')) {
            FSSpec ts;
            if (FindAppFileBySignature('MPSX', &ts) == noErr) {
                LaunchParamBlockRec lpb;
                lpb.launchBlockID      = extendedBlock;
                lpb.launchEPBLength    = extendedBlockLen;
                lpb.launchFileFlags    = 0;
                lpb.launchControlFlags = launchContinue | launchNoFileFlags;
                lpb.launchAppSpec      = &ts;
                lpb.launchAppParameters = NULL;
                if (LaunchApplication(&lpb) == noErr) launched = true;
            }
        }
        /* Let a freshly-launched ToolServer register before commands arrive.
         * (The connect + first-command lag usually covers this too.) */
        if (launched) {
            long until = TickCount() + 180L;   /* ~3s settle */
            while (TickCount() < until) { SystemTask(); }
        }
    }

    SetActivity("init network");        /* daemon activities -> top bar */

    SystemTask();

    /* Initialize network. ABSerialConfig is a no-op unless NET=Serial. */
    ABSerialConfig(gPrefs.serialPortB, gPrefs.serialBaud);
    err = ABNetInit(gPrefs.transport);
    if (err != noErr) {
        SetActivity("network init FAILED");
        /* Faceless: no mouse to wait for. Exit; Startup Items / the watchdog
         * relaunch us, and OpenTransport is usually ready on the next try. */
        return 1;
    }

    SetActivity("network OK");

    /* Parse host IP (from prefs, or the seeded fallback) */
    hostIP = ParseIPAddress(gPrefs.ip);

    /* Main connection loop with auto-reconnect */
    while (gRunning) {
        /* Pick up a live NET= change (Control-Panel radio flip or a prefs edit
         * over the bridge) and switch OT/MacTCP/Serial without a relaunch. Runs
         * only between commands; throttled internally to one prefs read / 5 s. */
        MaybeHotSwapTransport(&conn, &connected);

        /* Connect to host if not connected */
        if (!connected) {
            /* No configured host address -> do NOT dial. There is nothing to
             * derive here: the matching value lives on the host, and a guess
             * that happens to answer connects to the wrong machine while every
             * indicator reads healthy (R2). Re-read the prefs each round so
             * setting IP= later takes effect without a relaunch. */
            if (gPrefs.ip[0] == '\0') {
                SetActivity("NO HOST IP - set IP= in AppleBridge Prefs");
                LogNoHostIPHint();
                if (WaitForReconnect()) {
                    break;              /* User aborted */
                }
                LoadPrefs(&gPrefs);
                hostIP = ParseIPAddress(gPrefs.ip);
                continue;
            }

            SetActivity("CONNECTING");
            SystemTask();

            err = ABConnect(&conn, hostIP, BridgePort());
            if (err != noErr) {
                /* Two separate systems can't synchronise state when no link can
                 * be formed, so each can only ASSUME the other's state. Behind the
                 * host's stealth firewall a closed port returns no RST, so "server
                 * not running" and "wrong NIC" both surface as a timeout and can't
                 * be told apart here. Rather than over-claim a single cause, give
                 * the user an honest, actionable hint covering the likely fixes —
                 * a message with instructions still beats silence. */
                if (err == kABConnectTimeout) {
                    SetActivity("no host reply - server up? right NIC?");
                } else if (err == kABConnectRefused) {
                    SetActivity("host unreachable - run start_stack.sh on host?");
                } else {
                    SetActivity("connection FAILED");
                }

                /* Say it in the console too, with the actual fix steps — the
                 * one-line status bar can't carry them, and this window is the
                 * only place the user can be told while the bridge is down. */
                connectFails++;
                LogHostMissingHint(connectFails, err);

                /* Wait and retry */
                if (WaitForReconnect()) {
                    break;  /* User aborted */
                }
                continue;  /* Try again */
            }

            if (connectFails > 0) {
                StatusMessage("host server found - bridge is UP again");
                connectFails = 0;
            }

            /* Name the host we actually reached. The console said only
             * "Connecting to host..." and printed the address solely when the
             * attempt FAILED — so a healthy-looking console gave no way to tell
             * a correct host from a stranger's, which is exactly the state a
             * seeded default address produces (R4). */
            {
                char line[96];
                char *q = line;
                q = StatStr(q, "connected to ");
                q = StatStr(q, gPrefs.ip);
                q = StatStr(q, ":");
                q = StatDec(q, (long)BridgePort());
                *q = '\0';
                StatusMessage(line);
            }

            connected = true;
            /* Fresh link -> fresh auth state: a new host must re-negotiate
             * (HELLO) and, if a token is set, re-prove (AUTH2) before commands. */
            gNeedAuth = false; gAuthed = true; gDaemonNonceHex[0] = '\0';
            /* Seed the heartbeat clock so the watchdog measures silence from NOW,
             * not from the daemon's launch (gLastRX/gLastTX start at 0). */
            gLastRX = gLastTX = TickCount();
            SetActivity("CONNECTED - waiting for commands");
        }

        SystemTask();
        PollMonitorRequest();   /* LED "Mitlesen" pick -> open the monitor window */
        PublishStats();
        ShowAlive();

        if (CheckUserAbort()) {
            SetActivity("user quit");
            break;
        }

        /* Try to receive data */
        err = ABRecv(conn, requestBuffer, sizeof(requestBuffer) - 1, &bytesReceived);

        if (err == kABNoData) {
            /* Idle. Heartbeat watchdog: the host PINGs every HEARTBEAT_INTERVAL
             * while idle, so if we've heard NOTHING (and sent nothing) for longer
             * than HEARTBEAT_WATCHDOG_TICKS the link is dead — even though no
             * FIN/RST arrived, because the MACNAT path may never deliver one.
             * Measure silence in BOTH directions (max of last RX / last TX) so a
             * long command — during which the host waits instead of pinging — is
             * not mistaken for a dead link. */
            long lastIO = (gLastRX > gLastTX) ? gLastRX : gLastTX;
            if (TickCount() - lastIO > HEARTBEAT_WATCHDOG_TICKS) {
                StatusMessage("host silent - heartbeat lost");
                SetActivity("host heartbeat lost - reconnecting");
                ABClose(conn); conn = NULL;
                connected = false;
                /* Back off like the other reconnect paths: a genuinely down
                 * host would otherwise be hammered with immediate 10 s connect
                 * spins instead of the 30 s retry cadence. */
                if (WaitForReconnect()) {
                    break;   /* user aborted */
                }
            }
            continue;
        }

        if (err != noErr) {
            SetActivity("connection lost");
        }

        if (err != noErr || bytesReceived == 0) {
            SetActivity("connection lost");

            /* Close current connection */
            ABClose(conn); conn = NULL;
            connected = false;

            /* Wait before reconnecting */
            if (WaitForReconnect()) {
                break;  /* User aborted */
            }
            continue;  /* Try to reconnect */
        }

        /* Gather a fragmented COMMAND in full before parsing (no-op for verbs
         * and single-segment commands). */
        TopUpCommand(conn, requestBuffer, sizeof(requestBuffer) - 1, &bytesReceived);

        /* Each verb handler updates the top-bar activity (SCREENSHOT / LAUNCH /
         * QUIT / the command) and the console body itself. */
        requestBuffer[bytesReceived] = '\0';
        NoteHeap();
        gReqBusy = true;                     /* no typed command inside this one */
        reqOk = ProcessRequest(conn, requestBuffer, bytesReceived);
        gReqBusy = false;
        if (!reqOk) {
            /* A streamed response failed mid-send: the wire is desynced. Drop
             * the link and reconnect rather than misframe every later command. */
            ABClose(conn); conn = NULL;
            connected = false;
            if (WaitForReconnect()) {
                break;   /* user aborted */
            }
        }
    }

    /* Cleanup */
    if (gQuitByAE) QuitWatchdogFirst();     /* or it relaunches us mid-Shut-Down */
    if (connected) {
        ABClose(conn); conn = NULL;
    }
    ABNetShutdown();

    StatusMessage("Disconnected");

    /* Faceless: nothing to click. The loop ended because gRunning went false
     * (QUITDAEMON verb or a kAEQuitApplication), so just exit. */
    if (gLogTE) {
        TEDispose(gLogTE);
        gLogTE = NULL;
    }
    if (gStatusWindow) {
        DisposeWindow(gStatusWindow);
    }

    return 0;
}
