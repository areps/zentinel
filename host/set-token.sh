#!/bin/sh
# Store the Discord bot token. Run this yourself in your own SSH session, so the
# token is never typed into a chat, a JCL member or a shell command line.
#
#   sh host/set-token.sh [file]
FILE=${1:-/u/zentinel/secrets/discord.token}
umask 077
mkdir -p "$(dirname "$FILE")" || exit 8

# Echo goes off before the prompt, so that a quick paste is not shown.
trap 'stty echo 2>/dev/null' EXIT INT TERM
stty -echo 2>/dev/null
printf 'Bot token (input is hidden): '
read -r token
stty echo 2>/dev/null
printf '\n'
[ -n "$token" ] || { echo 'Nothing entered; nothing written.'; exit 4; }

# The shell works in EBCDIC. Python expects ASCII, so convert and tag the file.
: > "$FILE" && chmod 600 "$FILE" || exit 8
printf '%s\n' "$token" | iconv -f IBM-1047 -t ISO8859-1 > "$FILE" || exit 8
chtag -t -c ISO8859-1 "$FILE"
echo "Token stored in $FILE (readable by $(id -un) only)."
