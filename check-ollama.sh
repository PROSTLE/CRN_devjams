#!/usr/bin/env bash
# Status of the local Ollama setup. Safe to run any time; changes nothing.
Z=/c/Lang/crn/.tools/ollama.zip
echo "== download =="
if [ -f "$Z" ]; then
  a=$(stat -c %s "$Z"); sleep 3; b=$(stat -c %s "$Z")
  printf "  %d MB" $((b/1048576))
  [ "$a" != "$b" ] && echo "  (still growing)" || echo "  (finished / stalled)"
else
  echo "  no zip"
fi
echo "== binary =="
[ -f /c/Lang/crn/.tools/ollama.exe ] && echo "  extracted" || echo "  not extracted"
echo "== server =="
curl -s -m 3 http://localhost:11434/api/tags >/dev/null 2>&1 \
  && echo "  running: $(curl -s -m 3 http://localhost:11434/api/tags)" \
  || echo "  not running"
