#!/bin/sh
# Start Zentinel. Used by the started task and by hand.
#
# A started task does not run /etc/profile, so everything the program needs is
# set here. Adjust the two product paths if your system installs them elsewhere.
PYTHON_HOME=/usr/lpp/IBM/cyp/v3r11/pyz
export ZOAU_HOME=/usr/lpp/IBM/zoautil
export PATH="$PYTHON_HOME/bin:$ZOAU_HOME/bin:/bin:/usr/sbin"
export LIBPATH="$PYTHON_HOME/lib:$ZOAU_HOME/lib:/lib:/usr/lib"
export _BPXK_AUTOCVT=ON
export _CEE_RUNOPTS='FILETAG(AUTOCVT,AUTOTAG) POSIX(ON)'
export _TAG_REDIR_IN=txt
export _TAG_REDIR_OUT=txt
export _TAG_REDIR_ERR=txt
export SSL_CERT_FILE=/etc/cacert.pem

APP=$(cd "$(dirname "$0")/.." && pwd)
export PYTHONPATH="$APP"
cd "$APP" || exit 8
exec python3 -P -s -m zentinel --config "${ZENTINEL_CONFIG:-/u/zentinel/zentinel.json}" "$@"
