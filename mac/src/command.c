/*
 * AppleBridge - Command Execution  (DEBUG-INSTRUMENTED)
 * Execute MPW shell commands via Apple Events.
 *
 * Debug build: every step of the ToolServer/MPW Apple-Event path is traced,
 * both to the daemon window (live, via StatusMessage) and back over the
 * bridge in STDERR (so the host sees exactly which call fails and its
 * OSErr). Used to diagnose the -903/-907 PPC errors.
 */

#include <applebridge.h>
#include <mystring.h>
#include <AppleEvents.h>
#include <Aliases.h>     /* NewAliasMinimal: an 'F' node of type 'alis' */
#include <Processes.h>
#include <Memory.h>
#include <Gestalt.h>

/* MPW Shell signature */
#define kMPWShellCreator 'MPS '

/* ToolServer signature (preferred for automation) */
#define kToolServerCreator 'MPSX'

/* Provided by main.c - writes a line to the daemon status window. StatusDetail
 * marks the line as collapsible AE-trace detail (hidden unless "Show details"). */
extern void StatusMessage(const char *msg);
extern void StatusDetail(const char *msg);

static Boolean gAEInitialized = false;

/* ---- tiny debug helpers ------------------------------------------------ */

static void IntToStr(long num, char *str)
{
	long i = 0, j;
	char tmp[16];
	Boolean neg = false;

	if (num < 0) { neg = true; num = -num; }
	if (num == 0) { str[0] = '0'; str[1] = '\0'; return; }
	while (num > 0) { tmp[i++] = (char)('0' + (num % 10)); num /= 10; }
	j = 0;
	if (neg) str[j++] = '-';
	while (i > 0) str[j++] = tmp[--i];
	str[j] = '\0';
}

/* Trace one "label<num>" step to the window AND append it to diag (host). */
static void Trace(char *diag, const char *label, long num)
{
	char line[80];
	char nb[16];
	long i = 0, j = 0, d;

	while (label[j] && i < 48) line[i++] = label[j++];
	IntToStr(num, nb);
	j = 0;
	while (nb[j] && i < 72) line[i++] = nb[j++];
	line[i] = '\0';

	StatusDetail(line);                  /* live, on the daemon window (collapsible) */

	if (diag) {                          /* accumulate for the host (STDERR) */
		d = 0;
		while (diag[d]) d++;
		j = 0;
		while (line[j] && d < 230) diag[d++] = line[j++];
		if (d < 231) diag[d++] = ' ';
		diag[d] = '\0';
	}
}

static void StrAppend(char *dst, const char *src)
{
	long i = 0, j = 0;
	while (dst[i]) i++;
	while (src[j] && i < 250) dst[i++] = src[j++];
	dst[i] = '\0';
}

/* ----------------------------------------------------------------------- */

/* main.c: TSFRONT= from the prefs (default on). */
extern Boolean ToolServerFront(void);

/* ---- ToolServer to the front for a command (0.8d72) ----------------------
 * In the background ToolServer - and a Link running inside it - only gets the
 * processor when the front process yields, and with Basilisk's idlewait the
 * emulator sleeps through the gaps: the same Link took 20-37 s with the Finder
 * or the daemon in front, 0.3-0.4 s with ToolServer in front, the emulator at
 * ~5 % CPU throughout the slow ones (dev2019, 2026-12-09). So: ToolServer to
 * the front for the command, the front handed back afterwards - but only if
 * ToolServer still has it (nobody took it meanwhile), the previous process is
 * still alive, and it is not the daemon itself (a faceless front process gains
 * nothing, and would only make the next command slow again). */

static Boolean IsFront(ProcessSerialNumber *psn)
{
	ProcessSerialNumber front;
	Boolean same = false;
	if (GetFrontProcess(&front) != noErr) return false;
	if (SameProcess(&front, psn, &same) != noErr) return false;
	return same;
}

/* -> true if it switched; *prev then names the process to hand the front back to. */
static Boolean ToolServerToFront(ProcessSerialNumber *ts, ProcessSerialNumber *prev, char *diag)
{
	ProcessSerialNumber self;
	EventRecord e;
	unsigned long until;
	Boolean same = false;

	if (!ToolServerFront()) return false;
	if (GetFrontProcess(prev) != noErr) return false;
	if (SameProcess(prev, ts, &same) == noErr && same) return false;     /* already in front */
	if (SetFrontProcess(ts) != noErr) return false;
	/* SetFrontProcess is asynchronous: it takes effect when we yield. Mask 0
	 * leaves every event queued for the main loop. */
	until = TickCount() + 30;
	while (TickCount() < until && !IsFront(ts))
		(void)WaitNextEvent(0, &e, 1L, NULL);
	Trace(diag, "front=TS ", IsFront(ts) ? 1 : 0);
	if (GetCurrentProcess(&self) == noErr
		&& SameProcess(prev, &self, &same) == noErr && same)
		return false;                                   /* was us: leave ToolServer in front */
	return true;
}

static void FrontBack(ProcessSerialNumber *ts, ProcessSerialNumber *prev)
{
	ProcessInfoRec info;
	info.processInfoLength = sizeof(ProcessInfoRec);
	info.processName = NULL;
	info.processAppSpec = NULL;
	if (!IsFront(ts)) return;                           /* someone else took the front */
	if (GetProcessInformation(prev, &info) != noErr) return;   /* it quit meanwhile */
	(void)SetFrontProcess(prev);                        /* takes effect at the main loop's yield */
}

