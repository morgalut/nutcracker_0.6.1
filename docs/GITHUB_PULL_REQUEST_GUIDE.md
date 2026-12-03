How to Create a GitHub Pull Request
Practical Git + GitHub CLI guide  |  Nutcracker repository
A Pull Request (PR) proposes changes from your branch into a target branch (usually main). You commit locally, push the branch, and open the PR for review.
1  Check your repository before changing branches
cd ~/Desktop/Nutcracker
git status
git branch --show-current
If you have uncommitted work, commit it on the appropriate branch or save it with git stash push -u -m "WIP before PR". Do not discard local changes. A stash with -u also saves untracked files.
2  Create a branch from the latest main
git fetch origin
git switch -c docs/nutcracker-v08-results origin/main
If that branch already exists, switch to it with git switch docs/nutcracker-v08-results. Do not recreate it. Avoid pulling main while you are still on a release branch.
3  Add your files
mkdir -p docs/benchmarks/v0.8.0
# Copy your report/summary into this folder
ls -lah docs/benchmarks/v0.8.0/
For the benchmark PR, include only the summary/report you intend to publish. Do not commit API keys, .env files, credentials, or unrelated generated outputs.
4  Stage, review, and commit
git add docs/benchmarks/v0.8.0/
git diff --cached --stat
git diff --cached --check
git commit -m "docs: add Nutcracker v0.8 benchmark report"
If git reports “nothing to commit,” confirm that the files exist and are not excluded by .gitignore.
5  Push the branch
git push -u origin docs/nutcracker-v08-results
6  Sign in to GitHub CLI (first time only)
gh auth login --web
gh auth status
Choose GitHub.com, HTTPS, and browser login. Enter the one-time device code shown in your own terminal at github.com/login/device. Never use a code sent by another person.
7  Open the Pull Request
gh pr create \
  --base main \
  --head docs/nutcracker-v08-results \
  --title "docs: Nutcracker v0.8 benchmark results" \
  --body "Adds preliminary valid-pair A/B benchmark results."
The PR is created on GitHub; the command prints its URL. Alternatively, open github.com/morgalut/nutcracker_0.6.1/pulls and choose New pull request.
8  Review and update the PR
gh pr view --web
gh pr list
gh pr checks
gh pr diff
To update an existing PR, make changes on the same branch, then git add, git commit, and git push. GitHub updates the PR automatically.
Common problems
Message
What to do
Local changes would be overwritten
Commit or stash your changes before switching branches.
No tracking information
Push with git push -u origin <branch>; no merge is required.
gh auth login required
Run gh auth login --web and complete browser authorization.
No pull requests found
Check git push succeeded and run gh pr list --head <branch> --state all.
Benchmark files missing after stash
Untracked files may be under stash@{0}^3; inspect git ls-tree before restoring.

Safety reminder: keep documentation-only PRs separate from source-code changes. Do not use git reset --hard or git clean -fd to solve branch problems unless you deliberately intend to delete work.
