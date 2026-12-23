#!/bin/bash
# 対戦シミュレーターを作る：本家の決まった版に、Tet AI Labの変更（engine/lab.patch）を当てる
set -euo pipefail
ROOT=$(cd "$(dirname "$0")/.." && pwd)
read -r REPO COMMIT < <(python3 -c "import json;d=json.load(open('$ROOT/lab.json',encoding='utf-8'));print(d['engine_repo'],d['engine_commit'])")
WORK=$(mktemp -d)
git clone -q "$REPO" "$WORK/engine"
cd "$WORK/engine"
git checkout -q "$COMMIT"
git apply "$ROOT/engine/lab.patch"
cargo build --release --locked -p tetrisai-arena --bin tetrisai-arena
mkdir -p "$ROOT/arena"
cp target/release/tetrisai-arena "$ROOT/arena/"
