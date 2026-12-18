/*
 * AppleBridgeConfig - control panel for the faceless AppleBridge daemon
 *
 * The daemon (creator 'ABrg') is onlyBackground and has no UI, so this normal
 * foreground app is where a human:
 *   - sees whether the daemon is running + whether autostart is installed,
 *   - installs / removes autostart (an alias to the watchdog in Startup Items;
 *     at boot the watchdog launches the daemon and keeps it alive),
 *   - picks helper apps (e.g. ToolServer) to chain-launch, via Standard File,
 *   - reviews the prefs (host IP + helper list).
 * It shares prefs.c with the daemon and talks to it only through the prefs file
 * and the Startup Items alias — no direct linkage. The daemon is meant to run
 * continuously, so there are no Launch/Stop buttons (use autostart + the Finder).
 */

#include <Quickdraw.h>
#include <Fonts.h>
#include <Windows.h>
#include <Menus.h>
#include <Events.h>
#include <Controls.h>
#include <Dialogs.h>
#include <TextEdit.h>
#include <StandardFile.h>
#include <Processes.h>
#include <AppleEvents.h>
#include <Files.h>
#include <Folders.h>
#include <Aliases.h>
#include <Resources.h>
#include <Memory.h>          /* the logo player: NewPtr, BlockMove, HNoPurge */
#include <Lists.h>           /* the helper-application list (2026-12-01) */
#include <Devices.h>         /* OpenDeskAcc - the Apple menu */
#include <ToolUtils.h>
#include <Scrap.h>           /* ZeroScrap - Edit > Cut/Copy into the system scrap */
#include <prefs.h>
#include <mystring.h>

QDGlobals qd;

#define kDaemonCreator  'ABrg'
#define kConfigCreator  'ABcf'
#define kWatchdogCreator 'ABwd'
#define kInstallerCreator 'ABis'
#define kAddHelperAlert 300     /* config_res.r — what the Add picker wants */
#define kOwnSuiteAlert  301     /* ...and what it will not accept */
#define kNotAnAppAlert  302

/* Is this file one of AppleBridge's own? Chain-launching the suite from the
   suite is circular: the watchdog already owns the daemon's lifecycle, and an
   APP= line naming the daemon has it launch itself at every boot. */
static Boolean IsOwnSuite(OSType creator)
{
    return creator == kDaemonCreator || creator == kConfigCreator
        || creator == kWatchdogCreator || creator == kInstallerCreator;
}
#define DAEMON_PATH     "MeinMac:MPW:AppleBridge:bin:AppleBridge"
#define WATCHDOG_PATH   "MeinMac:MPW:AppleBridge:bin:AppleBridgeWatchdog"

static Boolean      gRunning = true;
static WindowPtr    gWin = NULL;
static AppPrefs     gPrefs;
static ControlHandle gAutoBox, gAddBtn, gRemoveBtn, gSetIPBtn;
static ListHandle    gList = NULL;      /* the helper applications, one leaf per row */
static Rect          gListBox;          /* the list's frame, scroll bar included */
static MenuHandle    gAppleMenu, gFileMenu, gEditMenu;
/* The host address is the one setting a guest cannot be shipped with: a kit
 * built for publication carries IP= empty on purpose, because an address baked
 * into a public artifact points every downloader at the machine that built it.
 * Until now three separate places told the operator to set it "in
 * AppleBridgeConfig" and this program could only DISPLAY it, so the only route
 * that existed was editing the prefs file by hand in the guest — or seeding the
 * disk image from the host, which real hardware does not have. */
static TEHandle     gIPField = NULL;
static Rect         gIPBox;             /* the framed rect, one pixel outside the view */
/* TCPPORT= and NAME= (2026-12-18). A second guest has to dial its OWN port and say its own name (D-028), or it
 * dials 9000 and takes the first guest's link - which happened on 2026-12-18, when the iPad and the Mac's
 * SheepShaver booted copies of one disk and stole the link from each other. Until now both could only be typed
 * into the prefs file by hand. Three one-line fields share the Set button; Tab moves between them, because a
 * guest set up from outside gets key events and no clicks. */
static TEHandle     gPortField = NULL, gNameField = NULL;
static Rect         gPortBox, gNameBox;
static TEHandle     gFocus = NULL;      /* the field that takes keys: one of the three */
static Str255       gIPMsg = "\p";      /* result of the last Set, shown beside the field */
static ControlHandle gOTRadio, gMacTCPRadio, gSerialRadio;  /* networking-service selector */
static ControlHandle gPortARadio, gPortBRadio;              /* serial port: modem (A) / printer (B) */
static ControlHandle gBaudRadio[4];                         /* 9600 / 19200 / 38400 / 57600 */
static ControlHandle gSys7Radio, gNeXTRadio;               /* the daemon console's frame (CHROME=) */
/* The dead-man switch (HANGKILL=, 2026-12-11): a checkbox and its limit. Off by default, because an
 * application that legitimately computes that long without yielding would be ended too. */
static ControlHandle gHangBox, gHangRadio[3];
static const short   kHangVals[3] = { 30, 60, 120 };
static short         gHangLast = 60;                      /* the limit a re-ticked box returns to */
static const long    kBaudVals[4] = { 9600L, 19200L, 38400L, 57600L };

/* ---- the AppleBridge logo, top right (2026-12-01) ----------------------
   The installer's animated logo (Claude -> bridge -> Macintosh), the same
   'GFin'/'clut'/'Gfrm' 200 resources Rez'd from mac/installer/installer_logo.r
   and the same player, copied verbatim from installer.c (which took it from
   mac/claudeapp): one artwork for the suite's two windows. It ticks on the
   panel's own WaitNextEvent loop and never spins - a busy loop would starve
   the daemon and freeze the bridge. */
#define kLogoBase 200
static short   gLogoFrame = 0;
static long    gLogoNext  = 0;    /* TickCount of the next frame */
static Rect    gLogoRect;

typedef struct {
    short count;    /* number of frames            */
    short w;        /* frame width  (== rowBytes)  */
    short h;        /* frame height                */
    short baseID;   /* 'Gfrm' id of frame 0        */
    short delay;    /* ticks between frames        */
    short packed;   /* 1 => rows are PackBits'd    */
} GifInfo;

static GifInfo    gGif;
static Boolean    gGifReady = false;
static CTabHandle gClut     = 0L;
static Ptr        gFrameBuf = 0L;      /* one unpacked frame, w*h bytes */
static PixMap     gSrcPM;              /* source pixmap over gFrameBuf   */
static Handle     gFrames[64];         /* the 'Gfrm' resources           */

static void GifLoad(void)
{
    Handle info;
    short  i;

    if (gGifReady) return;

    info = GetResource('GFin', kLogoBase);
    if (info == 0L) return;
    BlockMove(*info, &gGif, (long)sizeof(GifInfo));
    if (gGif.count <= 0 || gGif.count > 64) return;

    gClut = (CTabHandle) GetResource('clut', kLogoBase);
    if (gClut == 0L) return;
    HNoPurge((Handle)gClut);

    for (i = 0; i < gGif.count; i++) {
        gFrames[i] = GetResource('Gfrm', gGif.baseID + i);
        if (gFrames[i] == 0L) return;
        HNoPurge(gFrames[i]);
    }

    gFrameBuf = NewPtr((long)gGif.w * (long)gGif.h);
    if (gFrameBuf == 0L) return;

    gSrcPM.baseAddr   = gFrameBuf;
    gSrcPM.rowBytes   = (short)(gGif.w | 0x8000);   /* high bit => PixMap */
    SetRect(&gSrcPM.bounds, 0, 0, gGif.w, gGif.h);
    gSrcPM.pmVersion  = 0;
    gSrcPM.packType   = 0;
    gSrcPM.packSize   = 0;
    gSrcPM.hRes       = 0x00480000L;                /* 72 dpi */
    gSrcPM.vRes       = 0x00480000L;
    gSrcPM.pixelType  = 0;                          /* chunky */
    gSrcPM.pixelSize  = 8;
    gSrcPM.cmpCount   = 1;
    gSrcPM.cmpSize    = 8;
    gSrcPM.planeBytes = 0;
    gSrcPM.pmTable    = gClut;
    gSrcPM.pmReserved = 0;

    gGifReady = true;
}

