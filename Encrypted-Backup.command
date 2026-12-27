#!/bin/zsh
set -eu
cd "$(dirname "$0")"
echo "Close Household before continuing. Choose an external or private backup destination."
destination=$(osascript -e 'POSIX path of (choose folder with prompt "Save encrypted Household copy")')
[[ "$destination" != "$PWD/"* ]] || { echo "Choose a folder outside the project."; exit 1; }
if /usr/sbin/lsof -t household.sqlite3 >/dev/null 2>&1; then echo "Quit Household first."; exit 1; fi
echo "Use a new password, store it safely and wait for verification."
file="${destination}Household-$(date +%Y%m%d-%H%M%S).dmg"
hdiutil create -encryption AES-256 -srcfolder "$PWD" -volname Household -format UDZO "$file"
hdiutil verify "$file"
