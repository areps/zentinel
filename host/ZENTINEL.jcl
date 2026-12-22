//ZENTINEL PROC
//*-------------------------------------------------------------------*
//* Zentinel started task. Copy to a PROCLIB as member ZENTINEL.      *
//* Start:  S ZENTINEL                                                *
//* Stop:   create the file /u/zentinel/var/stop                      *
//*         (P ZENTINEL is not handled yet; C ZENTINEL also works)    *
//* The token file must be in place first. See docs/setup.md.         *
//*-------------------------------------------------------------------*
//AGENT    EXEC PGM=BPXBATSL,REGION=0M,TIME=NOLIMIT,
//             PARM='PGM /bin/sh /u/zentinel/app/host/run.sh'
//STDOUT   DD SYSOUT=*
//STDERR   DD SYSOUT=*
//         PEND
