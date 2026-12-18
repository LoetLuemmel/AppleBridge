/*
 * AppleBridge - Mac Side Daemon
 * Header file with type definitions and function declarations
 */

#ifndef APPLEBRIDGE_H
#define APPLEBRIDGE_H

#include <Types.h>
#include <Files.h>      /* FSSpec — FindAppFileBySignature hands one back */
#include <transport.h>     /* the transport seam: opaque ABConn + kABNoData.
                            * No <OpenTransport.h> here any more — OT is now just
                            * one backend (transport_ot.c); nothing above the seam
                            * sees EndpointRef / kOTNoDataErr. */

/* Configuration */
#define BRIDGE_PORT 9000
/* Custom connect-poll result code (kOTTimeOutErr isn't in these OT headers).
 * Returned by ConnectToHost on timeout so main.c can show the .154/NIC hint. */
#define kABConnectTimeout (-30001)
/* Host answered but REFUSED the connection (TCP RST), or the connect attempt
 * failed outright on the local .154 path. On a reachable host this almost
 * always means the host-side AppleBridge server simply isn't running yet, so
 * main.c shows a "start the host bridge" hint instead of a cryptic OTConnect
 * error. (A genuinely unreachable host / wrong NIC gives kABConnectTimeout.) */
#define kABConnectRefused (-30002)
#define MAX_COMMAND_LENGTH 8192
#define MAX_RESPONSE_LENGTH 65536          /* (legacy) — no longer stack-allocated */
#define MAX_DYNAMIC_RESPONSE (4L*1024L*1024L) /* 4 MB cap for command stdout (heap) */
#define MAX_FILE_BYTES (8L*1024L*1024L)    /* per-fork cap for WRITEFILE/READFILE (streamed, not buffered) */
#define RSRC_HDR_BYTES 256L                 /* WRITEFILE writes this much of a resource fork LAST (fileio.c) */
#define SOCKET_BACKLOG 5
#define RESP_SCRATCH 128                   /* small fixed verb/error replies; replaces the 64 KB stack frame */
#define AE_SCRIPT_TIMEOUT (18000L)         /* ticks (~5 min) for the 'dosc' AESend; kAEDefaultTimeout (~60 s) gave spurious -1712 on long Link/SC */

/* AESEND's wait is NOT AE_SCRIPT_TIMEOUT. That five minutes was reasoned about
 * for 'dosc' -> ToolServer: an application we own, that always answers. AESEND
 * addresses ANY application, and a cooperative scheduler gives the whole guest
 * to whichever one is not yielding. On 2026-07-27 a KAHL/RUN on a project that
 * could not link left the daemon inside AESend for the full five minutes and
 * the emulator had to be force-quit with the disk image open (R16).
 *   DEFAULT is the interactive figure, because that is what the verb usually
 * carries; MAX must stay clear of the host's own 240 s read timeout, so the
 * daemon gives up first and the guest is released rather than merely reported
 * on. A caller that knows better passes its own bound; 0 ticks means
 * kAENoReply, the right choice for an event whose 'aete' declares reply 'null'. */
#define AE_SEND_DEFAULT_TIMEOUT (1800L)    /* ticks (30 s) — the interactive default for AESEND */
#define AE_SEND_MAX_TIMEOUT (10800L)       /* ticks (180 s) — hard ceiling, under the host's 240 s */
/* Room for keyErrorString out of a reply. Well under errData[256], because the
 * daemon prefixes it with the numeric code — the code is the part a caller can
 * act on, so it must not be the part that gets truncated away. */
#define AE_HANDLER_MSG_MAX (160)

