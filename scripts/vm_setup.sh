#!/usr/bin/env bash
# First-time setup on the lab VM (fin556btvmcli). Run line by line; nothing here touches /db_pcaps.
# Why everything lives under /student_work: the home directory sits on a 62 GB system disk that is 100% full,
# so ~/.ssh, ~/.gitconfig and ~/.cache would fail to write. We redirect HOME for this shell instead.
set -euo pipefail
export W=/student_work/jiafeng4
export HOME=$W                                   # ssh keys, git config, pip/numba caches -> NFS, not the full disk
mkdir -p "$W" "$W/.ssh" "$W/.cache"
chmod 700 "$W/.ssh"

# 1) deploy key for GitHub (write access to fin556-team-project). Paste the printed key into
#    GitHub > repo > Settings > Deploy keys (tick "Allow write access"), then re-run from step 2.
if [ ! -f "$W/.ssh/id_ed25519" ]; then
  ssh-keygen -t ed25519 -f "$W/.ssh/id_ed25519" -N "" -C "jiafeng4@fin556btvmcli" >/dev/null
  echo "=== add this deploy key on GitHub, then continue ==="; cat "$W/.ssh/id_ed25519.pub"; exit 0
fi
cat > "$W/.ssh/config" <<'EOF'
Host github.com
  HostName github.com
  IdentityFile /student_work/jiafeng4/.ssh/id_ed25519
  UserKnownHostsFile /student_work/jiafeng4/.ssh/known_hosts
  StrictHostKeyChecking accept-new
EOF
chmod 600 "$W/.ssh/config"

# 2) clone (or pull) the team repo — code moves by git from now on, never by typing into Guacamole
if [ -d "$W/repo/.git" ]; then
  git -C "$W/repo" pull --ff-only
else
  git clone git@github.com:FIN-556-Group4/fin556-team-project.git "$W/repo"
fi
cd "$W/repo"

# 3) Python env on the big disk (system python3 is a stripped 3.10 without pandas or xml.etree)
if [ ! -x "$W/venv/bin/python" ]; then python3 -m venv "$W/venv"; fi
"$W/venv/bin/pip" install -q -U pip
"$W/venv/bin/pip" install -q -r requirements.txt numba zstandard lxml
"$W/venv/bin/python" -c "from src.mdp3 import have_numba; print('numba:', have_numba())"
"$W/venv/bin/python" -m pytest tests -q

echo "next: docs/pipeline.md section 2 (inventory -> timed pilot -> one trading day)"
