#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "${SCRIPT_DIR}/.." && pwd)"
APP_REPO="${1:-${REPO_ROOT}/../dokimasia}"
SRC_DIR="${APP_REPO}/docs/images"
DST_DIR="${REPO_ROOT}/public/assets/images"

if [ ! -d "${SRC_DIR}" ]; then
  echo "Source screenshot directory not found: ${SRC_DIR}" >&2
  echo "Usage: $0 [path-to-dokimasia-repo]" >&2
  exit 1
fi

if ! command -v cwebp >/dev/null 2>&1; then
  echo "Missing 'cwebp' binary (install the 'webp' package)." >&2
  exit 1
fi

shopt -s nullglob
pngs=("${SRC_DIR}"/portal-*.png)
if [ "${#pngs[@]}" -eq 0 ]; then
  echo "No portal-*.png screenshots found in ${SRC_DIR}" >&2
  exit 1
fi

for src in "${pngs[@]}"; do
  base="$(basename "${src}")"
  dst_png="${DST_DIR}/${base}"
  dst_webp="${DST_DIR}/${base%.png}.webp"
  cp -f "${src}" "${dst_png}"
  cwebp -quiet -q 90 -m 6 -sharp_yuv "${dst_png}" -o "${dst_webp}"
  echo "Synced ${base} -> ${base%.png}.webp"
done

python3 "${REPO_ROOT}/scripts/audit_site.py"
