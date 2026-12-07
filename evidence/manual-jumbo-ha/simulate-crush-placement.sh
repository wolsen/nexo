#!/bin/bash
# Offline simulation only: no live cluster configuration is changed here.
set -euo pipefail
cd "$HOME/nexojumbo"
dpkg-query -W ceph-base
crushtool -d crush-before.bin -o crush-before.txt
crushtool -i crush-before.bin --set-choose-total-tries 500 --enable-unsafe-tunables -o crush-tries500.bin
crushtool -d crush-tries500.bin -o crush-tries500.txt
python3 - <<'CHECK'
from pathlib import Path
before=Path('crush-before.txt').read_text()
after=Path('crush-tries500.txt').read_text()
assert before.count('tunable choose_total_tries 50\n')==1
assert before.replace('tunable choose_total_tries 50\n','tunable choose_total_tries 500\n')==after,'Unexpected CRUSH changes'
CHECK
crushtool -i crush-before.bin --test --show-statistics --rule 0 --num-rep 3 --min-x 1 --max-x 1048576 > crush-before-test.txt 2>&1
crushtool -i crush-tries500.bin --test --show-statistics --rule 0 --num-rep 3 --min-x 1 --max-x 1048576 > crush-tries500-test.txt 2>&1
cat crush-before-test.txt crush-tries500-test.txt