static OSErr InitAppleEvents(void)
{
	OSErr err;
	long response;

	if (gAEInitialized) return noErr;

	err = Gestalt(gestaltAppleEventsAttr, &response);
	if (err != noErr) return err;

	if (!(response & (1 << gestaltAppleEventsPresent))) {
		return -1;
	}

	gAEInitialized = true;
	return noErr;
}

/*
 * Find running application by signature
 */
static OSErr FindAppBySignature(OSType signature, ProcessSerialNumber *psn)
{
	ProcessInfoRec info;
	FSSpec appSpec;
	Str255 name;
	OSErr err;

	psn->highLongOfPSN = 0;
	psn->lowLongOfPSN = kNoProcess;

	info.processInfoLength = sizeof(ProcessInfoRec);
	info.processName = name;
	info.processAppSpec = &appSpec;

	while (GetNextProcess(psn) == noErr) {
		err = GetProcessInformation(psn, &info);
		if (err == noErr && info.processSignature == signature) {
			return noErr;
		}
	}

	return procNotFound;
}

/*
 * Is an application with the given creator signature currently running?
 * Used by the STAT verb to report whether ToolServer ('MPSX') is alive.
 */
Boolean IsAppRunning(OSType signature)
{
	ProcessSerialNumber psn;
	return FindAppBySignature(signature, &psn) == noErr;
}

/*
 * Send a Quit Apple Event (kCoreEventClass / kAEQuitApplication) to the running
 * application with the given creator signature. Lets the QUIT: verb stop a
 * launched GUI app (e.g. a game build) over the bridge — no manual quit needed.
 * Returns procNotFound if no such app is running.
 */
OSErr QuitAppBySignature(OSType signature)
{
	OSErr err;
	ProcessSerialNumber psn;
	AppleEvent event, reply;
	AEAddressDesc target;

	if (InitAppleEvents() != noErr) return -1;

	err = FindAppBySignature(signature, &psn);
	if (err != noErr) return err;          /* not running */

	err = AECreateDesc(typeProcessSerialNumber, &psn, sizeof(psn), &target);
	if (err != noErr) return err;

	err = AECreateAppleEvent(kCoreEventClass, kAEQuitApplication, &target,
							 kAutoGenerateReturnID, kAnyTransactionID, &event);
	AEDisposeDesc(&target);
	if (err != noErr) return err;

	err = AESend(&event, &reply, kAENoReply | kAECanSwitchLayer,
				 kAENormalPriority, kAEDefaultTimeout, NULL, NULL);
	AEDisposeDesc(&event);
	return err;
}

/* The reply text straight into TEMPORARY memory (diet, 0.8d50). The old path,
 * AEGetParamDesc(typeChar), makes a second copy of the reply in the daemon's own
 * heap while the Apple Event still holds the first: measured on dev2019, a 155 KB
 * MPW listing took the heap from 118 K to 429 K. Here the size is asked first
 * and the text is copied into a block OUTSIDE the partition, so the heap holds
 * the reply once, and only until the event is disposed. Returns false -- and the
 * caller takes the old path -- when the parameter is not plain text, absent, or
 * there is no temporary memory to borrow. */
static Boolean ReplyTextToTemp(const AppleEvent *reply, Handle *outH, long *outLen, Boolean *capped)
{
	DescType type;
	Size     size, got;
	long     n;
	OSErr    err, e;
	Handle   h;

	err = AESizeOfParam(reply, keyDirectObject, &type, &size);
	if (err != noErr || type != typeChar || size <= 0) return false;
	n = size;
	if (n > MAX_DYNAMIC_RESPONSE) n = MAX_DYNAMIC_RESPONSE;
	h = TempNewHandle((Size)n, &e);
	if (h == NULL || e != noErr) return false;
	HLock(h);
	err = AEGetParamPtr(reply, keyDirectObject, typeChar, &type, *h, (Size)n, &got);
	HUnlock(h);
	NoteHeap();
	if (err != noErr) { DisposeHandle(h); return false; }
	if (got < n) { n = got; SetHandleSize(h, (Size)n); }
	*outH = h;
	*outLen = n;
	*capped = (size > MAX_DYNAMIC_RESPONSE);
	return true;
}

/* A LIST reply as text, in AppleScript's own notation: {"Lesson 9", "untitled"}
 * (0.8d68). Until now a list went only through the typeChar coercion below: the
 * Apple Event Manager turns a ONE-item list of text into that text, but a list of
 * two fails with errAECoercionFail (-1700), so the caller got -1700 for a reply
 * that Script Editor shows without trouble (lesson 9's osax "window list",
 * 2026-12-06). Each item is coerced to text and quoted; an item that will not
 * coerce (a nested list, a record) is written as its type, e.g. <<list>>; an item
 * longer than 255 characters is cut there. A single text reply never gets here:
 * ReplyTextToTemp has taken it, unchanged. Returns false when the parameter is
 * not a list, so the caller keeps its old path. */
