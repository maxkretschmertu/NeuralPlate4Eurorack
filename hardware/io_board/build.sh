#!/bin/sh
# Builds the PLATEBERT I/O board: place -> autoroute -> GND pours -> DRC -> Gerber/drill.
# Needs KiCad 10 (installed, or the mounted .dmg) and Java 17+.
# ./build.sh export   keeps placement and routing of plateio.kicad_pcb: only DRC + Gerber/drill.
set -e
cd "$(dirname "$0")"
APP="${KICAD_APP:-/Applications/KiCad/KiCad.app}"
[ -d "$APP" ] || APP=/Volumes/KiCad/KiCad/KiCad.app
PY="$APP/Contents/Frameworks/Python.framework/Versions/3.9/bin/python3"
CLI="$APP/Contents/MacOS/kicad-cli"
export KICAD_FP="$APP/Contents/SharedSupport/footprints"
mkdir -p build gerber
if [ "$1" != "export" ]; then
rm -f build/plateio.ses
"$PY" build_pcb.py place
java -jar tools/freerouting-1.9.0.jar \
     -de build/plateio.dsn -do build/plateio.ses -mp 100 > build/freerouting.log 2>&1 || true
"$PY" build_pcb.py finish
fi
"$CLI" pcb drc --severity-error --format report -o build/drc.rpt plateio.kicad_pcb || true
# warnings too (silkscreen, dangling tracks ...), for review
"$CLI" pcb drc --severity-all --format report -o build/drc_all.rpt plateio.kicad_pcb || true
rm -rf gerber && mkdir -p gerber
"$CLI" pcb export gerbers --layers F.Cu,B.Cu,F.Mask,B.Mask,F.Silkscreen,B.Silkscreen,Edge.Cuts \
    --subtract-soldermask -o gerber/ plateio.kicad_pcb
"$CLI" pcb export drill --excellon-separate-th -o gerber/ plateio.kicad_pcb
rm -f plateio_gerber.zip && (cd gerber && zip -q ../plateio_gerber.zip *)
grep -E "Found|unconnected" build/drc.rpt