static void GifDrawFrame(WindowPtr w, short idx, Rect *dst)
{
    Handle   h;
    Ptr      src, dp;
    short    row;
    RGBColor savedFore, savedBack;

    h = gFrames[idx];
    if (h == 0L) return;

    HLock(h);
    src = *h;
    dp  = gFrameBuf;
    if (gGif.packed) {
        for (row = 0; row < gGif.h; row++)
            UnpackBits(&src, &dp, gGif.w);
    } else {
        BlockMove(src, gFrameBuf, (long)gGif.w * (long)gGif.h);
    }
    HUnlock(h);

    GetForeColor(&savedFore);
    GetBackColor(&savedBack);
    ForeColor(blackColor);
    BackColor(whiteColor);
    CopyBits((BitMap *)&gSrcPM,
             (BitMap *)*(((CGrafPtr)w)->portPixMap),
             &gSrcPM.bounds, dst, srcCopy, 0L);
    RGBForeColor(&savedFore);
    RGBBackColor(&savedBack);
}

/* ---- small helpers ---------------------------------------------------- */

static void CtoP(const char *c, Str255 p)
{
    short i = 0;
    while (c[i] && i < 255) { p[i + 1] = c[i]; i++; }
    p[0] = (unsigned char)i;
}

static void PtoC(const unsigned char *p, char *c)
{
    short i, n = p[0];
    for (i = 0; i < n; i++) c[i] = p[i + 1];
    c[n] = '\0';
}

/* Is the daemon (creator 'ABrg') currently running? */
static Boolean DaemonRunning(void)
{
    ProcessSerialNumber psn;
    ProcessInfoRec info;

    psn.highLongOfPSN = 0;
    psn.lowLongOfPSN = kNoProcess;
    while (GetNextProcess(&psn) == noErr) {
        info.processInfoLength = sizeof(info);
        info.processName = NULL;
        info.processAppSpec = NULL;
        if (GetProcessInformation(&psn, &info) == noErr) {
            if (info.processSignature == kDaemonCreator) return true;
        }
    }
    return false;
}

/* ---- autostart (a watchdog alias in the System Folder's Startup Items) ----
 * Autostart installs an alias to the *watchdog*, not the daemon: at boot the
 * watchdog comes up, launches the daemon (which chain-launches ToolServer), and
 * then keeps the daemon alive. One Startup Items entry owns the whole service. */

#define kStartupAliasName "\pAppleBridge Watchdog"

/* Build {HOME}<leaf> when the prefs carry an install location (set by the
 * installer), else the legacy compiled-in path — so autostart points at the
 * watchdog wherever it actually lives. HOME is a folder; ensure a trailing ':'. */
static void HomePath(const char *leaf, const char *legacy, char *out)
{
    if (gPrefs.home[0]) {
        short n;
        mystrcpy(out, gPrefs.home);
        n = (short)mystrlen(out);
        if (n > 0 && out[n - 1] != ':') { out[n] = ':'; out[n + 1] = '\0'; }
        mystrcat(out, leaf);
    } else {
        mystrcpy(out, legacy);
    }
}

/* FSSpec of the binary we want launched at boot — the watchdog. */
static OSErr WatchdogSpec(FSSpec *spec)
{
    char   path[PREFS_PATH_LEN + 24];
    Str255 pPath;
    HomePath("AppleBridgeWatchdog", WATCHDOG_PATH, path);
    CtoP(path, pPath);
    return FSMakeFSSpec(0, 0, pPath, spec);
}

/* FSSpec of our alias file inside Startup Items (fnfErr if not present). */
static OSErr StartupAliasSpec(FSSpec *spec)
{
    OSErr err;
    short vRefNum;
    long  dirID;

    err = FindFolder(kOnSystemDisk, kStartupFolderType, kDontCreateFolder,
                     &vRefNum, &dirID);
    if (err != noErr) return err;
    return FSMakeFSSpec(vRefNum, dirID, kStartupAliasName, spec);
}

static Boolean AutostartInstalled(void)
{
    FSSpec spec;
    return (StartupAliasSpec(&spec) == noErr);   /* noErr == file exists */
}

/* Drop an alias to the watchdog into Startup Items so it launches at boot. */
static OSErr InstallAutostart(void)
{
    FSSpec      target, aliasFile;
    AliasHandle alias;
    OSErr       err;
    short       refNum;
    FInfo       fi;

    err = WatchdogSpec(&target);
    if (err != noErr) return err;                 /* watchdog binary not found */
    err = StartupAliasSpec(&aliasFile);
    if (err == noErr) return noErr;               /* already installed */
    if (err != fnfErr) return err;

    err = NewAlias(NULL, &target, &alias);        /* absolute alias */
    if (err != noErr) return err;

    FSpCreateResFile(&aliasFile, 'ABwd', 'APPL', 0);
    err = ResError();
    if (err != noErr && err != dupFNErr) { DisposeHandle((Handle)alias); return err; }

    refNum = FSpOpenResFile(&aliasFile, fsRdWrPerm);
    if (refNum == -1) { DisposeHandle((Handle)alias); return ResError(); }
    UseResFile(refNum);
    AddResource((Handle)alias, 'alis', 0, aliasFile.name);
    if (ResError() == noErr) WriteResource((Handle)alias);
    CloseResFile(refNum);

    /* Mark it as an alias so the Finder resolves the target at startup. */
    if (FSpGetFInfo(&aliasFile, &fi) == noErr) {
        fi.fdFlags |= 0x8000;                     /* kIsAlias */
        FSpSetFInfo(&aliasFile, &fi);
    }
    return noErr;
}

static OSErr RemoveAutostart(void)
{
    FSSpec aliasFile;
    OSErr  err = StartupAliasSpec(&aliasFile);
    if (err != noErr) return err;                 /* not installed */
    return FSpDelete(&aliasFile);
}

/* Build a full "Vol:dir:...:name" HFS path from an FSSpec by walking parents. */
static void FSSpecToPath(const FSSpec *spec, char *path)
{
    CInfoPBRec pb;
    Str255 nm;
    char nameC[256];                /* NB: 'comp' is a reserved MPW type */
    char acc[512];
    char tmp[512];
    long dirID;

    PtoC(spec->name, acc);          /* leaf name */

    dirID = spec->parID;
    while (dirID != fsRtParID) {    /* fsRtParID (1) is "above" the root */
        pb.dirInfo.ioCompletion = NULL;
        pb.dirInfo.ioNamePtr = nm;
        pb.dirInfo.ioVRefNum = spec->vRefNum;
        pb.dirInfo.ioFDirIndex = -1;        /* info about dirID itself */
        pb.dirInfo.ioDrDirID = dirID;
        if (PBGetCatInfoSync(&pb) != noErr) break;
        PtoC(nm, nameC);
        mystrcpy(tmp, nameC);
        mystrcat(tmp, ":");
        mystrcat(tmp, acc);
        mystrcpy(acc, tmp);
        dirID = pb.dirInfo.ioDrParID;
    }
    mystrcpy(path, acc);
}

