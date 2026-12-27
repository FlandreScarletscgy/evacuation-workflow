#!/usr/bin/env bash
set -euo pipefail

engine_dir="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
source_file="${engine_dir}/ntca_c_playback_engine.c"
output_dir="${engine_dir}/bin"
output_file="${output_dir}/ntca_c_playback_engine_linux"

mkdir -p "${output_dir}"
gcc -O3 -fopenmp "${source_file}" -o "${output_file}"
chmod +x "${output_file}"
sha256sum "${output_file}"