static Boolean ReplyListToHandle(const AppleEvent *reply, Handle *outH, long *outLen, Boolean *capped)
{
	DescType   type, gotType;
	AEKeyword  kw;
	Size       size, got;
	AEDescList list;
	long       n, i, len;
	char       item[256];
	char       tag[16];
	Handle     h;
	OSErr      err;

	err = AESizeOfParam(reply, keyDirectObject, &type, &size);
	if (err != noErr || type != typeAEList) return false;
	err = AEGetParamDesc(reply, keyDirectObject, typeAEList, &list);
	if (err != noErr) return false;
	if (AECountItems(&list, &n) != noErr) { AEDisposeDesc(&list); return false; }
	h = NewHandle(0);
	if (h == NULL) { AEDisposeDesc(&list); return false; }
	PtrAndHand("{", h, 1);
	for (i = 1; i <= n && GetHandleSize(h) < MAX_DYNAMIC_RESPONSE - 300; i++) {
		if (i > 1) PtrAndHand(", ", h, 2);
		if (AEGetNthPtr(&list, i, typeChar, &kw, &gotType, item, sizeof(item), &got) == noErr) {
			len = (got > (Size)sizeof(item)) ? (long)sizeof(item) : (long)got;
			PtrAndHand("\"", h, 1);
			PtrAndHand(item, h, len);
			PtrAndHand("\"", h, 1);
		} else if (AESizeOfNthItem(&list, i, &gotType, &got) == noErr) {
			tag[0] = '<'; tag[1] = '<';
			BlockMove(&gotType, tag + 2, 4);
			tag[6] = '>'; tag[7] = '>';
			PtrAndHand(tag, h, 8);
		}
	}
	if (i <= n) { PtrAndHand(", ...", h, 5); *capped = true; }
	PtrAndHand("}", h, 1);
	AEDisposeDesc(&list);
	NoteHeap();
	*outH = h;
	*outLen = GetHandleSize(h);
	return true;
}

/*
 * Send DoScript event to target app (instrumented).
 *
 * The reply data is extracted into a dynamically sized Handle (outH) instead
 * of a fixed 64 KB buffer: AEGetParamDesc hands back a copy of the parameter
 * data AS a Handle, and we STEAL that handle (no extra NewHandle/BlockMove) so
 * it survives after the reply is disposed. Output larger than
 * MAX_DYNAMIC_RESPONSE is shrunk in place and *capped is set. A genuine
 * extraction failure (e.g. memFullErr on a huge reply) is surfaced as the
 * return code; "no output parameter" is not an error (outLen stays 0).
 */
static OSErr SendDoScript(ProcessSerialNumber *psn, const char *script,
						  Handle *outH, long *outLen, Boolean *capped,
						  char *diag)
{
	OSErr err;
	AppleEvent event, reply;
	AEAddressDesc target;
	AEDesc dataDesc;
	long size;

	*outH = NULL;
	*outLen = 0;
	*capped = false;

	err = AECreateDesc(typeProcessSerialNumber, psn, sizeof(*psn), &target);
	Trace(diag, "createDesc=", err);
	if (err != noErr) return err;

	err = AECreateAppleEvent('misc', 'dosc', &target,
							 kAutoGenerateReturnID, kAnyTransactionID, &event);
	Trace(diag, "createAE=", err);
	AEDisposeDesc(&target);
	if (err != noErr) return err;

	err = AEPutParamPtr(&event, keyDirectObject, typeChar, script, strlen(script));
	Trace(diag, "putParam=", err);
	if (err != noErr) {
		AEDisposeDesc(&event);
		return err;
	}

	/* AE_SCRIPT_TIMEOUT (~5 min) not kAEDefaultTimeout (~60 s): long Link/SC
	 * builds blew past the default and returned -1712 even though the build
	 * had completed, forcing "verify by the artifact, not the status". The
	 * generous bounded timeout lets the daemon report the real exit code for
	 * builds up to a few minutes, while still bailing if ToolServer wedges. */
	err = AESend(&event, &reply,
				 kAEWaitReply | kAECanSwitchLayer,
				 kAENormalPriority,
				 AE_SCRIPT_TIMEOUT,
				 NULL, NULL);
	Trace(diag, "send=", err);
	AEDisposeDesc(&event);
	if (err != noErr) return err;

	if (ReplyTextToTemp(&reply, outH, outLen, capped)) {
		Trace(diag, "temp len=", *outLen);
		AEDisposeDesc(&reply);
		return noErr;
	}

	/* Grab the reply data as a coerced typeChar descriptor. Try keyDirectObject
	 * first; only fall back to '----' if the parameter is genuinely absent. */
	dataDesc.descriptorType = typeNull;
	dataDesc.dataHandle = NULL;
	err = AEGetParamDesc(&reply, keyDirectObject, typeChar, &dataDesc);
	if (err == errAEDescNotFound) {
		err = AEGetParamDesc(&reply, '----', typeChar, &dataDesc);
	}
	Trace(diag, "getDesc=", err);

	if (err == noErr && dataDesc.dataHandle != NULL) {
		size = GetHandleSize(dataDesc.dataHandle);
		NoteHeap();   /* the reply is extracted and the AE copy not yet gone: the peak */
		Trace(diag, "rsize=", size);
		if (size > MAX_DYNAMIC_RESPONSE) {
			SetHandleSize(dataDesc.dataHandle, MAX_DYNAMIC_RESPONSE);
			size = MAX_DYNAMIC_RESPONSE;
			*capped = true;
		}
		*outH = dataDesc.dataHandle;   /* steal: keep it past AEDisposeDesc */
		*outLen = size;
		dataDesc.dataHandle = NULL;    /* so AEDisposeDesc won't free it */
		AEDisposeDesc(&dataDesc);      /* no-op now */
	} else if (err == errAEDescNotFound) {
		err = noErr;                   /* command ran but produced no output */
	} else {
		/* Real failure (e.g. memFullErr extracting a huge reply). Surface it. */
		Trace(diag, "getDesc-fail=", err);
		AEDisposeDesc(&dataDesc);
		AEDisposeDesc(&reply);
		return err;
	}

	Trace(diag, "len=", *outLen);
	AEDisposeDesc(&reply);
	return noErr;
}

