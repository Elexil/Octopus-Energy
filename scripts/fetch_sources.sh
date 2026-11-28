#!/usr/bin/env bash
# Fetch the reference sources (HA developer docs, HACS docs, reference integrations)
# into .sources/ (git-ignored). The agents in .claude/agents read from there.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p .sources && cd .sources
clone() { [ -d "$2" ] && git -C "$2" pull -q --ff-only || git clone -q --depth 1 "$1" "$2"; }
if [ ! -d ha-devdocs ]; then
  git clone -q --depth 1 --filter=blob:none --sparse https://github.com/home-assistant/developers.home-assistant.git ha-devdocs
  git -C ha-devdocs sparse-checkout set --no-cone 'docs/*.md' 'docs/core/**' 'docs/internationalization/**'
else
  git -C ha-devdocs pull -q --ff-only
fi
clone https://github.com/hacs/documentation.git hacs-docs
clone https://github.com/ludeeus/integration_blueprint.git integration_blueprint
clone https://github.com/thecem/octopus_germany.git octopus_germany
echo "Sources ready in .sources/"
