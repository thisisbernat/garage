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
- **Kind 1 (CLI invocations)**: checked against `gh 2.108.0` and `glab 1.141.0` `--help` output. Rows that need a recent `glab` say so; run `glab <command> --help` before relying on them with an older one.
- **Kind 2 (API paths and fields)**: checked against the GitLab REST API v4 documentation.
- **Kinds 5 and 6 (Review model, CI)**: checked against the GitLab documentation, not against a live project. GitLab approval rules, Code Owners, and merge trains vary by licence tier, and `.gitlab-ci.yml` keywords evolve between releases — verify rows you rely on against the target project or installed `glab --help`.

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
| `gh pr create --title <t> --body <b>` | `glab mr create --title <t> --description <b> --yes` | exact |
| `gh pr create --base <b> --head <h>` | `glab mr create --target-branch <b> --source-branch <h>` | exact |
| `gh pr create --draft` | `glab mr create --draft` | exact |
| `gh pr create --fill` | `glab mr create --fill --yes` | approximate |
| `gh pr list` | `glab mr list` | exact |
| `gh pr list --state all --head <h> --base <b> --limit <n>` | `glab mr list --all --source-branch <h> --target-branch <b> --per-page <n>` | approximate |
| `gh pr view <n>` | `glab mr view <iid>` | exact |
| `gh pr view <n> --json <fields>` | `glab mr view <iid> -F json` | approximate |
| `gh pr diff <n>` | `glab mr diff <iid> --raw` | exact |
| `gh pr checkout <n>` | `glab mr checkout <iid>` | exact |
| `gh pr ready <n>` | `glab mr update <iid> --ready` | exact |
| `gh pr edit <n> --title <t> --body <b>` | `glab mr update <iid> --title <t> --description <b>` | exact |
| `gh pr edit <n> --add-reviewer <u>` | `glab mr update <iid> --reviewer +<u>` | exact |
| `gh pr comment <n> --body <t>` | `glab mr note create <iid> -m <t> --resolvable=false` | exact |
| `gh pr review <n> --approve` | `glab mr approve <iid>` | exact |
| `gh pr review <n> --request-changes --body <t>` | `glab mr note draft create <iid> -m <t>`, then `glab mr note draft publish <iid> --reviewer-state requested_changes --yes` | approximate |
| `gh pr review <n> --comment --body <t>` | `glab mr note create <iid> -m <t> --resolvable=false` | approximate |
| `gh pr merge <n> --merge` | `glab mr merge <iid> --auto-merge=false --yes` | approximate |
| `gh pr merge <n> --squash` / `--rebase` | `glab mr merge <iid> --squash` / `--rebase`, plus `--auto-merge=false --yes` | approximate |
| `gh pr merge <n> --match-head-commit <sha>` | `glab mr merge <iid> --sha <sha>`, plus `--auto-merge=false --yes` | exact |
| `gh pr merge <n> --delete-branch` | `glab mr merge <iid> --remove-source-branch` | approximate |
| `gh pr merge <n> --auto` | `glab mr merge <iid> --auto-merge --yes` | approximate |
| `gh pr close <n>` / `gh pr reopen <n>` | `glab mr close <iid>` / `glab mr reopen <iid>` | exact |
| `gh pr checks <n>` | `glab ci get --merge-request <iid> --with-job-details` | approximate |
| `gh issue list`, `view`, `create`, `close`, `reopen` | `glab issue` with the same verb | approximate |
| `gh issue comment <n> --body <t>` | `glab issue note <iid> -m <t>` | exact |
| `gh issue edit <n> --title <t> --body <b>` | `glab issue update <iid> --title <t> --description <b>` | exact |
| `gh run list` | `glab ci list` | approximate |
| `gh run view <id>` | `glab ci get --pipeline-id <id>` | approximate |
| `gh run watch <id>` | `glab ci status --live --pipeline-id <id>`, or `--wait` for no TTY | approximate |
| `gh run rerun <id> --failed` | `glab api --method POST projects/:id/pipelines/<id>/retry` | approximate |
| `gh run rerun --job <job-id>` | `glab ci retry <job-id>` | approximate |
| `gh run rerun <id>` (every job) | `glab ci run --branch <ref>` | approximate |
| `gh run view --log` | `glab ci trace <job-id>` | approximate |
| `gh workflow run <name>` | `glab ci run` | approximate |
| `gh api <endpoint>` | `glab api <endpoint>` | approximate |
| `gh repo view` | `glab repo view` | exact |
| `gh release create <tag>` | `glab release create <tag>` | approximate |
| `gh auth status` | `glab auth status` | exact |
| `gh gist create <file>` | `glab snippet create --personal --title <t> <file>` | approximate |