/*
 * Execute command via Apple Events (instrumented)
 */
BridgeResult ExecuteCommand(const char *command, CommandResult *result)
{
	OSErr err;
	ProcessSerialNumber psn;
	Handle cmdHandle;
	long cmdLen;
	Boolean capped;
	char diag[256];
	OSType found = 0;

	result->exitCode = 0;
	result->outData = NULL;
	result->outLen = 0;
	result->errData[0] = '\0';
	diag[0] = '\0';

	err = InitAppleEvents();
	Trace(diag, "initAE=", err);
	if (err != noErr) {
		StrAppend(diag, "AE-not-available");
		strcpy(result->errData, diag);
		result->exitCode = -1;
		return kBridgeCommandErr;
	}

	/* Which target did we find? */
	err = FindAppBySignature(kToolServerCreator, &psn);
	if (err == noErr) {
		found = kToolServerCreator;
		Trace(diag, "found=TS psn=", psn.lowLongOfPSN);
	} else {
		err = FindAppBySignature(kMPWShellCreator, &psn);
		if (err == noErr) {
			found = kMPWShellCreator;
			Trace(diag, "found=MPW psn=", psn.lowLongOfPSN);
		} else {
			Trace(diag, "found=NONE ", 0);
		}
	}

	if (found == 0) {
		StrAppend(diag, "no-ToolServer/MPW");
		strcpy(result->errData, diag);
		result->exitCode = -1;
		return kBridgeCommandErr;
	}

	{
		ProcessSerialNumber prev;
		Boolean back = (found == kToolServerCreator) && ToolServerToFront(&psn, &prev, diag);
		err = SendDoScript(&psn, command, &cmdHandle, &cmdLen, &capped, diag);
		if (back) FrontBack(&psn, &prev);
	}

	if (err != noErr) {
		/* Surface the full step trace to the host on failure. */
		strcpy(result->errData, diag);
		result->exitCode = err;
		return kBridgeCommandErr;
	}

	result->outData = cmdHandle;
	result->outLen  = cmdLen;
	if (capped) {
		strcpy(result->errData,
			   "output capped at 4194304 bytes (4 MB daemon limit)");
	}

	return kBridgeNoErr;
}

/* Defined further down, after the senders it calls (0.8d69). */
static BridgeResult ExecuteAE(OSType targetSig, OSType evtClass, OSType evtID,
							  const char *payload, long len, long waitTicks,
							  Boolean asTree, CommandResult *result);

BridgeResult ExecuteAppleEvent(OSType targetSig, OSType evtClass, OSType evtID,
							   const char *directObj, long doLen, long waitTicks,
							   CommandResult *result)
{
	return ExecuteAE(targetSig, evtClass, evtID, directObj, doLen, waitTicks, false, result);
}

/* AEDESC: the parameters as a descriptor tree, the reply's direct parameter
 * back as a hex-encoded tree (see SendDescAE). */
BridgeResult ExecuteDescEvent(OSType targetSig, OSType evtClass, OSType evtID,
							  const char *tree, long treeLen, long waitTicks,
							  CommandResult *result)
{
	return ExecuteAE(targetSig, evtClass, evtID, tree, treeLen, waitTicks, true, result);
}

void CleanupCommandResult(CommandResult *result)
{
	if (result->outData != NULL) {
		DisposeHandle(result->outData);
		result->outData = NULL;
	}
	result->outLen = 0;
}

/*
 * Send an ARBITRARY Apple Event (any class/ID) with an optional text direct
 * object to a process, harvesting the reply text — the generalisation of
 * SendDoScript behind mac_send_apple_event. Same reply-stealing Handle logic.
 *
 * waitTicks bounds how long the daemon may block, because blocking here blocks
 * the guest: with waitTicks == 0 the event goes kAENoReply and this returns as
 * soon as the Apple Event Manager has queued it, which is the correct call for
 * an event whose vocabulary declares reply 'null' (KAHL/RUN, KAHL/MAKE and most
 * of the THINK suite). Anything else waits, but only for as long as it said it
 * would — see AE_SEND_DEFAULT_TIMEOUT in applebridge.h for what that cost.
 */
/* The reply's own error: keyErrorNumber and keyErrorString, as the handler set
 * them (see the comment at the call in SendGenericAE). Shared with AEDESC. */
static void ReadHandlerError(const AppleEvent *reply, long *handlerErr, char *handlerMsg)
{
	DescType gotType;
	Size     gotSize;
	long     code = 0;

	if (AEGetParamPtr(reply, keyErrorNumber, typeLongInteger, &gotType,
					  (Ptr)&code, sizeof(code), &gotSize) == noErr && code != 0) {
		*handlerErr = code;
		gotSize = 0;
		if (AEGetParamPtr(reply, keyErrorString, typeChar, &gotType,
						  (Ptr)handlerMsg, (Size)(AE_HANDLER_MSG_MAX - 1),
						  &gotSize) != noErr)
			gotSize = 0;
		if (gotSize < 0) gotSize = 0;
		handlerMsg[gotSize] = '\0';
	}
}

