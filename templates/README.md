# Templates

Text that you copy into your own Android app repository and then own. These
files are not toolkit assets: no skill or agent loads them, and they are not
installed by the plugin.

| File | What it is | How to use it |
|---|---|---|
| [consumer-claude-guidance.md](consumer-claude-guidance.md) | A section of project instructions for an app that uses the toolkit: install method and names, entry commands, which capability to use, working rules and project facts | Merge the section into your app's existing `CLAUDE.md` and replace each `<placeholder>`. Do not replace your file with it, and do not copy the toolkit's own `.claude/CLAUDE.md`, which is for toolkit maintainers |
| [ci/github-actions-aat-checks.yml](ci/github-actions-aat-checks.yml) | A GitHub Actions workflow that runs the deterministic `aat` checks on your project | Copy it to `.github/workflows/aat-checks.yml` |
| [ci/gitlab-ci-aat-checks.yml](ci/gitlab-ci-aat-checks.yml) | The same checks for GitLab CI/CD | Copy it to a file such as `ci/aat-checks.yml` and name it in the `include:` of `.gitlab-ci.yml` |
| [ci/Jenkinsfile.aat-checks](ci/Jenkinsfile.aat-checks) | The same checks as a Jenkins declarative pipeline | Use it as `Jenkinsfile`, or as the script path of a pipeline job |

`aat init` writes a shorter managed section into your `CLAUDE.md` for you;
see [docs/installation.md](../docs/installation.md#onboard-a-project-with-aat-init).

The CI templates start no model and need no secret. Before the first run,
replace every value in angle brackets, including the full commit id of the
toolkit revision you reviewed. What each template runs, what a passing run
proves and how to customize it are in
[docs/ci-templates.md](../docs/ci-templates.md).