Key shortfalls to report:
- **`--json <fields>` vs `-F json`**: `gh` selects named fields and rejects unknown ones; `glab` returns the whole JSON object. Downstream consumers receive a wider object, lose field-name validation, and must read the GitLab field names from Kind 2. `glab issue list` is the exception: there JSON is `--output json`, because `-F` picks `details`, `ids`, or `urls`.
- **`--jq`**: `glab 1.141.0` takes `--jq` on `mr view`, `mr list`, `ci get`, and `api`; `glab 1.116.0` has it on none of them. Pipe to `jq` when the installed version is unknown.
- **Short flags and `--head` change meaning**: `gh pr create -b` is the body while `glab mr create -b` is the target branch, and `gh pr create --head` is a branch while `glab mr create --head` is a repository. Write long flags when converting.
- **`--limit <n>` vs `--per-page <n>`**: the GitLab value is a page size capped at 100, not a total; page on with `--page`.
- **`gh pr create --fill`**: `glab mr create --fill` also pushes the branch; add `--push=false` when the skill pushes it in a step of its own.
- **`gh pr comment` vs `glab mr note create`**: `glab` opens a resolvable thread by default, which blocks the merge in projects that require all threads to be resolved. `--resolvable=false` posts the plain comment that `gh` does.
- **`gh issue` verbs**: `--body` becomes `--description`, and `glab issue close` takes no `--comment` or `--reason` (post the comment first with `glab issue note`). `develop`, `lock`, `pin`, and `transfer` have no `glab issue` verb; tier each on what the step needs.
- **`gh release create`**: `glab` updates a release that already exists, where `gh` fails (add `--no-update` to keep that), names the title `--name`, and has no `--draft`, `--prerelease`, or `--generate-notes`.
- **`gh api` vs `glab api`**: `{owner}/{repo}` placeholders become `:id`, and `glab api` has no `-R` repo override (`:id` resolves from the current git checkout; calls targeting another project must URL-encode the project path with `%2F` in the endpoint).
- **`gh pr merge` vs `glab mr merge`**: `--auto-merge` is on by default in `glab`, so a bare `glab mr merge` on a running pipeline schedules the merge and returns with the merge request still open. Pass `--auto-merge=false` wherever `gh` merged at once. The merge method is a project setting: `--merge` has no flag, and `--squash` or `--rebase` can still add a merge commit.
- **`--request-changes`**: the verdict blocks the merge only on Premium and Ultimate, and only from a user who may approve. `glab mr note draft` is experimental and missing from older versions (`1.116.0` lacks it); there, leave a thread with `glab mr note create <iid> -m <t>`, which blocks only if the project requires all threads to be resolved.
- **`--delete-branch` vs `--remove-source-branch`**: `gh` deletes both local and remote branches; `glab` deletes only the remote source branch, leaving the local branch in the checkout.
- **`--auto` vs `--auto-merge`**: GitHub's `--auto` requires the repository's auto-merge setting and waits on all branch protection rules; `glab` arms auto-merge only when the merge request has a pipeline, and without one it tries to merge at once. Before GitLab 17.7, auto-merge may wait for the pipeline alone rather than all merge checks.
- **`gh pr checks` vs `glab ci get`**: GitHub returns a flat pass/fail check list; GitLab returns a staged pipeline with `allow_failure`, `manual`, and `skipped` job states that do not map to binary pass/fail. `gh pr checks` also exits non-zero on failed (1) or pending (8) checks, while `glab ci get` exits 0 either way; for an exit code use `glab ci status --wait`, which fails when the pipeline does.
- **`gh run watch <id>`**: `--pipeline-id` needs a recent `glab` (`1.116.0` lacks it); without it, `glab ci status` follows the latest pipeline of a branch.
- **`gh run rerun`**: GitLab retries a pipeline's failed and canceled jobs or a single job, never every job of a finished pipeline. Repeating it all means a new pipeline, with a new ID, on whatever the branch holds now.

