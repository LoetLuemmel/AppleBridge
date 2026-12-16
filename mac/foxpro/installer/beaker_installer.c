/*
 * Install FoxPro Beaker - a one-window installer for the patched FoxPro 2.5b.
 *
 * The package folder holds this app and its payload as siblings:
 *
 *     FoxPro Beaker, FoxHelp.hlp, FoxPro.int, FoxPro Readme
 *         -> <startup volume>:Microsoft FoxPro:   (if that folder exists,
 *            next to an original FoxPro) else -> <startup>:FoxPro Beaker:
 *     Microsoft:Help:{Microsoft Help, Help On Help, FoxPro Help}
 *         -> System Folder:Microsoft:Help:
 *
 * FoxHelp.hlp is a Microsoft Help 1 document (type HELP, creator MSHE). It
 * opens only with the MSHE engine in System Folder:Microsoft:Help; without it
 * FoxPro's Help menu does nothing (found 2026-12-16 on dev2019). The Office
 * generation of that engine (creator MSH2) is a different program: if one is
 * found, it is left alone and reported, never overwritten.
 *
 * The registered name (shown in About FoxPro, returned by WHOAMI() and the
 * Apple Event "Do Whoami") is typed into the window and written into the
 * INSTALLED copy: DATA 0 at $A56A holds it as a Pascal string XORed with $A6
 * in a 64-byte field (plain "sxfs" 00 01 in front of it, the serial number
 * after it). The installer checks DATA 0's size and that signature before it
 * writes, and writes nothing into a FoxPro it does not recognise. At most 31
 * characters: WHOAMI() returns no more.
 *
 * Policy: FoxPro Beaker is REPLACED (a running copy is renamed aside - that
 * is allowed on an open file); everything else is kept when present. Every
 * copy is read back (fork lengths, CODE 0 for an application).
 *
 * No modal dialogs on purpose: an Alert starves the AppleBridge daemon on the
 * guests this is tested on. One window, two buttons; Return = Install.
 * The fork copy, ClearDestination and VerifyCopy are taken from the
 * AppleBridge installer (mac/installer/installer.c), where they were proved.
 */

#include <Quickdraw.h>
#include <Fonts.h>
#include <Windows.h>
#include <Menus.h>
#include <Events.h>
#include <Controls.h>
#include <Dialogs.h>
#include <TextEdit.h>
#include <Processes.h>
#include <Files.h>
#include <Folders.h>
#include <Resources.h>
#include <Memory.h>
#include <ToolUtils.h>
#include <Devices.h>    /* OpenDeskAcc (Desk.h is retired in these headers) - without it SC compiles a C call, Link fails */
#include <Sound.h>      /* SysBeep (moved there from OSUtils.h) */
#include <string.h>

QDGlobals qd;

#define kW 500
#define kH 360
#define kMaxLines 16

static WindowPtr     gWin;
static ControlHandle gInstallBtn, gQuitBtn;
static Boolean       gRunning = true, gInstalled = false;
static char          gLines[kMaxLines][80];
static short         gNLines = 0;
static char          gTarget[256];
static TEHandle      gTE;
static Rect          gFieldRect;
#define kMaxName 31

/* ---- text helpers ---------------------------------------------------- */

static void CtoP(const char *c, Str255 p)
{
    short n = (short)strlen(c);
    if (n > 255) n = 255;
    p[0] = (unsigned char)n;
    memcpy(p + 1, c, n);
}

static void PtoC(const unsigned char *p, char *c)
{
    memcpy(c, p + 1, p[0]);
    c[p[0]] = '\0';
}

static void CatNum(char *dst, long n)
{
    char tmp[16]; short i = 0; Boolean neg = n < 0;
    if (neg) n = -n;
    do { tmp[i++] = (char)('0' + n % 10); n /= 10; } while (n && i < 15);
    dst += strlen(dst);
    if (neg) *dst++ = '-';
    while (i) *dst++ = tmp[--i];
    *dst = '\0';
}

static void DrawContent(void);

static void Log(const char *a, const char *b)
{
    if (gNLines >= kMaxLines) return;
    strcpy(gLines[gNLines], a);
    if (b) strncat(gLines[gNLines], b, 79 - strlen(gLines[gNLines]));
    gNLines++;
    if (gWin) { SetPort(gWin); DrawContent(); }
}

/* ---- file system ----------------------------------------------------- */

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

