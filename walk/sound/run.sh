#!/usr/bin/env bash
# Runs main.mm in a simulator: run.sh HATTER OUT
set -eu
here=$(cd "$(dirname "$0")" && pwd)
hatter=$1 out=$2
mkdir -p "$out/Sound.app"
cp "$here/Info.plist" "$out/Sound.app/"
xcrun --sdk iphonesimulator clang++ -arch arm64 -mios-simulator-version-min=15.0 -fobjc-arc -std=gnu++20 -O1 -g -I"$hatter/include" -I"$hatter/ios/Hatter" \
  -framework UIKit -framework AVFoundation -framework AudioToolbox -framework UniformTypeIdentifiers "$here/main.mm" -o "$out/Sound.app/Sound"
codesign --force --sign - "$out/Sound.app"
phone=$(xcrun simctl list devices available -j | python3 -c '
import json, sys
devices = json.load(sys.stdin)["devices"]
print(next(d["udid"] for system in sorted(devices, reverse=True) for d in devices[system] if d["name"].startswith("iPhone")))')
xcrun simctl boot "$phone" || true
xcrun simctl bootstatus "$phone" > /dev/null
xcrun simctl install "$phone" "$out/Sound.app"
xcrun simctl privacy "$phone" grant microphone org.example.sound
xcrun simctl spawn "$phone" log stream --level info --style compact --predicate 'process == "Sound"' > "$out/log.txt" 2>&1 &
logger=$!
# The time limit also counts how long the simulator takes to open the app. GitHub's Macs once needed 48 s for that.
sound() {
  perl -e 'alarm shift; exec @ARGV' "$1" xcrun simctl launch --console-pty "$phone" org.example.sound "${@:2}" ||
    echo "       ended with status $? (142 is the time limit)"
}
{
  sound 180
  for seed in 1 2 3; do sound 300 40 "$seed"; done
  echo "       now the Mac is busy"
  busy=()
  for _ in $(seq "$(($(sysctl -n hw.ncpu) * 2))"); do yes > /dev/null & busy+=($!); done
  for seed in 4 5 6; do sound 300 40 "$seed"; done
  kill "${busy[@]}"
} | tee "$out/sound.txt"
kill "$logger"
# macOS needs a moment to write the reports.
sleep 15
python3 "$here/crashes.py" "$out" | tee "$out/crashes.txt"
! grep -q FAILED "$out/sound.txt" && [ "$(grep -c "^ok     40 calls" "$out/sound.txt")" = 6 ]
