#!/usr/bin/env bash
set -e
cd /mnt/c/Users/dhana/OneDrive/Desktop/TimeTrace
gcc -O2 -Wall -Wextra tracer.c sim_main.c -o sim_trace
./sim_trace --baseline -o baseline.bin
./sim_trace --fault -o trace.bin
pkill -9 -f "backend.py" 2>/dev/null || true
fuser -k 8080/tcp 2>/dev/null || true
python3 backend.py