/* dirID of `name` inside (vRef, parID); create it if `create`. */
static OSErr SubDir(short vRef, long parID, ConstStr255Param name, Boolean create, long *dirID)
{
    CInfoPBRec pb;
    Str255 nm;
    OSErr err;

    memcpy(nm, name, name[0] + 1);
    pb.dirInfo.ioCompletion = NULL;
    pb.dirInfo.ioNamePtr = nm;
    pb.dirInfo.ioVRefNum = vRef;
    pb.dirInfo.ioFDirIndex = 0;
    pb.dirInfo.ioDrDirID = parID;
    err = PBGetCatInfoSync(&pb);
    if (err == noErr) {
        if (!(pb.dirInfo.ioFlAttrib & 0x10)) return dirNFErr;   /* a file of that name */
        *dirID = pb.dirInfo.ioDrDirID;
        return noErr;
    }
    if (err != fnfErr || !create) return err;
    return DirCreate(vRef, parID, name, dirID);
}

/* A short yield per chunk: the copy of 5 MB from a file server must not
 * take the machine away from background processes (the bridge among them). */
static void Yield(void)
{
    EventRecord ev;
    (void)WaitNextEvent(0, &ev, 0L, NULL);
}

static OSErr CopyOneFork(const FSSpec *src, const FSSpec *dst, Boolean resFork)
{
    short sref, dref;
    OSErr err, e2;
    long  total, done, want;
    Ptr   buf;

    err = resFork ? FSpOpenRF(src, fsRdPerm, &sref) : FSpOpenDF(src, fsRdPerm, &sref);
    if (err != noErr) return resFork ? noErr : err;

    err = resFork ? FSpOpenRF(dst, fsRdWrPerm, &dref) : FSpOpenDF(dst, fsRdWrPerm, &dref);
    if (err != noErr) { FSClose(sref); return err; }

    SetEOF(dref, 0L);
    GetEOF(sref, &total);

    buf = NewPtr(32768L);
    if (buf == NULL) { FSClose(sref); FSClose(dref); return memFullErr; }

    done = 0; err = noErr;
    while (done < total) {
        want = total - done;
        if (want > 32768L) want = 32768L;
        e2 = FSRead(sref, &want, buf);
        if ((e2 != noErr && e2 != eofErr) || want == 0) { if (e2 != eofErr) err = e2; break; }
        e2 = FSWrite(dref, &want, buf);
        if (e2 != noErr) { err = e2; break; }
        done += want;
        Yield();
    }

    DisposePtr(buf);
    FSClose(sref);
    FSClose(dref);
    if (err == noErr && done != total) err = eofErr;   /* stopped early = failed */
    return err;
}

/* Rename an in-use destination aside ("<name> old"); delete a free one. */
static OSErr ClearDestination(const FSSpec *dst)
{
    FInfo  fi;
    OSErr  err;
    Str255 aside;
    FSSpec asideSpec;
    short  n, i;

    if (FSpGetFInfo(dst, &fi) != noErr) return noErr;
    err = FSpDelete(dst);
    if (err == noErr) return noErr;
    if (err != fBsyErr && err != opWrErr && err != permErr && err != fLckdErr)
        return err;
    n = dst->name[0]; if (n > 27) n = 27;
    for (i = 1; i <= n; i++) aside[i] = dst->name[i];
    memcpy(aside + n + 1, " old", 4);
    aside[0] = (unsigned char)(n + 4);
    if (FSMakeFSSpec(dst->vRefNum, dst->parID, aside, &asideSpec) == noErr)
        FSpDelete(&asideSpec);
    return FSpRename(dst, aside);
}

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
    if (type != 'APPL' || a.fileParam.ioFlRLgLen == 0) return noErr;
    {
        short s = HasCode0(src), d;
        if (s < 0) return noErr;
        d = HasCode0(dst);
        if (d < 0) return mapReadErr;
        if (s && !d) return resNotFound;
    }
    return noErr;
}

