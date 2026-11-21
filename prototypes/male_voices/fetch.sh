#!/bin/sh
# PROTOTYPE - downloads the shortlisted male voices from rhasspy/piper-voices into ./voices
set -e
B=https://huggingface.co/rhasspy/piper-voices/resolve/main
mkdir -p voices
for p in en/en_US/joe/medium en/en_US/mike/medium en/en_US/bryce/medium en/en_US/john/medium \
         en/en_US/norman/medium en/en_GB/northern_english_male/medium \
         fr/fr_FR/tom/medium fr/fr_FR/gilles/low fr/fr_FR/upmc/medium; do
  n=$(echo "$p" | awk -F/ '{print $2"-"$3"-"$4}')
  [ -f "voices/$n.onnx" ] || curl -sfL "$B/$p/$n.onnx" -o "voices/$n.onnx"
  curl -sfL "$B/$p/$n.onnx.json" -o "voices/$n.onnx.json"
done
ls -la voices