/* Protocol constants */
#define PROTO_COMMAND "COMMAND:"
#define PROTO_STATUS "STATUS:"
#define PROTO_STDOUT "STDOUT:"
#define PROTO_STDERR "STDERR:"
#define PROTO_SCREENSHOT "SCREENSHOT"
#define PROTO_IMAGE "IMAGE:"
#define PROTO_SCREENSHOT2 "SCREENSHOT2:" /* host->daemon: region + PackBits + row delta (0.8d46) */
#define PROTO_IMAGE2 "IMAGE2:"           /* SCREENSHOT2 response header */
#define PROTO_WRITEFILE "WRITEFILE:"   /* host->daemon: write both forks to disk */
#define PROTO_READFILE "READFILE:"     /* daemon->host: stream both forks back */
#define PROTO_READRANGE "READFILE/R:"  /* host->daemon: a byte range of the resource fork (0.8d71) */
#define PROTO_FILE "FILE:"             /* READFILE response header */
#define PROTO_KEY "KEY:"               /* host->daemon: inject one keystroke */
#define PROTO_TYPE "TYPE:"             /* host->daemon: inject a run of characters */
#define PROTO_TYPES "TYPES:"           /* the same for a secret: the console shows TYPES:*** only (0.8d88) */
#define PROTO_CLICK "CLICK:"           /* host->daemon: inject a mouse click */
#define PROTO_STAT "STAT"              /* host->daemon: report liveness counters */
#define PROTO_AESEND "AESEND:"         /* host->daemon: send an arbitrary Apple Event */
#define PROTO_AEDESC "AEDESC:"         /* host->daemon: the same, parameters as a descriptor tree (0.8d69) */
#define PROTO_CLIPGET "CLIPGET"        /* host->daemon: read the guest scrap; CLIPGET:<type> another type (0.8d74) */
#define PROTO_CLIPSET "CLIPSET:"       /* host->daemon: set the guest scrap; CLIPSET:<type>:<len> another type (0.8d74) */
#define PROTO_LISTDIR "LISTDIR:"       /* host->daemon: native directory listing (no ToolServer) */
#define PROTO_TREE    "TREE:"          /* host->daemon: folder tree, DOS TREE /A style (no ToolServer) */
#define PROTO_FIND    "FIND:"          /* host->daemon: name search by PBCatSearch (0.8d86, no ToolServer) */
#define PROTO_TREEOPT "TREE/"          /* host->daemon: TREE with options: /F files (DOS), /D save to disk */
#define PROTO_HELLO "HELLO:"           /* host->daemon: version negotiation + auth challenge (v0.2) */
#define PROTO_AUTH2 "AUTH2:"           /* host->daemon: host's proof of the shared token (v0.2) */
#define PROTO_SWAPSELF "SWAPSELF"      /* host->daemon: rename the staged '<name> new' binary over the running daemon (self-update) */
#define PROTO_SHUTDOWN "SHUTDOWN"      /* host->daemon: clean System 7 power-off via the Shutdown Manager (ShutDwnPower) */
#define PROTO_DELETE   "DELETE:"       /* host->daemon: delete one file or an EMPTY folder, no ToolServer (0.8d49) */
#define PROTO_MKDIR    "MKDIR:"        /* host->daemon: create one folder, no ToolServer (0.8d49) */
#define PROTO_NBPLOOK "NBPLOOK"        /* host->daemon: AppleTalk NBP name lookup (no Chooser, no ToolServer) */
#define PROTO_AFPMOUNT "AFPMOUNT"      /* host->daemon: mount an AppleShare volume (PBVolumeMount; 5th field is a PASSWORD) */
#define PROTO_AFPUNMOUNT "AFPUNMOUNT"  /* host->daemon: unmount a volume by name */
#define PROTO_PROCLIST "PROCLIST"      /* host->daemon: running processes (Process Manager, no ToolServer) */
#define PROTO_DISKINFO "DISKINFO"      /* host->daemon: volume totals/free (PBHGetVInfo, no ToolServer) */
#define PROTO_MONITOR "MONITOR"        /* host->daemon: hide/show the Verbose window (it covers the desktop) */
#define PROTO_SETCLOCK "SETCLOCK:"     /* host->daemon: set the Mac clock to <secs since 1904, local>; no number = read (0.8d75) */
#define PROTO_NOTIFY  "NOTIFY:"        /* host->daemon: tell the person at the Mac something (Notification Manager), e.g. a new release (0.8d61) */
#define PROTO_KEYSTAT "KEYSTAT"        /* host->daemon: what the last keystroke cost and why (retry counts, PostEvent errors, SysEvtMask) */
#define PROTO_TRACE   "TRACE:"        /* host->daemon: ABCore trace ring; TRACE:READ:<from>:<max>, TRACE:FILTER:<A5> (legacy PoC P3) */
#define PROTO_CRASH   "CRASH"         /* host->daemon: ABCore crash slots; CRASH, CRASH:READ[:CLEAR|:<seq>] (legacy PoC P4) */
#define PROTO_CORE    "CORE"          /* host->daemon: ABCore control block; CORE:ARM:<hex>, CORE:DISARM (legacy PoC P2) */
#define PROTO_MEMREAD "MEMREAD:"      /* host->daemon: read RAM/ROM, <addr hex>:<len hex>, at most 4 KB (legacy PoC P1) */
#define PROTO_MACUITREE "MACUITREE"    /* host->daemon: dump the live window/dialog UI tree (Toolbox ground truth) as JSON — read-only, no ToolServer */

