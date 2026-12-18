/*
 * AppleBridge Installer - a preflight-checking 68K setup app.
 *
 * Turns "copy four fork-bearing binaries and hope" into a verified, relocatable
 * install. It:
 *   1. PROBES PRECONDITIONS (Gestalt: System 7, Apple Events, a TCP stack —
 *      Open Transport or MacTCP —, 32-bit addressing, RAM) and refuses to
 *      install a setup that can't work. This is its real value: the daemon
 *      otherwise just hangs silently when the environment is wrong.
 *   2. COPIES the binaries (data + resource forks) from the installer's own
 *      folder to a destination folder on the boot volume.
 *   3. SEEDS the prefs — including the HOME= install location, so the watchdog
 *      and config app find the daemon wherever it landed (relocatable).
 *   4. INSTALLS AUTOSTART (a Startup Items alias to the installed watchdog).
 *
 * Payload model: the binaries (AppleBridge, AppleBridgeWatchdog,
 * AppleBridgeConfig, optional AppleBridgeMenuLED) ship as SIBLINGS of this app
 * in one folder; the installer locates its own folder and copies from there.
 *
 * It PROBES the TCP stack without linking Open Transport: Gestalt for OT, and
 * for classic MacTCP (which need not register the 'mtcp' selector) a Device-
 * Manager OpenDriver(".IPP") — still no OT dependency. Reuses prefs.c +
 * mystring.c from the daemon suite.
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
#include <Shutdown.h>       /* ShutDwnStart - the post-install restart */
#include <Resources.h>
#include <Memory.h>
#include <Gestalt.h>
#include <Devices.h>     /* OpenDriver -> reliable classic-MacTCP '.IPP' probe */
#include <OSUtils.h>     /* GetDateTime/SecondsToDate - the log's timestamp */
#include <ToolUtils.h>
#include <prefs.h>
#include <mystring.h>

QDGlobals qd;

/* Gestalt selectors (raw four-char codes — avoids header-constant availability). */
#define kGestaltSysVer    'sysv'
#define kGestaltAEAttr    'evnt'
#define kGestaltAddrMode  'addr'
#define kGestaltLRAM      'lram'
#define kGestaltPRAM      'ram '   /* PHYSICAL RAM - 'lram' counts virtual memory too */
#define kGestaltOT        'otan'   /* Open Transport attributes */
#define kGestaltMacTCP    'mtcp'   /* MacTCP version */

#define kInstallerCreator 'ABis'
#define kDaemonCreator    'ABrg'
#define kConfigCreator    'ABcf'
#define kWatchdogCreator  'ABwd'

#define DEST_FOLDER_NAME  "\pAppleBridge"

/* Binary leaf names — same in the payload folder and the destination. */
#define LEAF_DAEMON   "AppleBridge"
#define LEAF_WATCHDOG "AppleBridgeWatchdog"
#define LEAF_CONFIG   "AppleBridgeConfig"
/* The journaling driver. The daemon opens it BY FILE from its home folder
 * (OpenResFile "ABJournalDRVR"), so it has to be installed alongside the
 * binaries or the journal verbs fail with fnfErr on a machine that otherwise
 * looks healthy. OPTIONAL: it is a separate build step, and a payload without
 * it still yields a working bridge — journaling is an extra. */
#define LEAF_JOURNAL  "ABJournalDRVR"
/* The control panel ('cdev', creator 'ABcp', mac/controlpanel). It goes to the
 * System Folder's Control Panels folder, not to the AppleBridge folder: a cdev
 * anywhere else is a document. OPTIONAL like the driver - a kit without it
 * still installs a working bridge, and AppleBridgeConfig does the same job
 * (2026-12-01). */
#define LEAF_CP       "AppleBridge CP"

#define ST_FAIL  0
#define ST_WARN  1
#define ST_PASS  2

typedef struct {
    char    label[40];
    char    detail[48];
    short   status;     /* ST_FAIL / ST_WARN / ST_PASS */
    Boolean critical;
} Check;

#define MAX_CHECKS 8

static Boolean      gRunning = true;
static WindowPtr    gWin = NULL;
static AppPrefs     gPrefs;
static ControlHandle gInstallBtn, gQuitBtn, gRestartBtn;
static MenuHandle    gAppleMenu = NULL, gFileMenu = NULL, gEditMenu = NULL;
static short   gLogoFrame = 0;
static long    gLogoNext  = 0;    /* TickCount of the next frame */
static Rect    gLogoRect;

static Check   gChecks[MAX_CHECKS];
static short   gNumChecks = 0;
static Boolean gCanInstall = false;
static Boolean gHasOT = false, gHasMacTCP = false, gHasSerial = false;
static Boolean gInstalled = false;
static char    gDestPath[PREFS_PATH_LEN];   /* "Vol:AppleBridge:" once known */
static char    gStatus[160];    /* line 1: what happened */
static char    gStatus2[160];   /* line 2: where the prefs went */
static char    gStatus3[160];   /* line 3: what is still needed */
static char    gStatus4[160];   /* line 4: the optional extra */
static Boolean gHadPrefs = true; /* did this Mac already have AppleBridge Prefs? (R14, 2026-12-18) */
static const char *gOlderPrefs = NULL; /* where an older copy was found and used: "in the Trash" / "on the desktop" */
/* Result of copying the OPTIONAL journaling driver. fnfErr = the payload has
 * none, which is normal and silent; anything else is worth telling, because an
 * install that quietly lacks it answers every journal verb with fnfErr. */
static OSErr   gJournalErr = fnfErr;
/* The same for the control panel. */
static OSErr   gCpErr = fnfErr;
static short   gAsideRemoved = 0;  /* "<leaf> old" copies deleted after this install */
static short   gAsideLeft = 0;     /* ...still open, left for the daemon's next start */

/* Memory profile (2026-11-21). The daemon's SIZE asks 12 MB preferred / 8 MB
 * minimum — headroom for 4 MB replies on the emulators. On a 12 MB PowerBook
 * Duo 230 that took every free byte and nothing else could launch; the same
 * daemon ran all day at 4,000 K. So the installer sizes the INSTALLED copy to
 * the machine's physical RAM, the way Get Info would, and says which profile it
 * chose, written to SIZE 0 (what Get Info edits and the Process Manager reads
 * first). 0 = leave the built-in SIZE alone (big machines, emulators). */
static long    gProfilePrefK = 0, gProfileMinK = 0;
static long    gPhysRAM = 0;               /* bytes, from Gestalt 'ram ' */
static OSErr   gProfileErr = 1;            /* 1 = not attempted */
static long    gNeedBytes = 0, gFreeBytes = 0;

/* ---- install log -------------------------------------------------------
 * Everything this program knows is drawn and then forgotten: the preflight
 * table, the four status lines, the error code of whichever copy failed. That
 * is bearable while an install works, and useless the moment somebody needs
 * help with one that did not — a window cannot be attached to a message, and
 * during an install the bridge does not exist yet, so no remote tool can read
 * the screen either. This writes the same facts to a plain text file at a
 * FIXED, predictable place, so helping somebody starts with one sentence:
 * "send me the file `AppleBridge Install Log` on your hard disk".
 *
 * Best effort throughout. A log that cannot be written is silent and changes
 * nothing about the install — the run has already done its work, and failing
 * it over its own record would be the tail wagging the dog. */
#define LOG_LEAF   "AppleBridge Install Log"
#define LOG_SIZE   4096L

static char    gLogPath[PREFS_PATH_LEN];  /* where it landed, or empty */
static OSErr   gCopyErr[3];               /* per mandatory binary */
static Boolean gInstallTried = false;

/* ---- animated logo, top right ------------------------------------------
   Ported verbatim from mac/claudeapp (the About-box party GIF), because that
   code is already proven on this guest: 'GFin' info + 'clut' + PackBits'd
   'Gfrm' frames, unpacked into one buffer and CopyBits'd through an offscreen
   PixMap. Sized 104x39 x 10 frames here — 20 KB of resources on a 33 KB app,
   which a 2 MB kit will not notice.

   The animation ticks on the installer's existing WaitNextEvent loop and never
   spins: a busy loop here would starve the daemon and freeze the bridge, which
   is the rule that governs every guest program in this project. */
#define kLogoBase 200
/* ---- animated About-box logo (the party GIF) -------------------------- */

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


static void DrawWrapped(const char *text, short left, short *y,
                        short right);

/* ---- small string/struct helpers --------------------------------------- */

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

/* Append a non-negative decimal to a C string. */
static void CatNum(char *dst, long n)
{
    char tmp[16];
    short i = 0, j;
    long k = mystrlen(dst);
    if (n == 0) { dst[k] = '0'; dst[k + 1] = '\0'; return; }
    while (n > 0) { tmp[i++] = (char)('0' + (n % 10)); n /= 10; }
    for (j = 0; j < i; j++) dst[k + j] = tmp[i - 1 - j];
    dst[k + i] = '\0';
}

static void AddCheck(const char *label, short status, Boolean critical, const char *detail)
{
    if (gNumChecks >= MAX_CHECKS) return;
    mystrncpy(gChecks[gNumChecks].label, label, 39);  gChecks[gNumChecks].label[39] = '\0';
    mystrncpy(gChecks[gNumChecks].detail, detail, 47); gChecks[gNumChecks].detail[47] = '\0';
    gChecks[gNumChecks].status = status;
    gChecks[gNumChecks].critical = critical;
    gNumChecks++;
}

/* ---- preflight --------------------------------------------------------- */

static OSErr MyFolder(short *vRef, long *dirID);

