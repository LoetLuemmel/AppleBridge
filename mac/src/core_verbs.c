/*
 * core_verbs.c - the daemon side of the 68k layer (legacy PoC, docs/LEGACY_POC.md, D-035).
 *
 * P1: MEMREAD - read-only access to the guest's memory, so the host can see code and data that are not in any
 * file: a jump table after its segments loaded, a crash's stack, low-memory globals. Nothing here writes memory
 * and nothing here stops the machine (D-035).
 *
 *   MEMREAD:<addr hex>:<len hex>        at most 4 KB
 *   -> line 1  addr=<hex>;len=<hex>;mmu=24|32;ramtop=<hex>;rom=<hex>:<hex>
 *      line 2  the bytes as hex, two characters per byte
 *
 * Only RAM and the ROM are read. RAM ends at the larger of Gestalt's logical and physical RAM size and MemTop:
 * MemTop alone is not the top of RAM under System 7 - on mbp2013 it read $E20D3C (14 MB) while the daemon's own
 * A5 world sat at $07B22B80 (2026-12-10). Everything else (NuBus slots, I/O, the gap after the ROM) is
 * refused before it is touched: on a real 68030 a read there is a bus error, which no recovery code in a faceless
 * daemon can survive. In 24-bit mode the address is read in 32-bit mode, as CopyScreen (screenshot.c) does for a
 * Duo Dock framebuffer, so a caller can pass a full 32-bit address; a 24-bit master pointer's flag byte must be
 * stripped by the caller (the host knows which addresses are handles, the daemon does not).
 *
 * No opt-in switch (unlike the plan's first draft): whoever can reach the bridge can already run any ToolServer
 * command on this Mac, so a read-only view of its RAM adds no exposure.
 */
#include <applebridge.h>
#include <string.h>
#include <Memory.h>
#include <OSUtils.h>     /* GetMMUMode, SwapMMUMode */
#include <Gestalt.h>
#include <LowMem.h>

#define kMemReadMax 4096L

static const char kHex[] = "0123456789ABCDEF";

static char *CvHex(char *p, unsigned long v)
{
    short s;
    Boolean any = false;
    for (s = 28; s >= 0; s -= 4) {
        short d = (short)((v >> s) & 15);
        if (d || any || s == 0) { *p++ = kHex[d]; any = true; }
    }
    return p;
}

static char *CvStr(char *p, const char *s)
{
    while (*s) *p++ = *s++;
    return p;
}

/* parse hex digits from request[*i] up to ':' or the end; -> false if none or more than 8 */
static Boolean CvParseHex(const char *r, long n, long *i, unsigned long *out)
{
    unsigned long v = 0;
    short digits = 0;
    while (*i < n && r[*i] != ':' && r[*i] != '\r' && r[*i] != '\n' && r[*i] != '\0') {
        char c = r[*i];
        short d;
        if (c >= '0' && c <= '9') d = (short)(c - '0');
        else if (c >= 'a' && c <= 'f') d = (short)(c - 'a' + 10);
        else if (c >= 'A' && c <= 'F') d = (short)(c - 'A' + 10);
        else return false;
        v = (v << 4) | (unsigned long)d;
        digits++;
        (*i)++;
        if (digits > 8) return false;
    }
    *out = v;
    return digits > 0;
}

static void CvReply(ABConn *conn, long code, Handle h, long len, const char *err)
{
    CommandResult res;
    short k = 0;
    res.exitCode = code;
    res.outData = h;
    res.outLen = (h != NULL) ? len : 0;
    while (err != NULL && err[k] != '\0' && k < (short)sizeof(res.errData) - 1) { res.errData[k] = err[k]; k++; }
    res.errData[k] = '\0';
    SendCommandResult(conn, &res);
}

Boolean MemReadVerb(ABConn *conn, char *request, long requestLen)
{
    long i = (long)strlen(PROTO_MEMREAD);
    unsigned long addr = 0, len = 0, memTop, romBase, romSize = 0, end, ramL = 0, ramP = 0;
    long resp = 0;
    char head[96];
    char *p = head;
    Handle h;
    Ptr buf;
    Boolean is32 = GetMMUMode() == true32b;
    unsigned long k;

    if (!CvParseHex(request, requestLen, &i, &addr) || i >= requestLen || request[i] != ':') {
        CvReply(conn, -50, NULL, 0, "MEMREAD:<addr hex>:<len hex>");
        return true;
    }
    i++;
    if (!CvParseHex(request, requestLen, &i, &len) || len == 0 || len > (unsigned long)kMemReadMax) {
        CvReply(conn, -50, NULL, 0, "length must be 1..1000 (hex, at most 4 KB)");
        return true;
    }
    memTop  = (unsigned long)LMGetMemTop();
    if (Gestalt(gestaltLogicalRAMSize, (long *)&ramL) == noErr && ramL > memTop) memTop = ramL;
    if (Gestalt(gestaltPhysicalRAMSize, (long *)&ramP) == noErr && ramP > memTop) memTop = ramP;
    romBase = (unsigned long)LMGetROMBase();
    if (Gestalt(gestaltROMSize, (long *)&romSize) != noErr || romSize == 0) romSize = 0x00080000UL;
    if (!is32) {                         /* compare like with like: 24-bit low-mem values may carry flag bits */
        memTop &= 0x00FFFFFFUL;
        romBase &= 0x00FFFFFFUL;
    }
    end = addr + len;
    if (end < addr) {
        CvReply(conn, -50, NULL, 0, "range wraps past $FFFFFFFF");
        return true;
    }
    {
        unsigned long a24 = is32 ? addr : (addr & 0x00FFFFFFUL);
        unsigned long e24 = a24 + len;
        Boolean inRam = e24 <= memTop && (is32 || (addr & 0xFF000000UL) == 0);
        Boolean inRom = (a24 >= romBase && e24 <= romBase + romSize) ||
                        (addr >= (unsigned long)LMGetROMBase() && end <= (unsigned long)LMGetROMBase() + romSize);
        if (!inRam && !inRom) {
            CvReply(conn, -50, NULL, 0, "outside RAM and ROM - refused, a read there can bus-error");
            return true;
        }
    }

    p = CvStr(p, "addr=");     p = CvHex(p, addr);
    p = CvStr(p, ";len=");     p = CvHex(p, len);
    p = CvStr(p, is32 ? ";mmu=32" : ";mmu=24");
    p = CvStr(p, ";ramtop=");  p = CvHex(p, memTop);
    p = CvStr(p, ";rom=");     p = CvHex(p, romBase);
    p = CvStr(p, ":");         p = CvHex(p, romSize);
    *p++ = '\r';

    buf = NewPtr((long)len);
    h = NewHandle((long)(p - head) + (long)len * 2 + 1);
    if (buf == NULL || h == NULL) {
        if (buf) DisposePtr(buf);
        if (h) DisposeHandle(h);
        CvReply(conn, -108, NULL, 0, "no memory for the reply");
        return true;
    }
    {
        signed char mode = true32b;
        Ptr dst = StripAddress(buf);
        if (!is32) SwapMMUMode(&mode);
        BlockMoveData((Ptr)addr, dst, (long)len);
        if (!is32) SwapMMUMode(&mode);
    }
    HLock(h);
    for (k = 0; k < (unsigned long)(p - head); k++) (*h)[k] = head[k];
    resp = (long)(p - head);
    for (k = 0; k < len; k++) {
        unsigned char b = (unsigned char)buf[k];
        (*h)[resp++] = kHex[b >> 4];
        (*h)[resp++] = kHex[b & 15];
    }
    (*h)[resp++] = '\r';
    HUnlock(h);
    DisposePtr(buf);
    CvReply(conn, 0, h, resp, NULL);
    DisposeHandle(h);
    return true;
}

