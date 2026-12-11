"""Visual Architect 1.0 (THINK/Symantec C++ 7, creator BobF) gets eight Apple Events it never had (Weg 2, D-036):
  'ABrg'/'wins'  -> [title, WindowPtr, refCon] per visible window
  'ABrg'/'pans'  -> per TCL window: title, then per view (depth-first): depth, class-A5, id, hEncl, vEncl, width, height
  'ABrg'/'move'  '----' WindowPtr, 'name' identifier or 'pane' id, 'dh  ', 'dv  ' -> the pane's virtual Offset
  'ABrg'/'size'  same parameters, dh/dv = change of width/height -> the pane's virtual ChangeSize
  'ABrg'/'save'  '----' WindowPtr of any of the document's windows -> the document's virtual DoSave()
  'ABrg'/'text'  '----' WindowPtr, 'name' or 'pane', 'text' string -> the pane's SetTitle (control) / SetTextString
  'ABrg'/'cmnd'  '----' a TCL command number -> gGopher->DoCommand(n), as the menu; reply 1/0 = new undo task (v20)
  'ABrg'/'selc'  '----' a pane's identifier ("" = none) -> that pane alone selected in the front editor
Hand-assembled 68k, appended to CODE 22 as a cave; CODE 22 $5442 (inside TCL's AEInstallEventHandler call) jumps to it.
Usage: build_patch.py VA.bin [-d]  -> patch.json next to this file, for mac_binary_patch / host/rsrc_patch.py.
Measured 2026-12-11 on mbp2013 (docs/LEGACY_POC.md)."""
import json, os, struct, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "..", "..", "host"))
import macbinary, aete, m68k_disasm as M
exec(open(os.path.join(HERE, "asm_lib.py")).read())
DOC_CLASS = 43756          # VA's document class sits at A5-43756 (constant per VA version, like the classes 'pans' reports)

def emit_title(a, src):                  # title of window a2 into list; src: register holding nothing (uses d7,a4)
    a.w(0x206A, 0x0086, 0x2008); a.bs(0x67, src)          # movea.l titleHandle(a2),a0 ; move.l a0,d0 ; beq src
    a.w(0x2E08, 0xA069, 0x1C00, 0x2047, 0xA029, 0x2047, 0x2850)  # save state in d6, HLock  # move.l a0,d7 ; _HLock ; movea.l d7,a0 ; movea.l (a0),a4
    a.w(0x4267, 0x486E, 0xFFF8, 0x42A7, 0x2F3C); a.l(L("TEXT"))
    a.w(0x486C, 0x0001, 0x7000, 0x1014, 0x2F00, 0x303C, 0x0A08, PACK8, 0x548F)
    a.w(0x2047, 0x1006, 0xA06A)          # movea.l d7,a0 ; move.b d6,d0 ; _HSetState

def getname(a, p):                     # optional 'name' (TEXT) -> Pstring at -$220(a6), length 0 when absent
    a.w(0x422E, 0xFDE0, 0x4267, 0x2F2E, 0x0010, 0x2F3C); a.l(L("name")); a.w(0x2F3C); a.l(L("TEXT"))
    a.w(0x486E, 0xFFFC, 0x486E, 0xFDE1, 0x4878, 0x00FF, 0x486E, 0xFFF8, 0x303C, 0x0E11, PACK8, 0x301F)
    a.bs(0x66, p + "nn")
    a.w(0x202E, 0xFFF8, 0x0C80, 0x0000, 0x00FF, 0x6302, 0x70FF, 0x1D40, 0xFDE0)
    a.label(p + "nn")
def lookup(a, p, done):                 # a3 = window object -> d0 = the pane: by 'name' if given, else by 'pane' id
    a.w(0x284B, 0x4A2E, 0xFDE0); a.bs(0x67, p + "id")             # a4 = window object ; name given?
    a.w(0x2C2E, 0xFFF4, 0x43EE, 0xFDE0); a.pc16(0x6100, "byname"); a.bs(0x60, p + "got")
    a.label(p + "id"); a.w(0x7800, 0x200B); a.pc16(0x6100, "find")
    a.label(p + "got"); a.w(0x4A80); a.pc16(0x6700, done)
def prologue(a):
    a.w(0x4E56, 0xFFF8, 0x48E7, 0x1E3C)  # link a6,#-8 ; movem.l d3-d6/a2-a5?,-(a7)  (mask below)
