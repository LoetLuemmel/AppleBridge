* svc.prg - the order service on Microsoft's FoxPro 2.5 Foundation sample (1992 schema).
* Called by the service gateway through Do Script (misc/dosc):
*     DO "MeinMac:Service:foxpro:svc<ver>.prg" WITH "<op>", "<job>"
* reads   work:<job>.req   key=value lines (item=PNO,QTY may repeat)
* writes  work:<job>.out   sections: "@name", a header "field:type[decimals]" (TAB-separated), rows,
*                          and as the LAST line "#OK" or "#ERR <kind> <text>". Written as <job>.tmp and
*                          renamed at the end, so a file named .out is complete.
* The tables are a copy of Goodies:Fndation:DBFS in MeinMac:Service:foxpro:DBFS: (op "reset" restores it).
* The booking rules of "order" are ours, written for this demonstration in the sample's schema; the sample
* itself carries only screens.
*
* Rules learned on dev2019 (2026-12-16): no RETURN TO MASTER from an error handler inside a program started
* by Do Script - it froze the guest; the handler records the error and RETURNs, the program checks gerr.
* The handler stays on to the very end: an error with no handler is a modal dialog, and FoxPro then
* refuses every Apple Event until someone clicks it away (RENAME onto an existing .out did that).
* FoxPro runs a cached .fxp after its .prg changed: the gateway gives every version its own file name.
* A function of our own needs a name whose first four letters are no built-in function's: FoxPro
* reads "getp(" as GETPAD() (FOX10/1229). Hence xparam().
PARAMETERS op, job
SET TALK OFF
SET SAFETY OFF
SET EXCLUSIVE OFF
SET DELETED ON
SET EXACT OFF
PRIVATE base, gerr, gmsg, gkind, hout, nrq, nitm, tmpf, outf
base = "MeinMac:Service:foxpro:"
gerr = 0
gmsg = ""
gkind = ""
nrq = 0
nitm = 0
DIMENSION rqk[1], rqv[1], itm[1, 2]
tmpf = base + "work:" + job + ".tmp"
outf = base + "work:" + job + ".out"
CLOSE DATABASES
hout = FCREATE(tmpf)
ON ERROR DO svcerr WITH ERROR(), MESSAGE(), LINENO(), MESSAGE(1)
DO readreq WITH base + "work:" + job + ".req"
IF op <> "reset"
  DO opentabs
ENDIF
IF gerr = 0
  DO CASE
  CASE op = "customers"
    DO qcusts
  CASE op = "customer"
    DO qcust
  CASE op = "parts"
    DO qparts
  CASE op = "invoice"
    DO qinv WITH VAL(xparam("ino"))
  CASE op = "sales"
    DO qsales
  CASE op = "order"
    DO border
  CASE op = "reset"
    DO dreset
  OTHERWISE
    DO fail WITH "INVALID", "unknown operation " + op
  ENDCASE
ENDIF
DO CASE
CASE NOT EMPTY(gkind)
  =FWRITE(hout, "#ERR " + gkind + " " + gmsg + CHR(13))
CASE gerr > 0
  =FWRITE(hout, "#ERR FOX" + LTRIM(STR(gerr)) + " " + gmsg + CHR(13))
OTHERWISE
  =FWRITE(hout, "#OK" + CHR(13))
ENDCASE
=FCLOSE(hout)
CLOSE DATABASES
IF FILE(outf)
  DELETE FILE (outf)
ENDIF
RENAME (tmpf) TO (outf)
ON ERROR
RETURN

PROCEDURE svcerr
PARAMETERS nerr, msg, nline, src
IF gerr = 0
  gerr = nerr
  gmsg = msg + " (line " + LTRIM(STR(nline)) + ": " + ALLTRIM(LEFT(src, 80)) + ")"
ENDIF
RETURN

PROCEDURE fail
PARAMETERS kind, msg
IF EMPTY(gkind)
  gkind = kind
  gmsg = msg
ENDIF
RETURN

