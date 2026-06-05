# GitHub Bootstrap and PR Oversight

This repo is set up for a branch + PR workflow.

## 1) Create a public GitHub repo

Create an empty public repository in GitHub, for example `ollama-agent-team`.
Do not add README, .gitignore, or license from the UI because this repo already has files.

## 2) Add remote and push branches

```bash
git remote add origin https://github.com/<your-username>/ollama-agent-team.git
git push -u origin main
git push -u origin feat/pr-oversight-bootstrap
```

## 3) Open a PR with oversight

Open a PR from `feat/pr-oversight-bootstrap` into `main`.
Use the PR template and request review before merge.

## 4) Enable branch protection on main

In GitHub Settings -> Branches -> Add branch protection rule for `main`:

- Require a pull request before merging
- Require approvals: 1 or more
- Dismiss stale approvals when new commits are pushed
- Require status checks to pass before merging
- Require conversation resolution before merging
- Restrict who can push to matching branches (optional)

## 5) Recommended repo settings

- Enable "Automatically delete head branches"
- Enable Dependabot alerts
- Enable secret scanning (if available)

## 6) Day-to-day workflow

```bash
git checkout main
git pull --ff-only
git checkout -b feat/<short-topic>
# make changes
git add .
git commit -m "feat: describe change"
git push -u origin feat/<short-topic>
# open PR and merge after approval
```
