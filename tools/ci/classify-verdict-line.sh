#!/usr/bin/env bash
# WHAT A SENTENCE FROM gate_last_green.py MEANS, IN ONE PLACE, TESTED BOTH WAYS.
#
# The reader prints one line whose first word is its state, and ci.yml decides from that line whether to
# fail, to wait, or to stop waiting. That decision used to be an inline case matching a phrase, and on
# 30 Dec 2026 the producer retired the phrase - d94e46e replaced "NO VERDICT IS POSSIBLE FOR THIS SHA"
# with "NO VERDICT FOUND YET" - while the consumer kept matching the old words. The arm could not fire,
# so the case fell through to the wait path and a sha that changes no measured path was waited on for
# nothing.
#
# A consumer's vocabulary is part of the contract. This script is the contract: it names the classes,
# ci.yml switches on the class, and --self-test feeds BOTH the current sentence and the retired one so a
# sentence that stops being emitted is a test failure rather than a silent fall-through.
#
# Classes:
#   record-unreadable     the record ref is not in this clone - an emergency, not a missing measurement
#   no-verdict-yet        NOT TRIGGERED: nothing names this sha and its own diff matches no measured path
#   holds-no-certificate  a red with no certificate beside it - the wait continues
#   wait                  PENDING or NOT MEASURED: a sweep is in flight or nothing has measured yet
#   red                   a certificate exists and the tree it covers is not green
#   unknown               a sentence this job does not know - FAIL LOUDLY, do not wait on it
set -uo pipefail

classify() {
  local line="$1"
  case "$line" in
    *"is not in this clone"*) echo record-unreadable ;;
    *"NO VERDICT FOUND YET"*) echo no-verdict-yet ;;
    *"holds no certificate for"*) echo holds-no-certificate ;;
    PENDING*|NOT\ MEASURED*) echo wait ;;
    RED*) echo red ;;
    *) echo unknown ;;
  esac
}

if [ "${1:-}" = "--self-test" ]; then
  failures=0
  check() {
    local want="$1" got line
    line="$2"
    got="$(classify "$line")"
    if [ "$got" != "$want" ]; then
      echo "SELF-TEST FAILED: wanted $want, got $got, for: ${line:0:90}"
      failures=$((failures + 1))
    fi
  }
  # The sentence the producer emits now, taken character-for-character from gate_last_green.py's
  # "not triggered" return, prefixed with the state the reader adds.
  check no-verdict-yet 'NOT TRIGGERED  NO VERDICT FOUND YET: no certificate on the record ref names this sha, and its own diff changes none of the paths the API gate measures (apps/api), so a sweep of its own is not guaranteed. WHAT TO DO: this is red and not a pass.'
  # The sentence the producer RETIRED on 30 Dec 2026. It must NOT classify as no-verdict-yet: if the
  # consumer is ever pointed back at old words, this arm says so instead of waiting.
  retired='NOT TRIGGERED  NO VERDICT IS POSSIBLE FOR THIS SHA: it changes no path the API gate measures'
  if [ "$(classify "$retired")" = "no-verdict-yet" ]; then
    echo "SELF-TEST FAILED: the retired sentence still classifies as no-verdict-yet, so the consumer matches words the producer stopped emitting"
    failures=$((failures + 1))
  fi
  check record-unreadable 'NOT MEASURED  the record ref api-gate-record is not in this clone, so NO certificate can be read at all'
  check holds-no-certificate 'RED, and the ref holds no certificate for this sha'
  check red 'RED  a certificate naming abc exists and the tree it covers is not green'
  check wait 'PENDING  a certificate is being produced for this sha'
  if [ "$failures" -ne 0 ]; then
    exit 1
  fi
  echo "self-test OK - 6 arms, including the retired sentence"
  exit 0
fi

classify "$(cat)"
