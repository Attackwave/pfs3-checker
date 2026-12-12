; pkt -- sends DOS packets to a handler as a script says, and prints each
; result. All test logic is on the host (lib/pfspkt.py writes the script
; and reads the output); this program only carries packets.
;
;   pkt SCRIPT [DEVICE]  the output goes to Output(); DEVICE becomes
;                        string 31, so one script serves several volumes
;
; A script is lines of "<op> <arguments>", single blanks between them:
;
;   o A                 the handler of the device named by C string A
;                       (DeviceProc); prints "o PORT"
;   s K TEXT            string K (0..31) = the rest of the line
;   p V ACTION A1..A5   the packet; variable V = dp_Res1;
;                       prints "p RES1 RES2"
;   v V A               variable V (0..63) = A
;   l V A OFF           variable V = the longword at A + OFF
;   w A OFF X           the longword at A + OFF = X
;   f A SEED LEN        LEN pattern bytes at A (x = 5x + 1, bits 16..23)
;   c A LEN             prints "c CRC32" of LEN bytes at A
;   d A LEN             prints "d " and LEN bytes at A in hex
;   t TICKS             Delay
;   k V                 variable V = this task
;   g V                 variable V = 1 when signal 14 (Ctrl-E) had arrived,
;                       and clears it; prints "g VALUE"
;   e TEXT              prints "e TEXT"
;   z A                 A is 0: go on at the next "e" line (a call that
;                       failed has nothing to close)
;
; An argument is a decimal number (with "-"), $V (variable V), #K (string
; K as a BSTR's BPTR), &K (string K as a C string), @N (the address of
; memory page N, 0..63, 4096 bytes each and contiguous) or %N (that
; address as a BPTR). A missing argument is 0. Numbers print as 8 hex
; digits. Needs dos.library V36 (DoPkt).
            INCLUDE "structs.i"

LVO_DEVICEPROC EQU  -174
LVO_DOPKT   EQU     -240
NVARS       EQU     64
NSTRS       EQU     32
STRSZ       EQU     260             ; length byte, 255 characters, NUL; long aligned
PAGES       EQU     64
OUTSZ       EQU     256

            SECTION code,CODE
start:
            MOVEM.L D2-D7/A2-A6,-(SP)
            LEA     fname,A1        ; the script's name: the first word
.name:
            SUBQ.L  #1,D0
            BMI.S   .named
            MOVE.B  (A0)+,D1
            CMPI.B  #' ',D1
            BLS.S   .named
            MOVE.B  D1,(A1)+
            BRA.S   .name
.named:
            CLR.B   (A1)
            LEA     strs+31*STRSZ,A2 ; the second word: string 31
            LEA     1(A2),A1
            MOVEQ   #0,D2
.blank:
            SUBQ.L  #1,D0
            BMI.S   .second_end
            MOVE.B  (A0)+,D1
            CMPI.B  #' ',D1
            BEQ.S   .blank
.second:
            CMPI.B  #' ',D1
            BLS.S   .second_end
            MOVE.B  D1,(A1)+
            ADDQ.B  #1,D2
            SUBQ.L  #1,D0
            BMI.S   .second_end
            MOVE.B  (A0)+,D1
            BRA.S   .second
.second_end:
            CLR.B   (A1)
            MOVE.B  D2,(A2)
            MOVE.L  #outbuf,outptr
            MOVEA.L 4.W,A6
            LEA     dosname(PC),A1
            MOVEQ   #36,D0
            JSR     _LVOOpenLibrary(A6)
            MOVE.L  D0,dosbase
            BEQ     .exit
            MOVEA.L D0,A6
            JSR     _LVOOutput(A6)
            MOVE.L  D0,outfh
            ; the whole script into memory, a NUL behind it
            MOVE.L  #fname,D1
            MOVE.L  #MODE_OLDFILE,D2
            JSR     _LVOOpen(A6)
            MOVE.L  D0,D7           ; D7 = the file
            BEQ     .closedos
            MOVE.L  D7,D1
            MOVEQ   #0,D2
            MOVEQ   #OFFSET_END,D3
            JSR     _LVOSeek(A6)
            MOVE.L  D7,D1
            MOVEQ   #0,D2
            MOVEQ   #OFFSET_BEGINNING,D3
            JSR     _LVOSeek(A6)
            MOVE.L  D0,D6           ; D6 = its size
            BMI.S   .closefile
            ADDQ.L  #1,D0
            MOVE.L  #MEMF_PUBLIC_A|MEMF_CLEAR_A,D1
            MOVEA.L 4.W,A6
            JSR     _LVOAllocMem(A6)
            MOVEA.L dosbase,A6
            MOVE.L  D0,script
            BEQ.S   .closefile
            MOVE.L  D7,D1
            MOVE.L  D0,D2
            MOVE.L  D6,D3
            JSR     _LVORead(A6)
            CMP.L   D6,D0
            BNE.S   .free
            MOVE.L  D7,D1
            JSR     _LVOClose(A6)
            MOVEQ   #0,D7
            MOVEA.L script,A4       ; A4 = the place in the script
            BSR     run