/* Wire protocol version advertised in the HELLO reply (see docs/PROTOCOL_v0.2.md). */
#define AB_PROTOCOL_VERSION 2

/* Result codes */
typedef enum {
    kBridgeNoErr = 0,
    kBridgeSocketErr = -1,
    kBridgeBindErr = -2,
    kBridgeListenErr = -3,
    kBridgeAcceptErr = -4,
    kBridgeProtocolErr = -5,
    kBridgeCommandErr = -6
} BridgeResult;

/* Command execution result.
 *
 * outData is a dynamically allocated Handle (Mac heap, up to
 * MAX_DYNAMIC_RESPONSE) so command output is no longer bounded by a fixed
 * 64 KB stack buffer. errData stays a small fixed buffer (diagnostics/errors
 * are always short). The response is streamed straight from outData, so it
 * never needs to be assembled into one contiguous send buffer. */
typedef struct {
    short  exitCode;
    Handle outData;       /* dynamically allocated; NULL if no output */
    long   outLen;        /* valid bytes in outData */
    char   errData[256];  /* diagnostics / error text — always small */
} CommandResult;

/* Screenshot data.
 *
 * Captured from the main GDevice PixMap so we know the pixel depth and (for
 * indexed depths <= 8) the colour table. The raw pixels are streamed to the
 * host, which decodes them to PNG data-driven by these fields — no fixed
 * format or size assumption. */
typedef struct {
    short width;
    short height;
    short depth;              /* pixelSize: 1/2/4/8/16/32 */
    long  rowBytes;           /* bytes per scanline (may exceed width*depth/8) */
    long  dataSize;           /* height * rowBytes */
    Ptr   data;               /* raw pixels (dynamically allocated) */
    short clutCount;          /* CLUT entries (0 for direct-colour 16/32-bit) */
    unsigned char clut[768];  /* up to 256 * RGB (8-bit per channel) */
    /* SCREENSHOT2 (0.8d46): the rectangle actually carried, and how. The
     * legacy SendScreenshot ignores these; CaptureScreenshot leaves them 0. */
    short rx, ry, rw, rh;     /* region within the screen; full = 0,0,width,height */
    short enc;                /* 0 raw rows, 1 PackBits rows, 2 row delta of PackBits rows */
    long  gen;                /* generation of the retained full frame after this capture */
} ScreenshotData;

/* Function declarations */

/* Network: the transport seam (ABConn, ABNetInit/ABConnect/ABRecv/ABSend/ABClose,
 * ParseIPAddress) lives in <transport.h>, pulled in above. */

/* Protocol functions */
BridgeResult ParseCommand(const char *request, char *command, long *commandLength);
BridgeResult SendCommandResult(ABConn *conn, const CommandResult *result);
BridgeResult SendScreenshot(ABConn *conn, const ScreenshotData *screenshot);
BridgeResult SendScreenshot2(ABConn *conn, const ScreenshotData *screenshot);

/* Command execution */
BridgeResult ExecuteCommand(const char *command, CommandResult *result);
/* waitTicks: <0 = AE_SEND_DEFAULT_TIMEOUT, 0 = kAENoReply (do not block at all),
 * otherwise the caller's bound, clamped to AE_SEND_MAX_TIMEOUT. */
BridgeResult ExecuteAppleEvent(OSType targetSig, OSType evtClass, OSType evtID,
							   const char *directObj, long doLen, long waitTicks,
							   CommandResult *result);
