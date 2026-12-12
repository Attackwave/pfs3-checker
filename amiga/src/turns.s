; turns -- two files read in turns, 4 KB of the one, 4 KB of the other,
; until both have ended: what a filesystem does when two readers share
; it. A hunk executable.
;
;   turns FILE1 FILE2    (returns 20 when a file does not open or a read
;                         fails)
            INCLUDE "structs.i"

CHUNK       EQU     4096

            SECTION code,CODE
start:
            ; the two names out of the argument line, each ended by a 0
            LEA     names,A1
            MOVE.L  A1,A3           ; A3 = the first name
            MOVEQ   #0,D4           ; D4 = names ended
.copy:
            SUBQ.L  #1,D0
            BMI.S   .args_end
            MOVE.B  (A0)+,D1
            CMPI.B  #' ',D1
            BLS.S   .blank
            MOVE.B  D1,(A1)+
            CMPA.L  #names+NAMES_MAX-2,A1
            BLO.S   .copy
            BRA.S   .args_end
.blank:
            CMPA.L  A3,A1           ; (blanks in front of a name)
            BEQ.S   .copy
            CLR.B   (A1)+
            ADDQ.L  #1,D4
            CMPI.L  #2,D4
            BHS.S   .args_end
            MOVE.L  A1,A4           ; A4 = the second name
            MOVE.L  A1,A3
            BRA.S   .copy
.args_end:
            CLR.B   (A1)
            MOVEQ   #20,D7          ; D7 = the return code
            CMPI.L  #1,D4
            BLO.S   .out            ; no second name
            MOVEA.L $4.W,A6
            LEA     dosname(PC),A1
            MOVEQ   #0,D0
            JSR     _LVOOpenLibrary(A6)
            TST.L   D0
            BEQ.S   .out
            MOVE.L  D0,A6
            MOVE.L  #names,D1
            MOVE.L  #MODE_OLDFILE,D2
            JSR     _LVOOpen(A6)
            MOVE.L  D0,D5           ; D5 = the first file
            BEQ.S   .lib
            MOVE.L  A4,D1
            MOVE.L  #MODE_OLDFILE,D2
            JSR     _LVOOpen(A6)
            MOVE.L  D0,D6           ; D6 = the second
            BEQ.S   .close1
            MOVEQ   #3,D4           ; D4 = bit 0, 1: the file has not ended
.turn:
            BTST    #0,D4
            BEQ.S   .second
            MOVE.L  D5,D1
            BSR.S   .read
            BMI.S   .close2
            BNE.S   .second
            BCLR    #0,D4
.second:
            BTST    #1,D4
            BEQ.S   .both
            MOVE.L  D6,D1
            BSR.S   .read
            BMI.S   .close2
            BNE.S   .both
            BCLR    #1,D4
.both:
            TST.B   D4
            BNE.S   .turn
            MOVEQ   #0,D7
.close2:
            MOVE.L  D6,D1
            JSR     _LVOClose(A6)
.close1:
            MOVE.L  D5,D1
            JSR     _LVOClose(A6)
.lib:
            MOVE.L  A6,A1
            MOVEA.L $4.W,A6
            JSR     _LVOCloseLibrary(A6)
.out:
            MOVE.L  D7,D0
            RTS
; D1 = a file -> D0 = bytes read (flags set: 0 its end, minus an error)
.read:
            MOVE.L  #buf,D2
            MOVE.L  #CHUNK,D3
            JSR     _LVORead(A6)
            TST.L   D0
            RTS

NAMES_MAX   EQU     256
dosname:    DC.B    'dos.library',0
            EVEN

            SECTION bss,BSS
names:      DS.B    NAMES_MAX
buf:        DS.B    CHUNK