/* Copy both forks, Finder info and the dates; then read the copy back. */
static OSErr CopyFile(const FSSpec *src, const FSSpec *dst)
{
    FInfo fi;
    CInfoPBRec pb;
    Str255 nm;
    unsigned long crDat = 0, mdDat = 0;
    OSErr err;

    if (FSpGetFInfo(src, &fi) != noErr) return fnfErr;

    memcpy(nm, src->name, src->name[0] + 1);
    pb.hFileInfo.ioCompletion = NULL; pb.hFileInfo.ioNamePtr = nm;
    pb.hFileInfo.ioVRefNum = src->vRefNum; pb.hFileInfo.ioFDirIndex = 0;
    pb.hFileInfo.ioDirID = src->parID;
    if (PBGetCatInfoSync(&pb) == noErr) {
        crDat = pb.hFileInfo.ioFlCrDat; mdDat = pb.hFileInfo.ioFlMdDat;
    }

    err = ClearDestination(dst);
    if (err != noErr) return err;
    err = FSpCreate(dst, fi.fdCreator, fi.fdType, 0);
    if (err != noErr) return err;
    FSpCreateResFile(dst, fi.fdCreator, fi.fdType, 0);   /* a proper map first */

    if ((err = CopyOneFork(src, dst, false)) != noErr) return err;
    if ((err = CopyOneFork(src, dst, true)) != noErr) return err;

    fi.fdFlags &= ~0x0100;          /* hasBeenInited off: the Finder places it */
    fi.fdLocation.h = fi.fdLocation.v = 0;
    FSpSetFInfo(dst, &fi);

    if (crDat) {
        memcpy(nm, dst->name, dst->name[0] + 1);
        pb.hFileInfo.ioNamePtr = nm; pb.hFileInfo.ioVRefNum = dst->vRefNum;
        pb.hFileInfo.ioFDirIndex = 0; pb.hFileInfo.ioDirID = dst->parID;
        if (PBGetCatInfoSync(&pb) == noErr) {
            pb.hFileInfo.ioFlCrDat = crDat; pb.hFileInfo.ioFlMdDat = mdDat;
            pb.hFileInfo.ioDirID = dst->parID;
            (void)PBSetCatInfoSync(&pb);
        }
    }
    return VerifyCopy(src, dst, fi.fdType);
}

/* ---- the install ---------------------------------------------------- */

#define kReplace 1
#define kKeep    0

/* One payload item. -> true when it is in place afterwards. */
static Boolean InstallItem(short sV, long sD, short dV, long dD,
                           const char *name, short policy, OSType wantCreator)
{
    FSSpec src, dst;
    FInfo  have;
    Str255 pn;
    char   line[80];
    OSErr  err;

    CtoP(name, pn);
    if (FSMakeFSSpec(sV, sD, pn, &src) != noErr) {
        Log("  missing in the package: ", name);
        return false;
    }
    err = FSMakeFSSpec(dV, dD, pn, &dst);
    if (err == noErr && FSpGetFInfo(&dst, &have) == noErr && policy == kKeep) {
        if (wantCreator && have.fdCreator != wantCreator) {
            /* the Office engine (MSH2) under the same name: not ours to touch */
            strcpy(line, "  kept: "); strcat(line, name);
            strcat(line, " - creator is not ");
            {
                char t[5]; memcpy(t, &wantCreator, 4); t[4] = '\0'; strcat(line, t);
            }
            strcat(line, "; FoxPro help needs it");
            Log(line, NULL);
            return false;
        }
        Log("  already there, kept: ", name);
        return true;
    }
    Log("  copying ", name);
    err = CopyFile(&src, &dst);
    gNLines--;                          /* replace the "copying" line */
    if (err != noErr) {
        strcpy(line, "  FAILED: "); strcat(line, name);
        strcat(line, ", error "); CatNum(line, err);
        Log(line, NULL);
        return false;
    }
    Log("  copied: ", name);
    return true;
}

/* Write `name` (C string, MacRoman) into the installed copy's DATA 0. */
#define kNameOff   0xA56AL
#define kFieldLen  64
#define kData0Size 56248L
static OSErr SetRegisteredName(short vRef, long dirID, const char *name)
{
    FSSpec spec;
    short  ref, saved, n, i;
    Handle h;
    unsigned char *p;
    static const unsigned char sig[6] = { 's', 'x', 'f', 's', 0, 1 };
    OSErr  err;

    if (FSMakeFSSpec(vRef, dirID, "\pFoxPro Beaker", &spec) != noErr) return fnfErr;
    saved = CurResFile();
    ref = FSpOpenResFile(&spec, fsRdWrPerm);
    if (ref == -1) return ResError();
    UseResFile(ref);
    h = Get1Resource('DATA', 0);
    err = noErr;
    if (h == NULL) err = resNotFound;
    else if (GetHandleSize(h) != kData0Size) err = paramErr;         /* another FoxPro */
    else {
        p = (unsigned char *)*h + kNameOff;
        if (memcmp(p - 6, sig, 6) != 0 || (unsigned char)(p[0] ^ 0xA6) >= kFieldLen)
            err = paramErr;                                          /* not the field */
        else {
            n = (short)strlen(name);
            if (n > kMaxName) n = kMaxName;
            p[0] = (unsigned char)(n ^ 0xA6);
            for (i = 0; i < n; i++) p[1 + i] = (unsigned char)((unsigned char)name[i] ^ 0xA6);
            for (i = n + 1; i < kFieldLen; i++) p[i] = 0xA6;         /* encrypted zeros */
            ChangedResource(h);
            WriteResource(h);
            err = ResError();
        }
    }
    CloseResFile(ref);
    UseResFile(saved);
    return err;
}