/* Data + resource fork bytes of `leaf` in (vRef, dirID); 0 if absent. */
static long ForkBytes(short vRef, long dirID, const char *leaf)
{
    HParamBlockRec pb;
    Str255 name;
    CtoP(leaf, name);
    pb.fileParam.ioCompletion = NULL;
    pb.fileParam.ioNamePtr = name;
    pb.fileParam.ioVRefNum = vRef;
    pb.fileParam.ioDirID = dirID;
    pb.fileParam.ioFDirIndex = 0;
    if (PBHGetFInfoSync(&pb) != noErr) return 0;
    return pb.fileParam.ioFlLgLen + pb.fileParam.ioFlRLgLen;
}

/* The existing destination folder's dirID, WITHOUT creating it (preflight must
 * not change the disk). fnfErr when there is no earlier install. */
static OSErr DestDirID(short vRef, long *dirID)
{
    CInfoPBRec pb;
    Str255 nm;
    BlockMoveData(DEST_FOLDER_NAME, nm, DEST_FOLDER_NAME[0] + 1);
    pb.dirInfo.ioCompletion = NULL;
    pb.dirInfo.ioNamePtr = nm;
    pb.dirInfo.ioVRefNum = vRef;
    pb.dirInfo.ioDrDirID = fsRtDirID;
    pb.dirInfo.ioFDirIndex = 0;
    if (PBGetCatInfoSync(&pb) != noErr) return fnfErr;
    if (!(pb.dirInfo.ioFlAttrib & 0x10)) return fnfErr;   /* a file, not a folder */
    *dirID = pb.dirInfo.ioDrDirID;
    return noErr;
}

static void RunChecks(void)
{
    long v;
    short i;

    gNumChecks = 0;
    gHasOT = gHasMacTCP = false;

    /* System 7.0+ */
    if (Gestalt(kGestaltSysVer, &v) == noErr) {
        short sv = (short)(v & 0xFFFF);
        char ver[24];
        ver[0] = '\0';
        CatNum(ver, (sv >> 8) & 0xF); mystrcat(ver, ".");
        CatNum(ver, (sv >> 4) & 0xF); mystrcat(ver, ".");
        CatNum(ver, sv & 0xF);
        AddCheck("System 7.0 or later", (sv >= 0x0700) ? ST_PASS : ST_FAIL, true, ver);
    } else {
        AddCheck("System 7.0 or later", ST_FAIL, true, "Gestalt failed");
    }

    /* Apple Events present (daemon needs them, else -903) */
    if (Gestalt(kGestaltAEAttr, &v) == noErr && (v & (1L << 0)))
        AddCheck("Apple Events", ST_PASS, true, "present");
    else
        AddCheck("Apple Events", ST_FAIL, true, "missing");

    /* A TCP stack: Open Transport OR MacTCP */
    gHasOT     = (Gestalt(kGestaltOT, &v) == noErr && v != 0);
    gHasMacTCP = (Gestalt(kGestaltMacTCP, &v) == noErr && v != 0);
    /* Classic MacTCP (e.g. the SE/30's 2.0.4) does NOT register the 'mtcp'
     * Gestalt selector -- only Open Transport's MacTCP-compat shim does, which
     * is why the OT-backed emulator passed preflight while a real machine with
     * stock MacTCP failed it. Fall back to the reliable probe: open the '.IPP'
     * driver (Device Manager only -- no OT linkage), exactly as the daemon's
     * MacTCP backend (transport_mactcp.c) does to bring the stack up. */
    if (!gHasMacTCP) {
        short ippRef;
        if (OpenDriver("\p.IPP", &ippRef) == noErr)
            gHasMacTCP = true;
    }
    /* Serial is always a viable transport on 68k hardware (modem/printer port);
     * probe the .AOut driver to confirm. This lets an Ethernet-less machine
     * (Plus/SE/Classic) pass preflight via the serial backend. */
    {
        short serRef;
        if (OpenDriver("\p.AOut", &serRef) == noErr) {
            gHasSerial = true;
            CloseDriver(serRef);
        }
    }
    /* A transport is required, but any of the three satisfies it. */
    if (gHasOT || gHasMacTCP)
        AddCheck("Network transport", ST_PASS, true, gHasOT ? "Open Transport" : "MacTCP");
    else if (gHasSerial)
        AddCheck("Network transport", ST_PASS, true, "Serial (modem port)");
    else
        AddCheck("Network transport", ST_FAIL, true, "none - need OT/MacTCP or serial");

    /* 32-bit addressing (advisory) */
    if (Gestalt(kGestaltAddrMode, &v) == noErr && (v & (1L << 0)))
        AddCheck("32-bit addressing", ST_PASS, false, "on");
    else
        AddCheck("32-bit addressing", ST_WARN, false, "24-bit - caps usable RAM");

    /* RAM -> memory profile. PHYSICAL RAM ('ram '), not 'lram': the Duo's
     * 12 MB with virtual memory on reported 14 MB through 'lram' and passed a
     * 12 MB check it could not meet (2026-11-21). The profile is applied to
     * the installed daemon's SIZE 0 after the copy; nothing is refused here,
     * because the smallest profile is what a 12 MB Duo ran on all day. It goes
     * into the installed daemon's SIZE 0, see ApplyMemoryProfile. */
    if (Gestalt(kGestaltPRAM, &v) == noErr || Gestalt(kGestaltLRAM, &v) == noErr) {
        char d[48];
        gPhysRAM = v;
        /* Sizes from the 0.8d50 measurements (dev2019, 2026-11-21): ~120 K in
         * use at idle; screenshot buffers and ToolServer replies are borrowed
         * from temporary memory, so the partition holds the base plus ONE copy
         * of the largest MPW reply (a 225 KB listing peaked at 350 K). 1,000 K
         * leaves ~800 KB for a reply; a larger one fails with a memory error.
         * Before the diet the Duo needed 4,000 K. */
        if (v <= 16L * 1024L * 1024L)      { gProfilePrefK = 1000; gProfileMinK = 600; }
        else if (v <= 32L * 1024L * 1024L) { gProfilePrefK = 2000; gProfileMinK = 1000; }
        else                               { gProfilePrefK = 0;    gProfileMinK = 0; }
        d[0] = '\0';
        CatNum(d, v / (1024L * 1024L)); mystrcat(d, " MB -> daemon ");
        if (gProfilePrefK) { CatNum(d, gProfilePrefK); mystrcat(d, " K"); }
        else               mystrcat(d, "12 MB (built-in)");
        AddCheck("Memory profile", (v >= 8L * 1024L * 1024L) ? ST_PASS : ST_WARN, false, d);
    } else {
        AddCheck("Memory profile", ST_WARN, false, "RAM unknown - built-in sizes");
    }

    /* Free space on the startup volume: the payload, plus room for the prefs,
     * the log and the Finder's desktop file. A REQUIRED check: on the Duo the
     * disk had 598 KB free and every copy came out short while the log said
     * "copied" (2026-11-21). What the install replaces is counted as free. */
    {
        short srcV, sysV;
        long  srcD, sysD, destD;
        HParamBlockRec vp;
        char  d[48];
        static const char *kPay[5] = { LEAF_DAEMON, LEAF_WATCHDOG, LEAF_CONFIG, LEAF_JOURNAL, LEAF_CP };
        short k;
        gNeedBytes = 256L * 1024L;
        gFreeBytes = 0;
        if (MyFolder(&srcV, &srcD) == noErr)
            for (k = 0; k < 5; k++) gNeedBytes += ForkBytes(srcV, srcD, kPay[k]);
        if (FindFolder(kOnSystemDisk, kSystemFolderType, kDontCreateFolder, &sysV, &sysD) == noErr) {
            vp.volumeParam.ioCompletion = NULL;
            vp.volumeParam.ioNamePtr = NULL;
            vp.volumeParam.ioVRefNum = sysV;
            vp.volumeParam.ioVolIndex = 0;
            if (PBHGetVInfoSync(&vp) == noErr)
                gFreeBytes = (long)vp.volumeParam.ioVFrBlk * vp.volumeParam.ioVAlBlkSiz;
            if (DestDirID(sysV, &destD) == noErr)
                for (k = 0; k < 4; k++) gFreeBytes += ForkBytes(sysV, destD, kPay[k]);
        }
        d[0] = '\0';
        CatNum(d, gFreeBytes / 1024L); mystrcat(d, " K free, need ");
        CatNum(d, gNeedBytes / 1024L); mystrcat(d, " K");
        AddCheck("Disk space", (gFreeBytes >= gNeedBytes) ? ST_PASS : ST_FAIL, true, d);
    }

    /* ToolServer: no Gestalt; located optionally during install (advisory) */
    /* Says what happens, not what used to. The installer stopped opening a
       picker for this (a file dialog nobody asked for), so a preflight line
       promising to "locate during install" would be describing a step that no
       longer exists — the kind of stale claim that sends somebody looking for
       a dialog that never comes. */
    AddCheck("ToolServer", ST_WARN, false, "optional - add later in the config panel");

    gCanInstall = true;
    for (i = 0; i < gNumChecks; i++)
        if (gChecks[i].critical && gChecks[i].status == ST_FAIL) gCanInstall = false;
}

/* ---- file-system helpers ----------------------------------------------- */

/* The folder this installer app lives in (its payload siblings are here). */
static OSErr MyFolder(short *vRef, long *dirID)
{
    ProcessSerialNumber psn;
    ProcessInfoRec info;
    FSSpec appSpec;

    GetCurrentProcess(&psn);
    info.processInfoLength = sizeof(info);
    info.processName = NULL;
    info.processAppSpec = &appSpec;
    if (GetProcessInformation(&psn, &info) != noErr) return ioErr;
    *vRef = appSpec.vRefNum;
    *dirID = appSpec.parID;
    return noErr;
}