## 2. API paths and fields

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| `repos/{owner}/{repo}/pulls` | `projects/:id/merge_requests?state=opened` | exact |
| `repos/{owner}/{repo}/pulls/{n}` | `projects/:id/merge_requests/:iid` | exact |
| `repos/{owner}/{repo}/issues/{n}/comments` (on a pull request) | `projects/:id/merge_requests/:iid/notes` | approximate |
| `repos/{owner}/{repo}/issues/{n}/comments` (on an issue) | `projects/:id/issues/:issue_iid/notes` | approximate |
| `repos/{owner}/{repo}/pulls/{n}/comments` | `projects/:id/merge_requests/:iid/discussions` | approximate |
| `repos/{owner}/{repo}/pulls/{n}/reviews` | `projects/:id/merge_requests/:iid/approvals` | approximate |
| `repos/{owner}/{repo}/commits/{sha}/check-runs` | `projects/:id/repository/commits/:sha/statuses` | approximate |
| `repos/{owner}/{repo}/actions/runs` | `projects/:id/pipelines` | approximate |
| `{owner}/{repo}` as a path segment | `:id`, or the project path with `/` encoded as `%2F` | approximate |
| `number` | `iid` | approximate |
| `state: "open"` | `state: "opened"` | exact |
| `state` values `open`, `closed` | `opened`, `closed`, `merged`, `locked` | approximate |
| `mergeable`, `mergeable_state` | `detailed_merge_status` | approximate |
| `head.ref` / `base.ref` | `source_branch` / `target_branch` | exact |
| `head.sha` | `sha`, or `diff_refs.head_sha` for a diff-comment anchor | approximate |
| `html_url` | `web_url` | exact |
| `user.login` | `author.username` | exact |
| `requested_reviewers` | `reviewers` | approximate |
| `draft` | `draft` | exact |
| `body` (on a pull request) | `description` | exact |
| `merge_commit_sha` | `merge_commit_sha` | approximate |
| `gh --json` names `headRefName` / `baseRefName`, `headRefOid`, `isDraft`, `url` | `source_branch` / `target_branch`, `sha`, `draft`, `web_url` | exact |
| `gh --json` names `mergeable`, `mergeStateStatus` | `detailed_merge_status` | approximate |
| `gh --json` name `reviewDecision` | `projects/:id/merge_requests/:iid/approvals` | approximate |
| `gh --json` name `statusCheckRollup` | `head_pipeline.status` | approximate |
| `?per_page=100&page=N` | `glab api --paginate` (CLI flag outside the endpoint), or keep `?per_page=100&page=N` for direct REST/`curl` calls | approximate |

