#!/bin/bash
# Every test runs in a throwaway folder of its own and never touches a Jarvis that is running. They run four at a time.
#   tests/run.sh         no model calls and no microphone
#   tests/run.sh --live  also one test that talks to a real Claude session (uses your account, about two minutes)
cd "$(dirname "$0")" || exit 2
PY=../.venv/bin/python; [ -x "$PY" ] || { echo "No Python environment. Run ./install.sh first."; exit 2; }
tests="config signoff tuning call talk handoff session journal schedule notes morning tune"; [ "$1" = "--live" ] && tests="session_live $tests"
out=$(mktemp -d); trap 'rm -rf "$out"' EXIT
export PY out
printf '%s\n' $tests | xargs -P 4 -I{} bash -c '"$PY" "{}_test.py" >"$out/{}" 2>&1; echo $? >"$out/{}.code"'
bad=0
for t in $tests; do
  code=$(cat "$out/$t.code"); p=$(grep -c '^PASS' "$out/$t"); f=$(grep -c '^FAIL' "$out/$t")
  echo "$t: $p pass, $f fail"
  if [ "$f" -gt 0 ] || [ "$p" -eq 0 ] || [ "$code" != 0 ]; then bad=1; grep '^FAIL' "$out/$t"; [ "$code" = 0 ] || tail -5 "$out/$t"; fi
done
[ $bad -eq 0 ] && echo "ALL PASS" || echo "SOME FAILED"
exit $bad