def build():
    a = Asm()
    # ---------------- 'wins'
    a.label("W")
    a.w(0x4E56, 0xFFF8, 0x48E7, 0x1F38)  # link ; movem.l d3-d7/a2-a4,-(a7)
    create_list(a, "Wdone")
    a.w(0x2478, 0x09D6)
    a.label("Wloop"); a.w(0x200A); a.bs(0x67, "Wput")
    a.w(0x4A2A, 0x006E); a.bs(0x67, "Wnext")
    emit_title(a, "Wnext")
    a.w(0x200A); a.pc16(0x6100, "putl")
    a.w(0x202A, 0x0098); a.pc16(0x6100, "putl")
    a.label("Wnext"); a.w(0x246A, 0x0090); a.bra("Wloop")
    a.label("Wput"); finish(a, "W")
    # ---------------- 'pans'
    a.label("P")
    a.w(0x4E56, 0xFFF8, 0x48E7, 0x1F38)
    create_list(a, "Pdone")
    a.w(0x2478, 0x09D6)
    a.label("Ploop"); a.w(0x200A); a.bs(0x67, "Pput")
    a.w(0x4A2A, 0x006E); a.bs(0x67, "Pnext")
    a.w(0x302A, 0x006C, 0x0C40, 0x0008); a.bs(0x6D, "Pnext")        # windowKind < 8 -> skip
    a.w(0x202A, 0x0098); a.bs(0x67, "Pnext")                          # refCon
    a.w(0x2640, 0x2013); a.bs(0x67, "Pnext")                          # movea.l d0,a3 ; move.l (a3),d0 ; beq
    a.w(0x2040, 0xB5E8, 0x0010); a.bs(0x66, "Pnext")                  # obj->macPort == a2 ?
    emit_title(a, "Pnext")
    a.w(0x7800, 0x200B); a.pc16(0x6100, "walk")                       # depth 0, walk(a3)
    a.label("Pnext"); a.w(0x246A, 0x0090); a.bra("Ploop")
    a.label("Pput"); finish(a, "P")
    # ---------------- walk(d0 = view handle, d4 = depth)
    a.label("walk")
    a.w(0x48E7, 0x0718, 0x2640)          # movem.l d5-d7/a3-a4,-(a7) ; movea.l d0,a3
    a.w(0x0C84, 0x0000, 0x000C); a.pc16(0x6E00, "wret")                   # depth > 12 -> stop
    a.w(0x2004); a.pc16(0x6100, "putl")                               # depth
    a.w(0x2053, 0x2010, 0x908D); a.pc16(0x6100, "putl")               # class - A5
    for off in (0x20, 0x2C, 0x30):
        a.w(0x2053, 0x2028, off); a.pc16(0x6100, "putl")              # id, hEncl, vEncl
    for off in (0x28, 0x2A):
        a.w(0x2053, 0x3028, off, 0x48C0); a.pc16(0x6100, "putl")      # width, height
    a.w(0x2053, 0x2028, 0x0018); a.pc16(0x6700, "wret")                   # subviews list
    a.w(0x2840, 0x2014); a.pc16(0x6700, "wret")
    a.w(0x2040, 0x2A28, 0x000C, 0x7C00)  # n ; i = 0
    a.label("cl"); a.w(0xBC85); a.pc16(0x6C00, "wret")
    a.w(0x2054, 0x2068, 0x0016, 0x2050, 0x2006, 0xE588, 0x2030, 0x0800); a.bs(0x67, "cnext")
    a.w(0x5284); a.pc16(0x6100, "walk"); a.w(0x5384)
    a.label("cnext"); a.w(0x5286); a.bra("cl")
    a.label("wret"); a.w(0x4CDF, 0x18E0, 0x4E75)
    # ---------------- 'move'  '----' WindowPtr, 'pane' id, 'dh  ', 'dv  '  -> CPane::Offset(pane, dh, dv, true)
    a.label("M")
    a.w(0x4E56, 0xFDE0, 0x48E7, 0x1F38)                             # link a6,#-$220 ; identifier at -$220
    for loc, key in ((0xFFF4, "----"), (0xFFEC, "dh  "), (0xFFE8, "dv  ")):
        a.w(0x43EE, loc, 0x203C); a.l(L(key)); a.pc16(0x6100, "getl"); a.w(0x3600); a.pc16(0x6600, "Mdone")
    getname(a, "M"); a.w(0x4A2E, 0xFDE0); a.bs(0x66, "Mhn")         # 'name' given: 'pane' is not needed
    a.w(0x43EE, 0xFFF0, 0x203C); a.l(L("pane")); a.pc16(0x6100, "getl"); a.w(0x3600); a.pc16(0x6600, "Mdone")
    a.label("Mhn")
    a.w(0x363C, 0xF940)                  # d3 = errAENoSuchObject (-1728) until found
    a.w(0x2478, 0x09D6)
    a.label("Mvl"); a.w(0x200A); a.pc16(0x6700, "Mdone")
    a.w(0xB5EE, 0xFFF4); a.bs(0x67, "Mfound")
    a.w(0x246A, 0x0090); a.bra("Mvl")
    a.label("Mfound")
    a.w(0x302A, 0x006C, 0x0C40, 0x0008); a.pc16(0x6D00, "Mdone")
    a.w(0x202A, 0x0098); a.pc16(0x6700, "Mdone")
    a.w(0x2640, 0x2013); a.pc16(0x6700, "Mdone")
    a.w(0x2040, 0xB5E8, 0x0010); a.pc16(0x6600, "Mdone")
    lookup(a, "M", "Mdone")
    a.w(0x2640, 0x4AAE, 0x0008); a.pc16(0x6600, "Ssz")   # movea.l d0,a3 ; refcon 1 = 'size'
    a.w(0x1F3C, 0x0001, 0x2F2E, 0xFFE8, 0x2F2E, 0xFFEC, 0x2F0B)   # push redraw, dv, dh, this
    a.label("Mjsr"); a.w(0x4EB9, 0x0000, 0x0000)   # jsr abs.l: operand = A5-$4CE4 (Offset's selector), set by the cave
    a.w(0x4FEF, 0x000E, 0x7600)                          # pop 14 ; noErr
    a.bra("Mchg")
    # 'size': same parameters, dh/dv = change of width/height -> ChangeSize(pane, &{0,0,dv,dh}, true)
    a.label("Ssz")
    a.w(0x42AE, 0xFFE0, 0x3D6E, 0xFFEA, 0xFFE4, 0x3D6E, 0xFFEE, 0xFFE6)   # rect at -$20: top,left 0; bottom dv; right dh
    a.w(0x1F3C, 0x0001, 0x486E, 0xFFE0, 0x2F0B)                        # push redraw, &rect, this
    a.label("Sjsr"); a.w(0x4EB9, 0x0000, 0x0000)   # jsr abs.l: operand = A5-$4CE2 (ChangeSize's selector), set by the cave
    a.w(0x4FEF, 0x000A, 0x7600)
    # the window's director (VA's view editor) is told it changed, as a mouse edit does: only a changed
    # director's views are written into the document on Save, and Save is enabled at all
    a.label("Mchg"); a.pc16(0x6100, "Rfix")     # VA's editor record follows the pane (see Rfix)
    a.label("Mchg2"); a.w(0x2054, 0x2028, 0x000C); a.bs(0x67, "Mdone")
    a.w(0x1F3C, 0x0001, 0x2F00)
    a.label("Cjsr"); a.w(0x4EB9, 0x0000, 0x0000)   # jsr abs.l: operand = A5-$5A88 (SetChanged's selector), set by the cave
    a.w(0x5C8F)
    a.label("Mdone")
    a.w(0x3D43, 0x0014, 0x4CDF, 0x1CF8, 0x4E5E, 0x205F, 0x4FEF, 0x000C, 0x4ED0)
    # ---------------- Rfix(a3 = pane handle; dh -$14(a6), dv -$18(a6), refcon 8(a6)): VA's editor keeps its own
    # record of every pane it edits (class A5-31844): a list at the enclosure's +$A8, each record pointing back to its
    # pane at +$14 and holding two rects at +$3C and +$44. The editor's hit test and inspector read the record, and a
    # mouse drag computes the pane's new place FROM it, so a pane moved behind its back is grabbed at the old place and
    # put back (measured 2026-12-11). move shifts both rects by dv/dh; size moves their bottom/right.
    a.label("Rfix")
    a.w(0x2053, 0x2028, 0x0014); a.bs(0x67, "Rret")                   # pane obj ; enclosure handle
    a.w(0x2040, 0x2050, 0x2028, 0x00A8); a.bs(0x67, "Rret")           # enclosure obj ; record list handle
    a.w(0x2040, 0x2050, 0x2228, 0x000C, 0x2268, 0x0016, 0x2251)       # list obj ; d1 = n ; a1 = items
    a.label("Rl"); a.w(0x5381); a.bs(0x6B, "Rret")                    # subq.l #1,d1 ; bmi
    a.w(0x2019); a.bs(0x67, "Rl")                                     # move.l (a1)+,d0 ; beq
    a.w(0x2040, 0x2050, 0xB7E8, 0x0014); a.bs(0x66, "Rl")             # record obj ; its pane == a3 ?
    a.w(0x302E, 0xFFEA, 0x342E, 0xFFEE)                               # d0.w = dv ; d2.w = dh
    a.w(0x4AAE, 0x0008); a.bs(0x66, "Rsz")
    a.w(0xD168, 0x003C, 0xD168, 0x0044, 0xD568, 0x003E, 0xD568, 0x0046)   # tops, lefts
    a.label("Rsz")
    a.w(0xD168, 0x0040, 0xD168, 0x0048, 0xD568, 0x0042, 0xD568, 0x004A)   # bottoms, rights
    a.label("Rret"); a.w(0x4E75)
    # ---------------- 'text'  '----' WindowPtr, 'pane' id, 'text' string -> the pane's own setter: a control's
    # virtual SetTitle (CControl, selector A5-23680), a text pane's SetTextString (CAbstractText, A5-36542), found by
    # walking the pane's class chain; anything else -1708. VA keeps no copy of the text in its editor record (measured
    # 2026-12-11: an inspector edit changed only the pane's TERec), so only the director is marked changed afterwards.
    a.label("T")
    a.w(0x4E56, 0xFDE0, 0x48E7, 0x1F38)                               # link a6,#-$220 ; text at -$120, identifier at -$220
    a.w(0x43EE, 0xFFF4, 0x203C); a.l(L("----")); a.pc16(0x6100, "getl"); a.w(0x3600); a.pc16(0x6600, "Tdone")
    getname(a, "T"); a.w(0x4A2E, 0xFDE0); a.bs(0x66, "Thn")
    a.w(0x43EE, 0xFFF0, 0x203C); a.l(L("pane")); a.pc16(0x6100, "getl"); a.w(0x3600); a.pc16(0x6600, "Tdone")
    a.label("Thn")
    a.w(0x4267, 0x2F2E, 0x0010, 0x2F3C); a.l(L("text")); a.w(0x2F3C); a.l(L("TEXT"))   # AEGetParamPtr(evt, 'text', 'TEXT',
    a.w(0x486E, 0xFFFC, 0x486E, 0xFEE1, 0x4878, 0x00FF, 0x486E, 0xFFF8)              #   &type, buf+1, 255, &size)
    a.w(0x303C, 0x0E11, PACK8, 0x361F); a.pc16(0x6600, "Tdone")
    a.w(0x202E, 0xFFF8, 0x0C80, 0x0000, 0x00FF, 0x6302, 0x70FF, 0x1D40, 0xFEE0)       # length byte = min(size, 255)
    a.w(0x363C, 0xF940, 0x2478, 0x09D6)                                # d3 = -1728 ; a2 = WindowList
    a.label("Tvl"); a.w(0x200A); a.pc16(0x6700, "Tdone")
    a.w(0xB5EE, 0xFFF4); a.bs(0x67, "Tfound")
    a.w(0x246A, 0x0090); a.bra("Tvl")
    a.label("Tfound")
    a.w(0x302A, 0x006C, 0x0C40, 0x0008); a.pc16(0x6D00, "Tdone")
    a.w(0x202A, 0x0098); a.pc16(0x6700, "Tdone")
    a.w(0x2640, 0x2013); a.pc16(0x6700, "Tdone")
    a.w(0x2040, 0xB5E8, 0x0010); a.pc16(0x6600, "Tdone")
    lookup(a, "T", "Tdone")
    a.w(0x2640, 0x2053, 0x2050)                                        # a3 = pane ; a0 = its class
    a.w(0x220D, 0x0481, 0x0000, 0x5C6E)                                # d1 = A5-23662 (CControl)
    a.w(0x240D, 0x0482, 0x0000, 0x8E64, 0x7A0B)                        # d2 = A5-36452 (CAbstractText) ; 12 levels
    a.label("Tcl"); a.w(0xB1C1); a.bs(0x67, "Tctl")
    a.w(0xB1C2); a.bs(0x67, "Ttxt")
    a.w(0x3010); a.bs(0x6A, "Tpos")                                    # n < 0: the next table's address follows
    a.w(0x2068, 0x0002); a.bra("Tnx")
    a.label("Tpos"); a.w(0x48C0, 0x5280, 0xE780, 0x2070, 0x0802)      # parent = 2+(n+1)*8(a0)
    a.label("Tnx"); a.w(0x2008); a.bs(0x67, "Tno")
    a.pc16(0x51CD, "Tcl")
    a.label("Tno"); a.w(0x363C, 0xF954); a.bra("Tdone")               # errAEEventNotHandled
    a.label("Tctl"); a.w(0x486E, 0xFEE0, 0x2F0B)
    a.label("Tjc"); a.w(0x4EB9, 0x0000, 0x0000)    # jsr abs.l: operand = A5-23680 (SetTitle's selector), set by the cave
    a.w(0x508F); a.bra("Tok")
    a.label("Ttxt"); a.w(0x486E, 0xFEE0, 0x2F0B)
    a.label("Tjt"); a.w(0x4EB9, 0x0000, 0x0000)    # jsr abs.l: operand = A5-36542 (SetTextString's selector), set by the cave
    a.w(0x508F)
    a.label("Tok"); a.w(0x7600); a.pc16(0x6000, "Mchg2")
    a.label("Tdone"); a.pc16(0x6000, "Mdone")
    # ---------------- 'cmnd'  '----' a TCL command number -> gGopher->DoCommand(n), exactly where the menu sends it.
    # gGopher is the global A5-21066: VA's own Edit-menu Apple Events (CODE 22 +562a..+5782) send Undo/Cut/Copy/Paste
    # to it the same way. DoCommand's selector is A5-17140, the one slot that VA's application, document, director and
    # view classes all override. The command does its own Undo and changed-flag bookkeeping. -1708 when there is no
    # gopher. A command that opens a modal dialog runs it inside this handler: the reply waits until it is closed.
    # Reply '----' (long): 1 if the command left a new undo task in the document (or was Undo itself, or the document
    # changed), 0 if it changed nothing undoable. VA keeps its undo task in the document (class A5-43756, found up the
    # supervisor chain +$C from gGopher): +$28 the task, +$2C the undone flag (measured 2026-12-11: Bold replaces +$28,
    # Place 590 leaves it, Undo/Redo toggle +$2C). Undo (16) after a command that changed nothing would revert the
    # command BEFORE it, so it is refused (-1708, reason in 'errs') while the document still holds the task the no-op
    # saw; 'forc' (long, not 0) undoes anyway. Any later task (a menu command, crea) lifts the refusal.
    a.label("CM")
    a.w(0x4E56, 0xFFE0, 0x48E7, 0x1F38)
    a.w(0x43EE, 0xFFF4, 0x203C); a.l(L("----")); a.pc16(0x6100, "getl"); a.w(0x3600); a.pc16(0x6600, "CMd")
    a.w(0x42AE, 0xFFF0, 0x43EE, 0xFFF0, 0x203C); a.l(L("forc")); a.pc16(0x6100, "getl")   # optional 'forc' -> -$10
    a.w(0x363C, 0xF954, 0x202D, 0xADB6); a.pc16(0x6700, "CMd")       # d3 = -1708 ; move.l gGopher(a5),d0 ; beq
    a.w(0x2E00); a.pc16(0x6100, "CMdoc")                             # d7 = the gopher ; d0 = its document
    a.w(0x2C00, 0x7A00, 0x4A86); a.bs(0x67, "CM1")                   # d6 = document ; d5 = its task before
    a.w(0x2046, 0x2050, 0x2A28, 0x0028)
    a.label("CM1"); a.w(0x0CAE, 0x0000, 0x0010, 0xFFF4); a.bs(0x66, "CMrun")   # Undo?
    a.w(0x4AAE, 0xFFF0); a.bs(0x66, "CMrun")                         # 'forc'
    a.pc16(0x41FA, "CMst"); a.w(0x4A90); a.bs(0x67, "CMrun")         # the last cmnd a no-op ...
    a.w(0xBC90); a.bs(0x66, "CMrun"); a.w(0xBAA8, 0x0004); a.bs(0x66, "CMrun")   # ... in this document, same task
    a.w(0x4267, 0x2F2E, 0x000C, 0x2F3C); a.l(L("errs")); a.w(0x2F3C); a.l(L("TEXT"))
    a.pc16(0x487A, "CMmsg"); a.w(0x4878, 112, 0x303C, 0x0A0F, PACK8, 0x544F)    # AEPutParamPtr(reply, 'errs')
    a.w(0x363C, 0xF954); a.bra("CMd")
    a.label("CMrun"); a.w(0x2F2E, 0xFFF4, 0x2F07)                    # push the command ; push the gopher
    a.label("CMjsr"); a.w(0x4EB9, 0x0000, 0x0000)  # jsr abs.l: operand = A5-17140 (DoCommand's selector), set by the cave
    a.w(0x508F, 0x202D, 0xADB6); a.pc16(0x6100, "CMdoc")             # the document now
    a.w(0x2200, 0x7801, 0xBC81); a.bs(0x66, "CMch")                  # d4 = 1 ; another document: acted
    a.w(0x4A86); a.bs(0x67, "CMch")
    a.w(0x2046, 0x2050, 0xBAA8, 0x0028); a.bs(0x66, "CMch")          # a new task: acted
    a.w(0x0CAE, 0x0000, 0x0010, 0xFFF4); a.bs(0x67, "CMch")          # Undo/Redo itself: acted
    a.w(0x7800); a.pc16(0x41FA, "CMst"); a.w(0x2086, 0x2145, 0x0004); a.bs(0x60, "CMput")   # no-op: remember doc, task
    a.label("CMch"); a.pc16(0x41FA, "CMst"); a.w(0x4290)
    a.label("CMput"); a.w(0x2D44, 0xFFEC, 0x4267, 0x2F2E, 0x000C, 0x2F3C); a.l(L("----")); a.w(0x2F3C); a.l(L("long"))
    a.w(0x486E, 0xFFEC, 0x4878, 0x0004, 0x303C, 0x0A0F, PACK8, 0x544F, 0x7600)   # reply '----' = d4
    a.label("CMd"); a.pc16(0x6000, "Mdone")
    a.label("CMdoc")      # d0 = a handle -> d0 = the document (class A5-43756) up the supervisor chain (+$C), or 0
    a.w(0x7408, 0x4A80, 0x671A, 0x2040, 0x2050, 0x220D, 0x0481, 0x0000, 0xAAEC, 0xB290, 0x670A, 0x2028, 0x000C,
        0x51CA, 0xFFE6, 0x7000, 0x4E75)
    a.label("CMst"); a.l(0); a.l(0)                                   # the no-op's document and task (0 = none)
    a.label("CMmsg"); a.w(*[21870, 25711, 8306, 25958, 30067, 25956, 14880, 29800, 25888, 27745, 29556, 8291, 28014, 25632, 25448, 24942, 26469, 25632, 28271, 29800, 26990, 26412, 8307, 28448, 21870, 25711, 8311, 28533, 27748, 8306, 25974, 25970, 29728, 29800, 25888, 25455, 28013, 24942, 25632, 25189, 26223, 29285, 8297, 29742, 8231, 26223, 29283, 10016, 12576, 30062, 25711, 25971, 8289, 28281, 30561, 31022])
    # ---------------- 'selc'  '----' a pane's identifier (string, as the inspector shows it, e.g. "Stat9") -> that pane
    # alone is selected in the front editor; "" deselects all; 'add ' (long, not 0) adds it to the selection instead,
    # for the commands that act on several panes (Align 360-369). The editor is gGopher (class A5-31644), whose record list
    # (+$A8) holds one record per pane: +$14 the pane, +$1C its identifier, +$4C the selection flag. Each record goes
    # through VA's own Select(Boolean) (JT A5+$293A: sets the flag, redraws the handles, tells the editor). The TCL id
    # cannot be the key here: Duplicate copies it, the identifier it renumbers. Hidden panes (an undone Duplicate or
    # Clear keeps its panes, invisible, for Redo; CView +$1C) are skipped. No visible pane of that name: -1728, nothing
    # changes; no gopher or no record list: -1708.
    a.label("SL")
    a.w(0x4E56, 0xFEE0, 0x48E7, 0x1F38)
    a.w(0x42AE, 0xFFF0, 0x43EE, 0xFFF0, 0x203C); a.l(L("add ")); a.pc16(0x6100, "getl")   # optional 'add ' -> -$10
    a.w(0x4267, 0x2F2E, 0x0010, 0x2F3C); a.l(L("----")); a.w(0x2F3C); a.l(L("TEXT"))
    a.w(0x486E, 0xFFFC, 0x486E, 0xFEE1, 0x4878, 0x00FF, 0x486E, 0xFFF8)
    a.w(0x303C, 0x0E11, PACK8, 0x361F); a.pc16(0x6600, "SLd")
    a.w(0x202E, 0xFFF8, 0x0C80, 0x0000, 0x00FF, 0x6302, 0x70FF, 0x1D40, 0xFEE0)       # length byte = min(size, 255)
    a.w(0x363C, 0xF954, 0x202D, 0xADB6); a.pc16(0x6700, "SLd")       # d3 = -1708 ; gGopher
    a.w(0x2040, 0x2050, 0x2028, 0x00A8); a.pc16(0x6700, "SLd")       # its record list
    a.w(0x2040, 0x2050, 0x2A28, 0x000C, 0x2868, 0x0016)              # d5 = n ; a4 = items handle
    a.w(0x7E00, 0x7600, 0x4A2E, 0xFEE0); a.bs(0x67, "SL2")           # d7 = 0 ; d3 = 0 ; "" -> deselect all
    a.w(0x7C00, 0x43EE, 0xFEE0); a.pc16(0x6100, "byname")            # any window ; d7 = the pane
    a.w(0x363C, 0xF940, 0x2E00); a.pc16(0x6700, "SLd"); a.w(0x7600)  # none: -1728 (the move.l sets Z, not the code)
    a.label("SL2"); a.w(0x7800)
    a.label("SL3"); a.w(0xB885); a.pc16(0x6C00, "SLd")
    a.w(0x2054, 0x2004, 0xE588, 0x2230, 0x0800); a.bs(0x67, "SL4")
    a.w(0x2041, 0x2050, 0xBEA8, 0x0014)                              # this record's pane == the match ?
    a.w(0x57C0, 0x0200, 0x0001); a.bs(0x66, "SLcall")                # this one: select it
    a.w(0x4AAE, 0xFFF0); a.bs(0x66, "SL4")                           # 'add ': leave the others as they are
    a.label("SLcall"); a.w(0x1F00, 0x2F01, 0x4EAD, 0x293A, 0x5C8F)  # Select(record, that)
    a.label("SL4"); a.w(0x5284); a.bra("SL3")
    a.label("SLd"); a.pc16(0x6000, "Mdone")
    # ---------------- 'crea'  '----' tool number, 'h   ', 'v   ' (the editor's frame) -> the editor's own
    # DoClick(hitPt, 0, 0) with that tool set (+$A4), the mouse button up: what a click with a palette tool does.
    # Reply '----': the new pane's identifier (the editor's last record). Tools measured 2026-12-11: 2 static text,
    # 3 edit text, 4 button, 5 radio, 6 check box (these four leave VA's inline title editor open: type the title,
    # then Enter), 7 popup, 8 icon, 9 picture, 10 scroll bar, 11 icon button, 12 picture button, 13 table,
    # 14 subview, 15 panorama, 16/19 line, 17/20 rectangle, 18 round rectangle. Tool 21 is the polygon: its loop
    # (33:$e2e) polls OSEventAvail for clicks without yielding until a double-click or a click on its first point, which
    # starved the bridge, so it is refused (-1708), as are 1 (the arrow) and anything outside 2..20. gGopher must be
    # VA's view editor (class A5-31644), or -1708 and nothing is written. DoClick's selector: A5-18184.
    a.label("CR")
    a.w(0x4E56, 0xFFE0, 0x48E7, 0x1F38)
    for loc, key in ((0xFFF4, "----"), (0xFFF0, "h   "), (0xFFEC, "v   ")):
        a.w(0x43EE, loc, 0x203C); a.l(L(key)); a.pc16(0x6100, "getl"); a.w(0x3600); a.pc16(0x6600, "CRd")
    a.w(0x363C, 0xF954, 0x202E, 0xFFF4, 0x5580, 0x0C80); a.l(18)       # d3 = -1708 ; tool - 2 in 0..18 ?
    a.pc16(0x6200, "CRd")                                            # bhi (unsigned: also below 2)
    a.w(0x202D, 0xADB6); a.pc16(0x6700, "CRd")                       # gGopher
    a.w(0x2640, 0x2053, 0x220D, 0x0481); a.l(31644)                  # a3 = it ; d1 = A5-31644 (VA's editor class)
    a.w(0xB290); a.pc16(0x6600, "CRd")                               # its class pointer == that ?
    a.w(0x316E, 0xFFF6, 0x00A4)                                      # the tool word
    a.w(0x42A7, 0x4267, 0x3F2E, 0xFFF2, 0x3F2E, 0xFFEE, 0x2F0B)     # when 0, modifiers 0, Point {v, h}, this
    a.label("CRjsr"); a.w(0x4EB9, 0x0000, 0x0000)  # jsr abs.l: operand = A5-18184 (DoClick's selector), set by the cave
    a.w(0x4FEF, 0x000E, 0x7600)
    # the reply: the identifier of the editor's last record, the pane just made
    a.w(0x2053, 0x2028, 0x00A8); a.pc16(0x6700, "CRd")               # editor (a3 still) -> record list
    a.w(0x2040, 0x2050, 0x2028, 0x000C); a.pc16(0x6700, "CRd")       # n
    a.w(0x5380, 0xE588, 0x2068, 0x0016, 0x2050, 0x2070, 0x0800, 0x2050)   # the last record
    a.w(0x4267, 0x2F2E, 0x000C, 0x2F3C); a.l(L("----")); a.w(0x2F3C); a.l(L("TEXT"))
    a.w(0x4868, 0x001D, 0x7000, 0x1028, 0x001C, 0x2F00)              # its identifier's characters, length
    a.w(0x303C, 0x0A0F, PACK8, 0x544F)                               # AEPutParamPtr(reply, ...) ; drop its result
    a.label("CRd"); a.pc16(0x6000, "Mdone")
    # ---------------- 'nams'  no parameters -> per visible pane of the front view editor, in VA's record order:
    # identifier (TEXT), class-A5, hEncl, vEncl, width, height, selected (0/1), text (TEXT: a control's title through
    # its own GetTitle, A5-23678; a text pane's through GetTextHandle, A5-36536; "" for anything else). What a client
    # without RAM access needs before move/size/text/selc by name. Name and text are copied to a stack buffer first:
    # AEPutPtr may allocate and move the record's block. Not the editor (class A5-31644) in front: -1708.
    a.label("NM")
    a.w(0x4E56, 0xFEF8, 0x48E7, 0x1F38)                               # link a6,#-$108: buffer -$108, list -8
    create_list(a, "NMdone")
    a.w(0x363C, 0xF954, 0x202D, 0xADB6); a.pc16(0x6700, "NMput")     # d3 = -1708 ; gGopher
    a.w(0x2040, 0x2050, 0x220D, 0x0481); a.l(31644)
    a.w(0xB290); a.pc16(0x6600, "NMput")                             # VA's editor?
    a.w(0x2028, 0x00A8); a.pc16(0x6700, "NMput")                     # record list
    a.w(0x2040, 0x2050, 0x2A28, 0x000C, 0x2868, 0x0016, 0x7800)      # d5 = n ; a4 = items ; d4 = 0
    a.label("NMl"); a.w(0xB885); a.pc16(0x6C00, "NMok")
    a.w(0x2054, 0x2004, 0xE588, 0x2030, 0x0800); a.pc16(0x6700, "NMn")   # d0 = record handle
    a.w(0x2440, 0x2052, 0x2028, 0x0014); a.pc16(0x6700, "NMn")       # a2 = record ; d0 = pane handle
    a.w(0x2640, 0x2253, 0x4A29, 0x001C); a.pc16(0x6700, "NMn")       # a3 = pane ; visible?
    a.w(0x2052); a.pc16(0x6100, "ident"); a.pc16(0x6100, "nmcpy"); a.pc16(0x6100, "nmtxt")   # its identifier
    for wds in ((0x2053, 0x2010, 0x908D), (0x2053, 0x2028, 0x002C), (0x2053, 0x2028, 0x0030),
                (0x2053, 0x3028, 0x0028, 0x48C0), (0x2053, 0x3028, 0x002A, 0x48C0),
                (0x2052, 0x7000, 0x1028, 0x004C)):
        a.w(*wds); a.pc16(0x6100, "putl")                            # class, h, v, width, height, selected
    a.w(0x422E, 0xFEF8)                                              # text: "" unless the pane has one
    a.w(0x2053, 0x2050, 0x220D, 0x0481, 0x0000, 0x5C6E)              # a0 = its class ; d1 = CControl
    a.w(0x240D, 0x0482, 0x0000, 0x8E64, 0x7C0B)                      # d2 = CAbstractText ; 12 levels
    a.label("NMc"); a.w(0xB1C1); a.bs(0x67, "NMctl")
    a.w(0xB1C2); a.bs(0x67, "NMte")
    a.w(0x3010); a.bs(0x6A, "NMpos")
    a.w(0x2068, 0x0002); a.bra("NMnx")
    a.label("NMpos"); a.w(0x48C0, 0x5280, 0xE780, 0x2070, 0x0802)
    a.label("NMnx"); a.w(0x2008); a.bs(0x67, "NMput2")
    a.pc16(0x51CE, "NMc"); a.bra("NMput2")
    a.label("NMctl"); a.w(0x486E, 0xFEF8, 0x2F0B)
    a.label("NMjc"); a.w(0x4EB9, 0x0000, 0x0000)   # jsr abs.l: operand = A5-23678 (GetTitle's selector), set by the cave
    a.w(0x508F); a.bra("NMput2")
    a.label("NMte"); a.w(0x2F0B)
    a.label("NMjt"); a.w(0x4EB9, 0x0000, 0x0000)   # jsr abs.l: operand = A5-36536 (GetTextHandle's selector), by the cave
    a.w(0x588F, 0x2040, 0x2008); a.bs(0x67, "NMput2")                # a0 = the text handle
    a.w(0xA025, 0x2200, 0x0C81); a.l(255); a.bs(0x63, "NMsz")        # _GetHandleSize ; at most 255
    a.w(0x223C); a.l(255)
    a.label("NMsz"); a.w(0x1D41, 0xFEF8, 0x2050, 0x43EE, 0xFEF9, 0x2001, 0xA02E)   # length ; BlockMove the text
    a.label("NMput2"); a.pc16(0x6100, "nmtxt")
    a.label("NMn"); a.w(0x5284); a.bra("NMl")
    a.label("NMok"); a.w(0x7600)
    a.label("NMput"); finish(a, "NM")
    # nmcpy(a0 = Pstring) -> the stack buffer -$108(a6) ; nmtxt: the buffer as TEXT into the list at -8(a6)
    # ---------------- ident(a0 = an editor record) -> a0 = the pane's identifier (Pstring); nothing else changes
    # The record's +$1C is VA's copy, written when the pane is made. Identifier 331 (and the inspector) rename the
    # pane in its info block instead: VA keeps a table (A5-44198 -> object, +$14 -> handle) of 12-byte entries
    # {id, pane handle, info handle}, and the info block holds the class name at +$00 and the identifier at +$20.
    # That is the name VA generates code with, so it is the name the bridge answers to. +$1C when the pane is not in
    # the table or its identifier is empty (measured on mbp2013, 2026-12-11).
    a.label("ident")
    a.w(0x48E7, 0xE040)                                              # movem.l d0-d2/a1,-(sp)
    a.w(0x2228, 0x0014, 0x43E8, 0x001C)                              # d1 = pane handle ; a1 = +$1C (default)
    a.w(0x200D, 0x0480); a.l(44198)                                  # d0 = A5-44198
    a.w(0x2040, 0x2010); a.pc16(0x6700, "idd")                       # the table's owner
    a.w(0x2040, 0x2050, 0x2028, 0x0014); a.pc16(0x6700, "idd")       # +$14: the table's handle
    a.w(0x2040, 0xA025, 0x4A80); a.pc16(0x6F00, "idd")               # _GetHandleSize
    a.w(0x2050)                                                      # a0 = the entries
    a.label("idl"); a.w(0x0C80); a.l(12); a.pc16(0x6D00, "idd")      # fewer than 12 bytes left: not there
    a.w(0xB2A8, 0x0004); a.pc16(0x6700, "idf")                       # this pane?
    a.w(0x41E8, 0x000C, 0x0480); a.l(12); a.bra("idl")
    a.label("idf"); a.w(0x2028, 0x0008); a.pc16(0x6700, "idd")       # its info handle
    a.w(0x2040, 0x2010); a.pc16(0x6700, "idd")
    a.w(0x2040, 0x4A28, 0x0020); a.pc16(0x6700, "idd")               # an empty identifier: keep +$1C
    a.w(0x43E8, 0x0020)                                              # a1 = info +$20
    a.label("idd"); a.w(0x2049, 0x4CDF, 0x0207, 0x4E75)               # a0 = a1 ; movem.l (sp)+,d0-d2/a1
    a.label("nmcpy"); a.w(0x43EE, 0xFEF8, 0x7000, 0x1010, 0x5240, 0xA02E, 0x4E75)
    a.label("nmtxt")
    a.w(0x4267, 0x486E, 0xFFF8, 0x42A7, 0x2F3C); a.l(L("TEXT"))
    a.w(0x486E, 0xFEF9, 0x7000, 0x102E, 0xFEF8, 0x2F00, 0x303C, 0x0A08, PACK8, 0x548F, 0x4E75)
    # ---------------- 'save'  '----' WindowPtr of any window of the document -> the document's virtual DoSave()
    a.label("SV")
    a.w(0x4E56, 0xFFE0, 0x48E7, 0x1F38)
    a.w(0x43EE, 0xFFF4, 0x203C); a.l(L("----")); a.pc16(0x6100, "getl"); a.w(0x3600); a.pc16(0x6600, "SVd")
    a.w(0x363C, 0xF940, 0x2478, 0x09D6)                   # d3 = -1728 ; a2 = WindowList
    a.label("SVl"); a.w(0x200A); a.pc16(0x6700, "SVd")
    a.w(0xB5EE, 0xFFF4); a.bs(0x67, "SVf")
    a.w(0x246A, 0x0090); a.bra("SVl")
    a.label("SVf")
    a.w(0x302A, 0x006C, 0x0C40, 0x0008); a.pc16(0x6D00, "SVd")       # windowKind >= 8
    a.w(0x202A, 0x0098); a.pc16(0x6700, "SVd")                       # refCon = window object handle
    a.w(0x2640, 0x2013); a.pc16(0x6700, "SVd")
    a.w(0x2040, 0xB5E8, 0x0010); a.pc16(0x6600, "SVd")               # object's macPort == this window
    a.w(0x7807, 0x240D, 0x0482); a.l(DOC_CLASS)                      # d4 = 7 levels ; d2 = A5 - doc class offset
    a.label("SVw"); a.w(0x2053, 0xB490); a.bs(0x67, "SVdoc")         # class pointer == VA's document class?
    a.w(0x2028, 0x000C); a.pc16(0x6700, "SVd")                       # itsSupervisor
    a.w(0x2640); a.pc16(0x51CC, "SVw"); a.bra("SVd")
    a.label("SVdoc"); a.w(0x4AA8, 0x0024); a.bs(0x66, "SVgo")         # itsFile: none -> fnfErr, never the Save As dialog
    a.w(0x363C, 0xFFD5); a.bra("SVd")
    a.label("SVgo"); a.w(0x2F0B)
    a.label("SVjsr"); a.w(0x4EB9, 0x0000, 0x0000)   # jsr abs.l: operand = A5-$59E6 (DoSave's selector), set by the cave
    a.w(0x588F, 0x7600, 0x4A00); a.bs(0x66, "SVd")
    a.w(0x363C, 0xD8F0)                                              # FALSE -> errAEEventFailed
    a.label("SVd")
    a.w(0x3D43, 0x0014, 0x4CDF, 0x1CF8, 0x4E5E, 0x205F, 0x4FEF, 0x000C, 0x4ED0)
    # ---------------- byname(a1 = identifier Pstring, d6 = WindowPtr or 0) -> d0 = pane handle or 0. VA's identifier
    # ("Stat9") is the key that holds: the TCL id is copied by Duplicate and renumbered by load order on reopen (both
    # measured 2026-12-11). Searches the records of the front editor (gGopher, +$A8), visible panes only; d6 checks
    # the pane is in that window (CView macPort, +$10).
    a.label("byname")
    a.w(0x48E7, 0x7F78, 0x2E09, 0x7600, 0x202D, 0xADB6); a.bs(0x67, "bnr")
    a.w(0x2040, 0x2050, 0x2028, 0x00A8); a.bs(0x67, "bnr")
    a.w(0x2040, 0x2050, 0x2A28, 0x000C, 0x2868, 0x0016, 0x7800)
    a.label("bnl"); a.w(0xB885); a.bs(0x6C, "bnr")
    a.w(0x2054, 0x2004, 0xE588, 0x2230, 0x0800); a.bs(0x67, "bnn")
    a.w(0x2041, 0x2050, 0x2268, 0x0014, 0x2409, 0x2251, 0x4A29, 0x001C); a.bs(0x67, "bnn")   # a0 record, d2 pane, visible?
    a.w(0x4A86); a.bs(0x67, "bnc"); a.w(0xBCA9, 0x0010); a.bs(0x66, "bnn")
    a.label("bnc"); a.w(0x7000, 0x2247, 0x1011); a.pc16(0x6100, "ident"); a.w(0x2448)   # a2 = its identifier
    a.label("bnq"); a.w(0xB509); a.pc16(0x56C8, "bnq"); a.bs(0x66, "bnn")
    a.w(0x2602); a.bs(0x60, "bnr")
    a.label("bnn"); a.w(0x5284); a.bra("bnl")
    a.label("bnr"); a.w(0x2003, 0x4CDF, 0x1EFE, 0x4E75)
    # ---------------- getl(d0 = keyword, a1 = dest) -> d0 = OSErr
    a.label("getl")
    a.w(0x4267, 0x2F2E, 0x0010, 0x2F00, 0x2F3C); a.l(L("long"))
    a.w(0x486E, 0xFFFC, 0x2F09, 0x4878, 0x0004, 0x486E, 0xFFF8, 0x303C, 0x0E11, PACK8, 0x301F, 0x4E75)
    # ---------------- find(d0 = view handle, d4 = depth; id at -16(a6)) -> d0 = pane handle or 0
    a.label("find")
    a.w(0x48E7, 0x0718, 0x2640, 0x0C84, 0x0000, 0x000C); a.pc16(0x6E00, "fzero")
    a.w(0x2053, 0x2028, 0x0020, 0xB0AE, 0xFFF0); a.bs(0x66, "fkids")
    a.w(0x4A84); a.bs(0x67, "fkids")
    a.w(0x200B); a.bra("fret")
    a.label("fkids")
    a.w(0x2053, 0x2028, 0x0018); a.pc16(0x6700, "fzero")
    a.w(0x2840, 0x2014); a.pc16(0x6700, "fzero")
    a.w(0x2040, 0x2A28, 0x000C, 0x7C00)
    a.label("fl"); a.w(0xBC85); a.pc16(0x6C00, "fzero")
    a.w(0x2054, 0x2068, 0x0016, 0x2050, 0x2006, 0xE588, 0x2030, 0x0800); a.bs(0x67, "fnext")
    a.w(0x5284); a.pc16(0x6100, "find"); a.w(0x5384, 0x4A80); a.pc16(0x6600, "fret")
    a.label("fnext"); a.w(0x5286); a.bra("fl")
    a.label("fzero"); a.w(0x7000)
    a.label("fret"); a.w(0x4CDF, 0x18E0, 0x4E75)
    # ---------------- putl
    a.label("putl")
    a.w(0x2F00, 0x204F, 0x4267, 0x486E, 0xFFF8, 0x42A7, 0x2F3C); a.l(L("long"))
    a.w(0x2F08, 0x4878, 0x0004, 0x303C, 0x0A08, PACK8, 0x548F, 0x588F, 0x4E75)
    return a