/* AEDESC (0.8d69): every parameter as a descriptor tree, so object specifiers,
 * records and lists can be sent; the reply's direct parameter comes back as a
 * hex-encoded tree. Format: mac/src/command.c, host/aedesc.py. */
BridgeResult ExecuteDescEvent(OSType targetSig, OSType evtClass, OSType evtID,
							  const char *tree, long treeLen, long waitTicks,
							  CommandResult *result);
void CleanupCommandResult(CommandResult *result);

/* Send a Quit Apple Event to a running app by creator signature (QUIT: verb) */
OSErr QuitAppBySignature(OSType signature);
Boolean IsAppRunning(OSType signature);

/* Screenshot capture */
BridgeResult CaptureScreenshot(ScreenshotData *screenshot);
/* Region crop + PackBits rows + row delta against the retained frame (0.8d46).
 * rw/rh of 0 = whole screen; flags bit0 = PackBits, bit1 = delta if baseGen
 * names the frame the daemon retains. */
BridgeResult CaptureScreenshot2(ScreenshotData *screenshot, short rx, short ry,
                                short rw, short rh, short flags, long baseGen);
void CleanupScreenshot(ScreenshotData *screenshot);

/* Fork-aware binary file transfer (fileio.c). Each returns true if the
 * connection is still healthy, false if a transfer desynced the wire (the
 * caller must then drop + reconnect, like ProcessRequest's other verbs). */
Boolean WriteFileVerb(ABConn *conn, char *request, long requestLen);
Boolean ReadFileVerb(ABConn *conn, char *request, long requestLen);
Boolean ReadRangeVerb(ABConn *conn, char *request, long requestLen);  /* READFILE/R: a resource-fork range */

/* Native directory listing (fileio.c): enumerate a folder with PBGetCatInfo and
 * stream a tab-separated listing — works with NO ToolServer (unlike the MPW
 * `Files` path). One line per entry: name<TAB>type<TAB>creator<TAB>size<TAB>modSecs<CR> */
Boolean ListDirVerb(ABConn *conn, char *request, long requestLen);
OSErr SwapSelf(Boolean *exchanged);   /* self-update: '<name> new' becomes the running daemon's file;
                                        * *exchanged = contents swapped (file ID kept) vs renamed */
short RemoveOldBinaries(void);   /* at startup: delete '<self> old', watchdog/config 'old' (0.8d50) */

/* AppleTalk name lookup (nbp.c): list the entities the Chooser would show —
 * file servers, printers, workstations — via NBP instead of driving the Chooser
 * (a modal tracking loop a faceless daemon cannot reach). One line per entity:
 * object<TAB>type<TAB>zone<TAB>net.node.socket<CR> */
Boolean NbpLookupVerb(ABConn *conn, char *request, long requestLen);

/* AppleShare volume mounting (afp.c): the companion to the lookup above —
 * having found a server without the Chooser, mount it without the Chooser too
 * (PBVolumeMount). NOTE: the AFPMOUNT request carries a password in the clear,
 * so its request line is MASKED before it reaches the console/log. */
Boolean AfpMountVerb(ABConn *conn, char *request, long requestLen);
Boolean AfpUnmountVerb(ABConn *conn, char *request, long requestLen);

/* Volume totals (fileio.c): size/free for one volume or every mounted one, via
 * PBHGetVInfo — the sibling of LISTDIR, and like it independent of ToolServer
 * (so it also answers on a machine that has none). One line per volume:
 * name<TAB>vRefNum<TAB>totalBytes<TAB>freeBytes<CR> */
Boolean DiskInfoVerb(ABConn *conn, char *request, long requestLen);

/* MEMREAD (core_verbs.c, legacy PoC P1, docs/LEGACY_POC.md): read-only RAM (Gestalt RAM size) and ROM, at most 4 KB;
 * reply: a header line (addr, len, mmu, memtop, rom) and the bytes as hex. Anything else is refused untouched. */
Boolean MemReadVerb(ABConn *conn, char *request, long requestLen);
Boolean IsCoreVerb(char *request, long requestLen);
Boolean CoreVerb(ABConn *conn, char *request, long requestLen);
Boolean TraceVerb(ABConn *conn, char *request, long requestLen);
void CrashService(void);

