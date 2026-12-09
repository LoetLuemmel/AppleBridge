* AETEVIEW.PRG - browse the AppleBridge aete catalog of this Mac
* Tables: PROGS, EVENTS, CLASSES, PROPS, ELEMS, INHERITS, CODES (host/tools/aete_dbf.py)
* Built with FoxPro 2.5b via Apple Events (Do Script) only, 2026-12-09.
* The app sets up its windows and its AETE menu and RETURNS: FoxPro refuses Apple Events
* (-1708) while a program runs, so a resident event loop would shut the bridge out.
* The menu calls back into the app with DO ... IN.

SET TALK OFF
SET SAFETY OFF
SET EXACT OFF
SET DELETED ON
CLEAR ALL
CLOSE ALL

PUBLIC gc_app, gc_home
gc_app = SYS(16, 1)
gc_home = LEFT(gc_app, RAT(":", gc_app))
IF !FILE(gc_home + "PROGS.DBF")
	gc_home = "MeinMac:Microsoft FoxPro:"
ENDIF
SET DEFAULT TO (gc_home)
ON ERROR DO errlog IN (gc_app) WITH ERROR(), MESSAGE(), LINENO()

WAIT WINDOW "Opening the aete catalog ..." NOWAIT
DO opentables
WAIT CLEAR

CLEAR
MODIFY WINDOW SCREEN TITLE "AETE Viewer"
HIDE WINDOW Command

RELEASE PAD padAete OF _MSYSMENU
DEFINE PAD padAete OF _MSYSMENU PROMPT "AETE"
ON PAD padAete OF _MSYSMENU ACTIVATE POPUP popAete
DEFINE POPUP popAete MARGIN
DEFINE BAR 1 OF popAete PROMPT "Programs and their terminology"
DEFINE BAR 2 OF popAete PROMPT "Object model of the selected program"
DEFINE BAR 3 OF popAete PROMPT "Who understands ...?"
DEFINE BAR 4 OF popAete PROMPT "Shared vocabulary"
DEFINE BAR 5 OF popAete PROMPT "Script doors (Do Script)"
DEFINE BAR 6 OF popAete PROMPT "\-"
DEFINE BAR 7 OF popAete PROMPT "About the catalog"
DEFINE BAR 8 OF popAete PROMPT "\-"
DEFINE BAR 9 OF popAete PROMPT "Quit AETE Viewer"
ON SELECTION POPUP popAete DO menuhit IN (gc_app) WITH BAR()

DO showprogs
ON ERROR
RETURN


PROCEDURE opentables
	* indexes live in work files of our own, so the catalog tables stay untouched
	SELECT 0
	USE progs ALIAS progs
	INDEX ON UPPER(name) + volume TO aevprg
	SELECT 0
	USE events ALIAS events
	INDEX ON prog_id TO aevevt
	SELECT 0
	USE classes ALIAS classes
	INDEX ON prog_id TO aevcls
	SELECT 0
	USE props ALIAS props
	INDEX ON STR(prog_id, 6) + class TO aevprp
	SELECT 0
	USE elems ALIAS elems
	SELECT 0
	USE inherits ALIAS inherits
	SELECT 0
	USE codes ALIAS codes
	INDEX ON kind + code TO aevcod
	SELECT classes
	SET RELATION TO STR(prog_id, 6) + code INTO props
	SELECT progs
	SET FILTER TO kind = "aete"
	SET RELATION TO prog_id INTO events, prog_id INTO classes ADDITIVE
	GO TOP
RETURN


PROCEDURE menuhit
	PARAMETERS m.bar
	DO CASE
	CASE m.bar = 1
		DO showprogs
	CASE m.bar = 2
		DO objmodel
	CASE m.bar = 3
		DO whoknows
	CASE m.bar = 4
		DO vocab
	CASE m.bar = 5
		DO scriptdoors
	CASE m.bar = 7
		DO about
	CASE m.bar = 9
		DO cleanup
	ENDCASE
RETURN