static OSErr SendGenericAE(ProcessSerialNumber *psn, OSType evtClass, OSType evtID,
						   const char *directObj, long doLen, long waitTicks,
						   Handle *outH, long *outLen, Boolean *capped,
						   long *handlerErr, char *handlerMsg)
{
	OSErr err;
	AppleEvent event, reply;
	AEAddressDesc target;
	AEDesc dataDesc;
	long size;

	*outH = NULL;
	*outLen = 0;
	*capped = false;
	*handlerErr = 0;
	handlerMsg[0] = '\0';

	err = AECreateDesc(typeProcessSerialNumber, psn, sizeof(*psn), &target);
	if (err != noErr) return err;

	err = AECreateAppleEvent(evtClass, evtID, &target,
							 kAutoGenerateReturnID, kAnyTransactionID, &event);
	AEDisposeDesc(&target);
	if (err != noErr) return err;

	if (directObj != NULL && doLen > 0) {
		err = AEPutParamPtr(&event, keyDirectObject, typeChar, directObj, doLen);
		if (err != noErr) { AEDisposeDesc(&event); return err; }
	}

	if (waitTicks <= 0) {
		/* Queue it and go. No reply to harvest, so the daemon never sits in the
		 * Apple Event Manager waiting on an application it does not own. */
		err = AESend(&event, &reply, kAENoReply | kAECanSwitchLayer,
					 kAENormalPriority, kAEDefaultTimeout, NULL, NULL);
		AEDisposeDesc(&event);
		return err;
	}

	if (waitTicks > AE_SEND_MAX_TIMEOUT) waitTicks = AE_SEND_MAX_TIMEOUT;

	err = AESend(&event, &reply, kAEWaitReply | kAECanSwitchLayer,
				 kAENormalPriority, waitTicks, NULL, NULL);
	AEDisposeDesc(&event);
	if (err != noErr) return err;

	/* The reply's OWN error field, BEFORE the direct object.
	 *
	 * noErr from AESend means the event was delivered and a reply came back —
	 * NOT that the handler accepted it. A target that refuses puts its reason in
	 * keyErrorNumber, and until 0.8d45 nobody read it: the harvest below looks
	 * for keyDirectObject, falls back to '----', and on finding neither sets
	 * err = noErr with the comment "event sent, no reply parameter". So every
	 * REFUSED event reported STATUS:0 — indistinguishable from a successful one.
	 *
	 * Measured 2026-08-05 by the parallel session, which sent an event no
	 * application handles (class/ID 'ZZZZ') and got STATUS:0 back in 0.34 s. The
	 * Apple Event Manager had answered errAEEventNotHandled (-1708) in that very
	 * reply; the daemon dropped it on the floor. Same shape as menuHeight at
	 * offset 6 and the last column of PROCLIST: the answer was already in hand
	 * and simply not read.
	 *
	 * typeLongInteger and not typeShortInteger: the AEM coerces, and an app that
	 * returns a short would otherwise be read as errAECoercionFail here — which
	 * would invent a failure where the target reported none. */
	ReadHandlerError(&reply, handlerErr, handlerMsg);

	if (ReplyTextToTemp(&reply, outH, outLen, capped)) {
		AEDisposeDesc(&reply);
		return noErr;
	}
	if (ReplyListToHandle(&reply, outH, outLen, capped)) {
		AEDisposeDesc(&reply);
		return noErr;
	}

	dataDesc.descriptorType = typeNull;
	dataDesc.dataHandle = NULL;
	err = AEGetParamDesc(&reply, keyDirectObject, typeChar, &dataDesc);
	if (err == errAEDescNotFound)
		err = AEGetParamDesc(&reply, '----', typeChar, &dataDesc);

	if (err == noErr && dataDesc.dataHandle != NULL) {
		size = GetHandleSize(dataDesc.dataHandle);
		NoteHeap();   /* peak: extracted reply alongside the AE's own copy */
		if (size > MAX_DYNAMIC_RESPONSE) {
			SetHandleSize(dataDesc.dataHandle, MAX_DYNAMIC_RESPONSE);
			size = MAX_DYNAMIC_RESPONSE;
			*capped = true;
		}
		*outH = dataDesc.dataHandle;   /* steal so it survives AEDisposeDesc */
		*outLen = size;
		dataDesc.dataHandle = NULL;
		AEDisposeDesc(&dataDesc);
	} else if (err == errAEDescNotFound) {
		err = noErr;                   /* event sent, no reply parameter */
	} else {
		AEDisposeDesc(&dataDesc);
		AEDisposeDesc(&reply);
		return err;
	}

	AEDisposeDesc(&reply);
	return noErr;
}

/* ---- AEDESC (0.8d69): an Apple Event built from a descriptor tree --------
 *
 * AESEND carries one TEXT direct parameter, and that is all most events need.
 * The object model is different: `get text of window 2` sends an OBJECT
 * SPECIFIER, a nested record ('obj ' {want, form, seld, from}), and `make`
 * sends a class and a record of properties (lesson 11, 2026-12-08; also
 * THINK C's KAHL/MAKE, whose direct parameter is a required 'obj ').
 *
 * The host writes the parameters in a readable notation (host/aedesc.py, after
 * Apple's AEBuild) and sends them here as a small binary tree; the daemon only
 * rebuilds descriptors - no parser in C. One node:
 *   'D' type[4] len[4] bytes      a descriptor of that type with those bytes
 *   'L' count[4] node...          a list
 *   'R' type[4] count[4] (key[4] node)...   a record; type other than 'reco'
 *                                           is applied by AECoerceDesc
 *   'C' type[4] node              node coerced to type (AECoerceDesc)
 *   'F' type[4] len[4] path       a file by its full path (0.8d77): 'fss ' an
 *                                 FSSpec, 'alis' an alias, made on the guest
 * The request is count[4] (key[4] node)...: the event's parameters, '----' the
 * direct one. The reply's direct parameter comes back in the same notation,
 * hex-encoded, so the text control hop never sees a raw byte. */
