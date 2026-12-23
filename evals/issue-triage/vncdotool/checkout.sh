set -euo pipefail

suite="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
sha="$1"
shift

git init -q -b main .
git remote add origin https://github.com/sibson/vncdotool.git
git sparse-checkout set --no-cone '/*' '!/.claude/issue-triage-evals/'
git fetch -q --no-tags origin "$sha"
git checkout -q -B main FETCH_HEAD
git ls-remote --tags origin | while read -r object ref; do
  name="${ref#refs/tags/}"
  name="${name%^\{\}}"
  if git cat-file -e "$object^{commit}" 2>/dev/null && git merge-base --is-ancestor "$object" HEAD; then
    git tag -f "$name" "$object" >/dev/null
  fi
done
git remote remove origin

mkdir .triage-eval
for fixture in "$@"; do
  cp "$suite/fixtures/$fixture" .triage-eval/
done
if command -v xcrun >/dev/null 2>&1; then
  ln -s "$(xcrun -f git)" .triage-eval/git
else
  ln -s "$(command -v git)" .triage-eval/git
fi
echo '.triage-eval/' >> .git/info/exclude