* --- the request --------------------------------------------------------------------------------
PROCEDURE readreq
PARAMETERS fn
PRIVATE h, ln, p, k
h = FOPEN(fn)
IF h < 0
  DO fail WITH "INVALID", "no request file"
  RETURN
ENDIF
DO WHILE NOT FEOF(h)
  ln = FGETS(h)
  p = AT("=", ln)
  IF p > 1
    k = LOWER(LEFT(ln, p - 1))
    IF k == "item"
      nitm = nitm + 1
      DIMENSION itm[nitm, 2]
      itm[nitm, 1] = PADR(UPPER(LEFT(SUBSTR(ln, p + 1), AT(",", SUBSTR(ln, p + 1)) - 1)), 5)
      itm[nitm, 2] = VAL(SUBSTR(ln, p + 1 + AT(",", SUBSTR(ln, p + 1))))
    ELSE
      nrq = nrq + 1
      DIMENSION rqk[nrq], rqv[nrq]
      rqk[nrq] = k
      rqv[nrq] = SUBSTR(ln, p + 1)
    ENDIF
  ENDIF
ENDDO
=FCLOSE(h)
RETURN

FUNCTION xparam
PARAMETERS k
PRIVATE i
FOR i = 1 TO nrq
  IF rqk[i] == k
    RETURN rqv[i]
  ENDIF
ENDFOR
RETURN ""

PROCEDURE opentabs
SELECT 0
USE (base + "DBFS:Customer.dbf") SHARED ALIAS customer
SELECT 0
USE (base + "DBFS:Invoices.dbf") SHARED ALIAS invoices
SELECT 0
USE (base + "DBFS:Detail.dbf") SHARED ALIAS detail
SELECT 0
USE (base + "DBFS:Parts.dbf") SHARED ALIAS parts
SELECT 0
USE (base + "DBFS:Salesman.dbf") SHARED ALIAS salesman
SELECT 0
USE (base + "DBFS:Offices.dbf") SHARED ALIAS offices
RETURN

* --- the output: the current work area as one section --------------------------------------------
PROCEDURE dump
PARAMETERS sect, lim
PRIVATE nf, i, ln, v, cnt
=FWRITE(hout, "@" + sect + CHR(13))
nf = AFIELDS(fld)
ln = ""
FOR i = 1 TO nf
  ln = ln + IIF(i > 1, CHR(9), "") + LOWER(fld[i, 1]) + ":" + fld[i, 2] + ;
       IIF(fld[i, 2] = "N", LTRIM(STR(fld[i, 4])), "")
ENDFOR
=FWRITE(hout, ln + CHR(13))
cnt = 0
SCAN WHILE lim = 0 OR cnt < lim
  ln = ""
  FOR i = 1 TO nf
    v = EVALUATE(fld[i, 1])
    DO CASE
    CASE fld[i, 2] $ "CM"
      v = ALLTRIM(CHRTRAN(LEFT(v, 250), CHR(9) + CHR(13) + CHR(10), "   "))
    CASE fld[i, 2] $ "NF"
      v = LTRIM(STR(v, 20, fld[i, 4]))
    CASE fld[i, 2] = "D"
      v = DTOS(v)
    CASE fld[i, 2] = "L"
      v = IIF(v, "T", "F")
    OTHERWISE
      v = ""
    ENDCASE
    ln = ln + IIF(i > 1, CHR(9), "") + v
  ENDFOR
  =FWRITE(hout, ln + CHR(13))
  cnt = cnt + 1
ENDSCAN
RETURN

* --- the queries ----------------------------------------------------------------------------------
PROCEDURE qcusts
PRIVATE cname, ccity, cstate
cname = UPPER(ALLTRIM(xparam("name")))
ccity = UPPER(ALLTRIM(xparam("city")))
cstate = UPPER(ALLTRIM(xparam("state")))
SELECT cno, company, contact, city, state, zip, phone, ono, ytdpurch FROM customer ;
  WHERE (EMPTY(m.cname) OR m.cname $ UPPER(company)) AND (EMPTY(m.ccity) OR UPPER(city) = m.ccity) ;
  AND (EMPTY(m.cstate) OR state == m.cstate) ORDER BY company INTO CURSOR q NOCONSOLE