static void DoInstall(void)
{
    short sV, dV;
    long  sD, sysD, appD, msD, helpD, pkgMsD, pkgHelpD;
    short ok = 0, total = 0;
    char  line[80], name[kMaxName + 1];
    Boolean appOk;
    OSErr err;

    {   /* the registered name from the field */
        CharsHandle t = TEGetText(gTE);
        short n = (*gTE)->teLength;
        short i;
        if (n > kMaxName) n = kMaxName;
        /* A loop, not memcpy: with memcpy the name came out empty when the
         * installer ran from the AppleShare volume (teLength 7, first char
         * '!', name[0] 0 - 2026-12-16; not explained, not worth an hour). */
        for (i = 0; i < n; i++) name[i] = (*t)[i];
        name[n] = '\0';
    }
    gNLines = 0;
    if (name[0] == '\0') { Log("Please type a registered name first.", NULL); return; }
    if (MyFolder(&sV, &sD) != noErr) { Log("Cannot find the installer's own folder.", NULL); return; }
    if (FindFolder(kOnSystemDisk, kSystemFolderType, kDontCreateFolder, &dV, &sysD) != noErr) {
        Log("Cannot find the System Folder.", NULL); return;
    }

    /* 1. the program and its files */
    if (SubDir(dV, fsRtDirID, "\pMicrosoft FoxPro", false, &appD) == noErr)
        strcpy(gTarget, "the folder Microsoft FoxPro (next to the original)");
    else if (SubDir(dV, fsRtDirID, "\pFoxPro Beaker", true, &appD) == noErr)
        strcpy(gTarget, "a new folder FoxPro Beaker");
    else { Log("Cannot create the folder FoxPro Beaker.", NULL); return; }
    Log("Program -> ", gTarget);
    appOk = InstallItem(sV, sD, dV, appD, "FoxPro Beaker", kReplace, 0);
    total++; ok += appOk;
    if (appOk) {
        total++;
        err = SetRegisteredName(dV, appD, name);
        if (err == noErr) { ok++; Log("  registered name: ", name); }
        else {
            strcpy(line, "  registered name NOT set, error "); CatNum(line, err);
            Log(line, NULL);
        }
    }
    total++; ok += InstallItem(sV, sD, dV, appD, "FoxHelp.hlp",   kKeep, 0);
    total++; ok += InstallItem(sV, sD, dV, appD, "FoxPro.int",    kKeep, 0);
    total++; ok += InstallItem(sV, sD, dV, appD, "FoxPro Readme", kKeep, 0);

    /* 2. the Microsoft Help engine into the System Folder */
    Log("Help engine -> System Folder:Microsoft:Help", NULL);
    if (SubDir(sV, sD, "\pMicrosoft", false, &pkgMsD) != noErr ||
        SubDir(sV, pkgMsD, "\pHelp", false, &pkgHelpD) != noErr) {
        Log("  the package has no Microsoft:Help folder", NULL);
    } else if (SubDir(dV, sysD, "\pMicrosoft", true, &msD) != noErr ||
               SubDir(dV, msD, "\pHelp", true, &helpD) != noErr) {
        Log("  cannot create System Folder:Microsoft:Help", NULL);
    } else {
        total++; ok += InstallItem(sV, pkgHelpD, dV, helpD, "Microsoft Help", kKeep, 'MSHE');
        total++; ok += InstallItem(sV, pkgHelpD, dV, helpD, "Help On Help",   kKeep, 0);
        total++; ok += InstallItem(sV, pkgHelpD, dV, helpD, "FoxPro Help",    kKeep, 0);
    }

    strcpy(line, "Done: "); CatNum(line, ok); strcat(line, " of "); CatNum(line, total);
    strcat(line, ok == total ? " items in place." : " items in place - see above.");
    Log(line, NULL);
    gInstalled = (ok == total);
}

