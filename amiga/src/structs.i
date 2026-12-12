; ===========================================================================
; structs.i -- the AmigaOS structure layouts and library offsets the
; programs in this directory use.
;
; Offsets from the published include files (exec/nodes.h, exec/lists.h,
; exec/libraries.h, exec/execbase.h, exec/tasks.h, exec/ports.h,
; dos/dosextens.h, dos/dos.h); library vector offsets from the published fd
; files (exec_lib.fd, dos_lib.fd: bias 30, 6 bytes per entry).
; ===========================================================================

; --- exec/nodes.h -----------------------------------------------------------
LN_SUCC         EQU     0
LN_PRED         EQU     4
LN_TYPE         EQU     8
LN_PRI          EQU     9
LN_NAME         EQU     10
LN_SIZE         EQU     14

NT_TASK         EQU     1
NT_MSGPORT      EQU     4
NT_LIBRARY      EQU     9
NT_PROCESS      EQU     13

; --- exec/lists.h -----------------------------------------------------------
LH_HEAD         EQU     0
LH_TAIL         EQU     4
LH_TAILPRED     EQU     8
LH_TYPE         EQU     12
LH_SIZE         EQU     14

; MemHeader: a node, then
NT_MEMORY       EQU     10
MH_ATTRIBUTES   EQU     14              ; MEMF_* of the pool (word)
MH_FIRST        EQU     16
MH_LOWER        EQU     20
MH_UPPER        EQU     24              ; one past its last byte
MH_FREE         EQU     28
MH_SIZE         EQU     32

; --- exec/libraries.h -------------------------------------------------------
LIB_FLAGS       EQU     14
LIB_NEGSIZE     EQU     16
LIB_POSSIZE     EQU     18
LIB_VERSION     EQU     20
LIB_REVISION    EQU     22
LIB_IDSTRING    EQU     24
LIB_SUM         EQU     28
LIB_OPENCNT     EQU     32
LIB_SIZE        EQU     34
LIB_VECTSIZE    EQU     6

; --- exec/execbase.h --------------------------------------------------------
SoftVer         EQU     34
MaxLocMem       EQU     62
ThisTask        EQU     276
AttnFlags       EQU     296
MemList         EQU     322
ResourceList    EQU     336
DeviceList      EQU     350
IntrList        EQU     364
LibList         EQU     378
PortList        EQU     392
TaskReady       EQU     406
TaskWait        EQU     420
VBlankFrequency EQU     530
PowerSupplyFrequency EQU 531
SemaphoreList   EQU     532
ex_EClockFrequency EQU  568
SYSBASESIZE     EQU     632

AFB_68010       EQU     0
AFB_68020       EQU     1
AFB_68030       EQU     2
AFB_68040       EQU     3
AFB_68060       EQU     7

; --- exec/tasks.h -----------------------------------------------------------
TC_FLAGS        EQU     14
TC_STATE        EQU     15
TC_SIGALLOC     EQU     18
TC_SPLOWER      EQU     58
TC_SPUPPER      EQU     62
TC_SIZE         EQU     92

TS_RUNNING_A    EQU     2

; --- exec/ports.h -----------------------------------------------------------
MP_FLAGS        EQU     14
MP_SIGBIT       EQU     15
MP_SIGTASK      EQU     16
MP_MSGLIST      EQU     20
MP_SIZE         EQU     34

SIGB_DOS        EQU     8

; --- exec/memory.h ----------------------------------------------------------
MEMF_PUBLIC_A   EQU     $00000001
MEMF_CHIP_A     EQU     $00000002
MEMF_FAST_A     EQU     $00000004
MEMF_CLEAR_A    EQU     $00010000

; --- dos/dosextens.h: struct Process ----------------------------------------
pr_MsgPort      EQU     92
pr_SegList      EQU     128
pr_StackSize    EQU     132
pr_TaskNum      EQU     140
pr_StackBase    EQU     144             ; BPTR: the stack's upper end
pr_Result2      EQU     148
pr_CurrentDir   EQU     152
pr_CIS          EQU     156
pr_COS          EQU     160
pr_CLI          EQU     172
pr_ReturnAddr   EQU     176             ; the stack as the program was entered: the size's slot
pr_SIZE         EQU     228

; struct CommandLineInterface
cli_Result2     EQU     0
cli_CommandName EQU     16
cli_FailLevel   EQU     20
cli_StandardInput EQU   28
cli_CurrentInput EQU    32
cli_Interactive EQU     40
cli_CurrentOutput EQU   48
cli_DefaultStack EQU    52              ; in longwords
cli_StandardOutput EQU  56
cli_Module      EQU     60
cli_SIZE        EQU     64

; struct FileHandle
fh_Link         EQU     0
fh_Port         EQU     4               ; nonzero: interactive
fh_Type         EQU     8
fh_Args         EQU     36              ; the handler's own word for the file
fh_SIZE         EQU     44

