<p align="center">
  <img src="assets/logo.svg" alt="vstack logo" width="96" height="96" />
</p>

<h1 align="center">vstack</h1>

<p align="center">
  Curated multi-agent engineering skills distributed as a single-source plugin for
  <strong>Claude Code</strong>, <strong>OpenAI Codex</strong>, <strong>Cursor</strong>,
  <strong>Google Antigravity</strong>, <strong>Hermes Agent</strong>,
  <strong>Manus</strong>, and <strong>Devin</strong>.
</p>

<p align="center">
  <a href="https://github.com/souza-vinicius/vstack/actions/workflows/ci.yml">
    <img src="https://github.com/souza-vinicius/vstack/actions/workflows/ci.yml/badge.svg" alt="CI" />
  </a>
  <a href="LICENSE">
    <img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License" />
  </a>
</p>

---

Every supported agent consumes the same canonical `skills/` directory. Platform-specific adapters live as thin manifests at the repository root — zero duplicated skill instructions, zero drift between clients.

## Compatibility matrix

| Client | Adapter / Manifest | Install method |
| --- | --- | --- |
| **Claude Code** | `.claude-plugin/plugin.json` + `.claude-plugin/marketplace.json` | Native plugin marketplace |
| **OpenAI Codex** | `.codex-plugin/plugin.json` + `.agents/plugins/marketplace.json` | Native plugin marketplace |
| **Cursor** | `.cursor-plugin/plugin.json` + `.cursor-plugin/marketplace.json` | Team marketplace or local plugin link |
| **Google Antigravity** | `.antigravity-plugin/plugin.json` | `agy plugin install` |
| **Hermes Agent** | `plugin.yaml` + `__init__.py` | `hermes plugins install` |
| **Devin** | `.devin-plugin/plugin.json` | `devin plugins install` / Customize UI |
| **Manus** | `skills/` + `scripts/install.py` | Web ZIP upload or `~/.manus/user-skills/` |
| **Any Agent Skills client** | `skills/*/SKILL.md` | `npx skills add souza-vinicius/vstack` |

## Included skills

| Skill | Focus | Key capabilities | Requirements |
| --- | --- | --- | --- |
| [`dependabot-prs`](skills/dependabot-prs/SKILL.md) | Dependency maintenance | Inventories open Dependabot PRs by risk, checks changelogs against real code usage, combines healthy updates into one PR (`Closes #N` only for fully included PRs), merges only on explicit authorization, and schedules resumption for release-age holds. | `git`, `gh`, `python3 >= 3.9` |
| [`ci-makefile-parity`](skills/ci-makefile-parity/SKILL.md) | CI & local parity | Keeps CI configs (CircleCI, GitHub Actions, GitLab CI) as thin wrappers over `Makefile` targets so local runs match CI flag-for-flag. Includes `scripts/audit_ci_make.py` and a fallback workflow when CI runners or credits are down. | `make`, `python3` (`uv` or `pyyaml`) |
| [`git-pr-autopilot`](skills/git-pr-autopilot/SKILL.md) | GitHub PR lifecycle | Automates branch sync, local validation (pre-push gates, Git hooks, monorepo workspace discovery), read-only `prepare-pr`, push-guarded `ship`, non-blocking `check-once`, and bounded review thread resolution. | `git`, `gh`, `python3 >= 3.9` (macOS/Linux) |
| [`deep-review`](skills/deep-review/SKILL.md) | Code review | Reviews local changes and GitHub PRs with history, consumers and optional React Native checks. Read-only unless `--write-tests` or `--post` is requested. | Git, Python 3.9+ for line mapping, `gh` for GitHub |
| [`pr-review-triage`](skills/pr-review-triage/SKILL.md) | Bot review triage | Classifies automated review comments (Kilo, CodeRabbit, Copilot, Greptile, etc.) into `RESOLVABLE` / `DEFENSIBLE` / `OVERRULE` before replying, requiring inline code evidence instead of closing threads with `"intentional"`. | `python3 >= 3.9` (`gh` optional) |
| [`macos-maintenance`](skills/macos-maintenance/SKILL.md) | macOS diagnostics | Read-only RAM reconciliation (process footprint, file cache via `mincore`, compressor, and swap without double-counting), LaunchAgent/login-item auditing, and interactive unused app/Homebrew cleanup. | macOS, `ruby >= 2.7` |