/* Re-read the shared file right before every write, then change only what the user just changed
 * (R14, the ledger's "rewritten by whoever saves last", 2026-12-18). This panel stays open for as long
 * as somebody likes; meanwhile the daemon writes WIN=/CONSOLE=, AppleBridge CP writes APP= and CHROME=,
 * a host writes the file by hand. Saving the copy read at launch put all of that back the way it was.
 * Starts from the defaults, so a key somebody removed stays removed instead of returning from memory.
 * A missing or unreadable file leaves gPrefs as it is. Static: an AppPrefs is several KB.
 * The helper list is refilled too: it showed the launch-time list until the next Add (2026-12-18). */
static void FillHelperList(void);
static void FreshPrefs(void)
{
    static AppPrefs fresh;
    PrefsDefaults(&fresh);
    if (LoadPrefs(&fresh)) { gPrefs = fresh; FillHelperList(); }
}

/* Standard File picker -> append an APP= path to prefs, save, reload. */
static void AddHelperApp(void)
{
    StandardFileReply reply;
    FInfo             finfo;
    char path[PREFS_PATH_LEN];

    /* Say what the picker wants BEFORE opening it. A bare Standard File dialog
       told the operator nothing at all, and the answer is not guessable: it
       wants an application to chain-launch beside the daemon, ToolServer first.
       The alert is not laziness about a prompt string — StandardGetFile has no
       prompt parameter, and SFGetFile's is ignored by the Standard File
       package, so there is no string to fill in. */
    NoteAlert(kAddHelperAlert, (ModalFilterProcPtr) 0);

    /* Refuse a choice that cannot work, and hand the picker straight back
       rather than adding it or dropping the operator out of the task. Two
       things are refused, and both fail LATER and EXPENSIVELY if accepted:
       one of AppleBridge's own applications (circular — see IsOwnSuite), and
       anything that is not an 'APPL' at all, which the daemon's LAUNCH verb
       refuses at chain-launch time (R16), by which point the connection
       between the freeze and the file somebody picked days ago is gone. */
    for (;;) {
        StandardGetFile(NULL, -1, NULL, &reply);
        if (!reply.sfGood) return;              /* Cancel: add nothing, quietly */
        if (FSpGetFInfo(&reply.sfFile, &finfo) != noErr) return;
        if (IsOwnSuite(finfo.fdCreator)) {
            NoteAlert(kOwnSuiteAlert, (ModalFilterProcPtr) 0);
            continue;
        }
        if (finfo.fdType != 'APPL') {
            NoteAlert(kNotAnAppAlert, (ModalFilterProcPtr) 0);
            continue;
        }
        break;
    }

    FSSpecToPath(&reply.sfFile, path);
    FreshPrefs();                               /* the list as it is NOW, not at launch */
    if (path[0] && gPrefs.appCount < PREFS_MAX_APPS) {
        mystrncpy(gPrefs.apps[gPrefs.appCount], path, PREFS_PATH_LEN - 1);
        gPrefs.apps[gPrefs.appCount][PREFS_PATH_LEN - 1] = '\0';
        gPrefs.appCount++;
        SavePrefs(&gPrefs);
    }
    LoadPrefs(&gPrefs);
}

/* ---- UI ---------------------------------------------------------------- */

/* Pascal-string assignment for the one-line result shown beside the field.
 * Str255 is a length byte plus data, so a C strcpy would truncate at the first
 * zero byte and lose the count. */
static void SetIPMsg(const unsigned char *p)
{
    short i;
    for (i = 0; i <= p[0]; i++) gIPMsg[i] = p[i];
}

/* Take what is in the field, check it, and persist it.
 *
 * The check that earns its place is not "does this look like a number" but
 * WHOSE address it is. Under slirp the guest lives at 10.0.2.15 and its router
 * is 10.0.2.2, so nothing in 10.0.2.x can ever be the host — yet those numbers
 * are printed three lines away from the host's own address in every set-up
 * text, and picking the wrong one fails silently: the daemon dials, nothing
 * answers, and the log says only that there was no reply. Refusing them here
 * costs one comparison and removes a whole class of lost evening.
 *
 * An empty field is allowed and means "not configured". That is a real state,
 * not a mistake: a kit built for publication ships exactly that way, and the
 * daemon says so plainly instead of guessing an address that might answer.
 */
/* A field's text, trimmed of blanks at both ends, as a C string of at most max-1 characters. */
static void FieldText(TEHandle te, char *buf, short max)
{
    CharsHandle h;
    short len, i, first, last;

    h = TEGetText(te);
    len = (*te)->teLength;
    if (len > max - 1) len = (short)(max - 1);
    for (i = 0; i < len; i++) buf[i] = (*h)[i];
    buf[len] = 0;

    first = 0;
    while (buf[first] == ' ' || buf[first] == '\t') first++;
    last = len - 1;
    while (last >= first && (buf[last] == ' ' || buf[last] == '\t')) last--;
    for (i = 0; first + i <= last; i++) buf[i] = buf[first + i];
    buf[(last >= first) ? (last - first + 1) : 0] = 0;
}

/* TCPPORT=: empty means the default (9000), else digits only, 1..65535. -1 = refused. */
static long ParsePort(const char *s)
{
    long v = 0;
    short n = 0;
    if (s[0] == 0) return 0;
    while (s[n]) {
        if (s[n] < '0' || s[n] > '9' || n >= 5) return -1;
        v = v * 10 + (s[n] - '0');
        n++;
    }
    return (v >= 1 && v <= 65535L) ? v : -1;
}