; struct FileLock
fl_Link         EQU     0
fl_Key          EQU     4
fl_Access       EQU     8
fl_Task         EQU     12
fl_Volume       EQU     16
fl_SIZE         EQU     20

; struct FileInfoBlock (dos/dos.h)
fib_DiskKey     EQU     0
fib_DirEntryType EQU    4
fib_FileName    EQU     8               ; 108 bytes, NUL-terminated
fib_Protection  EQU     116
fib_EntryType   EQU     120
fib_Size        EQU     124
fib_NumBlocks   EQU     128
fib_Date        EQU     132             ; struct DateStamp: days, minute, tick
fib_Comment     EQU     144             ; 80 bytes
fib_OwnerUID    EQU     224
fib_OwnerGID    EQU     226
fib_SIZE        EQU     260
MAXFILENAMELENGTH EQU   108

ST_USERDIR_A    EQU     2               ; dos's ST_USERDIR
ST_FILE_A       EQU     -3

SHARED_LOCK     EQU     -2
EXCLUSIVE_LOCK  EQU     -1

; struct DosLibrary
DL_SIZE         EQU     70

; dos/dos.h
DOSTRUE         EQU     -1
MODE_OLDFILE    EQU     1005
MODE_NEWFILE    EQU     1006
MODE_READWRITE  EQU     1004
OFFSET_BEGINNING EQU    -1
OFFSET_CURRENT  EQU     0
OFFSET_END      EQU     1

; dos/dos.h error codes, as IoErr() reports them
ERROR_NO_FREE_STORE      EQU 103
ERROR_BAD_NUMBER         EQU 115
ERROR_BREAK              EQU 304
ERROR_OBJECT_NOT_FOUND   EQU 205
ERROR_ACTION_NOT_KNOWN   EQU 209
ERROR_OBJECT_WRONG_TYPE  EQU 212
ERROR_SEEK_ERROR         EQU 219
ERROR_DISK_WRITE_PROTECTED EQU 214
ERROR_OBJECT_IN_USE      EQU 202
ERROR_OBJECT_EXISTS      EQU 203
ERROR_INVALID_COMPONENT_NAME EQU 210
ERROR_DIRECTORY_NOT_EMPTY EQU 216
ERROR_DISK_FULL          EQU 221
ERROR_NO_DISK            EQU 226
ERROR_NO_MORE_ENTRIES    EQU 232

; --- exec_lib.fd: vector offsets ---------------------------------------------
_LVODisable         EQU -120
_LVOEnable          EQU -126
_LVOForbid          EQU -132
_LVOPermit          EQU -138
_LVOAllocMem        EQU -198
_LVOFreeMem         EQU -210
_LVOAvailMem        EQU -216
_LVOInsert          EQU -234
_LVOAddHead         EQU -240
_LVOAddTail         EQU -246
_LVORemove          EQU -252
_LVORemHead         EQU -258
_LVORemTail         EQU -264
_LVOEnqueue         EQU -270
_LVOFindName        EQU -276
_LVORawDoFmt        EQU -522
_LVOFindTask        EQU -294
_LVOSetSignal       EQU -306
_LVOOldOpenLibrary  EQU -408
_LVOCloseLibrary    EQU -414
_LVOOpenLibrary     EQU -552
_LVOCopyMem         EQU -624
_LVOCopyMemQuick    EQU -630
_LVOCacheClearU     EQU -636
_LVOCacheClearE     EQU -642
_LVOCacheControl    EQU -648
_LVOAllocVec        EQU -684
_LVOFreeVec         EQU -690
EXEC_VECTORS        EQU 135             ; through -810, the last of V40

; --- dos_lib.fd ----------------------------------------------------------------
_LVOOpen            EQU -30
_LVOClose           EQU -36
_LVORead            EQU -42
_LVOWrite           EQU -48
_LVOInput           EQU -54
_LVOOutput          EQU -60
_LVOSeek            EQU -66
_LVODeleteFile      EQU -72
_LVOLock            EQU -84
_LVOUnLock          EQU -90
_LVODupLock         EQU -96
_LVOExamine         EQU -102
_LVOExNext          EQU -108
_LVOCreateDir       EQU -120
_LVOCurrentDir      EQU -126
_LVOIoErr           EQU -132
_LVOExit            EQU -144
_LVODateStamp       EQU -192
_LVODelay           EQU -198
_LVOIsInteractive   EQU -216
_LVOFPuts           EQU -342
_LVOSetIoErr        EQU -462
_LVOWriteChars      EQU -942
_LVOPutStr          EQU -948
_LVOVFPrintf        EQU -354
_LVOVPrintf         EQU -954
DOS_VECTORS         EQU 166             ; through -996, the last of V40
