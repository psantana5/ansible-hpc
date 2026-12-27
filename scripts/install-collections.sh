#!/bin/bash
# Installs the collections in requirements.yml. Galaxy is sometimes down for
# hours, so after three tries the collections come from their git repositories,
# at the versions the container test last passed with.
set -euo pipefail
cd "$(dirname "$0")/.."

for try in 1 2 3; do
    if ansible-galaxy collection install -r requirements.yml "$@"; then
        exit 0
    fi
    echo "Galaxy failed (try $try of 3)" >&2
    sleep $((try * 20))
done

echo "Installing the collections from git instead" >&2
ansible-galaxy collection install "$@" \
    git+https://github.com/ansible-collections/ansible.mysql.git,5.2.1 \
    git+https://github.com/ansible-collections/ansible.posix.git,2.1.0 \
    git+https://github.com/ansible-collections/community.crypto.git,3.0.5 \
    git+https://github.com/ansible-collections/community.general.git,11.4.2