### How the skills work together

1. **`ci-makefile-parity`** ensures every CI check has a single local `make` target so agents can reproduce and verify fixes locally.
2. **`dependabot-prs`** triages and batches dependency bumps into a single validated PR instead of fighting lockfile conflicts across dozens of PRs.
3. **`git-pr-autopilot`** drives local validation, PR creation (with explicit push guard), and non-blocking CI + comment polling (`check-once`).
4. **`deep-review`** checks local changes before `git-pr-autopilot` opens a PR or reviews the PR itself.
5. **`pr-review-triage`** plugs directly into `git-pr-autopilot`'s `check-once` JSON output to enforce evidence-backed classification before replying to bot review threads.
5. **`macos-maintenance`** provides safe, read-only local host diagnostics when macOS RAM pressure, background services, or bloated apps slow down development.

---

## Installation

### Prerequisites

* **Git** and **GitHub CLI (`gh`)** authenticated via `gh auth login` (for GitHub/PR skills)
* **Python ≥ 3.9** (macOS/Linux)
* **Ruby ≥ 2.7** (only for `macos-maintenance`)
* **uv** or **PyYAML** (only for `ci-makefile-parity`'s audit script)

---

### Claude Code

**Via CLI (recommended):**

```bash
claude plugin marketplace add souza-vinicius/vstack
claude plugin install vstack@vstack-marketplace
```

**Inside a Claude Code session:**

```text
/plugin marketplace add souza-vinicius/vstack
/plugin install vstack@vstack-marketplace
/reload-plugins
```

**Update:**

```text
/plugin marketplace update vstack-marketplace
```

**Local checkout (development):**

```bash
git clone https://github.com/souza-vinicius/vstack.git ~/code/vstack
claude --plugin-dir ~/code/vstack
```

---

### OpenAI Codex

**Via CLI (recommended):**

```bash
codex plugin marketplace add souza-vinicius/vstack
codex plugin add vstack@vstack-marketplace
```

Start a new Codex session so the skill list refreshes.

**Update:**

```bash
codex plugin marketplace upgrade vstack-marketplace
codex plugin add vstack@vstack-marketplace
```

**Local checkout (development):**

```bash
git clone https://github.com/souza-vinicius/vstack.git ~/code/vstack
codex plugin marketplace add ~/code/vstack
```

---

### Cursor

**Local plugin install (recommended for individual use):**

```bash
git clone https://github.com/souza-vinicius/vstack.git ~/code/vstack
cd ~/code/vstack
python3 scripts/install.py --target cursor-plugin
```

Then reload Cursor (**Command Palette → `Developer: Reload Window`**).

**Team / Enterprise Marketplace:**

1. Open the Cursor Dashboard → **Plugins → Team Marketplaces**.
2. Import `https://github.com/souza-vinicius/vstack`.
3. Install `vstack` from your team marketplace (or run `/add-plugin vstack`).

**Skills-only fallback (`~/.cursor/skills/`):**

```bash
python3 scripts/install.py --target cursor
```

---

### Google Antigravity

**Direct install from GitHub:**

```bash
agy plugin install https://github.com/souza-vinicius/vstack.git
agy plugin list
```

**Local checkout (development & strict validation):**

```bash
git clone https://github.com/souza-vinicius/vstack.git ~/code/vstack
agy plugin validate --strict ~/code/vstack
agy plugin install ~/code/vstack
```

*(Alternatively, link into `~/.gemini/config/plugins/vstack` with `python3 scripts/install.py --target antigravity-plugin`.)*

---

### Hermes Agent

`vstack` ships a native Hermes adapter (`plugin.yaml` + `__init__.py`) that registers every bundled skill under the `vstack:` namespace (`vstack:dependabot-prs`, `vstack:git-pr-autopilot`, etc.).

**Install from GitHub (recommended):**

```bash
hermes plugins install souza-vinicius/vstack
hermes plugins enable vstack
```

**Update:**

```bash
hermes plugins update vstack
```

**Local checkout (development):**

```bash
git clone https://github.com/souza-vinicius/vstack.git ~/code/vstack
hermes plugins doctor ~/code/vstack --ci
hermes plugins validate ~/code/vstack
python3 ~/code/vstack/scripts/install.py --target hermes-plugin
hermes plugins enable vstack
```

---

### Devin

Devin loads `.devin-plugin/plugin.json` directly across **Devin Cloud**, **Devin CLI**, and **Devin Desktop**. This repository intentionally omits a root `AGENTS.md` so repository-maintainer instructions are never injected into your own project sessions.

**Via Devin CLI:**

```bash
devin plugins install souza-vinicius/vstack
```

**Via Devin Cloud UI:**

1. Open **Customize → Plugins → Add plugin → From repository**.
2. Enter `souza-vinicius/vstack` and choose your scope (Personal, Organization, or Enterprise).

**Update:**

```bash
devin plugins update vstack
```

**Local checkout (development):**

```bash
git clone https://github.com/souza-vinicius/vstack.git ~/code/vstack
devin plugins install --local ~/code/vstack
```

---

### Manus

Manus loads Agent Skills via **ZIP upload** in the web UI or from `~/.manus/user-skills/` locally.

**Option A — Manus Web UI (ZIP upload):**

```bash
git clone https://github.com/souza-vinicius/vstack.git ~/code/vstack
cd ~/code/vstack
make package-manus
```

This generates clean, artifact-free ZIP archives inside `dist/`:
* `dist/vstack-manus-skills.zip` (all 6 skills bundled)
* One individual `.zip` per skill (`dist/dependabot-prs.zip`, `dist/ci-makefile-parity.zip`, etc.)

Upload them in Manus under **Settings → Skills → + Add → Upload**.

**Option B — Local Manus user skills (`~/.manus/user-skills/`):**

```bash
git clone https://github.com/souza-vinicius/vstack.git ~/code/vstack
python3 ~/code/vstack/scripts/install.py --target manus
```

---

### Universal install (`npx skills` / `~/.agents/skills`)

For any other [Agent Skills](https://agentskills.io)-compatible client:

```bash
npx skills add souza-vinicius/vstack
```

Or link directly from a local clone into `~/.agents/skills/`:

```bash
python3 scripts/install.py --target agents
```

---

## Optional configuration (`.autopilot.json`)

Repositories using `git-pr-autopilot` can place an optional `.autopilot.json` at the repo root to customize the default base branch, pre-push gates, monorepo workspaces, or toggle ADR enforcement (see [`skills/git-pr-autopilot/autopilot.example.json`](skills/git-pr-autopilot/autopilot.example.json)):

```json
{
  "default_base": "main",
  "pre_push_gates": "scripts/pre-push-gates.sh",
  "adr_enforcement": false
}
```

## Development & validation

Run the full offline validation and test suite (same target executed by GitHub Actions CI):

```bash
make check
```

Available `Makefile` targets:

| Target | Description |
| --- | --- |
| `make validate` | Validates all 9 manifests, version/description sync, `SKILL.md` frontmatter, relative Markdown links, executable permissions, path hygiene, and Hermes `register(ctx)`. |
| `make test` | Runs all Python (`pytest`) and Ruby (`test_collectors.rb`) unit tests. |
| `make package-manus` | Builds clean ZIP archives in `dist/` for Manus upload. |
| `make check` | Runs `validate` + `test`. |

When native CLIs are installed locally, you can also run:

```bash
claude plugin validate --profile directory .
agy plugin validate --strict .
hermes plugins doctor . --ci
hermes plugins validate .
```

## Repository layout

```text
vstack/
├── .agents/plugins/marketplace.json   # OpenAI Codex marketplace catalog
├── .antigravity-plugin/plugin.json    # Google Antigravity plugin manifest
├── .claude-plugin/                    # Claude Code plugin + marketplace manifests
├── .codex-plugin/plugin.json          # OpenAI Codex plugin manifest
├── .cursor-plugin/                    # Cursor plugin + marketplace manifests
├── .devin-plugin/plugin.json          # Devin plugin manifest
├── plugin.yaml & __init__.py          # Native Hermes Agent plugin adapter
├── assets/logo.svg                    # Shared 1:1 plugin icon
├── skills/                            # Canonical SKILL.md directories (6 skills)
├── scripts/                           # validate.py & install.py (incl. Manus ZIP packager)
├── tests/                             # Unit tests (kept outside runtime skill trees)
├── evals/                             # Behavioral eval suites (kept outside runtime skill trees)
├── Makefile                           # Local/CI parity entrypoints
└── .github/workflows/ci.yml           # Thin GitHub Actions workflow calling `make check`
```

## License

[MIT](LICENSE)
