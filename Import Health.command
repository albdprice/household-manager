#!/bin/zsh
cd "${0:A:h}" || exit 1
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
umask 077
python3 bridge.py --interactive
read "?Press Return to close. "
