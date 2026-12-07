#!/bin/bash
# Test the microceph_auto_host rule used by every active pool.
set -euo pipefail
cd "$HOME/nexojumbo"
crushtool -i crush-before.bin --test --show-statistics --rule 2 --num-rep 3 --min-x 1 --max-x 1048576 > crush-before-rule2-test.txt 2>&1
crushtool -i crush-tries500.bin --test --show-statistics --rule 2 --num-rep 3 --min-x 1 --max-x 1048576 > crush-tries500-rule2-test.txt 2>&1