.free:
            MOVEA.L script,A1
            MOVE.L  D6,D0
            ADDQ.L  #1,D0
            MOVEA.L 4.W,A6
            JSR     _LVOFreeMem(A6)
            MOVEA.L dosbase,A6
.closefile:
            MOVE.L  D7,D1
            BEQ.S   .closedos
            JSR     _LVOClose(A6)
.closedos:
            MOVEA.L A6,A1
            MOVEA.L 4.W,A6
            JSR     _LVOCloseLibrary(A6)
.exit:
            MOVEM.L (SP)+,D2-D7/A2-A6
            MOVEQ   #0,D0
            RTS

; --- the lines ---------------------------------------------------------------
; A4 = the script, A6 = dos.library; D3-D7/A2-A3 are a line's own
run:
loop:
            MOVE.B  (A4)+,D0
            BEQ     run_end
            CMPI.B  #10,D0
            BEQ.S   loop
            CMPI.B  #' ',(A4)
            BNE.S   .op
            ADDQ.L  #1,A4
.op:
            CMPI.B  #'p',D0
            BEQ     op_p
            CMPI.B  #'s',D0
            BEQ     op_s
            CMPI.B  #'l',D0
            BEQ     op_l
            CMPI.B  #'w',D0
            BEQ     op_w
            CMPI.B  #'v',D0
            BEQ     op_v
            CMPI.B  #'f',D0
            BEQ     op_f
            CMPI.B  #'c',D0
            BEQ     op_c
            CMPI.B  #'d',D0
            BEQ     op_d
            CMPI.B  #'e',D0
            BEQ     op_e
            CMPI.B  #'o',D0
            BEQ     op_o
            CMPI.B  #'t',D0
            BEQ     op_t
            CMPI.B  #'g',D0
            BEQ     op_g
            CMPI.B  #'k',D0
            BEQ     op_k
            CMPI.B  #'z',D0
            BEQ     op_z
            MOVE.B  D0,D4           ; not an op: "? c"
            MOVEQ   #'?',D0
            BSR     putc
            MOVEQ   #' ',D0
            BSR     putc
            MOVE.B  D4,D0
            BSR     putc
            BSR     newline
eol:
            MOVE.B  (A4)+,D0
            BEQ.S   .last
            CMPI.B  #10,D0
            BNE.S   eol
            BRA     loop
.last:
            SUBQ.L  #1,A4
            BRA     loop
run_end:
            RTS

op_p:
            LEA     args,A2
            MOVEQ   #6,D3           ; the variable, the action, five arguments
.arg:
            BSR     getarg
            MOVE.L  D0,(A2)+
            DBRA    D3,.arg
            LEA     args,A2
            MOVE.L  port,D1
            MOVE.L  4(A2),D2
            MOVEM.L 8(A2),D3-D7
            JSR     LVO_DOPKT(A6)
            MOVE.L  D0,D4
            MOVE.L  args,D3
            BSR     setvar
            JSR     _LVOIoErr(A6)
            MOVE.L  D0,D5
            MOVEQ   #'p',D0
            BSR     out2
            BRA     eol

op_s:
            BSR     getarg
            ANDI.W  #NSTRS-1,D0
            MULU    #STRSZ,D0
            LEA     strs,A0
            ADDA.L  D0,A0
            LEA     1(A0),A1
            MOVEQ   #0,D1
.copy:
            MOVE.B  (A4),D0
            BEQ.S   .done
            CMPI.B  #10,D0
            BEQ.S   .done
            CMPI.W  #255,D1
            BHS.S   .done           ; longer than a BSTR: cut
            ADDQ.L  #1,A4
            MOVE.B  D0,(A1)+
            ADDQ.W  #1,D1
            BRA.S   .copy
.done:
            CLR.B   (A1)
            MOVE.B  D1,(A0)
            BRA     eol

op_l:
            BSR     getarg
            MOVE.L  D0,D3
            BSR     getarg
            MOVEA.L D0,A2
            BSR     getarg
            MOVE.L  0(A2,D0.L),D0
            BSR     setvar
            BRA     eol

op_w:
            BSR     getarg
            MOVEA.L D0,A2
            BSR     getarg
            MOVE.L  D0,D3
            BSR     getarg
            MOVE.L  D0,0(A2,D3.L)
            BRA     eol