Key shortfalls to report:
- **`number` vs `iid`**: GitLab merge requests carry both an instance-global `id` and a project-local `iid` (the number shown in URLs and CLI commands). Substituting `number` with `id` runs cleanly and targets the wrong merge request or 404s.
- **Listing merge requests**: GitHub lists open pull requests by default, while GitLab lists every state, so an endpoint without `state=opened` also returns merged and closed ones.
- **`state`**: `gh --json` prints `OPEN`, `CLOSED`, or `MERGED` in capitals, the GitLab API lowercase. GitLab spells open MRs `"opened"` (literal checks for `"open"` match nothing) and treats `"merged"` as a distinct state rather than `"closed"` plus a non-null `merged_at`.
- **`mergeable` vs `detailed_merge_status`**: GitHub's `mergeable` is a nullable boolean; GitLab's `detailed_merge_status` is a string enum (where `"mergeable"` is one value among project-configured blockers such as `"not_approved"`, `"discussions_not_resolved"`, `"ci_must_pass"`). Boolean truthiness breaks.
- **`requested_reviewers`**: GitHub drops a reviewer from the list once they submit a review; GitLab keeps them, so "still in the list" no longer means "has not reviewed".
- **`merge_commit_sha`**: GitHub fills it with a test merge commit while the pull request is open; GitLab leaves it `null` until merged. A squash commit is in `squash_commit_sha`.
- **Comments vs discussions**: GitHub serves both issue comments and pull request conversation comments through `issues/{n}/comments` and puts diff review comments on `pulls/{n}/comments`; GitLab separates issue notes (`projects/:id/issues/:issue_iid/notes`) from merge request notes (`projects/:id/merge_requests/:iid/notes`) — branch on context (and tier as `none` when ambiguous, matching Kind 4's `#123` rule) — and splits flat `notes` from threaded `discussions` (where a discussion holds one or more notes and optional diff `position` anchored via `diff_refs`). Both GitLab lists also carry system notes ("changed the title"); skip entries whose `system` is `true`.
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
| a review | an approval, or a thread (depending on which half is meant) | approximate |
| request changes | request changes (blocks the merge on Premium and Ultimate only) | approximate |
| squash and merge | merge with `--squash` | approximate |
| rebase and merge | merge with `--rebase` | approximate |
| a draft pull request | a draft merge request (`Draft: ` title prefix) | exact |
| resolve a conversation | resolve a thread | exact |
| a fork | a fork | exact |
| a milestone, a label, an assignee | a milestone, a label, an assignee | exact |

Key shortfalls to report:
- **"Review"**: GitHub bundles verdict and comments into one review object; GitLab separates approvals from discussion threads. Substitute whichever half the surrounding step actually performs.
- **"Squash and merge" / "rebase and merge"**: GitHub adds no merge commit for either. GitLab still adds one unless the project's merge method is fast-forward.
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
- **Ambiguous `#123` or `GH-123` is `none`**: When the file does not reveal whether a bare `#123` or `GH-123` is an issue or a pull request, tier it as `none` rather than guessing, give it the ambiguous-reference marker from `SKILL.md` step 4, and note the ambiguity in the report.
- **Posted text**: When a step posts a reference into a comment or description, prefer full URLs over short sigils (`!123`, `#123`), because short references depend on project context and render as literal text on group-level items. (Other GitLab sigils for context: `%` milestone, `&` epic, `$` snippet, `~` label.)

## 5. Review and approval model

Checked against the GitLab documentation, not a live project; approval rules, requested changes, Code Owners, and merge trains depend on the GitLab licence tier.

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| review with state `APPROVED` | an approval | exact |
| review with state `CHANGES_REQUESTED` | a reviewer's requested changes (`detailed_merge_status` is `requested_changes`) | approximate |
| review with state `COMMENTED` | a thread | approximate |
| dismiss a review | `glab mr revoke <iid>` | approximate |
| required number of approving reviews | approval rule with `approvals_required` | approximate |
| `CODEOWNERS` at `.github/CODEOWNERS` | `CODEOWNERS` at root or `.gitlab/CODEOWNERS` | approximate |
| code-owner review required by branch protection | Code Owners approval rule on a protected branch | approximate |
| resolved review conversation | resolved thread | exact |
| "all conversations must be resolved" | project's "all threads must be resolved" setting | exact |
| branch protection rule | protected branch plus approval rule | approximate |
| merge queue | merge train | approximate |
| auto-merge | `glab mr merge <iid> --auto-merge` | approximate |

Key shortfalls to report:
- **`CHANGES_REQUESTED` veto**: On GitHub, a changes-requested review blocks merging where a branch rule requires reviews, until it is dismissed or superseded. GitLab enforces the same verdict only on Premium and Ultimate, and anyone who may merge can bypass it. On Free, only an unresolved thread can block, when the project enables "all threads must be resolved", and the author can resolve it.
- **Dismissing a review**: `glab mr revoke` withdraws only your own approval. To undo somebody else's, they must revoke it, or a project or group bot token must call `PUT projects/:id/merge_requests/:iid/reset_approvals`.
- **`CODEOWNERS`**: Same filename, different gate: GitLab's Code Owners needs Premium or Ultimate and a protected target branch that requires code owner approval. On Free the file does nothing.
- **Merge queue**: A merge train queues merge requests and tests each with the ones ahead of it, but needs Premium or Ultimate and must be enabled in the project. There is no separate enqueue command: merge with auto-merge left on. Where the project has no merge train, nothing queues the merge; say so instead.
- **Auto-merge**: see `--auto` under Kind 1.

## 6. CI and checks

Checked against the GitLab documentation, not a live project; verify `.gitlab-ci.yml` keywords against the target GitLab version when relying on them.

| Foreign (GitHub) | GitLab | Tier |
| --- | --- | --- |
| `.github/workflows/<name>.yml` | `.gitlab-ci.yml` | approximate |
| `jobs:` | `stages:` plus one job per key | approximate |
| `steps:` inside a job | `script:` | approximate |
| `runs-on: ubuntu-latest` | `image:` plus runner `tags:` | approximate |
| `uses: actions/checkout@v4` | drop the step (GitLab CI clones before `script:` runs) | exact |
| `uses: actions/cache` | `cache: paths:` | approximate |
| `uses: <any action without a row here>` | nothing (packaged GitHub Action) | none |
| `continue-on-error: true` on a job | `allow_failure: true` | exact |
| `continue-on-error: true` on a step | ignore that command's exit code inside `script:` | approximate |
| `needs: [<job>]` | `needs: [<job>]` | approximate |
| `if: <expr>` | `rules: - if: <expr>` | approximate |
| `on: push` / `on: pull_request` | `rules:` on `$CI_PIPELINE_SOURCE` | approximate |
| `workflow_dispatch` | manual job or pipeline trigger | approximate |
| `${{ secrets.FOO }}` | `$FOO` (masked CI/CD variable) | approximate |
| `${{ github.sha }}`, `GITHUB_SHA` | `$CI_COMMIT_SHA` | approximate |
| `GITHUB_REF_NAME` | `$CI_COMMIT_REF_NAME` | approximate |
| `GITHUB_HEAD_REF` / `GITHUB_BASE_REF` | `$CI_MERGE_REQUEST_SOURCE_BRANCH_NAME` / `$CI_MERGE_REQUEST_TARGET_BRANCH_NAME` | exact |
| `GITHUB_REPOSITORY` | `$CI_PROJECT_PATH` | exact |
| `GITHUB_RUN_ID` | `$CI_PIPELINE_ID` | exact |
| `GITHUB_ACTOR` | `$GITLAB_USER_LOGIN` | exact |
| `GITHUB_TOKEN` | `$CI_JOB_TOKEN` | approximate |
| matrix strategy | `parallel: matrix:` | approximate |
| `actions/upload-artifact` | `artifacts: paths:` | approximate |
| required status check | pipeline job required to pass | approximate |

Key shortfalls to report:
- **`uses:` split**: `actions/checkout` is `exact` by deletion because GitLab CI already clones the repo before `script:` runs; carry over its `with:` options as variables (`fetch-depth` as `GIT_DEPTH`, `submodules` as `GIT_SUBMODULE_STRATEGY`). An action without a row is `none`: GitLab has no Actions registry, so keep the line with a stop-marker noting which tool the job needs.
- **`needs:` ordering**: Same keyword, different default. GitHub jobs run in parallel unless `needs:` orders them. GitLab jobs wait for every earlier stage unless `needs:` lets them start *sooner*, so give a job that had no `needs:` either the first stage or `needs: []`.
- **`GITHUB_SHA` and `GITHUB_REF_NAME`**: they match on a push. For a pull request, GitHub gives the test merge commit and `<number>/merge`, GitLab the source branch's commit (unless merged results pipelines are on) and its name.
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
| `.github/PULL_REQUEST_TEMPLATE.md` | `.gitlab/merge_request_templates/Default.md` | exact |
| `.github/ISSUE_TEMPLATE/` | `.gitlab/issue_templates/` (Markdown only, no YAML forms) | approximate |
| `.github/CODEOWNERS` | `CODEOWNERS` or `.gitlab/CODEOWNERS` | approximate |
| `.github/dependabot.yml` | nothing equivalent | none |
| GitHub Discussions | nothing | none |
| GitHub Projects | GitLab issue board | approximate |
| GitHub Pages | GitLab Pages | approximate |
| Codespaces | GitLab workspaces (Premium or Ultimate, on your own Kubernetes cluster) | approximate |

Key shortfalls to report:
- **`/-/` route separator**: GitLab separates the project path from sub-routes with `/-/` so a group named `issues` or `merge_requests` does not collide. Omitting `/-/` causes 404s or hits the wrong project.
- **Split config directories**: GitHub keeps workflows, templates, and `CODEOWNERS` under `.github/`; GitLab splits them across `.gitlab-ci.yml` at the repo root, `.gitlab/` for templates (several per project, where `Default.md` is the one applied by default), and `CODEOWNERS` at the root or `.gitlab/`. Any glob over `.github/**` has no single-directory equivalent.