/* NAME=: the guest's row name in the hub's guests.conf, so the same alphabet: letters, digits, - _ . */
static Boolean NameOK(const char *s)
{
    short n;
    for (n = 0; s[n]; n++) {
        char c = s[n];
        if (!((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') ||
              c == '-' || c == '_' || c == '.'))
            return false;
    }
    return true;
}

/* IP=: the daemon reads it with ParseIPAddress (transport.c), which takes digits and dots and never
 * complains - "192.168.3" becomes 0.192.168.3 and the daemon dials that, silently. So the field takes
 * exactly what the parser understands: four numbers 0-255, or nothing (unconfigured, R2). */
static Boolean IPOK(const char *s)
{
    short parts = 0, digits = 0, n;
    long v = 0;
    if (s[0] == 0) return true;
    for (n = 0; ; n++) {
        char c = s[n];
        if (c >= '0' && c <= '9') {
            if (++digits > 3) return false;
            v = v * 10 + (c - '0');
        } else if (c == '.' || c == 0) {
            if (digits == 0 || v > 255) return false;
            parts++; digits = 0; v = 0;
            if (c == 0) break;
            if (parts > 3) return false;
        } else return false;
    }
    return (Boolean)(parts == 4);
}

/* The field's raw length, before FieldText trims or truncates it. */
static short FieldLen(TEHandle te) { return (*te)->teLength; }

static void SaveHostIP(void)
{
    char buf[PREFS_IP_LEN], portText[16], nameText[PREFS_NAME_LEN];
    long port;

    FieldText(gIPField, buf, (short)sizeof(buf));
    FieldText(gPortField, portText, (short)sizeof(portText));
    FieldText(gNameField, nameText, (short)sizeof(nameText));

    /* Refuse the GUEST's own address and nothing else in that range.
     *
     * An earlier version of this check rejected all of 10.0.2.x on the strength
     * of a documented rule that 10.0.2.2 "is slirp's router only, and the
     * daemon's connection to it is refused". That rule is wrong, and the check
     * would have blocked the one address in the range that works: measured
     * 2026-07-31 on two hosts and two guests, a daemon dialling 10.0.2.2
     * connects and the host logs the peer as 127.0.0.1 — slirp forwards it to
     * the host's loopback, which the server hears because it binds 0.0.0.0.
     *
     * 10.0.2.15 is the guest itself, so it can never be the host, and it sits
     * three lines from the host's address in every set-up text. That one stays
     * refused. Message kept short: the strip beside the field is about 26
     * characters wide, and a message that runs off the window edge is exactly
     * as useful as no message.
     */
    if (buf[0] == '1' && buf[1] == '0' && buf[2] == '.' && buf[3] == '0' &&
        buf[4] == '.' && buf[5] == '2' && buf[6] == '.' && buf[7] == '1' &&
        buf[8] == '5' && buf[9] == 0) {
        SetIPMsg("\pthat is the guest itself");
        return;
    }
    /* Nothing is saved unless all three are right: a half-saved set is a guest that dials the right host
     * on the wrong port. */
    if (!IPOK(buf)) { SetIPMsg("\paddress: four numbers like 192.168.3.232"); return; }
    port = ParsePort(portText);
    if (port < 0) { SetIPMsg("\pport: a number 1-65535, or empty for 9000"); return; }
    if (FieldLen(gNameField) > PREFS_NAME_LEN - 1) { SetIPMsg("\pname: at most 31 characters"); return; }
    if (!NameOK(nameText)) { SetIPMsg("\pname: letters, digits, - _ . only"); return; }
    /* A guest on its own port must say who it is. The host accepts a NAMELESS daemon with a warning
     * (old daemons, one-at-a-time migration), so a nameless guest on another guest's port would be
     * served as that guest - the one wrong set-up the name check exists to stop (D-028). */
    if (port != 0 && port != 9000 && nameText[0] == 0) {
        SetIPMsg("\pname: needed with a port other than 9000");
        return;
    }

    FreshPrefs();
    strcpy(gPrefs.ip, buf);
    gPrefs.tcpPort = port;
    strcpy(gPrefs.name, nameText);
    if (SavePrefs(&gPrefs) == noErr)
        SetIPMsg(buf[0] ? "\psaved - port and name count at the next start" : "\pcleared");
    else
        SetIPMsg("\pprefs file not written");
}

/* Give the keys to another field: the old one stops blinking, the new one is all selected so typing replaces. */
static void SetFocus(TEHandle te)
{
    if (te == NULL || te == gFocus) return;
    if (gFocus) TEDeactivate(gFocus);
    gFocus = te;
    TESetSelect(0L, 32767L, gFocus);
    TEActivate(gFocus);
}

static void NextFocus(Boolean back)
{
    if (gFocus == gIPField)        SetFocus(back ? gNameField : gPortField);
    else if (gFocus == gPortField) SetFocus(back ? gIPField : gNameField);
    else                           SetFocus(back ? gPortField : gIPField);
}

/* ---- the window, laid out by the Human Interface Guidelines (2026-12-01) --
 *
 * One window, one column of titled groups, Chicago 12 for everything a person
 * reads as a control or a label, Geneva 9 only for the small notes. The head is
 * the suite's banner: the animated logo at the upper left, the program's name
 * and version beside it, a gray rule below - the installer has the same one, so
 * the two windows read as one product. No buttons along the bottom: the window
 * is not a dialog with an outcome, it closes with its close box or File > Quit,
 * and each action sits beside what it acts on (Set beside the address,
 * Add.../Remove beside the list). Autostart is a checkbox, because it is a
 * state, not two commands. */
#define kW            460
/* Two layouts (2026-12-18). The full window is 492 high; a 512x342 compact Mac (SE/30, PowerBook 100) has about
 * 300 lines under the menu bar and a title bar, and 640x480 or a PowerBook Duo's 640x400 are short too - the
 * window used to be shoved up until its title bar sat under the menu bar. Where it does not fit, the banner goes
 * and the groups split over two pages behind a two-button switch at the top: Connection (status, host, network)
 * and More (console look, hung applications, helpers), each page 290 high. The layout is chosen once, at start,
 * from the screen; every position below reads these variables, not constants. */
static Boolean gCompact = false;
static short   gPage = 0;               /* compact only: 0 = Connection, 1 = More */
static short   gH = 492;
static short   gStatusT = 66, gHostT = 128, gNetT = 214, gLookT = 320, gHangT = 360, gHelpT = 400;
static ControlHandle gPage0Radio = NULL, gPage1Radio = NULL;
#define kH            gH
#define kMargin       12
#define kGeneva       3
#define rAboutAlert   303

#define kGStatus_T    gStatusT
#define kGHost_T      gHostT
#define kGNet_T       gNetT
#define kGLook_T      gLookT
#define kGHang_T      gHangT
#define kGHelp_T      gHelpT
#define kFullH        492

/* Decide the layout from the screen: the window, a title bar (~20) and the menu bar (20) must fit. */
static void ChooseLayout(void)
{
#ifdef FORCE_COMPACT
    gCompact = true;                    /* a test build: the compact layout on any screen */
#else
    gCompact = (Boolean)(qd.screenBits.bounds.bottom < kFullH + 44);
#endif
    if (!gCompact) return;
    gH = 290;
    gStatusT = 34; gHostT = 96; gNetT = 182;        /* page Connection */
    gLookT = 34;   gHangT = 76; gHelpT = 118;       /* page More */
}

static Boolean OnPage(short page) { return (Boolean)(!gCompact || gPage == page); }

static Boolean IsColorPort(void)
{
    return (((CGrafPtr)gWin)->portVersion & 0xC000) == 0xC000 &&
           (**((CGrafPtr)gWin)->portPixMap).pixelSize > 1;
}

/* The suite's version, from this program's own 'vers' 1 (short string). */
static void VersString(Str255 out)
{
    Handle h = Get1Resource('vers', 1);
    short  i, n;
    out[0] = 0;
    if (h == NULL || *h == NULL) return;
    n = (short)((unsigned char *)*h)[6];
    for (i = 0; i <= n; i++) out[i] = ((unsigned char *)*h)[6 + i];
}

/* A System 7 group: a 1-pixel gray frame with its title set into the top line. */
static void DrawGroup(const Rect *r, ConstStr255Param title)
{
    Rect t;
    short w;
    if (IsColorPort()) {
        RGBColor g;
        g.red = g.green = g.blue = 0x8888;
        RGBForeColor(&g);
        FrameRect(r);
        ForeColor(blackColor);
    } else {
        PenPat(&qd.gray);
        FrameRect(r);
        PenNormal();
    }
    TextFont(0); TextSize(12); TextFace(0);
    w = StringWidth(title);
    SetRect(&t, (short)(r->left + 8), (short)(r->top - 8), (short)(r->left + 14 + w), (short)(r->top + 8));
    EraseRect(&t);
    MoveTo((short)(r->left + 11), (short)(r->top + 4));
    DrawString(title);
}

/* A small status light: green or red on a colour screen, filled or hollow on
 * a 1-bit one (the SE/30). The same lights the control panel shows. */
static void DrawLight(short left, short baseline, Boolean good)
{
    Rect led;
    SetRect(&led, left, (short)(baseline - 10), (short)(left + 11), (short)(baseline + 1));
    if (IsColorPort()) {
        RGBColor c;
        if (good) { c.red = 0x2000; c.green = 0xD000; c.blue = 0x2000; }
        else      { c.red = 0xF000; c.green = 0x3000; c.blue = 0x3000; }
        RGBForeColor(&c);
        PaintOval(&led);
        ForeColor(blackColor);
    } else {
        EraseOval(&led);
        if (good) PaintOval(&led);
    }
    FrameOval(&led);
}

/* The banner: logo, name, version, rule. */
static void DrawHeader(void)
{
    Str255 v;
    short  x = gGifReady ? (short)(gLogoRect.right + 12) : kMargin;
    TextFont(0); TextSize(12); TextFace(0);
    MoveTo(x, 26);
    DrawString("\pAppleBridge Config");
    TextFont(kGeneva); TextSize(9);
    MoveTo(x, 42);
    VersString(v);
    if (v[0]) { DrawString("\pVersion "); DrawString(v); DrawString("\p — "); }
    DrawString("\psettings for the AppleBridge daemon");
    if (IsColorPort()) {
        RGBColor g;
        g.red = g.green = g.blue = 0x8888;
        RGBForeColor(&g);
    } else {
        PenPat(&qd.gray);
    }
    MoveTo(kMargin, 56);
    LineTo((short)(kW - kMargin - 1), 56);
    ForeColor(blackColor);
    PenNormal();
}

/* Small explanatory text, Geneva 9 - the size Apple uses for notes. */
static void Note(short x, short baseline, ConstStr255Param s)
{
    TextFont(kGeneva); TextSize(9); TextFace(0);
    MoveTo(x, baseline);
    DrawString(s);
    TextFont(0); TextSize(12);
}

/* Fill the list from gPrefs: one row per helper, its file name only. */
static void FillHelperList(void)
{
    short i;
    Cell  c;
    if (gList == NULL) return;
    LSetDrawingMode(false, gList);
    LDelRow(0, 0, gList);                        /* 0 rows = all */
    if (gPrefs.appCount > 0) LAddRow(gPrefs.appCount, 0, gList);
    for (i = 0; i < gPrefs.appCount; i++) {
        const char *path = gPrefs.apps[i], *leaf = path;
        short k;
        for (k = 0; path[k]; k++) if (path[k] == ':') leaf = path + k + 1;
        c.h = 0; c.v = i;
        LSetCell((Ptr)leaf, (short)mystrlen(leaf), c, gList);
    }
    LSetDrawingMode(true, gList);
}

static Boolean HelperSelected(short *row)
{
    Cell c;
    c.h = 0; c.v = 0;
    if (gList == NULL || !LGetSelect(true, &c, gList)) return false;
    *row = c.v;
    return true;
}

static void SyncButtons(void)
{
    short row;
    if (gRemoveBtn) HiliteControl(gRemoveBtn, HelperSelected(&row) ? 0 : 255);
    if (gAutoBox) SetControlValue(gAutoBox, AutostartInstalled() ? 1 : 0);
}

/* Drop the selected helper's APP= line and save. */
static void RemoveHelperApp(void)
{
    short row, k;
    char  victim[PREFS_PATH_LEN];
    if (!HelperSelected(&row) || row >= gPrefs.appCount) return;
    /* By NAME, not by row: the file may have gained or lost a line since the list was filled. */
    mystrcpy(victim, gPrefs.apps[row]);
    FreshPrefs();
    for (row = 0; row < gPrefs.appCount && strcmp(gPrefs.apps[row], victim) != 0; row++) ;
    if (row >= gPrefs.appCount) { FillHelperList(); return; }   /* already gone */
    for (k = row; k < gPrefs.appCount - 1; k++)
        mystrcpy(gPrefs.apps[k], gPrefs.apps[k + 1]);
    gPrefs.appCount--;
    SavePrefs(&gPrefs);
    LoadPrefs(&gPrefs);
    FillHelperList();
}

static void DrawContent(void)
{
    Rect   r;
    Boolean running = DaemonRunning();

    SetPort(gWin);
    r = gWin->portRect;
    EraseRect(&r);
    if (!gCompact) DrawHeader();

    if (OnPage(0)) {
    /* Status */
    SetRect(&r, kMargin, kGStatus_T, kW - kMargin, kGStatus_T + 52);
    DrawGroup(&r, "\pStatus");
    DrawLight(24, kGStatus_T + 22, running);
    TextFont(0); TextSize(12);
    MoveTo(42, kGStatus_T + 22);
    DrawString(running ? "\pAppleBridge is running." : "\pAppleBridge is not running.");

    /* Host */
    SetRect(&r, kMargin, kGHost_T, kW - kMargin, kGHost_T + 76);
    DrawGroup(&r, "\pHost");
    TextFont(0); TextSize(12);
    MoveTo(24, kGHost_T + 24);
    DrawString("\pHost address:");
    MoveTo(24, kGHost_T + 48);
    DrawString("\pPort:");
    MoveTo(200, kGHost_T + 48);
    DrawString("\pName:");
    if (gIPField) {
        FrameRect(&gIPBox);
        FrameRect(&gPortBox);
        FrameRect(&gNameBox);
        TextFont(0); TextSize(12);
        TEUpdate(&(*gIPField)->viewRect, gIPField);
        TEUpdate(&(*gPortField)->viewRect, gPortField);
        TEUpdate(&(*gNameField)->viewRect, gNameField);
    }
    Note(24, kGHost_T + 68, gIPMsg[0] ? gIPMsg
         : "\pThe host server's Mac; port and name from its guest table.");

    /* Network */
    SetRect(&r, kMargin, kGNet_T, kW - kMargin, kGNet_T + 96);
    DrawGroup(&r, "\pNetwork");
    TextFont(0); TextSize(12);
    MoveTo(24, kGNet_T + 49);
    DrawString("\pPort:");
    MoveTo(24, kGNet_T + 71);
    DrawString("\pSpeed:");
    Note(24, kGNet_T + 89, "\pPort and speed take effect the next time AppleBridge starts.");
    }

    if (OnPage(1)) {

    /* Console look */
    SetRect(&r, kMargin, kGLook_T, kW - kMargin, kGLook_T + 32);
    DrawGroup(&r, "\pConsole Look");
    Note(250, kGLook_T + 22, "\pChanges the console window at once.");

    /* Hung applications (HANGKILL=) */
    SetRect(&r, kMargin, kGHang_T, kW - kMargin, kGHang_T + 32);
    DrawGroup(&r, "\pHung Applications");

    /* Helper applications */
    SetRect(&r, kMargin, kGHelp_T, kW - kMargin, kH - kMargin);
    DrawGroup(&r, "\pHelper Applications");
    FrameRect(&gListBox);
    if (gList) LUpdate(gWin->visRgn, gList);
    if (gPrefs.appCount == 0) Note(gListBox.left + 4, gListBox.top + 14, "\p(none)");
    Note(gListBox.left, kH - kMargin - 6, "\pStarted with AppleBridge, ToolServer first.");
    }

    TextFont(0); TextSize(12);
    DrawControls(gWin);
    if (gGifReady && !gCompact) GifDrawFrame(gWin, gLogoFrame, &gLogoRect);
}

/* Reflect gPrefs into the transport + serial radios, and dim the serial
 * sub-options unless Serial is selected. */
static void SyncTransportRadios(void)
{
    short i, hi;
    SetControlValue(gOTRadio,     gPrefs.transport == kTransportOT     ? 1 : 0);
    SetControlValue(gMacTCPRadio, gPrefs.transport == kTransportMacTCP ? 1 : 0);
    SetControlValue(gSerialRadio, gPrefs.transport == kTransportSerial ? 1 : 0);
    SetControlValue(gPortARadio,  gPrefs.serialPortB ? 0 : 1);
    SetControlValue(gPortBRadio,  gPrefs.serialPortB ? 1 : 0);
    for (i = 0; i < 4; i++)
        SetControlValue(gBaudRadio[i], gPrefs.serialBaud == kBaudVals[i] ? 1 : 0);
    SetControlValue(gSys7Radio, gPrefs.chrome == 1 ? 1 : 0);
    SetControlValue(gNeXTRadio, gPrefs.chrome == 1 ? 0 : 1);
    if (gPrefs.hangKill > 0) gHangLast = gPrefs.hangKill;
    SetControlValue(gHangBox, gPrefs.hangKill > 0 ? 1 : 0);
    for (i = 0; i < 3; i++) {
        /* the nearest offered value is marked; a hand-edited 45 shows as 60 until a radio is clicked */
        short pick = gHangLast <= 45 ? 0 : gHangLast <= 90 ? 1 : 2;
        SetControlValue(gHangRadio[i], i == pick ? 1 : 0);
        HiliteControl(gHangRadio[i], gPrefs.hangKill > 0 ? 0 : 255);
    }
    hi = (gPrefs.transport == kTransportSerial) ? 0 : 255;
    HiliteControl(gPortARadio, hi);
    HiliteControl(gPortBRadio, hi);
    for (i = 0; i < 4; i++) HiliteControl(gBaudRadio[i], hi);
}

/* Show or hide one control. A helper, not a function pointer: ShowControl and HideControl are inline traps,
 * and an inline trap has no address to take. */
static void Vis(ControlHandle c, Boolean visible)
{
    if (c == NULL) return;
    if (visible) ShowControl(c); else HideControl(c);
}

/* Compact only: show one page's controls, hide the other's, and move the keys accordingly. */
static void ShowPage(short page)
{
    short i;
    Boolean p0, p1;
    if (!gCompact) return;
    gPage = page;
    p0 = (Boolean)(page == 0); p1 = (Boolean)(page == 1);
    SetControlValue(gPage0Radio, p0 ? 1 : 0);
    SetControlValue(gPage1Radio, p1 ? 1 : 0);
    Vis(gAutoBox, p0); Vis(gSetIPBtn, p0); Vis(gOTRadio, p0); Vis(gMacTCPRadio, p0); Vis(gSerialRadio, p0);
    Vis(gPortARadio, p0); Vis(gPortBRadio, p0);
    for (i = 0; i < 4; i++) Vis(gBaudRadio[i], p0);
    Vis(gSys7Radio, p1); Vis(gNeXTRadio, p1); Vis(gHangBox, p1);
    for (i = 0; i < 3; i++) Vis(gHangRadio[i], p1);
    Vis(gAddBtn, p1); Vis(gRemoveBtn, p1);
    if (gList) { Vis((**gList).vScroll, p1); LSetDrawingMode(p1, gList); }
    if (gFocus) { if (p0) TEActivate(gFocus); else TEDeactivate(gFocus); }
    InvalRect(&gWin->portRect);
}

static void MakeControls(void)
{
    Rect r;

    if (gCompact) {
        SetRect(&r, 22, 8, 132, 24);
        gPage0Radio = NewControl(gWin, &r, "\pConnection", true, 1, 0, 1, 2, 0);
        SetRect(&r, 142, 8, 222, 24);
        gPage1Radio = NewControl(gWin, &r, "\pMore", true, 0, 0, 1, 2, 0);
    }

    /* Status: autostart is a state, so a checkbox (checkBoxProc = 1). */
    SetRect(&r, 22, kGStatus_T + 30, 340, kGStatus_T + 46);
    gAutoBox = NewControl(gWin, &r, "\pStart AppleBridge when this Mac starts up",
                          true, 0, 0, 1, 1 /*checkBoxProc*/, 0);

    /* Host: the field and its Set button. TENew wants the destination rect and
     * the view rect; one line, so they are the same. gIPBox is one pixel
     * outside so the frame does not eat the first character. */
    SetRect(&gIPBox, 124, kGHost_T + 11, 300, kGHost_T + 29);
    {
        Rect te = gIPBox;
        Str255 p;
        InsetRect(&te, 3, 2);
        TextFont(0); TextSize(12);              /* Chicago, as every label here */
        gIPField = TENew(&te, &te);
        CtoP(gPrefs.ip, p);
        if (p[0]) TESetText((Ptr)&p[1], (long)p[0], gIPField);
        /* Everything selected, so the first keystroke REPLACES the old address
         * instead of prepending to it. That is what a human expects of a
         * single-value field, and it is what makes the field usable from
         * outside: a machine being set up remotely receives key events but no
         * clicks, so "click at the end first" is not available to it. */
        TESetSelect(0L, 32767L, gIPField);
        TEActivate(gIPField);
        gFocus = gIPField;
    }
    /* Port and name, the second row. Empty port = the default 9000, shown empty rather than as 9000 so that
     * "not set" stays visible as such. */
    SetRect(&gPortBox, 124, kGHost_T + 35, 184, kGHost_T + 53);
    SetRect(&gNameBox, 250, kGHost_T + 35, 368, kGHost_T + 53);
    {
        Rect te;
        Str255 p;
        char num[8];
        short n = 0, k;
        long v = gPrefs.tcpPort;
        TextFont(0); TextSize(12);
        te = gPortBox; InsetRect(&te, 3, 2);
        gPortField = TENew(&te, &te);
        if (v > 0) {
            char tmp[8]; short t = 0;
            while (v > 0 && t < 7) { tmp[t++] = (char)('0' + v % 10); v /= 10; }
            for (k = t - 1; k >= 0; k--) num[n++] = tmp[k];
            TESetText(num, (long)n, gPortField);
        }
        te = gNameBox; InsetRect(&te, 3, 2);
        gNameField = TENew(&te, &te);
        CtoP(gPrefs.name, p);
        if (p[0]) TESetText((Ptr)&p[1], (long)p[0], gNameField);
    }
    SetRect(&r, 310, kGHost_T + 10, 368, kGHost_T + 30);
    gSetIPBtn = NewControl(gWin, &r, "\pSet", true, 0, 0, 1, 0 /*pushButProc*/, 0);

    /* Network (radioButProc == 2). */
    SetRect(&r, 22, kGNet_T + 14, 150, kGNet_T + 30);
    gOTRadio = NewControl(gWin, &r, "\pOpen Transport", true, 0, 0, 1, 2, 0);
    SetRect(&r, 160, kGNet_T + 14, 250, kGNet_T + 30);
    gMacTCPRadio = NewControl(gWin, &r, "\pMacTCP", true, 0, 0, 1, 2, 0);
    SetRect(&r, 260, kGNet_T + 14, 340, kGNet_T + 30);
    gSerialRadio = NewControl(gWin, &r, "\pSerial", true, 0, 0, 1, 2, 0);
    SetRect(&r, 80, kGNet_T + 36, 180, kGNet_T + 52);
    gPortARadio = NewControl(gWin, &r, "\pModem (A)", true, 0, 0, 1, 2, 0);
    SetRect(&r, 190, kGNet_T + 36, 300, kGNet_T + 52);
    gPortBRadio = NewControl(gWin, &r, "\pPrinter (B)", true, 0, 0, 1, 2, 0);
    {
        static unsigned char *baudLbl[4] = { "\p9600", "\p19200", "\p38400", "\p57600" };
        short i;
        for (i = 0; i < 4; i++) {
            SetRect(&r, (short)(80 + i * 76), kGNet_T + 58, (short)(80 + i * 76 + 72), kGNet_T + 74);
            gBaudRadio[i] = NewControl(gWin, &r, baudLbl[i], true, 0, 0, 1, 2, 0);
        }
    }

    /* Console look: System 7 or NeXT (the daemon's default). */
    SetRect(&r, 22, kGLook_T + 10, 112, kGLook_T + 26);
    gSys7Radio = NewControl(gWin, &r, "\pSystem 7", true, 0, 0, 1, 2, 0);
    SetRect(&r, 122, kGLook_T + 10, 200, kGLook_T + 26);
    gNeXTRadio = NewControl(gWin, &r, "\pNeXT", true, 0, 0, 1, 2, 0);

    /* Hung applications: a checkbox and its limit, one row. */
    SetRect(&r, 22, kGHang_T + 10, 236, kGHang_T + 26);
    gHangBox = NewControl(gWin, &r, "\pQuit a hung application after", true, 0, 0, 1, 1 /*checkBoxProc*/, 0);
    {
        static unsigned char *hangLbl[3] = { "\p30 s", "\p60 s", "\p120 s" };
        short i;
        for (i = 0; i < 3; i++) {
            SetRect(&r, (short)(244 + i * 62), kGHang_T + 10, (short)(244 + i * 62 + 60), kGHang_T + 26);
            gHangRadio[i] = NewControl(gWin, &r, hangLbl[i], true, 0, 0, 1, 2, 0);
        }
    }

    /* Helper applications: a real list with a scroll bar, Add.../Remove beside it. */
    SetRect(&gListBox, 24, kGHelp_T + 14, 320, kH - kMargin - 20);
    {
        Rect  view = gListBox, data;
        Point cell;
        InsetRect(&view, 1, 1);
        view.right -= 15;                       /* room for the vertical scroll bar */
        SetRect(&data, 0, 0, 1, 0);
        cell.h = (short)(view.right - view.left); cell.v = 0;
        TextFont(0); TextSize(12);              /* rows in Chicago 12, as Standard File's */
        gList = LNew(&view, &data, cell, 0, gWin, true, false, false, true);
        TextFont(0); TextSize(12);
        if (gList) (**gList).selFlags = lOnlyOne;
        FillHelperList();
    }
    SetRect(&r, 332, kGHelp_T + 14, 436, kGHelp_T + 34);
    gAddBtn = NewControl(gWin, &r, "\pAdd…", true, 0, 0, 1, 0, 0);
    SetRect(&r, 332, kGHelp_T + 42, 436, kGHelp_T + 62);
    gRemoveBtn = NewControl(gWin, &r, "\pRemove", true, 0, 0, 1, 0, 0);

    SyncTransportRadios();
    SyncButtons();
    ShowPage(0);
}

/* ---- menus: Apple, File, Edit (the HIG minimum) -------------------------- */

#define mApple 128
#define mFile  129
#define mEdit  130

static void MakeMenus(void)
{
    gAppleMenu = NewMenu(mApple, "\p\x14");
    AppendMenu(gAppleMenu, "\pAbout AppleBridge Config…;(-");
    AppendResMenu(gAppleMenu, 'DRVR');
    gFileMenu = NewMenu(mFile, "\pFile");
    AppendMenu(gFileMenu, "\pClose/W;(-;Quit/Q");
    gEditMenu = NewMenu(mEdit, "\pEdit");
    AppendMenu(gEditMenu, "\p(Undo/Z;(-;Cut/X;Copy/C;Paste/V;Clear");
    InsertMenu(gAppleMenu, 0);
    InsertMenu(gFileMenu, 0);
    InsertMenu(gEditMenu, 0);
    DrawMenuBar();
}

static void DoAbout(void)
{
    Str255 v;
    VersString(v);
    ParamText("\pAppleBridge Config", v, "\p", "\p");
    Alert(rAboutAlert, (ModalFilterProcPtr) 0);
}

static void DoEdit(short item)
{
    if (SystemEdit((short)(item - 1))) return;    /* a desk accessory had it */
    if (gFocus == NULL) return;
    switch (item) {
        case 3: TECut(gFocus);   ZeroScrap(); TEToScrap(); break;
        case 4: TECopy(gFocus);  ZeroScrap(); TEToScrap(); break;
        case 5: TEFromScrap();   TEPaste(gFocus);          break;
        case 6: TEDelete(gFocus);                          break;
    }
    if (gIPMsg[0]) SetIPMsg("\p");
    DrawContent();
}

static void DoMenu(long choice)
{
    short menu = HiWord(choice), item = LoWord(choice);
    if (menu == mApple) {
        if (item == 1) DoAbout();
        else {
            Str255 name;
            GetMenuItemText(gAppleMenu, item, name);
            OpenDeskAcc(name);
        }
    } else if (menu == mFile) {
        if (item == 1 || item == 3) gRunning = false;   /* Close: the only window */
    } else if (menu == mEdit) {
        DoEdit(item);
    }
    HiliteMenu(0);
}

static void HandleClick(EventRecord *ev)
{
    WindowPtr w;
    ControlHandle ctl;
    short part;
    Point pt;

    part = FindWindow(ev->where, &w);
    if (part == inMenuBar) {
        DoMenu(MenuSelect(ev->where));
    } else if (part == inSysWindow) {
        SystemClick(ev, w);
    } else if (part == inContent && w == gWin) {
        if (w != FrontWindow()) { SelectWindow(w); return; }
        pt = ev->where;
        GlobalToLocal(&pt);
        /* The field first: it is not a control, so FindControl would miss it
         * and the click would fall through to the window background. */
        if (OnPage(0)) {
            TEHandle hit = NULL;
            if (gIPField && PtInRect(pt, &gIPBox))   hit = gIPField;
            if (gPortField && PtInRect(pt, &gPortBox)) hit = gPortField;
            if (gNameField && PtInRect(pt, &gNameBox)) hit = gNameField;
            if (hit) {
                if (hit != gFocus) { if (gFocus) TEDeactivate(gFocus); gFocus = hit; TEActivate(gFocus); }
                TEClick(pt, (ev->modifiers & shiftKey) != 0, gFocus);
                return;
            }
        }
        if (gList && OnPage(1) && PtInRect(pt, &gListBox)) {
            LClick(pt, ev->modifiers, gList);
            SyncButtons();
            return;
        }
        if (FindControl(pt, gWin, &ctl)) {
            if (TrackControl(ctl, pt, NULL)) {
                if (gCompact && (ctl == gPage0Radio || ctl == gPage1Radio)) {
                    ShowPage(ctl == gPage0Radio ? 0 : 1);
                }
                else if (ctl == gAutoBox) {
                    if (GetControlValue(gAutoBox)) RemoveAutostart();
                    else                           InstallAutostart();
                }
                else if (ctl == gSetIPBtn)  { SaveHostIP(); }
                else if (ctl == gAddBtn)    { AddHelperApp(); FillHelperList(); }
                else if (ctl == gRemoveBtn) { RemoveHelperApp(); }
                else if (ctl == gOTRadio || ctl == gMacTCPRadio ||
                         ctl == gSerialRadio) {
                    /* Pick a networking service, reflect it in the radios, and
                     * persist it. The daemon re-reads NET= and swaps live. */
                    FreshPrefs();
                    gPrefs.transport = (ctl == gMacTCPRadio) ? kTransportMacTCP
                                     : (ctl == gSerialRadio) ? kTransportSerial
                                     : kTransportOT;
                    SyncTransportRadios();
                    SavePrefs(&gPrefs);
                }
                else if (ctl == gSys7Radio || ctl == gNeXTRadio) {
                    FreshPrefs();
                    gPrefs.chrome = (ctl == gSys7Radio) ? 1 : 0;
                    SyncTransportRadios();
                    SavePrefs(&gPrefs);
                }
                else if (ctl == gHangBox) {
                    /* The daemon re-reads HANGKILL= within ~5 s and arms or disarms the switch. */
                    FreshPrefs();
                    gPrefs.hangKill = GetControlValue(gHangBox) ? 0 : gHangLast;
                    SyncTransportRadios();
                    SavePrefs(&gPrefs);
                }
                else if (ctl == gHangRadio[0] || ctl == gHangRadio[1] || ctl == gHangRadio[2]) {
                    gHangLast = (ctl == gHangRadio[0]) ? kHangVals[0] : (ctl == gHangRadio[1]) ? kHangVals[1] : kHangVals[2];
                    FreshPrefs();
                    if (gPrefs.hangKill > 0) gPrefs.hangKill = gHangLast;
                    SyncTransportRadios();
                    SavePrefs(&gPrefs);
                }
                else if (ctl == gPortARadio || ctl == gPortBRadio) {
                    FreshPrefs();
                    gPrefs.serialPortB = (ctl == gPortBRadio);
                    SyncTransportRadios();
                    SavePrefs(&gPrefs);
                }
                else {
                    short i;
                    for (i = 0; i < 4; i++) {
                        if (ctl == gBaudRadio[i]) {
                            FreshPrefs();
                            gPrefs.serialBaud = kBaudVals[i];
                            SyncTransportRadios();
                            SavePrefs(&gPrefs);
                            break;
                        }
                    }
                }
                SyncButtons();
                DrawContent();
            }
        }
    } else if (part == inDrag && w == gWin) {
        Rect b; SetRect(&b, 4, 24, qd.screenBits.bounds.right - 4,
                        qd.screenBits.bounds.bottom - 4);
        DragWindow(w, ev->where, &b);
    } else if (part == inGoAway && w == gWin) {
        if (TrackGoAway(w, ev->where)) gRunning = false;
    }
}

/* The required Apple Events (2026-12-03). The SIZE resource says this app
 * understands high-level events, so on Shut Down or Restart the Finder sends
 * it a quit event and waits for the answer. Without a handler the event was
 * taken off the queue and never answered: the Finder waited, and a guest shut
 * down from outside (mac_shutdown, mac_reboot) stalled while this window was
 * open. Quitting needs no question: every change is saved when it is made,
 * except an address typed and not yet Set - dropped, as the close box drops
 * it. Only this panel quits; the daemon is not touched. */
static pascal OSErr HandleOpenApp(const AppleEvent *ae, AppleEvent *reply, long refcon)
{
#pragma unused(ae, reply, refcon)
    return noErr;
}

static pascal OSErr HandleNoDocs(const AppleEvent *ae, AppleEvent *reply, long refcon)
{
#pragma unused(ae, reply, refcon)
    return errAEEventNotHandled;    /* the panel opens and prints no documents */
}

static pascal OSErr HandleQuitApp(const AppleEvent *ae, AppleEvent *reply, long refcon)
{
#pragma unused(ae, reply, refcon)
    gRunning = false;
    return noErr;
}

static void InstallAEHandlers(void)
{
    AEInstallEventHandler(kCoreEventClass, kAEOpenApplication,
                          NewAEEventHandlerUPP(HandleOpenApp), 0, false);
    AEInstallEventHandler(kCoreEventClass, kAEOpenDocuments,
                          NewAEEventHandlerUPP(HandleNoDocs), 0, false);
    AEInstallEventHandler(kCoreEventClass, kAEPrintDocuments,
                          NewAEEventHandlerUPP(HandleNoDocs), 0, false);
    AEInstallEventHandler(kCoreEventClass, kAEQuitApplication,
                          NewAEEventHandlerUPP(HandleQuitApp), 0, false);
}

int main(void)
{
    EventRecord ev;
    Rect bounds;

    InitGraf(&qd.thePort);
    InitFonts();
    InitWindows();
    InitMenus();
    TEInit();
    InitDialogs(NULL);
    InitCursor();
    InstallAEHandlers();
    MakeMenus();

    PrefsDefaults(&gPrefs);
    LoadPrefs(&gPrefs);
    /* 0.8d49: the daemon's window position moved out of the shared prefs into
     * "AppleBridge Window", and SavePrefs no longer writes WIN=. Carry an old
     * WIN= across BEFORE this panel's first save drops it — but only when that
     * file does not exist yet, so the daemon's own newer value always wins. */
    if (!LoadWinPrefs(&gPrefs)) (void)SaveWinPrefs(&gPrefs);

    ChooseLayout();
    SetRect(&bounds, 0, 0, kW, kH);
    OffsetRect(&bounds, gCompact ? 26 : 40, 44);
    if (bounds.bottom > qd.screenBits.bounds.bottom - 4)          /* a small screen */
        OffsetRect(&bounds, 0, (short)(qd.screenBits.bounds.bottom - 4 - bounds.bottom));
    gWin = NewCWindow(NULL, &bounds, "\pAppleBridge Config", true,
                      noGrowDocProc, (WindowPtr)-1L, true, 0);
    SetPort(gWin);

    /* The banner's logo, upper left (installer_logo.r). */
    if (!gCompact) GifLoad();       /* compact: no banner, and no logo ticking for nothing */
    if (gGifReady) {
        SetRect(&gLogoRect, kMargin, 9, (short)(kMargin + gGif.w), (short)(9 + gGif.h));
        gLogoNext = TickCount();
    }
    MakeControls();
    DrawContent();

    while (gRunning) {
        if (gGifReady && TickCount() >= gLogoNext) {
            GrafPtr save;
            GetPort(&save);
            SetPort(gWin);
            GifDrawFrame(gWin, gLogoFrame, &gLogoRect);
            SetPort(save);
            gLogoFrame = (short)((gLogoFrame + 1) % gGif.count);
            gLogoNext  = TickCount() + gGif.delay;
        }
        if (WaitNextEvent(everyEvent, &ev, gGifReady ? 2L : 30L, NULL)) {
            switch (ev.what) {
                case mouseDown:
                    HandleClick(&ev);
                    break;
                case keyDown:
                case autoKey: {
                    /* 13 = Return, 3 = Enter, 8 = Backspace. Written as numbers
                     * on purpose: MPW C maps '\n' to CR and '\r' to LF, the
                     * reverse of every other C compiler, so a character literal
                     * here would read correctly and behave wrongly. */
                    char ch = (char)(ev.message & charCodeMask);
                    if (ev.modifiers & cmdKey) {
                        /* Cmd-S kept: it was this window's save-the-address key. */
                        if (ch == 's' || ch == 'S') { SaveHostIP(); DrawContent(); }
                        else DoMenu(MenuKey(ch));
                        break;
                    }
                    /* Return commits the field. A keyboard commit is not a
                     * convenience here: a guest driven from outside receives key
                     * events where synthetic clicks never arrive, so a button
                     * with no key equivalent is where remote setup stops. */
                    if (ch == 13 || ch == 3) { SaveHostIP(); DrawContent(); break; }
                    if (!OnPage(0)) break;          /* compact, page More: no field to type into */
                    if (ch == 9) { NextFocus((ev.modifiers & shiftKey) != 0); break; }   /* Tab */
                    if (gFocus) {
                        TEKey(ch, gFocus);
                        /* A stale "saved" beside a field being retyped is a lie;
                         * drop it on the first keystroke, and only then. */
                        if (gIPMsg[0]) { SetIPMsg("\p"); DrawContent(); }
                    }
                    break;
                }
                case activateEvt:
                    if ((WindowPtr)ev.message == gWin) {
                        Boolean on = (ev.modifiers & activeFlag) != 0;
                        if (gFocus && OnPage(0)) { if (on) TEActivate(gFocus); else TEDeactivate(gFocus); }
                        if (gList) LActivate(on, gList);
                    }
                    break;
                case kHighLevelEvent:
                    AEProcessAppleEvent(&ev);   /* quit at Shut Down, see above */
                    break;
                case updateEvt:
                    if ((WindowPtr)ev.message == gWin) {
                        BeginUpdate(gWin);
                        DrawContent();
                        EndUpdate(gWin);
                    }
                    break;
            }
        } else if (gFocus && OnPage(0)) {
            TEIdle(gFocus);         /* blink the caret; TE does nothing on its own */
        }
    }

    if (gList) LDispose(gList);
    if (gIPField) TEDispose(gIPField);
    if (gPortField) TEDispose(gPortField);
    if (gNameField) TEDispose(gNameField);
    if (gWin) DisposeWindow(gWin);
    return 0;
}