/* ---- window --------------------------------------------------------- */

static void FrameDefault(ControlHandle c)
{
    Rect r;
    if (!c || !(*c)->contrlVis || (*c)->contrlHilite == 255) return;
    r = (*c)->contrlRect;
    InsetRect(&r, -4, -4);
    PenSize(3, 3);
    FrameRoundRect(&r, 16, 16);
    PenSize(1, 1);
}

static void DrawContent(void)
{
    Rect r;
    short y, i;

    r = gWin->portRect;
    r.bottom -= 84;
    EraseRect(&r);
    r = gWin->portRect;                  /* the button strip: a hidden button's */
    r.top = r.bottom - 44;               /* default ring must go with it */
    EraseRect(&r);
    TextFont(0); TextSize(12);
    MoveTo(16, 24); DrawString("\pFoxPro Beaker 2.5b");
    TextFont(1); TextSize(9);
    MoveTo(16, 40);
    DrawString("\pMicrosoft FoxPro 2.5b with !BeakerTest, the Apple Event \"Do Whoami\"");
    MoveTo(16, 52);
    DrawString("\pand the language function WHOAMI(). Patched copy, AppleBridge 2026-12-16.");
    MoveTo(16, 64); LineTo(kW - 16, 64);

    y = 80;
    if (gNLines == 0) {
        MoveTo(16, y); DrawString("\pInstalls the program, FoxHelp.hlp, FoxPro.int and the Readme into");
        y += 12; MoveTo(16, y); DrawString("\p\"Microsoft FoxPro\" on the startup disk (or a new folder \"FoxPro Beaker\"),");
        y += 12; MoveTo(16, y); DrawString("\pand the Microsoft Help engine into System Folder:Microsoft:Help.");
        y += 18; MoveTo(16, y); DrawString("\pFiles already present are kept; FoxPro Beaker itself is replaced.");
        y += 12; MoveTo(16, y); DrawString("\pThe original Microsoft FoxPro is never touched.");
        y += 18; MoveTo(16, y); DrawString("\pThe name below appears in About FoxPro and is what WHOAMI() returns");
        y += 12; MoveTo(16, y); DrawString("\p(at most 31 characters).");
    } else {
        Str255 p;
        for (i = 0; i < gNLines; i++, y += 12) {
            CtoP(gLines[i], p);
            MoveTo(16, y); DrawString(p);
        }
    }
    TextFont(0); TextSize(12);
    MoveTo(16, gFieldRect.bottom - 5); DrawString("\pRegistered name:");
    r = gFieldRect; InsetRect(&r, -3, -3); FrameRect(&r);
    TEUpdate(&gFieldRect, gTE);
    DrawControls(gWin);
    FrameDefault(gInstalled ? gQuitBtn : gInstallBtn);
}

static void DoPrimary(void)
{
    if (gInstalled) { gRunning = false; return; }
    SetCursor(*GetCursor(watchCursor));
    DoInstall();
    InitCursor();
    if (gInstalled) {
        TEDeactivate(gTE);
        HideControl(gInstallBtn);
        SetControlTitle(gQuitBtn, "\pDone");
    }
    SetPort(gWin);
    InvalRect(&gWin->portRect);
}

#define mApple 128
#define mFile  129
#define mEdit  130
static MenuHandle gAppleMenu;

static void MakeMenus(void)
{
    MenuHandle m;
    gAppleMenu = NewMenu(mApple, "\p\x14");
    AppendMenu(gAppleMenu, "\p(Install FoxPro Beaker;(-");
    AppendResMenu(gAppleMenu, 'DRVR');
    InsertMenu(gAppleMenu, 0);
    m = NewMenu(mFile, "\pFile"); AppendMenu(m, "\pQuit/Q"); InsertMenu(m, 0);
    m = NewMenu(mEdit, "\pEdit");
    AppendMenu(m, "\p(Undo/Z;(-;Cut/X;Copy/C;Paste/V;Clear");
    InsertMenu(m, 0);
    DrawMenuBar();
}

