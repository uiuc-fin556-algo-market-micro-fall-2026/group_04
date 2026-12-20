#!/bin/bash
# Build the extractor, the book builder, the event study and the queue simulator. Usage: scripts/build.sh
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build
"${CC:-cc}" -O2 -std=c11 -Wall -Wextra -o build/mdp3x src/mdp3x.c
"${CC:-cc}" -O2 -std=c11 -Wall -Wextra -o build/mdp3book src/mdp3book.c -lm
"${CC:-cc}" -O2 -std=c11 -Wall -Wextra -o build/evlab src/evlab.c -lm
"${CC:-cc}" -O2 -std=c11 -Wall -Wextra -o build/mdp3q src/mdp3q.c -lm
"${CC:-cc}" -O2 -std=c11 -Wall -Wextra -ffp-contract=off -o build/pairlab src/pairlab.c -lm
"${CC:-cc}" -O2 -std=c11 -Wall -Wextra -o build/mbostat src/mbostat.c
echo "built build/mdp3x build/mdp3book build/evlab build/mdp3q build/pairlab build/mbostat"
