//ZENTINEL PROC
//*-------------------------------------------------------------------*
//* Zentinel started task. Copy to a PROCLIB as member ZENTINEL.      *
//* Start:  S ZENTINEL                                                *
//* Stop:   create the file /u/zentinel/var/stop                      *
//*         (P ZENTINEL is not handled yet; C ZENTINEL also works)    *
//* NOT YET RUN AS A STARTED TASK. See docs/tasks.md.                 *
//*-------------------------------------------------------------------*
//AGENT    EXEC PGM=BPXBATSL,REGION=0M,TIME=NOLIMIT,
//             PARM='PGM /u/zentinel/app/host/run.sh'
//STDOUT   DD SYSOUT=*
//STDERR   DD SYSOUT=*
//         PEND