DO dump WITH "customers", VAL(xparam("limit"))
RETURN

PROCEDURE qcust
PRIVATE ccno
ccno = PADR(UPPER(ALLTRIM(xparam("cno"))), 5)
SELECT cno, company, contact, address, city, state, zip, phone, ono, ytdpurch FROM customer ;
  WHERE cno == m.ccno INTO CURSOR q NOCONSOLE
IF _TALLY = 0
  DO fail WITH "NOTFOUND", "customer " + m.ccno
  RETURN
ENDIF
DO dump WITH "customer", 0
SELECT ino, idate, itotal, salesman FROM invoices WHERE cno == m.ccno ORDER BY idate DESC ;
  INTO CURSOR q2 NOCONSOLE
DO dump WITH "invoices", 0
RETURN

PROCEDURE qparts
PRIVATE cname, nlow
cname = UPPER(ALLTRIM(xparam("name")))
nlow = VAL(xparam("low_stock"))
SELECT pno, descript, onhand, onorder, price, ytdunits, ytdsales FROM parts ;
  WHERE (EMPTY(m.cname) OR m.cname $ UPPER(descript)) AND (m.nlow = 0 OR onhand < m.nlow) ;
  ORDER BY pno INTO CURSOR q NOCONSOLE
DO dump WITH "parts", VAL(xparam("limit"))
RETURN

PROCEDURE qinv
PARAMETERS nino
SELECT i.ino, i.cno, c.company, c.city, c.ono, i.idate, i.itotal, i.salesman FROM invoices i, customer c ;
  WHERE i.ino = m.nino AND c.cno == i.cno INTO CURSOR q NOCONSOLE
IF _TALLY = 0
  DO fail WITH "NOTFOUND", "invoice " + LTRIM(STR(m.nino))
  RETURN
ENDIF
DO dump WITH "invoice", 0
SELECT d.line, d.pno, p.descript, d.qty, d.price, d.ltotal, p.onhand FROM detail d, parts p ;
  WHERE d.ino = m.nino AND p.pno == d.pno ORDER BY d.line INTO CURSOR q2 NOCONSOLE
DO dump WITH "lines", 0
RETURN

PROCEDURE qsales
SELECT s.salesman, s.name, s.ono, s.ytdsales, COUNT(i.ino) AS ninv, SUM(i.itotal) AS invtotal ;
  FROM salesman s, invoices i WHERE i.salesman == s.salesman GROUP BY s.salesman ;
  ORDER BY 6 DESC INTO CURSOR q NOCONSOLE
DO dump WITH "salesmen", 0
SELECT ono, city, state, zmin, zmax, ytdsales FROM offices ORDER BY ono INTO CURSOR q2 NOCONSOLE
DO dump WITH "offices", 0
RETURN

* --- booking an order -----------------------------------------------------------------------------
PROCEDURE border
PRIVATE ccno, csm, cono, i, k, need, nino, ntot, nlt, nprice, cpno, nqty, dlast
ccno = PADR(UPPER(ALLTRIM(xparam("cno"))), 5)
csm = PADR(ALLTRIM(xparam("salesman")), 3)
IF nitm = 0
  DO fail WITH "INVALID", "an order has at least one item"
  RETURN
ENDIF
SELECT customer
LOCATE FOR cno == m.ccno
IF NOT FOUND()
  DO fail WITH "NOTFOUND", "customer " + m.ccno
  RETURN
ENDIF
cono = customer.ono
* every item first: the part exists and the stock covers the whole order (an item may repeat)
FOR i = 1 TO nitm
  cpno = itm[i, 1]
  IF itm[i, 2] < 1
    DO fail WITH "INVALID", "quantity of " + m.cpno + " is below 1"
    RETURN
  ENDIF
  SELECT parts
  LOCATE FOR pno == m.cpno
  IF NOT FOUND()
    DO fail WITH "NOTFOUND", "part " + m.cpno
    RETURN
  ENDIF
  need = 0
  FOR k = 1 TO nitm
    IF itm[k, 1] == m.cpno
      need = need + itm[k, 2]
    ENDIF
  ENDFOR
  IF parts.onhand < need
    DO fail WITH "STOCK", m.cpno + " on hand " + LTRIM(STR(parts.onhand)) + ", ordered " + LTRIM(STR(need))
    RETURN
  ENDIF
