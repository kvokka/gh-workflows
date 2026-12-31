#!/bin/sh
# Lychee runs this on each file and reads the links from the output instead of the file.
# Documents pass unchanged, templates of documents too. Elsewhere only comments keep their web addresses.
# The shell answers for most files, because Python takes ten times longer to start.
case ${1##*/} in
  *.md | *.markdown | *.mkd | *.mdx | *.mdown | *.mdwn | *.mkdn | *.mkdown | *.html | *.htm | *.txt | *.rst | *.adoc | *.asciidoc | *.org) ;;
  *.md.* | *.html.* | *.txt.* | README* | LICENSE* | LICENCE* | COPYING* | NOTICE* | AUTHORS* | CHANGELOG* | CONTRIBUTING*) ;;
  *) if grep -Eiq 'https?://' -- "$1"; then exec python3 -IB "${0%/*}/links.py" "$1"; fi ;;
esac
exec cat -- "$1"
