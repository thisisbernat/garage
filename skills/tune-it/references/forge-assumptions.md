# Forge assumption catalogue (GitHub -> GitLab)

Reference mappings used by `tune-it --forge gitlab` to adapt a skill written for GitHub so it runs cleanly against GitLab. Read this file only when `--forge gitlab` is active.

## Contents

- [Verification level and trust](#verification-level-and-trust)
- [Marker sweep pattern](#marker-sweep-pattern)
- [1. CLI invocations](#1-cli-invocations)
- [2. API paths and fields](#2-api-paths-and-fields)
- [3. Vocabulary](#3-vocabulary)
- [4. Reference syntax](#4-reference-syntax)
- [5. Review and approval model](#5-review-and-approval-model)
- [6. CI and checks](#6-ci-and-checks)
- [7. Repository conventions and URLs](#7-repository-conventions-and-urls)

## Verification level and trust

The seven kinds are the rule and the tables below are the seeded lookup data. If you encounter a GitHub assumption not listed in a table, judge it against GitLab and include it in your report.

Trust calibration by kind:
- **Kind 1 (CLI invocations)**: checked against `gh 2.100.0` and `glab 1.116.0` `--help` output.
- **Kind 2 (API paths and fields)**: checked on the GitLab REST API v4 side.
- **Kinds 5 and 6 (Review model, CI)**: unchecked against a live project. GitLab approval rules and Code Owners enforcement vary by licence tier, and `.gitlab-ci.yml` keywords evolve between releases — verify rows you rely on against the target project or installed `glab --help`.

Tier definitions and the `<!-- tune-it: ... -->` stop-marker rule for `none` live in `SKILL.md`.

## Marker sweep pattern

Use this pattern in step 1 (initial sweep) and step 6 (residual sweep):

```sh
grep -rnIiE "\bgh\b|github|\brepos/|pull[-_ ]?requests?|\bPRs?\b|(^|[^&])#[0-9]{1,5}\b|\bactions/(cache|checkout|download|github-script|runs|setup|upload)|runs-on|\buses:|continue-on-error|workflow_dispatch|workflow runs?|\bsecrets\.|check[-_ ]?(runs?|suites?)|status[-_ ]?checks?|CODEOWNERS|dependabot|codespaces?|(base|head) branch|(base|head)(\.(ref|sha)|_?ref)|html_url|isDraft|mergeable|mergeStateStatus|requested_reviewers|reviewRequests|reviewDecision|state.{0,6}\bopen\b|changes[_ ]requested|request(ed|s|ing)? changes|approving reviews?|branch protection|merge[-_ ](queue|group)|(squash|rebase) and merge" "<dir>"
```

With ripgrep, pass the same pattern as `rg -ni --hidden --no-ignore -e "<pattern>" "<dir>"`: there `-E` means encoding, and the default run skips `.github/`.

Expect broad hits on skills that mention pull requests or issue numbers, plus the odd three-digit hex colour; most resolve quickly on reading. Also inspect prose for assumptions that carry none of these tokens, such as "auto-merge" or "organisation", which are left out because GitLab or ordinary English uses them too.

## 1. CLI invocations

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| `gh pr create` | `glab mr create` | exact |
| `gh pr create --draft` | `glab mr create --draft` | exact |
| `gh pr create --fill` | `glab mr create --fill` | exact |
| `gh pr list` | `glab mr list` | exact |
| `gh pr view <n>` | `glab mr view <iid>` | exact |
| `gh pr view <n> --json <fields>` | `glab mr view <iid> -F json` | approximate |
| `gh pr diff <n>` | `glab mr diff <iid>` | exact |
| `gh pr checkout <n>` | `glab mr checkout <iid>` | exact |
| `gh pr ready <n>` | `glab mr update <iid> --ready` | exact |
| `gh pr edit <n> --title <t> --body <b>` | `glab mr update <iid> --title <t> --description <b>` | exact |
| `gh pr edit <n> --add-reviewer <u>` | `glab mr update <iid> --reviewer +<u>` | exact |
| `gh pr comment <n> --body <t>` | `glab mr note create <iid> -m <t>` | exact |
| `gh pr review <n> --approve` | `glab mr approve <iid>` | exact |
| `gh pr review <n> --request-changes --body <t>` | `glab mr note create <iid> -m <t>`, left unresolved | approximate |
| `gh pr review <n> --comment --body <t>` | `glab mr note create <iid> -m <t>` | approximate |
| `gh pr merge <n>` | `glab mr merge <iid>` | exact |
| `gh pr merge <n> --squash` | `glab mr merge <iid> --squash` | exact |
| `gh pr merge <n> --delete-branch` | `glab mr merge <iid> --remove-source-branch` | approximate |
| `gh pr merge <n> --auto` | `glab mr merge <iid> --auto-merge` | approximate |
| `gh pr close <n>` / `gh pr reopen <n>` | `glab mr close <iid>` / `glab mr reopen <iid>` | exact |
| `gh pr checks <n>` | `glab ci get --merge-request <iid> --with-job-details` | approximate |
| `gh issue <verb>` | `glab issue <verb>` | exact |
| `gh run list` | `glab ci list` | approximate |
| `gh run view <id>` | `glab ci get --pipeline-id <id>` | approximate |
| `gh run watch <id>` | `glab ci status --live`, or `--wait` for no TTY | approximate |
| `gh run rerun <id>` | `glab ci retry <job-id>` | approximate |
| `gh run view --log` | `glab ci trace <job-id>` | approximate |
| `gh workflow run <name>` | `glab ci run` | approximate |
| `gh api <endpoint>` | `glab api <endpoint>` | approximate |
| `gh repo view` | `glab repo view` | exact |
| `gh release create <tag>` | `glab release create <tag>` | exact |
| `gh auth status` | `glab auth status` | exact |
| `gh gist create` | `glab snippet create` | approximate |

Key shortfalls to report:
- **`--json <fields>` vs `-F json`**: `gh` selects named fields and rejects unknown ones; `glab` returns the whole JSON object. Downstream consumers receive a wider object and lose field-name validation (`--jq` survives on both `gh pr view` and `glab mr view`).
- **`gh api` vs `glab api`**: `glab api` has no `--jq` flag (pipe output to `jq` instead) and no `-R` repo override (`:id` resolves from the current git checkout; calls targeting another project must URL-encode the project path with `%2F` in the endpoint).
- **`--request-changes`**: `glab mr` offers `approve` and `revoke` with no changes-requested verdict. Leaving an unresolved note/thread carries the objection without guaranteeing a merge block (GitLab blocks only if the project requires all threads to be resolved, and the author can resolve threads).
- **`--delete-branch` vs `--remove-source-branch`**: `gh` deletes both local and remote branches; `glab` deletes only the remote source branch, leaving the local branch in the checkout.
- **`--auto` vs `--auto-merge`**: GitHub's `--auto` requires the repository's auto-merge setting and waits on all branch protection rules; GitLab's `--auto-merge` arms only while a pipeline or merge check is pending (and on older GitLab versions waits only for the pipeline to succeed rather than all merge checks).
- **`gh pr checks` vs `glab ci get`**: GitHub returns a flat pass/fail check list; GitLab returns a staged pipeline with `allow_failure`, `manual`, and `skipped` job states that do not map to binary pass/fail.
- **`gh run rerun` vs `glab ci retry`**: `gh` reruns the full workflow run; `glab ci retry` retries one job (`<job-id>`), not the whole pipeline.

## 2. API paths and fields

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| `repos/{owner}/{repo}/pulls` | `projects/:id/merge_requests` | exact |
| `repos/{owner}/{repo}/pulls/{n}` | `projects/:id/merge_requests/:iid` | exact |
| `repos/{owner}/{repo}/issues/{n}/comments` (on a pull request) | `projects/:id/merge_requests/:iid/notes` | approximate |
| `repos/{owner}/{repo}/issues/{n}/comments` (on an issue) | `projects/:id/issues/:issue_iid/notes` | approximate |
| `repos/{owner}/{repo}/pulls/{n}/comments` | `projects/:id/merge_requests/:iid/discussions` | approximate |
| `repos/{owner}/{repo}/pulls/{n}/reviews` | `projects/:id/merge_requests/:iid/approvals` | approximate |
| `repos/{owner}/{repo}/commits/{sha}/check-runs` | `projects/:id/pipelines/:pipeline_id/jobs` | approximate |
| `repos/{owner}/{repo}/actions/runs` | `projects/:id/pipelines` | approximate |
| `{owner}/{repo}` as a path segment | `:id`, or the project path with `/` encoded as `%2F` | approximate |
| `number` | `iid` | approximate |
| `state: "open"` | `state: "opened"` | exact |
| `state` values `open`, `closed` | `opened`, `closed`, `merged`, `locked` | approximate |
| `mergeable`, `mergeable_state` | `detailed_merge_status` | approximate |
| `head.ref` / `base.ref` | `source_branch` / `target_branch` | exact |
| `head.sha` | `sha`, or `diff_refs.head_sha` for a diff-comment anchor | approximate |
| `html_url` | `web_url` | exact |
| `user` | `author` | exact |
| `requested_reviewers` | `reviewers` | exact |
| `draft` | `draft` | exact |
| `body` (on a pull request) | `description` | exact |
| `merge_commit_sha` | `merge_commit_sha` | exact |
| `?per_page=100&page=N` | `glab api --paginate` (CLI flag outside the endpoint), or keep `?per_page=100&page=N` for direct REST/`curl` calls | approximate |

Key shortfalls to report:
- **`number` vs `iid`**: GitLab merge requests carry both an instance-global `id` and a project-local `iid` (the number shown in URLs and CLI commands). Substituting `number` with `id` runs cleanly and targets the wrong merge request or 404s.
- **`state`**: GitLab spells open MRs `"opened"` (literal checks for `"open"` match nothing) and treats `"merged"` as a distinct state rather than `"closed"` plus a non-null `merged_at`.
- **`mergeable` vs `detailed_merge_status`**: GitHub's `mergeable` is a nullable boolean; GitLab's `detailed_merge_status` is a string enum (where `"mergeable"` is one value among project-configured blockers such as `"not_approved"`, `"discussions_not_resolved"`, `"ci_must_pass"`). Boolean truthiness breaks.
- **Comments vs discussions**: GitHub serves both issue comments and pull request conversation comments through `issues/{n}/comments` and puts diff review comments on `pulls/{n}/comments`; GitLab separates issue notes (`projects/:id/issues/:issue_iid/notes`) from merge request notes (`projects/:id/merge_requests/:iid/notes`) — branch on context (and tier as `none` when ambiguous, matching Kind 4's `#123` rule) — and splits flat `notes` from threaded `discussions` (where a discussion holds one or more notes and optional diff `position` anchored via `diff_refs`).
- **Pagination (`?per_page=100&page=N` vs `--paginate`)**: `--paginate` is a `glab api` CLI flag placed outside the endpoint string, not a URL query parameter; substituting it inside a quoted endpoint or `curl` URL produces a malformed URL. Direct REST/`curl` calls keep `?per_page=100&page=N`, which GitLab REST API v4 accepts natively.

## 3. Vocabulary

Rewrite vocabulary and reference syntax wherever they appear (prose included) during step 4 rather than deferring them to step 5.

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| pull request | merge request | exact |
| PR, PRs | MR, MRs | exact |
| the base branch | the target branch | exact |
| the head branch | the source branch | exact |
| repository owner, `owner/repo` | group (or namespace) and project path | approximate |
| organisation | group | approximate |
| checks, status checks | pipeline, jobs | approximate |
| a check run | a job | approximate |
| GitHub Actions, a workflow, a workflow run | GitLab CI, a pipeline | approximate |
| a review | an approval, or a thread (depending which half is meant) | approximate |
| request changes | leave the thread unresolved | approximate |
| squash and merge | merge with `--squash` | exact |
| rebase and merge | merge with `--rebase` | exact |
| a draft pull request | a draft merge request (`Draft: ` title prefix) | exact |
| resolve a conversation | resolve a thread | exact |
| a fork | a fork | exact |
| a milestone, a label, an assignee | a milestone, a label, an assignee | exact |

Key shortfalls to report:
- **"Review"**: GitHub bundles verdict and comments into one review object; GitLab separates approvals from discussion threads. Substitute whichever half the surrounding step actually performs.
- **"Organisation" / `owner/repo`**: GitHub namespaces are single-level; GitLab groups nest arbitrarily (for example, `acme/apps/web`), so parsers assuming a single `/` segment mis-parse nested project paths.

## 4. Reference syntax

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| `#123` meaning a pull request | `!123` | exact |
| `#123` meaning an issue | `#123` | exact |
| `owner/repo#123` | `group/project#123` or `group/project!123` | approximate |
| `@username` | `@username` | exact |
| `Closes #123`, `Fixes #123`, `Resolves #123` | same keywords (`#` for an issue) | exact |
| `GH-123` meaning a pull request | `!123` | exact |
| `GH-123` meaning an issue | `#123` | exact |

Key rules:
- **Context decides `#123` and `GH-123`**: GitHub shares one sequence for issues and pull requests (and `GH-123` is an alias for `#123`); GitLab separates `#123` (issue) from `!123` (merge request) and does not recognize `GH-123`. Leaving a pull-request `#123` unchanged renders and links to the wrong object, and converting an issue `GH-123` to `!123` points at a merge request instead. Convert to `!123` when surrounding text clearly refers to a pull request, merge commit, or review; use `#123` when it refers to an issue or bug.
- **Ambiguous `#123` or `GH-123` is `none`**: When the file does not reveal whether a bare `#123` or `GH-123` is an issue or a pull request, mark it as `none` rather than guessing and note the ambiguity in the report.
- **Posted text**: When a step posts a reference into a comment or description, prefer full URLs over short sigils (`!123`, `#123`), because short references depend on project context and render as literal text on group-level items. (Other GitLab sigils for context: `%` milestone, `&` epic, `$` snippet, `~` label.)

## 5. Review and approval model

Unchecked against a live project; approval rules and Code Owners enforcement depend on GitLab licence tier.

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| review with state `APPROVED` | an approval | exact |
| review with state `CHANGES_REQUESTED` | an unresolved thread | approximate |
| review with state `COMMENTED` | a thread | approximate |
| dismiss a review | `glab mr revoke <iid>` | approximate |
| required number of approving reviews | approval rule with `approvals_required` | approximate |
| `CODEOWNERS` at `.github/CODEOWNERS` | `CODEOWNERS` at root or `.gitlab/CODEOWNERS` | exact |
| code-owner review required by branch protection | Code Owners approval rule on a protected branch | approximate |
| resolved review conversation | resolved thread | exact |
| "all conversations must be resolved" | project's "all threads must be resolved" setting | exact |
| branch protection rule | protected branch plus approval rule | approximate |
| merge queue | nothing | none |
| auto-merge | `glab mr merge <iid> --auto-merge` | approximate |

Key shortfalls to report:
- **`CHANGES_REQUESTED` veto loss**: On GitHub, a changes-requested review blocks merging until dismissed or superseded; on GitLab, an unresolved thread blocks only when the project enables "all threads must be resolved", and any participant (including the author) can resolve it.
- **`CODEOWNERS` enforcement**: Same filename, different gate — on GitLab, Code Owners approval rules require a paid tier, and without it the file is advisory only.
- **Merge queue**: Tier `none`. GitLab merge trains have different mechanics and failure modes and are not a drop-in substitute; place a stop-marker rather than substituting.
- **Auto-merge**: GitHub's auto-merge requires a repository opt-in and waits on all branch protection rules; GitLab's `--auto-merge` arms only while a pipeline or merge check is pending (and on older GitLab versions waits only for the pipeline to succeed).

## 6. CI and checks

Unchecked against a live project; verify `.gitlab-ci.yml` keywords against the target GitLab version when relying on them.

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| `.github/workflows/<name>.yml` | `.gitlab-ci.yml` | approximate |
| `jobs:` | `stages:` plus one job per key | approximate |
| `steps:` inside a job | `script:` | approximate |
| `runs-on: ubuntu-latest` | `image:` plus runner `tags:` | approximate |
| `uses: actions/checkout@v4` | drop the step (GitLab CI clones before `script:` runs) | exact |
| `uses: <any other action>` | nothing (packaged GitHub Action) | none |
| `continue-on-error: true` | `allow_failure: true` | exact |
| `needs: [<job>]` | `needs: [<job>]` | approximate |
| `if: <expr>` | `rules: - if: <expr>` | approximate |
| `on: push` / `on: pull_request` | `rules:` on `$CI_PIPELINE_SOURCE` | approximate |
| `workflow_dispatch` | manual job or pipeline trigger | approximate |
| `${{ secrets.FOO }}` | `$FOO` (masked CI/CD variable) | approximate |
| `${{ github.sha }}`, `GITHUB_SHA` | `$CI_COMMIT_SHA` | exact |
| `GITHUB_REF_NAME` | `$CI_COMMIT_REF_NAME` | exact |
| `GITHUB_REPOSITORY` | `$CI_PROJECT_PATH` | exact |
| `GITHUB_RUN_ID` | `$CI_PIPELINE_ID` | exact |
| `GITHUB_ACTOR` | `$GITLAB_USER_LOGIN` | exact |
| `GITHUB_TOKEN` | `$CI_JOB_TOKEN` | approximate |
| matrix strategy | `parallel: matrix:` | approximate |
| `actions/upload-artifact` | `artifacts: paths:` | approximate |
| required status check | pipeline job required to pass | approximate |

Key shortfalls to report:
- **`uses:` split**: `actions/checkout` is `exact` by deletion because GitLab CI already clones the repo before `script:` runs. Any other `uses:` action is `none` — GitLab has no Actions registry, so keep the line with a stop-marker noting which tool the job needs.
- **`needs:` ordering**: Same keyword, different semantics — GitHub `needs:` orders jobs sequentially, whereas GitLab `needs:` builds a DAG that can start a job *earlier* than its stage order.
- **`GITHUB_TOKEN` vs `$CI_JOB_TOKEN`**: Both are short-lived job tokens, but their API permission scopes differ; API calls that worked with `GITHUB_TOKEN` may authenticate and be refused under `$CI_JOB_TOKEN`.

## 7. Repository conventions and URLs

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| `github.com/<owner>/<repo>` | `<host>/<group>/<project>` | approximate |
| `.../pull/<n>` | `.../-/merge_requests/<iid>` | exact |
| `.../issues/<n>` | `.../-/issues/<n>` | exact |
| `.../blob/<ref>/<path>` | `.../-/blob/<ref>/<path>` | exact |
| `.../actions` | `.../-/pipelines` | exact |
| `.../commit/<sha>` | `.../-/commit/<sha>` | exact |
| `api.github.com` | `<host>/api/v4` | exact |
| `raw.githubusercontent.com/<o>/<r>/<ref>/<path>` | `<host>/<group>/<project>/-/raw/<ref>/<path>` | exact |
| `codeload.github.com/<o>/<r>/tar.gz/<sha>` | `<host>/<group>/<project>/-/archive/<sha>/<project>-<sha>.tar.gz` | approximate |
| `.github/PULL_REQUEST_TEMPLATE.md` | `.gitlab/merge_request_templates/<name>.md` | approximate |
| `.github/ISSUE_TEMPLATE/` | `.gitlab/issue_templates/` | approximate |
| `.github/CODEOWNERS` | `CODEOWNERS` or `.gitlab/CODEOWNERS` | exact |
| `.github/dependabot.yml` | nothing equivalent | none |
| GitHub Discussions | nothing | none |
| GitHub Projects | GitLab issue board | approximate |
| GitHub Pages | GitLab Pages | approximate |
| Codespaces | nothing | none |

Key shortfalls to report:
- **`/-/` route separator**: GitLab separates the project path from sub-routes with `/-/` so a group named `issues` or `merge_requests` does not collide. Omitting `/-/` causes 404s or hits the wrong project.
- **Split config directories**: GitHub keeps workflows, templates, and `CODEOWNERS` under `.github/`; GitLab splits them across `.gitlab-ci.yml` at the repo root, `.gitlab/` for named templates (a directory rather than one default PR template file), and `CODEOWNERS` at the root or `.gitlab/`. Any glob over `.github/**` has no single-directory equivalent.
