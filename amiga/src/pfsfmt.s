; pfsfmt -- formats PDH0: with the filesystem its mount names (the PFS3
; handler from the RDB), the handler choosing the layout for the size:
; dos.library Inhibit, Format, Inhibit off. Prints "format ok" or
; "format failed". For lib/mkpfs.py, under Kickstart; Format (the
; Workbench command) needs a disk-based icon.library 3.2 does not have.
            INCLUDE "structs.i"

LVO_FORMAT  EQU     -714            ; dos.library V36
LVO_INHIBIT EQU     -726

            SECTION code,CODE
start:
            MOVE.L  4.W,A6
            LEA     dosname(PC),A1
            MOVEQ   #36,D0
            JSR     _LVOOpenLibrary(A6)
            TST.L   D0
            BEQ.S   .nodos
            MOVE.L  D0,A6
            LEA     dev(PC),A0
            MOVE.L  A0,D1
            MOVEQ   #-1,D2          ; DOSTRUE
            JSR     LVO_INHIBIT(A6)
            LEA     dev(PC),A0
            MOVE.L  A0,D1
            LEA     vol(PC),A0
            MOVE.L  A0,D2
            MOVE.L  #$50465303,D3   ; PFS\3
            JSR     LVO_FORMAT(A6)
            MOVE.L  D0,D7           ; D7 = success
            LEA     dev(PC),A0
            MOVE.L  A0,D1
            MOVEQ   #0,D2
            JSR     LVO_INHIBIT(A6)
            JSR     _LVOOutput(A6)
            MOVE.L  D0,D1
            LEA     okmsg(PC),A0
            MOVEQ   #okend-okmsg,D3
            TST.L   D7
            BNE.S   .say
            LEA     failmsg(PC),A0
            MOVEQ   #failend-failmsg,D3
.say:
            MOVE.L  A0,D2
            JSR     _LVOWrite(A6)
            MOVE.L  A6,A1
            MOVE.L  4.W,A6
            JSR     _LVOCloseLibrary(A6)
.nodos:
            MOVEQ   #0,D0
            RTS

dosname:    DC.B    'dos.library',0
dev:        DC.B    'PDH0:',0
vol:        DC.B    'PFSBig',0
okmsg:      DC.B    'format ok',10
okend:
failmsg:    DC.B    'format failed',10
failend:
            EVEN