/* Build a "Vol:dir:...:name" HFS path from an FSSpec by walking parents. */
static void FSSpecToPath(const FSSpec *spec, char *path)
{
    CInfoPBRec pb;
    Str255 nm;
    char nameC[256];
    char acc[512];
    char tmp[512];
    long dirID;

    PtoC(spec->name, acc);
    dirID = spec->parID;
    while (dirID != fsRtParID) {
        pb.dirInfo.ioCompletion = NULL;
        pb.dirInfo.ioNamePtr = nm;
        pb.dirInfo.ioVRefNum = spec->vRefNum;
        pb.dirInfo.ioFDirIndex = -1;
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

/* The destination folder ("AppleBridge" at the boot volume root), creating it
 * if absent. Returns its vRefNum + own dirID. */
static OSErr DestFolder(short *vRef, long *dirID)
{
    OSErr  err;
    short  sysVRef;
    long   sysDir, newDir;
    FSSpec folderSpec;
    CInfoPBRec pb;
    Str255 nm;

    err = FindFolder(kOnSystemDisk, kSystemFolderType, kDontCreateFolder, &sysVRef, &sysDir);
    if (err != noErr) return err;

    err = FSMakeFSSpec(sysVRef, fsRtDirID, DEST_FOLDER_NAME, &folderSpec);
    if (err == fnfErr) {
        err = FSpDirCreate(&folderSpec, 0, &newDir);
        if (err != noErr) return err;
    } else if (err != noErr) {
        return err;
    }

    /* Resolve the folder's own dirID. */
    BlockMoveData(folderSpec.name, nm, folderSpec.name[0] + 1);
    pb.dirInfo.ioCompletion = NULL;
    pb.dirInfo.ioNamePtr = nm;
    pb.dirInfo.ioVRefNum = folderSpec.vRefNum;
    pb.dirInfo.ioFDirIndex = 0;
    pb.dirInfo.ioDrDirID = folderSpec.parID;
    if (PBGetCatInfoSync(&pb) != noErr) return ioErr;
    *vRef = folderSpec.vRefNum;
    *dirID = pb.dirInfo.ioDrDirID;
    return noErr;
}

/* Copy one fork (data or resource) from src to dst. A missing source resource
 * fork is not an error. */
static OSErr CopyOneFork(const FSSpec *src, const FSSpec *dst, Boolean resFork)
{
    short sref, dref;
    OSErr err, e2;
    long  total, done, want;
    Ptr   buf;

    err = resFork ? FSpOpenRF(src, fsRdPerm, &sref) : FSpOpenDF(src, fsRdPerm, &sref);
    if (err != noErr) return resFork ? noErr : err;   /* no rsrc fork is fine */

    err = resFork ? FSpOpenRF(dst, fsRdWrPerm, &dref) : FSpOpenDF(dst, fsRdWrPerm, &dref);
    if (err != noErr) { FSClose(sref); return err; }

    SetEOF(dref, 0L);
    GetEOF(sref, &total);

    buf = NewPtr(16384L);
    if (buf == NULL) { FSClose(sref); FSClose(dref); return memFullErr; }

    done = 0; err = noErr;
    while (done < total) {
        want = total - done;
        if (want > 16384L) want = 16384L;
        e2 = FSRead(sref, &want, buf);
        if ((e2 != noErr && e2 != eofErr) || want == 0) { if (e2 != eofErr) err = e2; break; }
        e2 = FSWrite(dref, &want, buf);
        if (e2 != noErr) { err = e2; break; }
        done += want;
    }

    DisposePtr(buf);
    FSClose(sref);
    FSClose(dref);
    /* A copy that stopped early is a FAILED copy. The loop above leaves on
     * eofErr with err still noErr, so a fork could come out short and this
     * returned success: on the Duo the installer logged "copied" for three
     * programs that then failed to open with -39 (2026-11-21). */
    if (err == noErr && done != total) err = eofErr;
    return err;
}

/* Fork-aware copy of one file (both forks + type/creator + Finder flags). */
/* "<name> old", clamped to HFS's 31-character limit. */
static void AsideName(ConstStr255Param base, Str255 out)
{
    const char *suffix = " old";
    short n = base[0], i;

    if (n > 31 - 4) n = 31 - 4;
    for (i = 1; i <= n; i++) out[i] = base[i];
    for (i = 0; i < 4; i++) out[n + 1 + i] = (unsigned char)suffix[i];
    out[0] = (unsigned char)(n + 4);
}

/* With no prefs in the Preferences folder, look for the copy somebody moved away: the Trash
 * and the desktop of the boot volume, which is where a dragged-out file lands (R14; on the
 * Duo the prefs vanished just before an install and the kit's half-empty set replaced them,
 * 2026-11-21). A copy found is only READ: it stays where it is, so nothing the user can
 * see moves, and the window names the place. -> the place's name, or NULL. */
static const char *LoadOlderPrefs(AppPrefs *p)
{
    static const OSType     kWhere[2] = { kTrashFolderType, kDesktopFolderType };
    static const char      *kName[2]  = { "in the Trash", "on the desktop" };
    short  v, k;
    long   d;
    FSSpec spec;

    for (k = 0; k < 2; k++) {
        if (FindFolder(kOnSystemDisk, kWhere[k], kDontCreateFolder, &v, &d) != noErr) continue;
        if (FSMakeFSSpec(v, d, "\pAppleBridge Prefs", &spec) != noErr) continue;
        if (LoadPrefsFrom(p, &spec)) return kName[k];
    }
    return NULL;
}

/* Delete the "<leaf> old" copies this or an earlier install renamed aside (R14, 2026-12-18).
 * Nothing removed them but the daemon at its next start, and only three of the four: an
 * "AppleBridge old" started by hand on the Duo cost the prefs their TCPPORT=/NAME=. A copy
 * that is still OPEN (the running daemon or watchdog, a journaling driver the daemon has
 * loaded) refuses with fBsyErr and is counted as left: the daemon removes it when it
 * next starts, before it opens anything (RemoveOldBinaries). */
static void RemoveAsideCopies(short vRef, long dirID)
{
    static const char *kAside[4] = { LEAF_DAEMON, LEAF_WATCHDOG, LEAF_CONFIG, LEAF_JOURNAL };
    Str255 leaf, aside;
    FSSpec spec;
    OSErr  err;
    short  i;

    for (i = 0; i < 4; i++) {
        CtoP(kAside[i], leaf);
        AsideName(leaf, aside);
        if (FSMakeFSSpec(vRef, dirID, aside, &spec) != noErr) continue;   /* none: the usual case */
        err = FSpDelete(&spec);
        if (err == noErr) gAsideRemoved++;
        else              gAsideLeft++;
    }
}

/* Make `dst` replaceable. -> noErr when the name is free to be re-created.
 *
 * The old code called FSpDelete and IGNORED the result, which is wrong in the
 * one case that matters. Installing over an existing AppleBridge means the
 * destination is the RUNNING daemon: FSpDelete fails with fBsyErr, FSpCreate
 * then returns dupFNErr — which was treated as success — and the copy went on
 * to write into the open application's forks. It happened to fail at the first
 * fork open rather than corrupting a running binary, which is luck, not design.
 *
 * Renaming an open file IS allowed: it edits the catalog entry, not the forks.
 * That is exactly the trick `SWAPSELF` uses to let the daemon replace itself
 * (docs/SELF_UPDATE.md), proven on System 7 and Mac OS 9. Reusing it here is
 * what lets the installer upgrade a machine without stopping its bridge first —
 * and a bridge cannot be stopped by the thing driving the install, because
 * stopping it is what takes the driver away.
 */
static OSErr ClearDestination(const FSSpec *dst)
{
    FInfo  fi;
    OSErr  err;
    Str255 aside;
    FSSpec asideSpec;

    if (FSpGetFInfo(dst, &fi) != noErr) return noErr;   /* nothing in the way */

    err = FSpDelete(dst);
    if (err == noErr) return noErr;
    if (err != fBsyErr && err != opWrErr && err != permErr && err != fLckdErr)
        return err;                                      /* a real failure */

    AsideName(dst->name, aside);
    if (FSMakeFSSpec(dst->vRefNum, dst->parID, aside, &asideSpec) == noErr)
        FSpDelete(&asideSpec);      /* a previous aside; if it is open too, the
                                     * rename below fails and we report that */
    return FSpRename(dst, aside);
}

/* Read the copy back instead of trusting the writes (2026-11-21).
 *   1. both fork lengths equal the source's (a source without a resource fork
 *      is skipped there: FSpCreateResFile gave the copy an empty map);
 *   2. for an application, its resource map opens and CODE 0 is in it. The
 *      map sits at the END of the fork, so a truncated fork fails here even
 *      when the SOURCE was already short and the lengths agree.
 * -> noErr, eofErr (a fork is short) or the Resource Manager's error. */
/* 1 if the file's resource map opens and holds CODE 0, 0 if it opens without
 * one, -1 if the map cannot be opened at all. */
static short HasCode0(const FSSpec *spec)
{
    short ref, saved, has;
    saved = CurResFile();
    ref = FSpOpenResFile(spec, fsRdPerm);
    if (ref == -1) return -1;
    UseResFile(ref);
    SetResLoad(false);
    has = (Get1Resource('CODE', 0) != NULL) ? 1 : 0;
    SetResLoad(true);
    CloseResFile(ref);
    UseResFile(saved);
    return has;
}

static OSErr VerifyCopy(const FSSpec *src, const FSSpec *dst, OSType type)
{
    HParamBlockRec a, b;
    OSErr err;

    a.fileParam.ioCompletion = b.fileParam.ioCompletion = NULL;
    a.fileParam.ioNamePtr = (StringPtr)src->name; a.fileParam.ioVRefNum = src->vRefNum;
    a.fileParam.ioDirID = src->parID;             a.fileParam.ioFDirIndex = 0;
    b.fileParam.ioNamePtr = (StringPtr)dst->name; b.fileParam.ioVRefNum = dst->vRefNum;
    b.fileParam.ioDirID = dst->parID;             b.fileParam.ioFDirIndex = 0;
    if ((err = PBHGetFInfoSync(&a)) != noErr) return err;
    if ((err = PBHGetFInfoSync(&b)) != noErr) return err;
    if (a.fileParam.ioFlLgLen != b.fileParam.ioFlLgLen) return eofErr;
    if (a.fileParam.ioFlRLgLen > 0 && a.fileParam.ioFlRLgLen != b.fileParam.ioFlRLgLen) return eofErr;

    /* Only what the SOURCE has can be asked of the copy. ABJournalDRVR is typed
     * APPL but holds a DRVR and no CODE 0, and the first version of this check
     * reported it "not copied (error -192)" on the Duo while the file was whole
     * (2026-11-21). So: the copy's map must open whenever the source's does,
     * and CODE 0 is required only when the source carries one. */
    if (type != 'APPL' || a.fileParam.ioFlRLgLen == 0) return noErr;
    {
        short srcHasCode = HasCode0(src);
        short dstHasCode;
        if (srcHasCode < 0) return noErr;            /* the source's own map is unreadable: nothing to compare */
        dstHasCode = HasCode0(dst);
        if (dstHasCode < 0) return mapReadErr;       /* a truncated fork loses its map: it sits at the end */
        if (srcHasCode && !dstHasCode) return resNotFound;
    }
    return noErr;
}

/* Size the installed daemon the way Get Info does: in SIZE 0. The Process
 * Manager reads ID 0 FIRST and falls back to ID -1 only when there is no 0
 * ("the Finder stores the new size in a 'SIZE' resource with a resource ID of
 * 0 ... looks first for a 'SIZE' resource with an ID of 0", THINK Reference,
 * The Size Resource). The first version of this wrote -1; the daemon ships its
 * own SIZE 0 (12 MB / 8 MB), so the 4,000 K were ignored and the Duo's daemon
 * came up at 8,519 K with no room left for ToolServer (2026-11-21). ID 0 is
 * created from -1 when the binary has none. Bytes 2-5 preferred, 6-9 minimum. */
static OSErr ApplyMemoryProfile(const FSSpec *app, long prefK, long minK)
{
    short ref, saved;
    Handle h;
    OSErr err;

    saved = CurResFile();
    ref = FSpOpenResFile(app, fsRdWrPerm);
    if (ref == -1) { err = ResError(); return err ? err : mapReadErr; }
    UseResFile(ref);
    h = Get1Resource('SIZE', 0);
    if (h == NULL) {
        Handle dev = Get1Resource('SIZE', -1);
        if (dev != NULL) {
            h = dev;
            HandToHand(&h);
            if (h != NULL) AddResource(h, 'SIZE', 0, "\p");
        }
    }
    if (h == NULL || GetHandleSize(h) < 10) { CloseResFile(ref); UseResFile(saved); return resNotFound; }
    HNoPurge(h);
    *(long *)(*h + 2) = prefK * 1024L;
    *(long *)(*h + 6) = minK * 1024L;
    ChangedResource(h);
    WriteResource(h);
    err = ResError();
    CloseResFile(ref);
    UseResFile(saved);
    return err;
}

static OSErr CopyForks(const FSSpec *src, const FSSpec *dst)
{
    FInfo fi;
    OSErr err;

    if (FSpGetFInfo(src, &fi) != noErr) return fnfErr;

    err = ClearDestination(dst);
    if (err != noErr) return err;
    err = FSpCreate(dst, fi.fdCreator, fi.fdType, 0);
    if (err != noErr && err != dupFNErr) return err;
    /* Lay down a proper resource map first (a raw FSpOpenRF write onto a bare
     * FSpCreate'd file corrupts at offset 48 — same gotcha as fileio.c). */
    FSpCreateResFile(dst, fi.fdCreator, fi.fdType, 0);

    err = CopyOneFork(src, dst, false);
    if (err != noErr) return err;
    err = CopyOneFork(src, dst, true);
    if (err != noErr) return err;

    FSpSetFInfo(dst, &fi);   /* carry type/creator/flags */
    return VerifyCopy(src, dst, fi.fdType);
}

/* Drop a Startup Items alias to the installed watchdog (same recipe as the
 * config app's InstallAutostart). */
static OSErr InstallAutostart(const FSSpec *watchdog)
{
    FSSpec      aliasFile;
    AliasHandle alias;
    OSErr       err;
    short       vRef, refNum;
    long        dir;
    FInfo       fi;

    err = FindFolder(kOnSystemDisk, kStartupFolderType, kDontCreateFolder, &vRef, &dir);
    if (err != noErr) return err;
    err = FSMakeFSSpec(vRef, dir, "\pAppleBridge Watchdog", &aliasFile);
    /* An installer should point autostart at the watchdog it just installed, so
     * REPLACE any prior alias (unlike the config app, which leaves it alone). */
    if (err == noErr) FSpDelete(&aliasFile);
    else if (err != fnfErr) return err;

    err = NewAlias(NULL, watchdog, &alias);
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

    if (FSpGetFInfo(&aliasFile, &fi) == noErr) {
        fi.fdFlags |= 0x8000;              /* kIsAlias */
        FSpSetFInfo(&aliasFile, &fi);
    }
    return noErr;
}

/* ---- the install ------------------------------------------------------- */

/* -> noErr, or fnfErr when the file is not beside the installer, or whatever
 * the copy itself failed with. Returning a Boolean merged those two into one
 * verdict, and the caller then printed "are the binaries beside this
 * installer?" for BOTH — advice that points at the one thing which is not the
 * problem when the real cause is a busy destination. Measured on the SE/30,
 * 2026-07-28: the binaries were demonstrably beside it. */
static OSErr CopyBinary(short srcV, long srcD, short dstV, long dstD, const char *leaf)
{
    Str255 pLeaf;
    FSSpec src, dst;
    CtoP(leaf, pLeaf);
    if (FSMakeFSSpec(srcV, srcD, pLeaf, &src) != noErr) return fnfErr;
    FSMakeFSSpec(dstV, dstD, pLeaf, &dst);
    return CopyForks(&src, &dst);
}

/* The control panel into the Control Panels folder. NOT through
 * ClearDestination's rename-aside: an OPEN control panel holds its file, and
 * "AppleBridge CP old" left in Control Panels would be a second panel at the
 * next boot. A file that cannot be deleted is reported instead, so the reader
 * closes the panel and installs again. fnfErr = not in this payload. */
static OSErr CopyCdev(short srcV, long srcD)
{
    Str255 pLeaf;
    FSSpec src, dst;
    short  cpV;
    long   cpD;
    OSErr  err;
    CtoP(LEAF_CP, pLeaf);
    if (FSMakeFSSpec(srcV, srcD, pLeaf, &src) != noErr) return fnfErr;
    err = FindFolder(kOnSystemDisk, kControlPanelFolderType, kCreateFolder, &cpV, &cpD);
    if (err != noErr) return err;
    err = FSMakeFSSpec(cpV, cpD, pLeaf, &dst);
    if (err == noErr) {
        err = FSpDelete(&dst);
        if (err != noErr) return err;
    } else if (err != fnfErr) {
        return err;
    }
    return CopyForks(&src, &dst);
}

/* Append one CR-terminated line, never overrunning the buffer. Classic Mac
 * text is CR-separated; a log full of LFs opens as one long line in every
 * editor on this machine, which is exactly the kind of small wrongness that
 * makes somebody distrust the rest of the file. */
static void LogLine(char *buf, const char *text)
{
    if ((long)mystrlen(buf) + (long)mystrlen(text) + 2L >= LOG_SIZE) return;
    mystrcat(buf, text);
    mystrcat(buf, "\r");
}

/* "<label><pad>" so the columns line up without a tab, which classic editors
 * render at widths nobody agrees on. */
static void LogPad(char *buf, const char *text, short width)
{
    short i, n = (short)mystrlen(text);
    if ((long)mystrlen(buf) + width + 2L >= LOG_SIZE) return;
    mystrcat(buf, text);
    for (i = n; i < width; i++) mystrcat(buf, " ");
}

/* Two digits, zero-filled. An unpadded "2026-8-1" reads as sloppy and sorts
 * wrong, and a log's first line is where trust in the rest of it is decided. */
static void CatNum2(char *buf, long n)
{
    if (n < 10) mystrcat(buf, "0");
    CatNum(buf, n);
}

/* The installer's own build, straight out of its 'vers' resource. It is the
 * first thing anyone answering a support question has to ask, so it should
 * never have to be asked. */
static void LogVersion(char *buf)
{
    Handle h = Get1Resource('vers', 1);
    if (h == NULL || *h == NULL) { mystrcat(buf, "(no vers resource)"); return; }
    {
        unsigned char *p = (unsigned char *)*h + 6;   /* short version string */
        short n = (short)p[0], i;
        for (i = 1; i <= n; i++) {
            char one[2]; one[0] = (char)p[i]; one[1] = '\0';
            mystrcat(buf, one);
        }
    }
}

/* An OSErr as text, sign included — the number IS the diagnosis here. */
static void LogErrNum(char *buf, OSErr e)
{
    if (e < 0) { mystrcat(buf, "-"); CatNum(buf, -(long)e); }
    else       { CatNum(buf, (long)e); }
}

static void WriteInstallLog(void)
{
    FSSpec spec;
    short  refNum;
    long   count;
    char  *buf;
    short  i;
    unsigned long secs;
    DateTimeRec dt;
    Str255 pLeaf;
    OSErr  err;
    short  bootV;
    long   bootDir;
    static const char *kLeaf[3] = { LEAF_DAEMON, LEAF_WATCHDOG, LEAF_CONFIG };

    buf = NewPtr(LOG_SIZE);
    if (buf == NULL) return;
    buf[0] = '\0';

    LogLine(buf, "AppleBridge Installer - run log");
    mystrcat(buf, "when:  ");
    GetDateTime(&secs);
    SecondsToDate(secs, &dt);
    CatNum(buf, (long)dt.year);    mystrcat(buf, "-");
    CatNum2(buf, (long)dt.month);  mystrcat(buf, "-");
    CatNum2(buf, (long)dt.day);    mystrcat(buf, "  ");
    CatNum2(buf, (long)dt.hour);   mystrcat(buf, ":");
    CatNum2(buf, (long)dt.minute); mystrcat(buf, ":");
    CatNum2(buf, (long)dt.second);
    LogLine(buf, "");
    mystrcat(buf, "installer: ");
    LogVersion(buf);
    LogLine(buf, "");
    LogLine(buf, "");

    LogLine(buf, "--- preflight ---");
    for (i = 0; i < gNumChecks; i++) {
        if (gChecks[i].status == ST_PASS)      mystrcat(buf, "OK   ");
        else if (gChecks[i].status == ST_WARN) mystrcat(buf, "?    ");
        else                                   mystrcat(buf, "FAIL ");
        LogPad(buf, gChecks[i].label, 34);
        mystrcat(buf, gChecks[i].detail);
        if (gChecks[i].critical && gChecks[i].status == ST_FAIL)
            mystrcat(buf, "   <-- required");
        LogLine(buf, "");
    }
    LogLine(buf, gCanInstall ? "install enabled: yes"
                             : "install enabled: NO - a required check failed");
    LogLine(buf, "");

    LogLine(buf, "--- transports detected ---");
    LogLine(buf, gHasOT     ? "Open Transport: yes" : "Open Transport: no");
    LogLine(buf, gHasMacTCP ? "MacTCP:         yes" : "MacTCP:         no");
    LogLine(buf, gHasSerial ? "Serial:         yes" : "Serial:         no");
    LogLine(buf, "");

    LogLine(buf, "--- install ---");
    if (!gInstallTried) {
        LogLine(buf, "not attempted - this run only ran the preflight checks.");
    } else {
        mystrcat(buf, "destination: ");
        LogLine(buf, gDestPath[0] ? gDestPath : "(not resolved)");
        for (i = 0; i < 3; i++) {
            LogPad(buf, kLeaf[i], 24);
            if (gCopyErr[i] == 1)           mystrcat(buf, "not reached");
            else if (gCopyErr[i] == noErr)  mystrcat(buf, "copied");
            else if (gCopyErr[i] == fnfErr) mystrcat(buf, "MISSING - not beside the installer");
            else { mystrcat(buf, "FAILED - error "); LogErrNum(buf, gCopyErr[i]);
                   if (gCopyErr[i] == eofErr) mystrcat(buf, " (copy came out SHORT - disk full?)"); }
            LogLine(buf, "");
        }
        LogPad(buf, LEAF_JOURNAL, 24);
        if (gJournalErr == noErr)       mystrcat(buf, "copied");
        else if (gJournalErr == fnfErr) mystrcat(buf, "not in this payload (normal)");
        else { mystrcat(buf, "FAILED - error "); LogErrNum(buf, gJournalErr); }
        LogLine(buf, "");
        mystrcat(buf, "older copies ('... old'): ");
        CatNum(buf, (long)gAsideRemoved); mystrcat(buf, " removed");
        if (gAsideLeft) {
            mystrcat(buf, ", "); CatNum(buf, (long)gAsideLeft);
            mystrcat(buf, " still open - the daemon removes them at its next start");
        }
        LogLine(buf, "");
        LogPad(buf, LEAF_CP, 24);
        if (gCpErr == noErr)       mystrcat(buf, "copied to Control Panels");
        else if (gCpErr == fnfErr) mystrcat(buf, "not in this payload (normal)");
        else { mystrcat(buf, "FAILED - error "); LogErrNum(buf, gCpErr); }
        LogLine(buf, "");
        mystrcat(buf, "physical RAM: ");
        CatNum(buf, gPhysRAM / (1024L * 1024L)); mystrcat(buf, " MB; daemon memory: ");
        if (!gProfilePrefK)            mystrcat(buf, "built-in SIZE (12 MB / 8 MB)");
        else {
            CatNum(buf, gProfilePrefK); mystrcat(buf, " K / min ");
            CatNum(buf, gProfileMinK);  mystrcat(buf, " K");
            if (gProfileErr == noErr)  mystrcat(buf, " - set");
            else if (gProfileErr == 1) mystrcat(buf, " - not reached");
            else { mystrcat(buf, " - FAILED, error "); LogErrNum(buf, gProfileErr); }
        }
        LogLine(buf, "");
        mystrcat(buf, "disk: ");
        CatNum(buf, gFreeBytes / 1024L); mystrcat(buf, " K free, ");
        CatNum(buf, gNeedBytes / 1024L); mystrcat(buf, " K needed");
        LogLine(buf, "");
        LogLine(buf, gInstalled ? "result: installed" : "result: DID NOT COMPLETE");
    }
    LogLine(buf, "");

    if (gInstalled) {
        LogLine(buf, "--- prefs written ---");
        mystrcat(buf, "taken from: ");
        if (gHadPrefs)        LogLine(buf, "this Mac's Preferences folder");
        else if (gOlderPrefs) { mystrcat(buf, "an older copy "); LogLine(buf, gOlderPrefs); }
        else                  LogLine(buf, "the kit only - this Mac had none");
        mystrcat(buf, "IP=");
        LogLine(buf, gPrefs.ip[0] ? gPrefs.ip : "(empty - the host address is not set yet)");
        mystrcat(buf, "NET=");
        LogLine(buf, gPrefs.transport == kTransportMacTCP ? "MacTCP" :
                     gPrefs.transport == kTransportSerial ? "Serial" : "OT");
        mystrcat(buf, "HOME="); LogLine(buf, gPrefs.home);
        mystrcat(buf, "helper apps listed: "); CatNum(buf, (long)gPrefs.appCount);
        LogLine(buf, "");
        LogLine(buf, "");
    }

    LogLine(buf, "--- what the window said ---");
    if (!gStatus[0] && !gStatus2[0] && !gStatus3[0] && !gStatus4[0])
        LogLine(buf, "(nothing yet - no install has been attempted)");
    if (gStatus[0])  LogLine(buf, gStatus);
    if (gStatus2[0]) LogLine(buf, gStatus2);
    if (gStatus3[0]) LogLine(buf, gStatus3);
    if (gStatus4[0]) LogLine(buf, gStatus4);
    LogLine(buf, "");
    LogLine(buf, "Send this file with any question about this install.");

    /* Boot volume root (vRefNum 0 = default volume), ALWAYS the same place.
     * Not the destination folder: the runs that most need a log are the ones
     * where that folder was never created. */
    gLogPath[0] = '\0';
    CtoP(LOG_LEAF, pLeaf);
    /* The BOOT volume, resolved through FindFolder — NOT vRefNum 0.
     *
     * vRefNum 0 is the DEFAULT volume, which is the one the running
     * application was launched from. That is the same thing as the boot volume
     * only when the installer is run from the hard disk, which is how it was
     * tested and is NOT how it is used: the documented route runs it straight
     * off the mounted kit. Measured 2026-08-01 on a second machine — the log
     * landed on `AppleBridge Kit:`, the volume the user is told to drag to the
     * Trash immediately afterwards, so the record vanished with the medium it
     * documented. The first test passed for the wrong reason. */
    if (FindFolder(kOnSystemDisk, kSystemFolderType, kDontCreateFolder,
                   &bootV, &bootDir) != noErr)
        bootV = 0;                      /* last resort: the default volume */
    err = FSMakeFSSpec(bootV, fsRtDirID, pLeaf, &spec);
    if (err != noErr && err != fnfErr) { DisposePtr(buf); return; }
    /* 'ttxt' so a double-click opens it in SimpleText rather than nothing. */
    (void)FSpCreate(&spec, 'ttxt', 'TEXT', 0);
    if (FSpOpenDF(&spec, fsRdWrPerm, &refNum) != noErr) { DisposePtr(buf); return; }
    SetEOF(refNum, 0L);
    count = (long)mystrlen(buf);
    (void)FSWrite(refNum, &count, buf);
    FSClose(refNum);
    FlushVol(NULL, spec.vRefNum);      /* the machine may be restarted next */
    FSSpecToPath(&spec, gLogPath);
    DisposePtr(buf);
}

/* Every install path ends here, including the ones that gave up early, so the
 * log exists whatever happened. */
static void DoInstallRun(void);

static void DoInstall(void)
{
    DoInstallRun();
    WriteInstallLog();
}

static void DoInstallRun(void)
{
    short  srcV, dstV;
    long   srcD, dstD;
    FSSpec folderSpec, wdSpec;
    Str255 pName;

    gInstallTried = true;
    gCopyErr[0] = gCopyErr[1] = gCopyErr[2] = 1;   /* 1 = not reached */

    if (!gCanInstall) {
        mystrcpy(gStatus, "Cannot install: a required check failed.");
        return;
    }
    if (MyFolder(&srcV, &srcD) != noErr) {
        mystrcpy(gStatus, "Could not find the installer's own folder.");
        return;
    }
    if (DestFolder(&dstV, &dstD) != noErr) {
        mystrcpy(gStatus, "Could not create the destination folder.");
        return;
    }

    /* Resolve the destination path HERE, not after the copies. It is needed
     * for HOME= either way, and a run that fails on the first file should
     * still be able to say where it was aiming — "wrong volume" is a real
     * diagnosis and the log cannot offer it without this. */
    FSMakeFSSpec(dstV, fsRtDirID, DEST_FOLDER_NAME, &folderSpec);
    FSSpecToPath(&folderSpec, gDestPath);
    mystrcat(gDestPath, ":");

    /* Copy the three binaries (daemon, watchdog, config), naming whichever one
     * fails and why. One message for every cause is how "are the binaries
     * beside this installer?" came to be printed about a busy destination. */
    {
        static const char *kLeaves[3] = { LEAF_DAEMON, LEAF_WATCHDOG, LEAF_CONFIG };
        short i;
        for (i = 0; i < 3; i++) {
            OSErr cerr = CopyBinary(srcV, srcD, dstV, dstD, kLeaves[i]);
            gCopyErr[i] = cerr;
            if (cerr == noErr) continue;
            gStatus[0] = '\0';
            mystrcat(gStatus, "Copy failed for ");
            mystrcat(gStatus, kLeaves[i]);
            if (cerr == fnfErr) {
                mystrcat(gStatus, " - it is not beside this installer.");
            } else {
                mystrcat(gStatus, " - error ");
                if (cerr < 0) { mystrcat(gStatus, "-"); CatNum(gStatus, -(long)cerr); }
                else          { CatNum(gStatus, (long)cerr); }
                if (cerr == fBsyErr || cerr == opWrErr || cerr == permErr)
                    mystrcat(gStatus, " (in use, and could not be renamed aside)");
                if (cerr == eofErr)
                    mystrcat(gStatus, " (the copy came out short - is the disk full?)");
                mystrcat(gStatus, ".");
            }
            return;
        }
    }

    /* The journaling driver, if the payload carries one. Absent is the normal
     * case for a kit built before the driver existed, or from a guest that
     * never built it, so fnfErr is NOT an error here and says nothing.
     *
     * Any OTHER failure is reported (below, on the optional-extra line) rather
     * than swallowed: a copy that fails for a real reason — a locked file, a
     * full disk — would otherwise leave an install that looks complete and
     * whose journal verbs all return fnfErr, which is the "reports success,
     * does nothing" shape this project keeps paying for. It does not abort the
     * install: an optional extra must not cost somebody their bridge. */
    gJournalErr = CopyBinary(srcV, srcD, dstV, dstD, LEAF_JOURNAL);
    gCpErr = CopyCdev(srcV, srcD);
    RemoveAsideCopies(dstV, dstD);

    /* Size the installed daemon to this machine (see gProfilePrefK). A failure
     * here does not fail the install — the daemon still runs with its built-in
     * SIZE — but it is logged, because on a small machine that built-in SIZE is
     * exactly what keeps everything else from launching. */
    if (gProfilePrefK) {
        FSSpec dmn;
        CtoP(LEAF_DAEMON, pName);
        if (FSMakeFSSpec(dstV, dstD, pName, &dmn) == noErr)
            gProfileErr = ApplyMemoryProfile(&dmn, gProfilePrefK, gProfileMinK);
    }

    /* Seed prefs in three LAYERS, weakest first. The order is the whole point.
     *
     *   1. PrefsDefaults   — compiled-in fallbacks.
     *   2. the kit's prefs — shipped beside this installer by the host, which
     *      is the only party that knows which address the guest should dial.
     *   3. the machine's own prefs — whatever is already in the Preferences
     *      folder, which must WIN.
     *
     * Layer 2 is new (2026-07-28) and it closes an R2 hole. Until now nothing
     * read the kit's prefs file at all: LoadPrefs resolves its path through
     * FindFolder and looks nowhere else, so a fresh machine took its `IP=`
     * from the installer's COMPILED-IN default. That default was one
     * developer's address, so the install looked perfect on that LAN and
     * would have pointed a stranger's daemon at a stranger's computer — while
     * reporting full health, which is why nobody would have caught it.
     *
     * Layer 3 must come last, or reinstalling from a kit built on another host
     * would silently repoint a working daemon and drop its `APP=` chain-launch
     * list. A kit supplies what a machine does not know; it does not overrule
     * a machine that already knows. LoadPrefs resets `appCount` only after it
     * has opened a file, so a machine with no prefs keeps the kit's list.
     */
    PrefsDefaults(&gPrefs);
    {
        FSSpec kitPrefs;
        if (FSMakeFSSpec(srcV, srcD, "\pAppleBridge Prefs", &kitPrefs) == noErr)
            (void)LoadPrefsFrom(&gPrefs, &kitPrefs);   /* absent is fine */
    }
    /* No prefs of its own means everything below comes from the kit, which is written for the FIRST
     * guest: a second guest would dial port 9000 under no name and be served as another guest. On the
     * Duo that is how TCPPORT=/NAME= were lost (2026-11-21, the file most likely moved away just before
     * the install). Say so in the window and the log rather than write it quietly. */
    gHadPrefs = LoadPrefs(&gPrefs);
    if (!gHadPrefs) gOlderPrefs = LoadOlderPrefs(&gPrefs);
    /* Carry an old WIN= into "AppleBridge Window" before SavePrefs below drops
     * it (0.8d49). Without this the Duo's daemon lost its window position on the
     * first install of 0.8d49 (2026-11-21). An existing window file wins. */
    if (!LoadWinPrefs(&gPrefs)) (void)SaveWinPrefs(&gPrefs);
    mystrncpy(gPrefs.home, gDestPath, PREFS_PATH_LEN - 1);
    gPrefs.home[PREFS_PATH_LEN - 1] = '\0';
    /* Prefer a detected TCP stack; on an Ethernet-less machine fall to serial
     * (modem port A, 9600), so the daemon can reach the host over a cable. */
    if (gHasOT)
        gPrefs.transport = kTransportOT;
    else if (gHasMacTCP)
        gPrefs.transport = kTransportMacTCP;
    else {
        gPrefs.transport   = kTransportSerial;
        gPrefs.serialPortB = false;   /* modem port A */
        gPrefs.serialBaud  = 9600;
    }

    /* NO helper picker here, deliberately (operator's call, 2026-07-29).
       This used to open Standard File in the middle of the install, and a file
       dialog nobody asked for is confusing exactly because it is unexpected —
       a first-time user cannot know it wants ToolServer, and adding an alert to
       explain it was treating the symptom. Helpers are an OPTIONAL extra, so
       they belong where somebody goes looking for them: the Add Helper App
       button in AppleBridgeConfig (and the control panel), which is where the
       guidance and the guards live. The status line below points there, and
       README/docs/SETUP.md carry it too. */

    SavePrefs(&gPrefs);

    /* Install autostart: alias to the freshly-copied watchdog. */
    CtoP(LEAF_WATCHDOG, pName);
    FSMakeFSSpec(dstV, dstD, pName, &wdSpec);
    InstallAutostart(&wdSpec);

    /* Leave a one-shot marker for the daemon: it means "this next boot is the
     * first one after an install", and the daemon shows its welcome window
     * once and deletes the file. It lives beside the binaries rather than in
     * the prefs because it is a fact about ONE boot, not configuration, and
     * because deleting a file is a cleaner one-shot than rewriting prefs the
     * daemon may re-read at any time. */
    {
        FSSpec markSpec;
        CtoP("AppleBridge Welcome", pName);
        if (FSMakeFSSpec(dstV, dstD, pName, &markSpec) == fnfErr)
            (void)FSpCreate(&markSpec, kDaemonCreator, 'TEXT', 0);   /* 0 = system script */
    }

    gInstalled = true;
    gStatus[0] = '\0';
    mystrcat(gStatus, "Installed to ");
    mystrcat(gStatus, gDestPath);
    /* An install with no host address is incomplete, and saying "reboot to start
     * the bridge" would be a promise it cannot keep — the daemon will come up and
     * refuse to dial. Nothing here can derive the address: it belongs to the host.
     * So name the missing step instead of implying there is none (R2). */
    /* Name the file that was written. The preferences do NOT live in the
     * installation folder — they go to the System Folder's Preferences folder —
     * and somebody looking for them beside the binaries finds a template
     * instead, edits it, and changes nothing (R3). */
    /* "the Preferences folder", not a spelled-out English path: the folder is
     * located with FindFolder and is called whatever this System calls it. On
     * the German System 7.5 of the SE/30 it is `Systemordner:Preferences:`,
     * and printing `System Folder:…` sent a reader looking for a folder that
     * does not exist on their machine (2026-07-28). */
    /* ONE FACT PER LINE. This was a single sentence drawn with one DrawString
       at x=16 in a 460-pixel window, and it ran off the right edge: the reader
       saw "...prefs in the Preferences folder (AppleB" and could not discover
       how it ended. Reported 2026-07-29 by someone reading the window instead
       of the source. The destination path is machine-specific and unbounded,
       so no single line can be guaranteed to fit — splitting it is what makes
       the layout predictable rather than lucky. */
    gStatus2[0] = '\0';
    if (gHadPrefs)
        mystrcat(gStatus2, "Prefs in the Preferences folder (AppleBridge Prefs), this Mac's settings kept.");
    else if (gOlderPrefs) {
        mystrcat(gStatus2, "No AppleBridge Prefs in the Preferences folder: the copy ");
        mystrcat(gStatus2, gOlderPrefs);
        mystrcat(gStatus2, " was used, and left there.");
    } else
        mystrcat(gStatus2, "This Mac had no AppleBridge Prefs: the kit's were used. A second guest: "
                           "set Port and Name in AppleBridgeConfig.");

    gStatus3[0] = '\0';
    if (gPrefs.ip[0] == '\0')
        mystrcat(gStatus3, "Now set the host IP in the AppleBridge config panel.");
    else
        mystrcat(gStatus3, "Restart to start the bridge.");

    /* Name the optional extra rather than performing it uninvited. */
    gStatus4[0] = '\0';
    mystrcat(gStatus4, "Helper apps (ToolServer): add them in the AppleBridge config panel.");
    /* Only a REAL failure speaks. "The payload had no driver" (fnfErr) is the
     * ordinary case and would be noise on every install that does not use
     * journaling; a locked file or a full disk is not. */
    if (gJournalErr != noErr && gJournalErr != fnfErr) {
        mystrcat(gStatus4, " Note: ");
        mystrcat(gStatus4, LEAF_JOURNAL);
        mystrcat(gStatus4, " was not copied (error ");
        if (gJournalErr < 0) { mystrcat(gStatus4, "-"); CatNum(gStatus4, -(long)gJournalErr); }
        else                 { CatNum(gStatus4, (long)gJournalErr); }
        mystrcat(gStatus4, "); menu journaling stays unavailable.");
    }
    /* The panel: a busy file means it is open - say how to fix it. */
    if (gCpErr != noErr && gCpErr != fnfErr) {
        gStatus4[0] = '\0';
        mystrcat(gStatus4, "AppleBridge CP was not installed (error ");
        if (gCpErr < 0) { mystrcat(gStatus4, "-"); CatNum(gStatus4, -(long)gCpErr); }
        else            { CatNum(gStatus4, (long)gCpErr); }
        if (gCpErr == fBsyErr || gCpErr == opWrErr || gCpErr == permErr)
            mystrcat(gStatus4, "): close the control panel and install again.");
        else
            mystrcat(gStatus4, ").");
    }
}

/* ---- UI ---------------------------------------------------------------- */

/* Name the log file on the two screens somebody stares at when the install did
 * NOT work. Not on the success screen: there is no room below four status
 * lines, and nobody needs a log for a run that worked. */
static void DrawLogLine(short *y)
{
    char line[300];
    if (!gLogPath[0]) return;
    mystrcpy(line, "Log written to: ");
    mystrcat(line, gLogPath);
    DrawWrapped(line, 16, y, gWin->portRect.right - 16);
}


/* Defined below, beside the action it advertises; declared here because
 * DrawContent draws the ring and MPW C is C89 — an undeclared call would be
 * assumed to return int and the link would not care. */
static void FrameDefaultButton(ControlHandle c);

/* ---- the window, laid out by the Human Interface Guidelines (2026-12-01) --
 * The suite's banner at the top (the animated logo at the upper left, name and
 * version beside it, a gray rule - the same head as AppleBridgeConfig), the
 * checks in a titled group with a status light each, the outcome below it in
 * Chicago 12, and the buttons at the lower right with the default one
 * rightmost. The copyright moved to the About box (Apple menu). */
#define kW          460
#define kH          328
#define kMargin     12
#define kGeneva     3
#define kGroupTop   66
#define kRowH       15
#define rAboutAlert 303

static Boolean IsColorPort(void)
{
    return (((CGrafPtr)gWin)->portVersion & 0xC000) == 0xC000 &&
           (**((CGrafPtr)gWin)->portPixMap).pixelSize > 1;
}

static void GrayPen(void)
{
    if (IsColorPort()) {
        RGBColor g;
        g.red = g.green = g.blue = 0x8888;
        RGBForeColor(&g);
    } else {
        PenPat(&qd.gray);
    }
}

static void BlackPen(void)
{
    ForeColor(blackColor);
    PenNormal();
}

static void DrawGroup(const Rect *r, ConstStr255Param title)
{
    Rect t;
    short w;
    GrayPen();
    FrameRect(r);
    BlackPen();
    TextFont(0); TextSize(12); TextFace(0);
    w = StringWidth(title);
    SetRect(&t, (short)(r->left + 8), (short)(r->top - 8), (short)(r->left + 14 + w), (short)(r->top + 8));
    EraseRect(&t);
    MoveTo((short)(r->left + 11), (short)(r->top + 4));
    DrawString(title);
}

/* A check's light: green / yellow / red on colour; on a 1-bit screen filled
 * (pass), gray (optional) or crossed (failed). */
static void DrawCheckLight(short left, short baseline, short status)
{
    Rect led;
    SetRect(&led, left, (short)(baseline - 9), (short)(left + 10), (short)(baseline + 1));
    if (IsColorPort()) {
        RGBColor c;
        if (status == ST_PASS)      { c.red = 0x2000; c.green = 0xD000; c.blue = 0x2000; }
        else if (status == ST_WARN) { c.red = 0xF000; c.green = 0xC000; c.blue = 0x0000; }
        else                        { c.red = 0xF000; c.green = 0x3000; c.blue = 0x3000; }
        RGBForeColor(&c);
        PaintOval(&led);
        ForeColor(blackColor);
        FrameOval(&led);
    } else {
        EraseOval(&led);
        if (status == ST_PASS)      PaintOval(&led);
        else if (status == ST_WARN) FillOval(&led, &qd.gray);
        FrameOval(&led);
        if (status == ST_FAIL) {
            MoveTo(led.left + 2, led.top + 2); LineTo(led.right - 3, led.bottom - 3);
            MoveTo(led.right - 3, led.top + 2); LineTo(led.left + 2, led.bottom - 3);
        }
    }
}

static void DrawHeader(void)
{
    char   vbuf[64];
    Str255 pv;
    short  x = gGifReady ? (short)(gLogoRect.right + 12) : kMargin;
    TextFont(0); TextSize(12); TextFace(0);
    MoveTo(x, 26);
    DrawString("\pAppleBridge Installer");
    /* The build, beside the name. It is stamped into the log too, but a log is
     * read after the fact - somebody looking at the screen, or at a screenshot
     * in a bug report, has to be able to tell which installer it was (asked
     * for 2026-08-01). */
    TextFont(kGeneva); TextSize(9);
    MoveTo(x, 42);
    vbuf[0] = '\0';
    LogVersion(vbuf);
    if (vbuf[0]) { DrawString("\pVersion "); CtoP(vbuf, pv); DrawString(pv); DrawString("\p — "); }
    DrawString("\pinstalls the AppleBridge daemon on this Mac");
    GrayPen();
    MoveTo(kMargin, 56);
    LineTo((short)(kW - kMargin - 1), 56);
    BlackPen();
}

static void DrawContent(void)
{
    Rect r;
    short i, y;

    SetPort(gWin);
    r = gWin->portRect;
    r.bottom -= 44;
    EraseRect(&r);
    DrawHeader();

    /* The checks, one row each: light, what was checked, what was found. */
    SetRect(&r, kMargin, kGroupTop, kW - kMargin, (short)(kGroupTop + 14 + gNumChecks * kRowH));
    DrawGroup(&r, "\pThis Mac");
    TextFont(kGeneva); TextSize(10);
    y = kGroupTop + 22;
    for (i = 0; i < gNumChecks; i++) {
        Str255 p;
        DrawCheckLight(24, y, gChecks[i].status);
        MoveTo(42, y);
        CtoP(gChecks[i].label, p); DrawString(p);
        MoveTo(200, y);
        CtoP(gChecks[i].detail, p); DrawString(p);
        y += kRowH;
    }

    /* The outcome, in the dialog font. */
    y = (short)(r.bottom + 20);
    TextFont(0); TextSize(12);
    if (!gCanInstall) {
        MoveTo(kMargin + 4, y);
        DrawString("\pA required check failed, so AppleBridge cannot be installed here.");
        y += 16;
        TextFont(kGeneva); TextSize(10);
        DrawLogLine(&y);
    } else if (gInstalled) {
        DrawWrapped(gStatus,  kMargin + 4, &y, kW - kMargin - 4);
        TextFont(kGeneva); TextSize(10);
        DrawWrapped(gStatus2, kMargin + 4, &y, kW - kMargin - 4);
        DrawWrapped(gStatus3, kMargin + 4, &y, kW - kMargin - 4);
        DrawWrapped(gStatus4, kMargin + 4, &y, kW - kMargin - 4);
    } else {
        MoveTo(kMargin + 4, y);
        DrawString(gStatus[0] ? "\pThe install did not finish." : "\pReady to install.");
        y += 16;
        TextFont(kGeneva); TextSize(10);
        if (gStatus[0]) {
            DrawWrapped(gStatus, kMargin + 4, &y, kW - kMargin - 4);
            DrawLogLine(&y);          /* a failed attempt: point at the record */
        } else {
            MoveTo(kMargin + 4, y);
            DrawString("\pInstall copies AppleBridge to this Mac and starts it with every startup.");
        }
    }
    TextFont(0); TextSize(12);

    /* Wipe both ring positions before redrawing: the erase above stops at the
     * button strip, which is where the ring lives, so a ring that moved would
     * otherwise stay behind and the window would advertise two default
     * buttons at once (seen 2026-07-31). */
    {
        Rect rr;
        if (gInstallBtn) { rr = (**gInstallBtn).contrlRect; InsetRect(&rr, -4, -4); EraseRect(&rr); }
        if (gRestartBtn) { rr = (**gRestartBtn).contrlRect; InsetRect(&rr, -4, -4); EraseRect(&rr); }
    }
    DrawControls(gWin);
    /* Ring whichever button Return will press. Before installing that is
     * Install - unless the preflight refused, in which case there is no
     * default action and promising one would be a lie. Afterwards it is
     * Restart, the only door that leads anywhere. */
    if (gInstalled)          FrameDefaultButton(gRestartBtn);
    else if (gCanInstall)    FrameDefaultButton(gInstallBtn);
    if (gGifReady) GifDrawFrame(gWin, gLogoFrame, &gLogoRect);
}

/* Draw `text` from `left` to `right`, wrapping on word boundaries and
   advancing *y per line.

   The status line used to be one DrawString at x=16 in a 460-pixel window,
   and it says things like "Installed to <path>; prefs in the Preferences
   folder (AppleBridge Prefs) - now set the host IP in AppleBridgeConfig."
   That runs past the right edge and the tail is simply unreachable — the
   operator sees a sentence stop mid-word and cannot find out how it ends.
   Reported 2026-07-29 by somebody reading the window rather than the source.
   The destination path is machine-specific and unbounded, so no fixed window
   width can be "wide enough": it has to wrap. */
static void DrawWrapped(const char *text, short left, short *y, short right)
{
    Str255 line, test;
    short  i = 0, w, k, n;
    char   word[80];

    line[0] = 0;
    while (text[i]) {
        w = 0;
        while (text[i] && text[i] != ' ' && w < 78) word[w++] = text[i++];
        while (text[i] == ' '            && w < 78) word[w++] = text[i++];

        n = line[0];
        for (k = 1; k <= n; k++) test[k] = line[k];
        for (k = 0; k < w && n < 254; k++) test[++n] = word[k];
        test[0] = (unsigned char) n;

        if (line[0] > 0 && StringWidth(test) > right - left) {
            MoveTo(left, *y);
            DrawString(line);
            *y += (qd.thePort->txSize >= 12) ? 16 : 13;
            n = 0;
            for (k = 0; k < w && n < 254; k++) line[++n] = word[k];
            line[0] = (unsigned char) n;
        } else {
            for (k = 0; k <= n; k++) line[k] = test[k];
            line[0] = (unsigned char) n;
        }
    }
    if (line[0]) {
        MoveTo(left, *y);
        DrawString(line);
        *y += (qd.thePort->txSize >= 12) ? 16 : 13;
    }
}

static void MakeButtons(void)
{
    Rect r;
    short top = gWin->portRect.bottom - 32;
    short right = gWin->portRect.right - 16;

    /* HIG: the default button at the lower right, the other one to its left.
     * Install and Restart share the rightmost place - Restart is hidden until
     * there is something to reboot INTO, and shown by DoPrimaryAction. */
    SetRect(&r, right - 80, top, right, top + 20);
    gInstallBtn = NewControl(gWin, &r, "\pInstall", true, 0, 0, 1, 0, 0);
    gRestartBtn = NewControl(gWin, &r, "\pRestart", false, 0, 0, 1, 0, 0);
    SetRect(&r, right - 80 - 12 - 70, top, right - 80 - 12, top + 20);
    gQuitBtn = NewControl(gWin, &r, "\pQuit", true, 0, 0, 1, 0, 0);

    HiliteControl(gInstallBtn, gCanInstall ? 0 : 255);   /* 255 = disabled */
}

/* The one action the window is asking for, whichever stage it is at.
 *
 * Before installing that is Install; afterwards it is Restart, because the
 * daemon comes up through Startup Items and nothing else starts it, so an
 * installed machine that is not restarted is an install that does not work
 * yet — which is why the Quit button is taken away at that point.
 *
 * It exists as a function so the button and the Return key cannot drift apart,
 * and it matters beyond convenience: a guest being set up from another machine
 * receives key events but not synthetic clicks (measured 2026-07-31 — TCC
 * blocks event posting from outside the GUI session, so neither cliclick nor
 * System Events reaches the guest, while keystrokes arrive). Everything up to
 * this window can be driven by key alone — Cmd-O opens the kit volume and this
 * application, arrow keys select in the Finder — and without this the chain
 * stopped at a button, one step from done. The daemon's own click injection
 * would hit the button easily and is precisely what does not exist yet: it is
 * what this installer installs.
 */
static void DoPrimaryAction(void)
{
    if (!gInstalled) {
        if (!gCanInstall) return;              /* preflight said no; stay put */
        DoInstall();
        HiliteControl(gInstallBtn, gInstalled ? 255 : 0);
        if (gInstalled) {
            HideControl(gInstallBtn);
            ShowControl(gRestartBtn);
            HideControl(gQuitBtn);
            if (gFileMenu) DisableItem(gFileMenu, 1);   /* Quit: as the button */
        }
    } else {
        ShutDwnStart();
    }
    DrawContent();
}

/* The heavy ring classic Mac OS draws around the default button. Purely a
 * promise to the eye — the behaviour lives in DoPrimaryAction — but a Return
 * key that works and is not advertised helps nobody. */
static void FrameDefaultButton(ControlHandle c)
{
    Rect r;
    if (!c || !(*c)->contrlVis) return;
    r = (*c)->contrlRect;
    InsetRect(&r, -4, -4);
    PenSize(3, 3);
    FrameRoundRect(&r, 16, 16);
    PenSize(1, 1);
}

/* ---- menus: Apple, File, Edit (the HIG minimum; Edit serves desk accessories) */
#define mApple 128
#define mFile  129
#define mEdit  130

static void MakeMenus(void)
{
    gAppleMenu = NewMenu(mApple, "\p\x14");
    AppendMenu(gAppleMenu, "\pAbout AppleBridge Installer…;(-");
    AppendResMenu(gAppleMenu, 'DRVR');
    gFileMenu = NewMenu(mFile, "\pFile");
    AppendMenu(gFileMenu, "\pQuit/Q");
    gEditMenu = NewMenu(mEdit, "\pEdit");
    AppendMenu(gEditMenu, "\p(Undo/Z;(-;(Cut/X;(Copy/C;(Paste/V;(Clear");
    InsertMenu(gAppleMenu, 0);
    InsertMenu(gFileMenu, 0);
    InsertMenu(gEditMenu, 0);
    DrawMenuBar();
}

static void DoMenu(long choice)
{
    short menu = HiWord(choice), item = LoWord(choice);
    if (menu == mApple) {
        if (item == 1) {
            char vbuf[64];
            Str255 pv;
            vbuf[0] = '\0';
            LogVersion(vbuf);
            CtoP(vbuf, pv);
            ParamText("\pAppleBridge Installer", pv, "\p", "\p");
            Alert(rAboutAlert, (ModalFilterProcPtr) 0);
        } else {
            Str255 name;
            GetMenuItemText(gAppleMenu, item, name);
            OpenDeskAcc(name);
        }
    } else if (menu == mFile) {
        /* Gated as the Quit button is: once installed, only Restart leads on. */
        if (item == 1 && !gInstalled) gRunning = false;
    } else if (menu == mEdit) {
        (void)SystemEdit((short)(item - 1));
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
        pt = ev->where;
        GlobalToLocal(&pt);
        if (FindControl(pt, gWin, &ctl)) {
            if (TrackControl(ctl, pt, NULL)) {
                /* Install and Restart both go through DoPrimaryAction, which is
                   also what Return triggers, so the button and the key cannot
                   come to mean different things. Install only disables on
                   success — a failed attempt stays retryable — and once the
                   install has happened Restart is the only action that leads
                   anywhere, so Quit is taken away (operator's call 2026-07-29).
                   The cost is stated rather than hidden: somebody who wants out
                   without restarting has to quit the emulator instead. */
                if (ctl == gInstallBtn && gCanInstall && !gInstalled) {
                    DoPrimaryAction();
                } else if (ctl == gRestartBtn) {
                    DoPrimaryAction();
                } else if (ctl == gQuitBtn) {
                    gRunning = false;
                }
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
    MakeMenus();

    gStatus[0] = '\0';
    RunChecks();
    /* Before any button is pressed. A preflight that disables the Install
     * button is precisely the run somebody writes in about, and until now it
     * left nothing behind at all. Rewritten in full after an install. */
    WriteInstallLog();

    SetRect(&bounds, 0, 0, kW, kH);
    OffsetRect(&bounds, 40, 44);
    if (bounds.bottom > qd.screenBits.bounds.bottom - 4)          /* a small screen */
        OffsetRect(&bounds, 0, (short)(qd.screenBits.bounds.bottom - 4 - bounds.bottom));
    gWin = NewCWindow(NULL, &bounds, "\pAppleBridge Installer", true,
                      noGrowDocProc, (WindowPtr)-1L, true, 0);
    SetPort(gWin);
    MakeButtons();

    /* The banner's logo, upper left - the same head as AppleBridgeConfig. */
    GifLoad();
    if (gGifReady) {
        SetRect(&gLogoRect, kMargin, 9, (short)(kMargin + gGif.w), (short)(9 + gGif.h));
        gLogoNext = TickCount();
    }
    DrawContent();

    while (gRunning) {
        /* One frame per delay, driven by the event loop's own idle. The sleep
           below is 30 ticks, so ask for a shorter one while animating. */
        if (gGifReady && TickCount() >= gLogoNext) {
            GifDrawFrame(gWin, gLogoFrame, &gLogoRect);
            gLogoFrame = (short)((gLogoFrame + 1) % gGif.count);
            gLogoNext  = TickCount() + gGif.delay;
        }
        if (WaitNextEvent(everyEvent, &ev, gGifReady ? 2L : 30L, NULL)) {
            switch (ev.what) {
                case mouseDown:
                    HandleClick(&ev);
                    break;
                case keyDown:
                case autoKey:
                    if (ev.modifiers & cmdKey) {
                        char k = (char)(ev.message & charCodeMask);
                        /* Cmd-W as well as Cmd-Q, and both cases of each. The
                         * window has a close box, so a Mac user reaches for
                         * Cmd-W first and it did nothing; Cmd-Q matched only
                         * lowercase, so Caps Lock defeated it too.
                         *
                         * Gated on !gInstalled deliberately, mirroring the Quit
                         * BUTTON, which is hidden once the install succeeds: the
                         * bridge does not run until the machine restarts, so
                         * leaving by any door would leave a machine that looks
                         * installed and is not. The keyboard equivalent exists
                         * exactly when the button does — no hidden escape, and
                         * no key that silently disagrees with the UI. */
                        if ((k == 'w' || k == 'W') && !gInstalled)
                            gRunning = false;
                        else
                            DoMenu(MenuKey(k));
                    } else {
                        /* 13 = Return, 3 = Enter. Numbers rather than character
                         * literals because MPW C maps '\n' to CR and '\r' to
                         * LF, the reverse of every other C compiler — a literal
                         * would read correctly here and behave wrongly. */
                        char k = (char)(ev.message & charCodeMask);
                        if (k == 13 || k == 3) DoPrimaryAction();
                    }
                    break;
                case updateEvt:
                    BeginUpdate((WindowPtr)ev.message);
                    DrawContent();
                    EndUpdate((WindowPtr)ev.message);
                    break;
            }
        }
    }

    if (gWin) DisposeWindow(gWin);
    return 0;
}
