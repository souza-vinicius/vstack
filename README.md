# vstack

Curated multi-agent engineering skills packaged as a single-source plugin for **Claude Code**, **OpenAI Codex**, **Cursor**, **Google Antigravity**, **Hermes Agent**, **Manus**, and **Devin**.

Every client consumes the same canonical `skills/` tree — platform-specific adapters are thin manifests at the repository root, with no duplicated skill instructions.

## Included skills

| Skill | What it does |
| --- | --- |
| `dependabot-prs` | Triages open Dependabot PRs by risk, reviews changelogs against actual usage, batches healthy updates into one combined PR (`Closes #N` only for fully included PRs), merges only on explicit user authorization, and schedules resumption for release-age holds. |
| `ci-makefile-parity` | Keeps CI providers (CircleCI, GitHub Actions, GitLab CI) as a thin wrapper over `Makefile` targets so local runs match CI flag-for-flag, with an audit script (`scripts/audit_ci_make.py`) and fallback workflow when CI runners/credits are unavailable. |
| `git-pr-autopilot` | Drives the full GitHub Pull Request lifecycle: branch sync, local validation (pre-push gates, Git hooks, monorepo workspace discovery), read-only `prepare-pr`, push-guarded `ship`, non-blocking `check-once`, and bounded review thread resolution. |
| `pr-review-triage` | Classifies automated/bot PR review comments (Kilo, CodeRabbit, Copilot, Greptile, etc.) into `RESOLVABLE` / `DEFENSIBLE` / `OVERRULE` before replying, requiring inline code evidence rather than hand-waving with `"intentional"`. Pairs directly with `git-pr-autopilot`. |
| `macos-maintenance` | Read-only macOS RAM reconciliation (separating process footprint, file cache via `mincore`, compressor, and swap without double-counting), login/LaunchAgent auditing, and interactive app/Homebrew cleanup. |

## Platform support & installation

### Claude Code

Uses `.claude-plugin/marketplace.json` and `.claude-plugin/plugin.json`:

```bash
claude plugin marketplace add souza-vinicius/vstack
claude plugin install vstack@vstack-marketplace
```

Or inside a Claude Code session:

```text
/plugin marketplace add souza-vinicius/vstack
/plugin install vstack@vstack-marketplace
/reload-plugins
```

Local development:

```bash
claude --plugin-dir ~/code/vstack
```

### OpenAI Codex

Uses `.agents/plugins/marketplace.json` and `.codex-plugin/plugin.json`:

```bash
codex plugin marketplace add souza-vinicius/vstack
codex plugin add vstack@vstack-marketplace
```

Local development:

```bash
codex plugin marketplace add ~/code/vstack
```

### Cursor

Uses `.cursor-plugin/marketplace.json` and `.cursor-plugin/plugin.json`:

* **Local plugin install**:
  ```bash
  python3 scripts/install.py --target cursor-plugin
  ```
  Then reload Cursor (`Developer: Reload Window`).
* **Team / Enterprise Marketplace**: import `https://github.com/souza-vinicius/vstack` under **Plugins → Team Marketplaces**, then install `vstack`.
* **Skills-only fallback**: `python3 scripts/install.py --target cursor`.

### Google Antigravity

Uses `.antigravity-plugin/plugin.json`:

```bash
agy plugin install https://github.com/souza-vinicius/vstack.git
agy plugin list
```

Local development:

```bash
agy plugin validate --strict ~/code/vstack
agy plugin install ~/code/vstack
```

### Hermes Agent

Uses `plugin.yaml` + `__init__.py` (registers all 5 bundled skills as `vstack:<skill>`):

```bash
hermes plugins install souza-vinicius/vstack
hermes plugins enable vstack
```

Local development:

```bash
hermes plugins doctor ~/code/vstack --ci
hermes plugins validate ~/code/vstack
python3 scripts/install.py --target hermes-plugin
```

### Devin

Uses `.devin-plugin/plugin.json` (intentionally omits root `AGENTS.md` so repository authoring notes never leak into user sessions):

```bash
devin plugins install souza-vinicius/vstack
```

Local development:

```bash
devin plugins install --local ~/code/vstack
```

Devin Cloud users can also add `souza-vinicius/vstack` from **Customize → Plugins → Add plugin → From repository**.

### Manus

Manus loads Agent Skills via ZIP upload or `~/.manus/user-skills/`:

* **Manus Web UI (ZIP upload)**:
  ```bash
  make package-manus
  ```
  This creates clean ZIP bundles in `dist/` (`dist/vstack-manus-skills.zip` plus one ZIP per skill). Upload under **Settings → Skills → + Add → Upload**.
* **Local Manus desktop/CLI**:
  ```bash
  python3 scripts/install.py --target manus
  ```

### Universal (`npx skills`)

Any Agent Skills-compatible client can also install directly from GitHub:

```bash
npx skills add souza-vinicius/vstack
```

## Development & validation

```bash
make check          # Runs scripts/validate.py + pytest + Ruby collector tests
make package-manus  # Generates clean ZIP archives in dist/ for Manus upload
```

Native CLI checks (when installed locally):

```bash
claude plugin validate --profile directory .
agy plugin validate --strict .
hermes plugins doctor . --ci
hermes plugins validate .
```

## Repository structure

```text
vstack/
├── .agents/plugins/marketplace.json   # Codex marketplace catalog
├── .antigravity-plugin/plugin.json    # Google Antigravity manifest
├── .claude-plugin/                    # Claude Code manifest + marketplace
├── .codex-plugin/plugin.json          # Codex manifest
├── .cursor-plugin/                    # Cursor manifest + marketplace
├── .devin-plugin/plugin.json          # Devin manifest
├── plugin.yaml & __init__.py          # Native Hermes plugin adapter
├── assets/logo.svg                    # Shared plugin icon
├── skills/                            # Canonical SKILL.md directories (5 skills)
├── scripts/                           # validate.py & install.py (incl. Manus ZIP)
├── tests/                             # Unit tests (outside runtime skill trees)
└── evals/                             # Behavioral eval suites (outside runtime skill trees)
```

## License

MIT