PROCEDURE showprogs
	PRIVATE m.r, m.c, m.mr, m.mc
	* quadrants of the FoxPro screen, in its own rows and columns
	m.r = SROWS() - 2
	m.c = SCOLS() - 2
	m.mr = INT(m.r / 2)
	m.mc = INT(m.c * 0.45)
	RELEASE WINDOW wProgs, wEvents, wClasses, wProps
	DEFINE WINDOW wProgs   FROM 2, 0 TO m.mr - 1, m.mc - 1 TITLE "Programs with an aete" ;
		FONT "Geneva", 10 SYSTEM CLOSE GROW ZOOM FLOAT
	DEFINE WINDOW wEvents  FROM 2, m.mc + 1 TO m.mr - 1, m.c TITLE "Events of the selected program" ;
		FONT "Geneva", 10 SYSTEM CLOSE GROW ZOOM FLOAT
	DEFINE WINDOW wClasses FROM m.mr + 1, 0 TO m.r, m.mc - 1 TITLE "Classes" ;
		FONT "Geneva", 10 SYSTEM CLOSE GROW ZOOM FLOAT
	DEFINE WINDOW wProps   FROM m.mr + 1, m.mc + 1 TO m.r, m.c TITLE "Properties of the selected class" ;
		FONT "Geneva", 10 SYSTEM CLOSE GROW ZOOM FLOAT
	SELECT props
	BROWSE FIELDS prop :H="Property" :25, code :H="Code", type :H="Type", ;
		writable :H="Set?" NOWAIT NOMODIFY NOAPPEND NODELETE NOMENU WINDOW wProps
	SELECT classes
	BROWSE FIELDS class :H="Class" :25, code :H="Code", props :H="Props", ;
		elements :H="Elems" NOWAIT NOMODIFY NOAPPEND NODELETE NOMENU WINDOW wClasses
	SELECT events
	BROWSE FIELDS event :H="Event" :25, code :H="Code", suite :H="Suite", ;
		direct :H="Direct", reply :H="Reply" NOWAIT NOMODIFY NOAPPEND NODELETE NOMENU WINDOW wEvents
	SELECT progs
	BROWSE FIELDS name :H="Program" :28, creator :H="Crea", events :H="Ev", ;
		classes :H="Cl", volume :H="Volume" :10 NOWAIT NOMODIFY NOAPPEND NODELETE NOMENU WINDOW wProgs
RETURN


PROCEDURE objmodel
	* containment (ELEMS) and inheritance (INHERITS) of the program selected in wProgs
	PRIVATE m.pid, m.pname
	SELECT progs
	m.pid = progs.prog_id
	m.pname = TRIM(progs.name)
	SELECT cname(e.class) AS classname, e.class AS code, "contains     " AS relation, ;
		cname(e.element) AS othername, e.element AS other, e.forms AS keyforms ;
		FROM elems e WHERE e.prog_id = m.pid ;
		UNION ;
		SELECT cname(i.class), i.class, "inherits from", cname(i.parent), i.parent, SPACE(40) ;
		FROM inherits i WHERE i.prog_id = m.pid ;
		ORDER BY 1, 3, 4 INTO CURSOR omodel
	IF _TALLY = 0
		SELECT progs
		WAIT WINDOW m.pname + ": no containment or inheritance declared" NOWAIT
		RETURN
	ENDIF
	DEFINE WINDOW wModel FROM 6, 8 TO 36, 118 ;
		TITLE "Object model of " + m.pname + " (" + LTRIM(STR(_TALLY)) + " relations)" ;
		FONT "Geneva", 10 SYSTEM CLOSE GROW ZOOM FLOAT
	BROWSE FIELDS classname :H="Class" :20, code :H="Code", relation :H="Relation", ;
		othername :H="Element / parent" :20, other :H="Code", keyforms :H="Reached by" :30 ;
		NOWAIT NOMODIFY NOAPPEND NODELETE NOMENU WINDOW wModel
RETURN


FUNCTION cname
	* class code -> its name in the shared vocabulary; the code itself if no program declares it
	PARAMETERS m.code
	IF SEEK("class" + m.code, "codes")
		RETURN PADR(codes.name, 30)
	ENDIF
	RETURN PADR("(" + m.code + ")", 30)


PROCEDURE whoknows
	PRIVATE m.what, m.ok, m.w
	m.what = SPACE(30)
	m.ok = 1
	DEFINE WINDOW wAsk FROM 8, 20 TO 15, 80 TITLE "Who understands ...?" ;
		FONT "Geneva", 10 SYSTEM
	ACTIVATE WINDOW wAsk
	@ 1, 2 SAY "Event code or name, e.g. core/getd or open:"
	@ 2, 2 GET m.what SIZE 1, 30
	@ 4, 2 GET m.ok PICTURE "@*HT \!OK;\?Cancel" SIZE 1.5, 10, 2
	READ MODAL
	RELEASE WINDOW wAsk
	IF m.ok <> 1 OR EMPTY(m.what)
		RETURN
	ENDIF
	m.w = LOWER(ALLTRIM(m.what))
	SELECT DISTINCT progs.name, progs.creator, events.code, events.event ;
		FROM progs, events ;
		WHERE progs.prog_id = events.prog_id ;
		AND (LOWER(TRIM(events.code)) == m.w OR LOWER(TRIM(events.event)) == m.w) ;
		ORDER BY 1 INTO CURSOR who
	IF _TALLY = 0
		WAIT WINDOW "No program understands " + m.w NOWAIT
		RETURN
	ENDIF
	DEFINE WINDOW wWho FROM 4, 10 TO 34, 100 ;
		TITLE LTRIM(STR(_TALLY)) + " entries understand " + m.w ;
		FONT "Geneva", 10 SYSTEM CLOSE GROW ZOOM FLOAT
	BROWSE FIELDS name :H="Program" :35, creator :H="Crea", code :H="Code", ;
		event :H="Event" :25 NOWAIT NOMODIFY NOAPPEND NODELETE NOMENU WINDOW wWho
