; tick -- the benchmark's clock: prints its argument and the CIA-A
; time-of-day counter, which counts the vertical blanks (50 a second on a
; PAL machine) in the hardware. A hunk executable for AmigaOS:
;
;   tick dir1            ->  "dir1 123456" on the output
;   tick dir1 result     ->  the same line, also appended to the file
;                            "result" (created when missing): for scripts
;                            whose lines cannot redirect
            INCLUDE "structs.i"

CIAA_TODHI  EQU     $BFEA01
CIAA_TODMID EQU     $BFE901
CIAA_TODLO  EQU     $BFE801

            SECTION code,CODE
start:
            MOVE.L  A0,A2           ; A2 = the argument line
            MOVE.L  D0,D2           ; D2 = its length
            ; the counter: the high byte first latches the others until
            ; the low one is read -- no carry between the reads
            MOVEQ   #0,D4
            MOVE.B  CIAA_TODHI,D4
            LSL.L   #8,D4
            MOVE.B  CIAA_TODMID,D4
            LSL.L   #8,D4
            MOVE.B  CIAA_TODLO,D4   ; D4 = blanks counted

            ; the line: the first word (without the line's end), a blank,
            ; the count in decimal, a line feed
            LEA     line,A1
.arg:
            TST.L   D2
            BEQ.S   .arg_end
            MOVE.B  (A2)+,D0
            SUBQ.L  #1,D2
            CMPI.B  #' ',D0
            BLS.S   .arg_end        ; the first blank or control ends it
            MOVE.B  D0,(A1)+
            BRA.S   .arg
.arg_end:
            ; the second word, if any: the file to append to
            LEA     fname,A3
.skip:
            TST.L   D2
            BEQ.S   .fname_end
            CMPI.B  #' ',(A2)
            BHI.S   .fname
            ADDQ.L  #1,A2
            SUBQ.L  #1,D2
            BRA.S   .skip
.fname:
            TST.L   D2
            BEQ.S   .fname_end
            MOVE.B  (A2)+,D0
            SUBQ.L  #1,D2
            CMPI.B  #' ',D0
            BLS.S   .fname_end
            MOVE.B  D0,(A3)+
            CMPA.L  #fname+FNAME_MAX-1,A3
            BLO.S   .fname
.fname_end:
            CLR.B   (A3)

            MOVE.B  #' ',(A1)+
            LEA     pow10(PC),A0
            MOVEQ   #0,D3           ; D3 = a digit was written
.place:
            MOVE.L  (A0)+,D1
            BEQ.S   .digits_done
            MOVEQ   #'0',D0
.sub:
            CMP.L   D1,D4
            BLO.S   .digit
            SUB.L   D1,D4
            ADDQ.B  #1,D0
            BRA.S   .sub
.digit:
            CMPI.B  #'0',D0
            BNE.S   .put
            TST.B   D3
            BEQ.S   .place          ; no leading zeros
.put:
            MOVE.B  D0,(A1)+
            MOVEQ   #1,D3
            BRA.S   .place
.digits_done:
            TST.B   D3
            BNE.S   .some
            MOVE.B  #'0',(A1)+      ; a count of 0
.some:
            MOVE.B  #10,(A1)+
            MOVE.L  A1,D5
            SUB.L   #line,D5        ; D5 = the line's length

            MOVEA.L $4.W,A6
            LEA     dosname(PC),A1
            MOVEQ   #0,D0
            JSR     _LVOOpenLibrary(A6)
            TST.L   D0
            BEQ.S   .out
            MOVE.L  D0,A6
            JSR     _LVOOutput(A6)
            MOVE.L  D0,D1
            MOVE.L  #line,D2
            MOVE.L  D5,D3
            JSR     _LVOWrite(A6)
            ; and to the file, at its end
            TST.B   fname
            BEQ.S   .close
            MOVE.L  #fname,D1
            MOVE.L  #MODE_READWRITE,D2
            JSR     _LVOOpen(A6)
            MOVE.L  D0,D7           ; D7 = the file
            BEQ.S   .close
            MOVE.L  D7,D1
            MOVEQ   #0,D2
            MOVEQ   #OFFSET_END,D3
            JSR     _LVOSeek(A6)
            MOVE.L  D7,D1
            MOVE.L  #line,D2
            MOVE.L  D5,D3
            JSR     _LVOWrite(A6)
            MOVE.L  D7,D1
            JSR     _LVOClose(A6)
.close:
            MOVE.L  A6,A1
            MOVEA.L $4.W,A6
            JSR     _LVOCloseLibrary(A6)
.out:
            MOVEQ   #0,D0
            RTS

FNAME_MAX   EQU     96
pow10:      DC.L    10000000, 1000000, 100000, 10000, 1000, 100, 10, 1, 0
dosname:    DC.B    'dos.library',0
            EVEN

            SECTION bss,BSS
line:       DS.B    128
fname:      DS.B    FNAME_MAX
