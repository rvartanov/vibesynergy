#!/usr/bin/env bash
# CI: install ffmpeg (workout video tests). The runner's package mirror is sometimes very slow
# (seen: half an hour for 60 MB, past the job's time limit), so one try is bounded and the
# next one takes the main Ubuntu archive. apt keeps what it already downloaded.
set -euo pipefail

install() {
  sudo timeout 60 apt-get update &&
    sudo timeout "$1" apt-get install -y --no-install-recommends ffmpeg
}

install 180 && exit 0
echo "::warning::ffmpeg from the default mirror was too slow or failed; trying archive.ubuntu.com"
for file in /etc/apt/apt-mirrors.txt /etc/apt/sources.list.d/ubuntu.sources; do
  if [ -f "$file" ]; then
    sudo sed -i 's/azure\.archive\.ubuntu\.com/archive.ubuntu.com/g' "$file"
  fi
done
sudo dpkg --configure -a
install 480