#define AED_MAX_DEPTH 16

static long AedGet32(const unsigned char *p)
{
	return ((long)p[0] << 24) | ((long)p[1] << 16) | ((long)p[2] << 8) | (long)p[3];
}

static OSErr AedDecode(const unsigned char **pp, const unsigned char *end, AEDesc *out, short depth)
{
	const unsigned char *p = *pp;
	unsigned char tag;
	DescType type;
	AEKeyword key;
	long     n, i;
	AEDesc   item, rec;
	OSErr    err = noErr;

	out->descriptorType = typeNull;
	out->dataHandle = NULL;
	if (depth > AED_MAX_DEPTH || p >= end) return paramErr;
	tag = *p++;
	if (tag == 'D') {
		if (end - p < 8) return paramErr;
		type = (DescType)AedGet32(p); n = AedGet32(p + 4); p += 8;
		if (n < 0 || end - p < n) return paramErr;
		err = AECreateDesc(type, (Ptr)p, n, out);
		p += n;
	} else if (tag == 'L') {
		if (end - p < 4) return paramErr;
		n = AedGet32(p); p += 4;
		err = AECreateList(NULL, 0, false, out);
		for (i = 0; err == noErr && i < n; i++) {
			err = AedDecode(&p, end, &item, depth + 1);
			if (err == noErr) {
				err = AEPutDesc(out, 0, &item);     /* 0 = append */
				AEDisposeDesc(&item);
			}
		}
	} else if (tag == 'R') {
		if (end - p < 8) return paramErr;
		type = (DescType)AedGet32(p); n = AedGet32(p + 4); p += 8;
		err = AECreateList(NULL, 0, true, &rec);
		for (i = 0; err == noErr && i < n; i++) {
			if (end - p < 4) { err = paramErr; break; }
			key = (AEKeyword)AedGet32(p); p += 4;
			err = AedDecode(&p, end, &item, depth + 1);
			if (err == noErr) {
				err = AEPutKeyDesc(&rec, key, &item);
				AEDisposeDesc(&item);
			}
		}
		if (err != noErr)
			AEDisposeDesc(&rec);
		else if (type == typeAERecord)
			*out = rec;
		else {
			/* A record coerces to any type by taking that type (IM IAC 4-46):
			 * this is how 'obj ', 'rang' and the like are made. */
			err = AECoerceDesc(&rec, type, out);
			AEDisposeDesc(&rec);
		}
	} else if (tag == 'C') {
		if (end - p < 4) return paramErr;
		type = (DescType)AedGet32(p); p += 4;
		err = AedDecode(&p, end, &item, depth + 1);
		if (err == noErr) {
			err = AECoerceDesc(&item, type, out);
			AEDisposeDesc(&item);
		}
	} else if (tag == 'F') {
		/* A file by its full path (0.8d77). System 7.6.1's Apple Event Manager
		 * has no TEXT -> alias coercion (-1700; AppleScript coerces in its own
		 * handlers), and an FSSpec built on the host would need the folder's
		 * dirID. So the guest resolves the path: 'fss ' an FSSpec (a file that
		 * does not exist yet is fine: a save destination), 'alis' a minimal
		 * alias of an existing one (Toast's compare, 2026-12-10). */
		Str255   path;
		FSSpec   spec;
		AliasHandle al;
		if (end - p < 8) return paramErr;
		type = (DescType)AedGet32(p); n = AedGet32(p + 4); p += 8;
		if (n < 1 || n > 255 || end - p < n) return paramErr;
		path[0] = (unsigned char)n;
		BlockMove(p, path + 1, n);
		p += n;
		err = FSMakeFSSpec(0, 0, path, &spec);
		if (type == typeAlias) {
			if (err == noErr) {
				err = NewAliasMinimal(&spec, &al);
				if (err == noErr) {
					HLock((Handle)al);
					err = AECreateDesc(typeAlias, (Ptr)*al, GetHandleSize((Handle)al), out);
					DisposeHandle((Handle)al);
				}
			}
		} else {
			if (err == fnfErr) err = noErr;
			if (err == noErr)
				err = AECreateDesc(typeFSS, (Ptr)&spec, sizeof(FSSpec), out);
		}
	} else
		err = paramErr;
	if (err != noErr) AEDisposeDesc(out);
	*pp = p;
	return err;
}

static void AedPut32(Handle h, long v)
{
	unsigned char b[4];
	b[0] = (unsigned char)(v >> 24); b[1] = (unsigned char)(v >> 16);
	b[2] = (unsigned char)(v >> 8);  b[3] = (unsigned char)v;
	PtrAndHand(b, h, 4);
}

static Boolean AedIsRecordType(DescType t)
{
	/* object specifier, range, comparison, logical, insertion location,
	 * the 'whose' test - written as codes, AEObjects.h is not included here */
	return t == typeAERecord || t == 'obj ' || t == 'rang' || t == 'cmpd'
		|| t == 'logi' || t == 'insl' || t == 'exmn';
}