op_v:
            BSR     getarg
            MOVE.L  D0,D3
            BSR     getarg
            BSR     setvar
            BRA     eol

op_f:
            BSR     getarg
            MOVEA.L D0,A2
            BSR     getarg
            MOVE.L  D0,D3
            BSR     getarg
.fill:
            SUBQ.L  #1,D0
            BMI     eol
            MOVE.L  D3,D1
            LSL.L   #2,D1
            ADD.L   D1,D3
            ADDQ.L  #1,D3           ; x = 5x + 1
            MOVE.L  D3,D1
            SWAP    D1
            MOVE.B  D1,(A2)+
            BRA.S   .fill

op_c:
            BSR     getarg
            MOVEA.L D0,A2
            BSR     getarg
            MOVE.L  D0,D3
            MOVEQ   #-1,D4
.byte:
            SUBQ.L  #1,D3
            BMI.S   .done
            MOVEQ   #0,D1
            MOVE.B  (A2)+,D1
            EOR.L   D1,D4
            MOVEQ   #7,D2
.bit:
            LSR.L   #1,D4
            BCC.S   .next
            EORI.L  #$EDB88320,D4
.next:
            DBRA    D2,.bit
            BRA.S   .byte
.done:
            NOT.L   D4
            MOVEQ   #'c',D0
            BSR     out1
            BRA     eol

op_d:
            BSR     getarg
            MOVEA.L D0,A2
            BSR     getarg
            MOVE.L  D0,D3
            MOVEQ   #'d',D0
            BSR     putc
            MOVEQ   #' ',D0
            BSR     putc
.byte:
            SUBQ.L  #1,D3
            BMI.S   .done
            MOVE.B  (A2),D0
            LSR.B   #4,D0
            BSR     hexdig
            MOVE.B  (A2)+,D0
            BSR     hexdig
            BRA.S   .byte
.done:
            BSR     newline
            BRA     eol

op_e:
            MOVEQ   #'e',D0
            BSR     putc
            MOVEQ   #' ',D0
            BSR     putc
.char:
            MOVE.B  (A4),D0
            BEQ.S   .done
            CMPI.B  #10,D0
            BEQ.S   .done
            ADDQ.L  #1,A4
            BSR     putc
            BRA.S   .char
.done:
            BSR     newline
            BRA     eol

op_o:
            BSR     getarg
            MOVE.L  D0,D1
            JSR     LVO_DEVICEPROC(A6)
            MOVE.L  D0,port
            MOVE.L  D0,D4
            MOVEQ   #'o',D0
            BSR     out1
            TST.L   port            ; no handler: nothing to send to
            BEQ     run_end
            BRA     eol

op_t:
            BSR     getarg
            MOVE.L  D0,D1
            JSR     _LVODelay(A6)
            BRA     eol

op_g:
            BSR     getarg
            MOVE.L  D0,D3
            MOVEQ   #0,D0
            MOVE.L  #$4000,D1
            MOVEA.L 4.W,A6
            JSR     _LVOSetSignal(A6)
            MOVEA.L dosbase,A6
            MOVEQ   #14,D1
            LSR.L   D1,D0
            ANDI.L  #1,D0
            MOVE.L  D0,D4
            BSR     setvar
            MOVEQ   #'g',D0
            BSR     out1
            BRA     eol

op_k:
            BSR     getarg
            MOVE.L  D0,D3
            SUBA.L  A1,A1
            MOVEA.L 4.W,A6
            JSR     _LVOFindTask(A6)
            MOVEA.L dosbase,A6
            BSR     setvar
            BRA     eol

op_z:
            BSR     getarg
            TST.L   D0
            BNE     eol
.line:
            MOVE.B  (A4)+,D0
            BEQ.S   .end
            CMPI.B  #10,D0
            BNE.S   .line
            CMPI.B  #'e',(A4)
            BNE.S   .line
            BRA     loop
.end:
            SUBQ.L  #1,A4
            BRA     loop

; --- arguments ---------------------------------------------------------------
; getarg: D0 = the argument at A4, A4 behind it and one blank; at the
; line's end 0. Uses D1, D2, A0.
getarg:
            MOVEQ   #0,D0
            MOVE.B  (A4),D1
            BEQ.S   .ret
            CMPI.B  #10,D1
            BEQ.S   .ret
            CMPI.B  #'$',D1
            BEQ.S   .var
            CMPI.B  #'#',D1
            BEQ.S   .bstr
            CMPI.B  #'&',D1
            BEQ.S   .cstr
            CMPI.B  #'@',D1
            BEQ.S   .mem
            CMPI.B  #'%',D1
            BEQ.S   .bmem
            BSR.S   getnum