RETURN


PROCEDURE vocab
	SELECT code, kind, name, IIF(standard, "Apple", "own  ") AS origin, programs ;
		FROM codes ORDER BY programs DESC INTO CURSOR vocab
	DEFINE WINDOW wVocab FROM 4, 10 TO 38, 100 ;
		TITLE "Shared vocabulary: terms by number of programs" ;
		FONT "Geneva", 10 SYSTEM CLOSE GROW ZOOM FLOAT
	BROWSE FIELDS programs :H="Programs", code :H="Code", kind :H="Kind", ;
		name :H="Name" :30, origin :H="Origin" NOWAIT NOMODIFY NOAPPEND NODELETE NOMENU WINDOW wVocab
RETURN


PROCEDURE scriptdoors
	SELECT DISTINCT progs.name, progs.creator, progs.path ;
		FROM progs, events ;
		WHERE progs.prog_id = events.prog_id AND events.code = "misc/dosc" ;
		ORDER BY 1 INTO CURSOR doors
	DEFINE WINDOW wDoors FROM 4, 10 TO 30, 110 ;
		TITLE LTRIM(STR(_TALLY)) + " files take Do Script (misc/dosc)" ;
		FONT "Geneva", 10 SYSTEM CLOSE GROW ZOOM FLOAT
	BROWSE FIELDS name :H="Program" :35, creator :H="Crea", path :H="Where" :60 ;
		NOWAIT NOMODIFY NOAPPEND NODELETE NOMENU WINDOW wDoors
RETURN


PROCEDURE about
	PRIVATE m.np, m.na, m.ne, m.nc, m.npr, m.nco
	SELECT COUNT(*) FROM progs INTO ARRAY a1
	SELECT COUNT(*) FROM progs WHERE kind = "aete" INTO ARRAY a2
	SELECT COUNT(*) FROM events INTO ARRAY a3
	SELECT COUNT(*) FROM classes INTO ARRAY a4
	SELECT COUNT(*) FROM props INTO ARRAY a5
	SELECT COUNT(*) FROM codes INTO ARRAY a6
	SELECT progs
	WAIT WINDOW "AETE Viewer - the scripting landscape of this Mac" + CHR(13) + ;
		LTRIM(STR(a1[1])) + " program files, " + LTRIM(STR(a2[1])) + " with an aete" + CHR(13) + ;
		LTRIM(STR(a3[1])) + " events, " + LTRIM(STR(a4[1])) + " classes, " + ;
		LTRIM(STR(a5[1])) + " properties, " + LTRIM(STR(a6[1])) + " distinct terms" + CHR(13) + ;
		"Collected by AppleBridge (host/tools/aete_dbf.py)"
RETURN


PROCEDURE cleanup
	RELEASE WINDOW wProgs, wEvents, wClasses, wProps, wWho, wVocab, wDoors, wModel
	RELEASE PAD padAete OF _MSYSMENU
	RELEASE POPUP popAete
	MODIFY WINDOW SCREEN TITLE "Microsoft FoxPro"
	SHOW WINDOW Command
	ON ERROR
	CLOSE ALL
	ERASE aevprg.idx
	ERASE aevevt.idx
	ERASE aevcls.idx
	ERASE aevprp.idx
	ERASE aevcod.idx
RETURN


PROCEDURE errlog
	PARAMETERS m.num, m.msg, m.line
	PRIVATE m.h
	m.h = FOPEN("aeteview.log", 2)
	IF m.h < 0
		m.h = FCREATE("aeteview.log")
	ENDIF
	=FSEEK(m.h, 0, 2)
	=FPUTS(m.h, STR(m.num) + " line " + STR(m.line) + ": " + m.msg)
	=FCLOSE(m.h)
	WAIT WINDOW "Error " + LTRIM(STR(m.num)) + " in line " + LTRIM(STR(m.line)) + ": " + m.msg NOWAIT
RETURN
