#!/usr/bin/env bash
set -eu
python3 "$(dirname "$0")/../_shared/build_fixture.py" --dest "$PWD/sandbox" --scenario retomada