.blank:
            CMPI.B  #' ',(A4)
            BNE.S   .ret
            ADDQ.L  #1,A4
.ret:
            RTS
.var:
            ADDQ.L  #1,A4
            BSR.S   getnum
            ANDI.W  #NVARS-1,D0
            LSL.W   #2,D0
            LEA     vars,A0
            MOVE.L  0(A0,D0.W),D0
            BRA.S   .blank
.bstr:
            BSR.S   straddr
            LSR.L   #2,D0
            BRA.S   .blank
.cstr:
            BSR.S   straddr
            ADDQ.L  #1,D0
            BRA.S   .blank
.mem:
            BSR.S   memaddr
            BRA.S   .blank
.bmem:
            BSR.S   memaddr
            LSR.L   #2,D0
            BRA.S   .blank

straddr:
            ADDQ.L  #1,A4
            BSR.S   getnum
            ANDI.W  #NSTRS-1,D0
            MULU    #STRSZ,D0
            ADDI.L  #strs,D0
            RTS

memaddr:
            ADDQ.L  #1,A4
            BSR.S   getnum
            ANDI.L  #PAGES-1,D0
            MOVEQ   #12,D1
            LSL.L   D1,D0
            ADDI.L  #arena,D0
            RTS

; getnum: D0 = the decimal number at A4 (a "-" before it: negative)
getnum:
            MOVEQ   #0,D0
            MOVEQ   #0,D2
            CMPI.B  #'-',(A4)
            BNE.S   .digit
            MOVEQ   #1,D2
            ADDQ.L  #1,A4
.digit:
            MOVEQ   #0,D1
            MOVE.B  (A4),D1
            SUBI.B  #'0',D1
            CMPI.B  #9,D1
            BHI.S   .end
            ADDQ.L  #1,A4
            ADD.L   D0,D0
            MOVE.L  D0,-(SP)
            LSL.L   #2,D0
            ADD.L   (SP)+,D0        ; times 10
            ADD.L   D1,D0
            BRA.S   .digit
.end:
            TST.B   D2
            BEQ.S   .ret
            NEG.L   D0
.ret:
            RTS

; setvar: variable D3 = D0
setvar:
            ANDI.W  #NVARS-1,D3
            LSL.W   #2,D3
            LEA     vars,A0
            MOVE.L  D0,0(A0,D3.W)
            RTS

; --- output ------------------------------------------------------------------
; out1: "<D0> <D4>", out2: "<D0> <D4> <D5>", a line each
out2:
            BSR.S   putc
            MOVEQ   #' ',D0
            BSR.S   putc
            MOVE.L  D4,D0
            BSR.S   puthex
            MOVE.L  D5,D4
            MOVEQ   #' ',D0
            BSR.S   putc
            BRA.S   out1hex
out1:
            BSR.S   putc
            MOVEQ   #' ',D0
            BSR.S   putc
out1hex:
            MOVE.L  D4,D0
            BSR.S   puthex
newline:
            MOVEQ   #10,D0
            BSR.S   putc
            BRA.S   flush

puthex:
            MOVEM.L D2-D3,-(SP)
            MOVE.L  D0,D2
            MOVEQ   #7,D3
.digit:
            ROL.L   #4,D2
            MOVE.B  D2,D0
            BSR.S   hexdig
            DBRA    D3,.digit
            MOVEM.L (SP)+,D2-D3
            RTS

hexdig:
            ANDI.B  #15,D0
            ADDI.B  #'0',D0
            CMPI.B  #'9',D0
            BLS.S   putc
            ADDI.B  #'a'-'9'-1,D0
putc:
            MOVEA.L outptr,A0
            MOVE.B  D0,(A0)+
            MOVE.L  A0,outptr
            CMPA.L  #outbuf+OUTSZ,A0
            BLO.S   putc_ret
flush:
            MOVEM.L D0-D3/A0-A1,-(SP)
            MOVE.L  outptr,D3
            SUBI.L  #outbuf,D3
            BEQ.S   .none
            MOVE.L  outfh,D1
            MOVE.L  #outbuf,D2
            JSR     _LVOWrite(A6)
            MOVE.L  #outbuf,outptr
.none:
            MOVEM.L (SP)+,D0-D3/A0-A1
putc_ret:
            RTS

dosname:    DC.B    'dos.library',0
            EVEN

            SECTION bss,BSS
dosbase:    DS.L    1
outfh:      DS.L    1
outptr:     DS.L    1
script:     DS.L    1
port:       DS.L    1
args:       DS.L    7
vars:       DS.L    NVARS
strs:       DS.B    NSTRS*STRSZ
arena:      DS.B    PAGES*4096
fname:      DS.B    256
outbuf:     DS.B    OUTSZ