static void AedEncode(const AEDesc *d, Handle h, short depth)
{
	DescType  t = d->descriptorType;
	AEKeyword key;
	AEDesc    item, rec;
	long      n, i, size;
	unsigned char tag;

	if (GetHandleSize(h) > MAX_DYNAMIC_RESPONSE / 2 - 64) return;   /* the host sees a short tree */
	if (depth < AED_MAX_DEPTH && t == typeAEList && AECountItems(d, &n) == noErr) {
		tag = 'L'; PtrAndHand(&tag, h, 1); AedPut32(h, n);
		for (i = 1; i <= n; i++)
			if (AEGetNthDesc(d, i, typeWildCard, &key, &item) == noErr) {
				AedEncode(&item, h, depth + 1);
				AEDisposeDesc(&item);
			} else {
				tag = 'D'; PtrAndHand(&tag, h, 1); AedPut32(h, typeNull); AedPut32(h, 0);
			}
		return;
	}
	if (depth < AED_MAX_DEPTH && AedIsRecordType(t)
			&& AECoerceDesc(d, typeAERecord, &rec) == noErr) {
		if (AECountItems(&rec, &n) == noErr) {
			tag = 'R'; PtrAndHand(&tag, h, 1); AedPut32(h, t); AedPut32(h, n);
			for (i = 1; i <= n; i++)
				if (AEGetNthDesc(&rec, i, typeWildCard, &key, &item) == noErr) {
					AedPut32(h, key);
					AedEncode(&item, h, depth + 1);
					AEDisposeDesc(&item);
				} else {
					AedPut32(h, '????');
					tag = 'D'; PtrAndHand(&tag, h, 1); AedPut32(h, typeNull); AedPut32(h, 0);
				}
			AEDisposeDesc(&rec);
			return;
		}
		AEDisposeDesc(&rec);
	}
	size = (d->dataHandle != NULL) ? GetHandleSize(d->dataHandle) : 0;
	tag = 'D'; PtrAndHand(&tag, h, 1); AedPut32(h, t); AedPut32(h, size);
	if (size > 0) {
		HLock(d->dataHandle);
		PtrAndHand(*d->dataHandle, h, size);
		HUnlock(d->dataHandle);
	}
}

/* Binary -> hex in place (the handle doubles). */
static Boolean AedToHex(Handle h)
{
	static const char hx[] = "0123456789ABCDEF";
	long n = GetHandleSize(h), i;
	unsigned char *p;

	SetHandleSize(h, n * 2);
	if (MemError() != noErr) return false;
	p = (unsigned char *)*h;
	for (i = n - 1; i >= 0; i--) {
		unsigned char b = p[i];
		p[2 * i + 1] = hx[b & 15];
		p[2 * i] = hx[b >> 4];
	}
	return true;
}

static OSErr SendDescAE(ProcessSerialNumber *psn, OSType evtClass, OSType evtID,
						const char *payload, long len, long waitTicks,
						Handle *outH, long *outLen, Boolean *badTree,
						long *handlerErr, char *handlerMsg)
{
	const unsigned char *p = (const unsigned char *)payload, *end = p + len;
	AppleEvent event, reply;
	AEAddressDesc target;
	AEDesc   param;
	AEKeyword key;
	long     n, i;
	OSErr    err;
	Handle   h;

	*outH = NULL;
	*outLen = 0;
	*badTree = false;
	*handlerErr = 0;
	handlerMsg[0] = '\0';

	err = AECreateDesc(typeProcessSerialNumber, psn, sizeof(*psn), &target);
	if (err != noErr) return err;
	err = AECreateAppleEvent(evtClass, evtID, &target,
							 kAutoGenerateReturnID, kAnyTransactionID, &event);
	AEDisposeDesc(&target);
	if (err != noErr) return err;

	n = (len >= 4) ? AedGet32(p) : 0;
	if (len >= 4) p += 4;
	for (i = 0; err == noErr && i < n; i++) {
		if (end - p < 4) { err = paramErr; break; }
		key = (AEKeyword)AedGet32(p); p += 4;
		err = AedDecode(&p, end, &param, 0);
		if (err == noErr) {
			err = AEPutParamDesc(&event, key, &param);
			AEDisposeDesc(&param);
		}
	}
	if (err != noErr) {
		*badTree = true;          /* nothing was sent */
		AEDisposeDesc(&event);
		return err;
	}

	if (waitTicks <= 0) {
		err = AESend(&event, &reply, kAENoReply | kAECanSwitchLayer,
					 kAENormalPriority, kAEDefaultTimeout, NULL, NULL);
		AEDisposeDesc(&event);
		return err;
	}
	if (waitTicks > AE_SEND_MAX_TIMEOUT) waitTicks = AE_SEND_MAX_TIMEOUT;
	err = AESend(&event, &reply, kAEWaitReply | kAECanSwitchLayer,
				 kAENormalPriority, waitTicks, NULL, NULL);
	AEDisposeDesc(&event);
	if (err != noErr) return err;

	ReadHandlerError(&reply, handlerErr, handlerMsg);
	h = NewHandle(0);
	if (h == NULL) {
		AEDisposeDesc(&reply);
		return noErr;
	}
	if (AEGetParamDesc(&reply, keyDirectObject, typeWildCard, &param) == noErr) {
		AedEncode(&param, h, 0);
		AEDisposeDesc(&param);
	}
	/* The reply's OTHER parameters (0.8d84). A handler may answer under its own
	 * keywords and leave '----' empty: THINK Project Manager's KAHL/MAKE puts its
	 * verdict in 'CMPD' and the compile errors in 'CERR', declared nowhere in its
	 * aete - measured with the ABCore AE hook, 2026-12-11. Until now they were
	 * dropped here. Appended after the direct parameter's tree as
	 * 'P' <count> (<key> <tree>)*; errn/errs are already reported as the
	 * handler's error and are left out. */
	{
		long np, k, cnt = 0, at;
		AEKeyword pk;
		if (AECountItems(&reply, &np) == noErr && np > 0) {
			unsigned char tag = 'P';
			PtrAndHand(&tag, h, 1);
			at = GetHandleSize(h);
			AedPut32(h, 0);                       /* count, patched below */
			for (k = 1; k <= np; k++)
				if (AEGetNthDesc(&reply, k, typeWildCard, &pk, &param) == noErr) {
					if (pk != keyDirectObject && pk != keyErrorNumber && pk != keyErrorString) {
						AedPut32(h, pk);
						AedEncode(&param, h, 0);
						cnt++;
					}
					AEDisposeDesc(&param);
				}
			if (cnt == 0)
				SetHandleSize(h, at - 1);             /* nothing extra: no section */
			else {
				unsigned char *c = (unsigned char *)*h + at;
				c[0] = (unsigned char)(cnt >> 24); c[1] = (unsigned char)(cnt >> 16);
				c[2] = (unsigned char)(cnt >> 8);  c[3] = (unsigned char)cnt;
			}
		}
	}
	NoteHeap();
	if (GetHandleSize(h) > 0 && AedToHex(h)) {
		*outH = h;
		*outLen = GetHandleSize(h);
	} else
		DisposeHandle(h);
	AEDisposeDesc(&reply);
	return noErr;
}

