; icon.library stub for a reference Kickstart booted from a disk without
; one (its ROM icon.library asks for LIBS:icon.library): every call returns
; 0 (GetDiskObject: no icon), so a program that opens it reads no tooltypes
            MOVEQ   #-1,D0
            RTS
tag:        DC.W    $4AFC
            DC.L    tag,endtag
            DC.B    $80,40,9,0              ; RTF_AUTOINIT, version 40, NT_LIBRARY
            DC.L    name,idstr,inittab
endtag:
inittab:    DC.L    34,funcs,0,initr
funcs:      DC.L    open,close,zero,zero
            REPT    48
            DC.L    zero
            ENDR
            DC.L    -1
initr:      MOVEA.L D0,A1
            LEA     name(PC),A0
            MOVE.L  A0,10(A1)
            MOVE.B  #9,8(A1)
            MOVE.W  #40,20(A1)
            RTS
open:       ADDQ.W  #1,32(A6)
            MOVE.L  A6,D0
            RTS
close:      SUBQ.W  #1,32(A6)
zero:       MOVEQ   #0,D0
            RTS
name:       DC.B    'icon.library',0
idstr:      DC.B    'icon.library 40.0 stub',13,10,0
            EVEN
