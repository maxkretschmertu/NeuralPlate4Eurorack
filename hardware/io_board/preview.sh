#!/bin/sh
# 2D preview PNG of the board -> build/img/<name>.png  (layers optional as 2nd argument)
cd "$(dirname "$0")"
APP="${KICAD_APP:-/Applications/KiCad/KiCad.app}"; [ -d "$APP" ] || APP=/Volumes/KiCad/KiCad/KiCad.app
N="${1:-preview}"; L="${2:-F.Cu,B.Cu,F.Silkscreen,F.Courtyard,Edge.Cuts}"
mkdir -p build/img
"$APP/Contents/MacOS/kicad-cli" pcb export svg --layers "$L" --mode-single --fit-page-to-board \
    --exclude-drawing-sheet -o "build/img/$N.svg" plateio.kicad_pcb >/dev/null
# quicklook crops thumbnails to a square: pad the viewBox to a square first
python3 - "build/img/$N.svg" <<'PY'
import re, sys
p = sys.argv[1]; s = open(p).read()
m = re.search(r'viewBox="([-\d.]+) ([-\d.]+) ([\d.]+) ([\d.]+)"', s)
x, y, w, h = map(float, m.groups()); side = max(w, h)
s = s.replace(m.group(0), 'viewBox="%g %g %g %g"' % (x - (side - w) / 2, y - (side - h) / 2, side, side), 1)
s = re.sub(r'(<svg[^>]*?)width="[^"]*"', r'\1width="2000"', s, count=1)
s = re.sub(r'(<svg[^>]*?)height="[^"]*"', r'\1height="2000"', s, count=1)
open(p, "w").write(s)
PY
qlmanage -t -s 2000 -o build/img "build/img/$N.svg" >/dev/null 2>&1
mv "build/img/$N.svg.png" "build/img/$N.png"