static void DoMenu(long choice)
{
    short menu = HiWord(choice), item = LoWord(choice);
    if (menu == mApple && item > 2) {
        Str255 name;
        GetMenuItemText(gAppleMenu, item, name);
        OpenDeskAcc(name);
    } else if (menu == mFile && item == 1) {
        gRunning = false;
    } else if (menu == mEdit && !SystemEdit((short)(item - 1))) {
        switch (item) {
        case 3: TECut(gTE); break;
        case 4: TECopy(gTE); break;
        case 5: if ((*gTE)->teLength - ((*gTE)->selEnd - (*gTE)->selStart)
                    + TEGetScrapLength() <= kMaxName) TEPaste(gTE);
                else SysBeep(1);
                break;
        case 6: TEDelete(gTE); break;
        }
    }
    HiliteMenu(0);
}

static void HandleClick(EventRecord *ev)
{
    WindowPtr w;
    ControlHandle ctl;
    short part = FindWindow(ev->where, &w);
    Point pt;

    if (part == inMenuBar) DoMenu(MenuSelect(ev->where));
    else if (part == inSysWindow) SystemClick(ev, w);
    else if (part == inDrag && w == gWin) {
        Rect b; SetRect(&b, 4, 24, qd.screenBits.bounds.right - 4, qd.screenBits.bounds.bottom - 4);
        DragWindow(w, ev->where, &b);
    } else if (part == inGoAway && w == gWin) {
        if (TrackGoAway(w, ev->where)) gRunning = false;
    } else if (part == inContent && w == gWin) {
        pt = ev->where; GlobalToLocal(&pt);
        if (PtInRect(pt, &gFieldRect)) {
            TEClick(pt, (ev->modifiers & shiftKey) != 0, gTE);
        } else if (FindControl(pt, gWin, &ctl) && TrackControl(ctl, pt, NULL)) {
            if (ctl == gInstallBtn) DoPrimary();
            else if (ctl == gQuitBtn) gRunning = false;
        }
    }
}

int main(void)
{
    EventRecord ev;
    Rect r;
    short top, right;

    InitGraf(&qd.thePort); InitFonts(); InitWindows(); InitMenus();
    TEInit(); InitDialogs(NULL); InitCursor();
    MakeMenus();

    SetRect(&r, 0, 0, kW, kH);
    OffsetRect(&r, 60, 60);
    gWin = NewCWindow(NULL, &r, "\pInstall FoxPro Beaker", true, noGrowDocProc,
                      (WindowPtr)-1L, true, 0);
    SetPort(gWin);
    top = kH - 32; right = kW - 16;
    SetRect(&r, right - 80, top, right, top + 20);
    gInstallBtn = NewControl(gWin, &r, "\pInstall", true, 0, 0, 1, 0, 0);
    SetRect(&r, right - 80 - 12 - 70, top, right - 80 - 12, top + 20);
    gQuitBtn = NewControl(gWin, &r, "\pQuit", true, 0, 0, 1, 0, 0);

    SetRect(&gFieldRect, 140, kH - 74, kW - 16, kH - 58);
    TextFont(0); TextSize(12);
    gTE = TENew(&gFieldRect, &gFieldRect);
    TESetText("!BeakerTest", 11L, gTE);
    TESetSelect(0, 32767, gTE);
    TEActivate(gTE);

    while (gRunning) {
        TEIdle(gTE);
        if (WaitNextEvent(everyEvent, &ev, 15L, NULL)) {
            switch (ev.what) {
            case mouseDown: HandleClick(&ev); break;
            case keyDown: case autoKey: {
                char k = (char)(ev.message & charCodeMask);
                if (ev.modifiers & cmdKey) {
                    if (k == 'w' || k == 'W') gRunning = false;
                    else DoMenu(MenuKey(k));
                } else if (k == 13 || k == 3) DoPrimary();     /* Return, Enter */
                else if (k == 9) { }                            /* Tab: one field */
                else if (!gInstalled) {
                    /* 8 = Delete, 28..31 = arrows; anything else adds a char */
                    Boolean grows = !(k == 8 || (k >= 28 && k <= 31) || k == 127);
                    if (grows && (*gTE)->selStart == (*gTE)->selEnd
                              && (*gTE)->teLength >= kMaxName) SysBeep(1);
                    else TEKey(k, gTE);
                }
                break; }
            case updateEvt:
                BeginUpdate((WindowPtr)ev.message);
                DrawContent();
                EndUpdate((WindowPtr)ev.message);
                break;
            }
        }
    }
    DisposeWindow(gWin);
    return 0;
}