/* TREE (fileio.c): the folder tree under a path, drawn like DOS `TREE /A`
 * (+--- / \--- / |), walked in the daemon with PBGetCatInfo — one request
 * instead of one LISTDIR per folder. TREE:<path> = folders only, TREE/F:<path>
 * = with files; /D also saves it as <home>TREE:<name> <date>[ F] and, past
 * 45 s, finishes that file in the background (TreeService, from the main loop).
 * The tree goes to the host (LF rows + a summary line); the console shows the
 * first lines and the summary. */
Boolean TreeVerb(ABConn *conn, char *request, long requestLen);
void    TreeService(void);   /* main loop: carry a background TREE/D on */

/* FIND (fileio.c, 0.8d86): FIND:<root>\t<name>[\t<type>[\t<creator>[\t<max>]]]
 * - a catalog search (PBCatSearch); on AppleShare the SERVER searches
 * (FPCatSearch), so only the matches cross the network. */
Boolean FindVerb(ABConn *conn, char *request, long requestLen);
/* ProcessRequest's one branch for LISTDIR: and FIND: (it sets the activity). */
Boolean IsListOrFindVerb(const char *request);
Boolean ListOrFindVerb(ABConn *conn, char *request, long requestLen);

/* PROCLIST (fileio.c): the running processes from the Process Manager — no
 * ToolServer, no GUI, no actuation. The system's own "what is running" view is
 * the Application menu, which is a pull-down and therefore effectively
 * unreadable over the bridge (a held-open menu starves the daemon). One line
 * per process:
 * name<TAB>type<TAB>signature<TAB>psnHi<TAB>psnLo<TAB>location<TAB>size<TAB>free<TAB>front<CR>
 * `location`+`size` bound the process partition, so an A5 observed elsewhere
 * (the counter probe's LastA5) can be attributed to a NAME by containment. */
Boolean ProcListVerb(ABConn *conn, char *request, long requestLen);
void ColPad(char *buf, short *pos, short col);              /* console tables */
void ColNum(char *buf, short *pos, unsigned long n, short w, char suffix);

/* Monitor window visibility (main.c): the Verbose console covers the desktop,
 * which is in the way when the guest's GUI is being driven. MONITOR:0 hides it
 * WITHOUT tearing it down (the log ring and scroll position survive), MONITOR:1
 * shows it again, opening it first if it was closed outright. */
Boolean MonitorVerb(ABConn *conn, char *request, long requestLen);

/* events.c -- synthetic input injection (drive the front GUI app). */
/* Keystroke instrument: what the last injected keystroke actually cost, and
 * what PostEvent answered for each half of it. See events.c. */
short KeyProbeMaskFix(void);
void KeyProbeRead(short *kdTries, short *kuTries, short *kdErr, short *kuErr,
                  long *ticks, long *count, short *sysEvtMask);
/* Locate an application by creator via the Desktop Database (no path assumed). */
OSErr FindAppFileBySignature(OSType creator, FSSpec *spec);
OSErr InjectKey(short charCode, short keyCode);
OSErr InjectKeyMod(short charCode, short keyCode, short modifiers);
OSErr InjectType(const char *text, long len);
/* events.c (0.8d73): a keystroke not posted because the event queue stayed full for
 * 2 s - no application in front reads keys. Posting anyway would push out the
 * OLDEST queued event (PostEvent has no queue-full error). */
#define kErrQueueStuck  (-30731)
void TypeQueueRead(short *maxDepth, long *waited);
OSErr InjectClick(short h, short v);
OSErr InjectClickMod(short h, short v, short count, short modifiers);

/* Utility functions */
/* Heap watermark (diet, 2026-11-21). NoteHeap() samples the heap and keeps the
 * PEAK of bytes in use; it is called where the big buffers are live
 * (an extracted ToolServer reply, the screenshot buffers, a READFILE handle) and
 * after every request, so STAT's heappeak= says what the partition really had to
 * hold, not what it was sized for. */
void NoteHeap(void);
long HeapPeak(void);      /* most bytes in use at once since launch */
long HeapLimit(void);     /* bytes the heap may grow to (partition minus stack) */
long HeapZoneSize(void);

void LogMessage(const char *message);
void LogError(const char *message, OSStatus err);

#endif /* APPLEBRIDGE_H */