A = build(); H = A.done(); offW, offP, offM, offJ, offS = A.lab["W"], A.lab["P"], A.lab["M"], A.lab["Mjsr"], A.lab["Sjsr"]
offSV, offSVj, offC = A.lab["SV"], A.lab["SVjsr"], A.lab["Cjsr"]
offT, offTc, offTt = A.lab["T"], A.lab["Tjc"], A.lab["Tjt"]
offCM, offCMj, offSL = A.lab["CM"], A.lab["CMjsr"], A.lab["SL"]
offCR, offCRj = A.lab["CR"], A.lab["CRjsr"]
offNM, offNMc, offNMt = A.lab["NM"], A.lab["NMjc"], A.lab["NMjt"]
def cave():
    a = Asm()
    a.w(0x2F0A, 0x203C); a.l(len(H)); a.w(0xA11E, 0x2448, 0x200A); a.pc16(0x6700, "skip")
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offJ + 2)        # lea H(pc),a0 ; adda.w #operand,a0
    a.w(0x200D, 0x0480, 0x0000, 0x4CE4, 0x2080)       # move.l a5,d0 ; subi.l #$4CE4,d0 ; move.l d0,(a0)
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offS + 2)
    a.w(0x200D, 0x0480, 0x0000, 0x4CE2, 0x2080)       # ChangeSize's selector A5-$4CE2
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offSVj + 2)
    a.w(0x200D, 0x0480, 0x0000, 0x59E6, 0x2080)       # DoSave's selector A5-$59E6
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offC + 2)
    a.w(0x200D, 0x0480, 0x0000, 0x5A88, 0x2080)       # SetChanged's selector A5-$5A88
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offTc + 2)
    a.w(0x200D, 0x0480, 0x0000, 0x5C80, 0x2080)       # SetTitle's selector A5-23680
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offTt + 2)
    a.w(0x200D, 0x0480, 0x0000, 0x8EBE, 0x2080)       # SetTextString's selector A5-36542
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offCMj + 2)
    a.w(0x200D, 0x0480, 0x0000, 0x42F4, 0x2080)       # DoCommand's selector A5-17140
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offCRj + 2)
    a.w(0x200D, 0x0480, 0x0000, 0x4708, 0x2080)       # DoClick's selector A5-18184
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offNMc + 2)
    a.w(0x200D, 0x0480, 0x0000, 0x5C7E, 0x2080)       # GetTitle's selector A5-23678
    a.pc16(0x41FA, "H"); a.w(0xD0FC, offNMt + 2)
    a.w(0x200D, 0x0480, 0x0000, 0x8EB8, 0x2080)       # GetTextHandle's selector A5-36536
    a.pc16(0x41FA, "H"); a.w(0x224A, 0x203C); a.l(len(H)); a.w(0xA02E)
    for cls, eid, off, rc in (("ABrg", "wins", offW, 0), ("ABrg", "pans", offP, 0), ("ABrg", "move", offM, 0), ("ABrg", "size", offM, 1), ("ABrg", "save", offSV, 0), ("ABrg", "text", offT, 0), ("ABrg", "cmnd", offCM, 0), ("ABrg", "selc", offSL, 0), ("ABrg", "crea", offCR, 0), ("ABrg", "nams", offNM, 0)):
        a.w(0x4267, 0x2F3C); a.l(L(cls)); a.w(0x2F3C); a.l(L(eid))
        a.w(0x486A, off)                 # pea off(a2)
        a.w(0x4878, rc)                  # pea rc.w = refcon (move 0, size 1)
        a.w(0x4227, 0x303C, 0x091F, PACK8, 0x548F)
    a.label("skip"); a.w(0x245F, 0x2F17, 0x2F7C); a.l(L("****")); a.w(0x0004, 0x4E75)
    a.label("H"); return a.done()
C = cave(); blob = C + H
rsrc = macbinary.decode(open(sys.argv[1], "rb").read())["rsrc"]
seg = dict(aete.extract(rsrc, b"CODE"))[22]; cave_at = len(seg) - 4; assert cave_at % 2 == 0
disp = cave_at - (0x5442 + 2)
edits = [{"code": 22, "append": blob.hex()},
         {"code": 22, "offset": "0x5442", "old": "2f3c 2a2a 2a2a", "new": "4eba %04x 4e71" % disp}]
json.dump(edits, open(os.path.join(HERE, "patch.json"), "w"))
print("cave $%x: %d bytes, handlers %d (wins +%d, pans +%d, move +%d)" % (cave_at, len(blob), len(H), offW, offP, offM))
if "-d" in sys.argv:
    for x in M.Disasm(blob, cave_at).range(cave_at, cave_at + len(blob)): print("%6x  %s" % (x.addr, x.text))