/*
 * CORE, CORE:ARM:<mask hex>, CORE:DISARM - the ABCore control block (legacy PoC P2, mac/abcore/).
 *
 * The boot INIT publishes the block through Gestalt 'ABcr' (the selector's answer IS the block's address).
 * CORE reports every field; ARM and DISARM write the 16-bit armed mask at +6 and report again. In P2 nothing
 * reads the mask yet - the patches arrive in P3 - so arming is a no-op apart from the word itself.
 * Layout: docs/LEGACY_POC.md, "Control block". An absent INIT answers -5551 (gestaltUndefSelectorErr).
 */
#define kCoreMagic 0x41424352L  /* 'ABCR' */

static char *CvField(char *p, const char *name, unsigned long v)
{
    p = CvStr(p, name);
    return CvHex(p, v);
}

Boolean CoreVerb(ABConn *conn, char *request, long requestLen)
{
    long resp = 0;
    unsigned char *b;
    unsigned long mask = 0;
    long i;
    char out[320];
    char *p = out;
    Handle h;

    if (Gestalt('ABcr', &resp) != noErr || resp == 0) {
        CvReply(conn, -5551, NULL, 0, "ABCore not installed (no Gestalt 'ABcr': extension missing, or Shift/Control held at boot)");
        return true;
    }
    b = (unsigned char *)resp;
    if (*(unsigned long *)b != kCoreMagic) {
        CvReply(conn, -50, NULL, 0, "Gestalt 'ABcr' does not point at an ABCR block");
        return true;
    }
    if (requestLen >= 9 && strncmp(request, "CORE:ARM:", 9) == 0) {
        i = 9;
        if (!CvParseHex(request, requestLen, &i, &mask) || mask > 0xFFFFUL) {
            CvReply(conn, -50, NULL, 0, "CORE:ARM:<mask hex, at most FFFF>");
            return true;
        }
        *(unsigned short *)(b + 6) = (unsigned short)mask;
    } else if (requestLen >= 11 && strncmp(request, "CORE:DISARM", 11) == 0) {
        *(unsigned short *)(b + 6) = 0;
    } else if (requestLen > 4 && request[4] == ':') {
        CvReply(conn, -50, NULL, 0, "CORE, CORE:ARM:<mask hex> or CORE:DISARM");
        return true;
    }
    p = CvField(p, "block=", (unsigned long)resp);
    p = CvField(p, ";version=", *(unsigned short *)(b + 4));
    p = CvField(p, ";armed=", *(unsigned short *)(b + 6));
    p = CvField(p, ";seq=", *(unsigned long *)(b + 8));
    p = CvField(p, ";ring=", *(unsigned long *)(b + 12));
    p = CvField(p, ";entries=", *(unsigned long *)(b + 16));
    p = CvField(p, ";head=", *(unsigned long *)(b + 20));
    p = CvField(p, ";dropped=", *(unsigned long *)(b + 24));
    p = CvField(p, ";crashseq=", *(unsigned long *)(b + 28));
    p = CvField(p, ";slots=", *(unsigned long *)(b + 32));
    p = CvField(p, ";a5filter=", *(unsigned long *)(b + 36));
    p = CvField(p, ";vbr=", *(unsigned long *)(b + 40));
    p = CvField(p, ";flags=", *(unsigned long *)(b + 44));
    p = CvField(p, ";orig=", *(unsigned long *)(b + 48));
    *p++ = '\r';
    h = NewHandle((Size)(p - out));
    if (h == NULL) {
        CvReply(conn, -108, NULL, 0, "no memory for the reply");
        return true;
    }
    BlockMoveData(out, *h, (Size)(p - out));
    CvReply(conn, 0, h, (long)(p - out), NULL);
    DisposeHandle(h);
    return true;
}
