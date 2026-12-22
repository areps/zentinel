/* rexx */
/* List Health Checker exceptions from the SDSF CK panel.              */
/* Reads only: no command is sent to the Health Checker. It takes no   */
/* arguments. It needs READ on ISFCMD.ODSP.HCHECKER.sysname (SDSF).    */
/* Output: one ZCK|owner|check|status line per exception, then         */
/* ZCK CHECKS total EXCEPTIONS n. Any failure ends with code 8, so a   */
/* refusal can never look like "no exceptions".                        */
rc = isfcalls('ON')
if rc <> 0 then exit 8
address SDSF "ISFEXEC CK"
if rc <> 0 | datatype(isfrows, 'W') = 0 then call fail 'CK panel rc='rc isfmsg
if isfrows = 0 then call fail 'CK panel is empty'
/* A site can trim the panel. Without STATUS every check would look fine. */
if wordpos('STATUS', isfcols) = 0 then call fail 'CK panel has no STATUS column'
found = 0
do i = 1 to isfrows
  status = value('STATUS.'i)
  if left(status, 10) = 'EXCEPTION-' then do
    found = found + 1
    say 'ZCK|'value('OWNER.'i)'|'value('NAME.'i)'|'status
  end
end
say 'ZCK CHECKS' isfrows 'EXCEPTIONS' found
call isfcalls 'OFF'
exit 0

fail:
  parse arg reason
  say 'ZCK FAILED' reason
  call isfcalls 'OFF'
  exit 8
