* fm_merge.prg - AETEDEMO.DBF -> FileMaker merge file (first line = field names)
* German FileMaker reads ";" as the merge separator, not ","; field names unquoted
SET SAFETY OFF
SET TALK OFF
SELECT 0
USE "MeinMac:Microsoft FoxPro:AETEDEMO.DBF" ALIAS ae
h = FCREATE("MeinMac:FileMaker 3.0:AETE.mer")
=FWRITE(h, "Programm;Typ;Creator;Suite;Event;Code;Direct;Reply;Named" + CHR(13))
SCAN
  =FWRITE(h, q(ae.program) + ";" + q(ae.ptype) + ";" + q(ae.creator) + ";" + ;
    q(ae.suitename) + ";" + q(ae.event) + ";" + q(ae.code) + ";" + ;
    q(ae.direct) + ";" + q(ae.reply) + ";" + LTRIM(STR(ae.named)) + CHR(13))
ENDSCAN
=FCLOSE(h)
USE
RETURN

FUNCTION q
PARAMETERS s
RETURN '"' + STRTRAN(TRIM(s), '"', "'") + '"'