/*
 * Send an arbitrary Apple Event to the app with the given creator signature and
 * return its reply text as a CommandResult — reusing the command response path.
 */
static BridgeResult ExecuteAE(OSType targetSig, OSType evtClass, OSType evtID,
							  const char *directObj, long doLen, long waitTicks,
							  Boolean asTree, CommandResult *result)
{
	OSErr err;
	ProcessSerialNumber psn;
	Handle h;
	long len;
	Boolean capped;
	long handlerErr;
	char handlerMsg[AE_HANDLER_MSG_MAX];

	result->exitCode = 0;
	result->outData = NULL;
	result->outLen = 0;
	result->errData[0] = '\0';

	if (InitAppleEvents() != noErr) {
		strcpy(result->errData, "AE-not-available");
		result->exitCode = -1;
		return kBridgeCommandErr;
	}

	err = FindAppBySignature(targetSig, &psn);
	if (err != noErr) {
		strcpy(result->errData, "target app not running");
		result->exitCode = err;
		return kBridgeCommandErr;
	}

	/* A caller that did not state a bound gets the interactive one, not the
	 * five minutes 'dosc' needs — the whole point of R16's second verb. */
	if (waitTicks < 0) waitTicks = AE_SEND_DEFAULT_TIMEOUT;

	if (asTree) {
		Boolean badTree;
		capped = false;
		err = SendDescAE(&psn, evtClass, evtID, directObj, doLen, waitTicks,
						 &h, &len, &badTree, &handlerErr, handlerMsg);
		if (err != noErr && badTree) {
			if (err == fnfErr || err == dirNFErr || err == nsvErr || err == bdNamErr)
				strcpy(result->errData, "AEDESC: a file parameter's path does not resolve on the guest - nothing was sent");
			else
				strcpy(result->errData, "AEDESC: malformed descriptor tree - nothing was sent");
			result->exitCode = err;
			return kBridgeCommandErr;
		}
	} else
		err = SendGenericAE(&psn, evtClass, evtID, directObj, doLen, waitTicks,
							&h, &len, &capped, &handlerErr, handlerMsg);
	if (err != noErr) {
		/* -1712 here is the guard doing its job, not a fault: the target did not
		 * answer inside the bound. Say which, so the caller can tell a timeout
		 * from a refusal without reading the daemon source. */
		if (err == errAETimeout) {
			char nb[16];
			IntToStr(waitTicks, nb);
			strcpy(result->errData, "AESend timed out after ");
			StrAppend(result->errData, nb);
			StrAppend(result->errData, " ticks - target did not reply");
		} else {
			strcpy(result->errData, "AESend failed");
		}
		result->exitCode = err;
		return kBridgeCommandErr;
	}

	result->outData = h;
	result->outLen = len;
	if (capped)
		strcpy(result->errData, "output capped at 4194304 bytes (4 MB daemon limit)");

	/* The target answered, and said no. Report THAT, not the delivery.
	 *
	 * The reply is kept: a handler may return both an error and output, and
	 * throwing the output away would take the only description of the failure
	 * with it. The exitCode is what a caller branches on, so it carries the
	 * target's code — a -1708 now looks like a -1708 instead of like success. */
	if (handlerErr != 0) {
		char nb[16];
		IntToStr(handlerErr, nb);
		result->exitCode = handlerErr;
		strcpy(result->errData, "target refused the event: ");
		StrAppend(result->errData, nb);
		if (handlerMsg[0] != '\0') {
			StrAppend(result->errData, " - ");
			StrAppend(result->errData, handlerMsg);
		}
		return kBridgeCommandErr;
	}
	return kBridgeNoErr;
}