ENDFOR
* the salesman: as given, else the one of the customer's latest invoice, else the first of the office
IF NOT EMPTY(m.csm)
  SELECT salesman
  LOCATE FOR salesman == m.csm
  IF NOT FOUND()
    DO fail WITH "NOTFOUND", "salesman " + m.csm
    RETURN
  ENDIF
ELSE
  dlast = {}
  SELECT invoices
  SCAN FOR cno == m.ccno
    IF EMPTY(m.dlast) OR idate >= m.dlast
      dlast = idate
      csm = invoices.salesman
    ENDIF
  ENDSCAN
  IF EMPTY(m.csm)
    SELECT salesman
    LOCATE FOR ono == m.cono
    IF FOUND()
      csm = salesman.salesman
    ENDIF
  ENDIF
ENDIF
IF gerr > 0
  RETURN
ENDIF
IF NOT (FLOCK("invoices") AND FLOCK("detail") AND FLOCK("parts") AND FLOCK("customer") ;
        AND FLOCK("salesman") AND FLOCK("offices"))
  UNLOCK ALL
  DO fail WITH "BUSY", "the tables are locked by another user"
  RETURN
ENDIF
SELECT invoices
CALCULATE MAX(ino) TO nino
nino = nino + 1
ntot = 0
FOR i = 1 TO nitm
  cpno = itm[i, 1]
  nqty = itm[i, 2]
  SELECT parts
  LOCATE FOR pno == m.cpno
  nprice = parts.price
  nlt = ROUND(m.nqty * m.nprice, 2)
  ntot = m.ntot + m.nlt
  REPLACE onhand WITH onhand - m.nqty, ytdunits WITH ytdunits + m.nqty, ytdsales WITH ytdsales + m.nlt
  SELECT detail
  APPEND BLANK
  REPLACE ino WITH m.nino, line WITH m.i, qty WITH m.nqty, pno WITH m.cpno, price WITH m.nprice, ;
          ltotal WITH m.nlt
ENDFOR
SELECT invoices
APPEND BLANK
REPLACE ino WITH m.nino, cno WITH m.ccno, idate WITH DATE(), itotal WITH m.ntot, salesman WITH m.csm
SELECT customer
LOCATE FOR cno == m.ccno
REPLACE ytdpurch WITH ytdpurch + m.ntot
SELECT salesman
LOCATE FOR salesman == m.csm
IF FOUND()
  REPLACE ytdsales WITH ytdsales + m.ntot
ENDIF
SELECT offices
LOCATE FOR ono == m.cono
IF FOUND()
  REPLACE ytdsales WITH ytdsales + m.ntot
ENDIF
FLUSH
UNLOCK ALL
DO qinv WITH m.nino
RETURN

* --- back to the sample's data --------------------------------------------------------------------
PROCEDURE dreset
PRIVATE src, i, nm
src = "MeinMac:Microsoft FoxPro:Goodies:Fndation:DBFS:"
DIMENSION fls[9]
fls[1] = "Customer.dbf"
fls[2] = "Invoices.dbf"
fls[3] = "Detail.dbf"
fls[4] = "Detail.cdx"
fls[5] = "Parts.dbf"
fls[6] = "Parts.cdx"
fls[7] = "Salesman.dbf"
fls[8] = "Salesman.fpt"
fls[9] = "Offices.dbf"
=FWRITE(hout, "@reset" + CHR(13) + "file:C" + CHR(13))
FOR i = 1 TO 9
  nm = fls[i]
  COPY FILE (src + nm) TO (base + "DBFS:" + nm)
  =FWRITE(hout, nm + CHR(13))
ENDFOR
RETURN
