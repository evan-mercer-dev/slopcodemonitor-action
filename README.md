# SlopCodeMonitor GitHub Action — Deterministic AST & Supply-Chain PR Gate

[![SlopCodeMonitor Observatory](https://slopcodemonitor.ai/badges/astral-sh/ruff.svg)](https://slopcodemonitor.ai/)

Zero-dependency composite GitHub Action that runs **deterministic static heuristics** on pull requests (control-flow nesting depth, oversized functions, silent exception swallowing, and undeclared Python imports vs `pyproject.toml` / `requirements.txt`) and contextualizes your repository's score against the **7,352-repository empirical baselines** published at [**slopcodemonitor.ai**](https://slopcodemonitor.ai/).

---

## Why Deterministic Structural Signals?

AI-assisted code generation is not inherently a software defect. The engineering bottleneck is **review throughput versus diff velocity**. Rather than relying on noisy probabilistic "AI authorship detectors," this Action surfaces deterministic review-friction hotspots straight into your `$GITHUB_STEP_SUMMARY` and compares your codebase against language-specific open-source benchmarks:

- [**Python OSS Supply-Chain Benchmark (1,310 repos · Mean `13.34/100`)**](https://slopcodemonitor.ai/benchmark-language-python.html)
- [**TypeScript OSS Benchmark (1,240 repos · Mean `2.34/100`)**](https://slopcodemonitor.ai/benchmark-language-typescript.html)
- [**Rust OSS Benchmark (492 repos · Mean `1.70/100`)**](https://slopcodemonitor.ai/benchmark-language-rust.html)
- [**Go OSS Benchmark (671 repos · Mean `1.40/100`)**](https://slopcodemonitor.ai/benchmark-language-go-6cc8519b91.html)
- [**Interactive 7,352-Repo Explorer Space**](https://huggingface.co/spaces/Evan-Mercer-Dev/slopcodemonitor-explorer)

---

## Quick Start

Add `.github/workflows/slopcodemonitor.yml` to any repository:

```yaml
name: Code Review & Supply-Chain Gate

on:
  pull_request:
  push:
    branches: [main]

jobs:
  review-risk:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - name: SlopCodeMonitor AST & Dependency Gate
        uses: evan-mercer-dev/slopcodemonitor-action@v1
        with:
          path: "."
          fail-on-score: "35"   # Optional: omit or set "101" for non-blocking PR summary
```

## Inputs & Outputs

| Input | Default | Description |
| :--- | :---: | :--- |
| `path` | `"."` | Root directory to scan |
| `fail-on-score` | `"101"` | Fail workflow if heuristic score `>=` threshold (`0-100`); report-only by default |

| Output | Description |
| :--- | :--- |
| `score` | Deterministic review-friction score (`0.0 - 100.0`) |
| `band` | Categorical band (`low`, `medium`, `high`, `critical`) |
| `findings-count` | Number of static review prompts surfaced |
| `benchmark-url` | Canonical language cohort benchmark URL on [slopcodemonitor.ai](https://slopcodemonitor.ai/) |

## Project Authorship & Governance

- **SlopCodeMonitor Creator & Original Author**: [**Marco Ramilli**](https://marcoramilli.com/) ([GitHub `@marcoramilli`](https://github.com/marcoramilli))
- **Maintainer (GitHub Action, Open Benchmark Datasets & Cohort Studies)**: **Evan Mercer** ([GitHub `@evan-mercer-dev`](https://github.com/evan-mercer-dev))

## Open Data & Methodology

- **Live Observatory & README Badges**: [https://slopcodemonitor.ai/](https://slopcodemonitor.ai/)
- **Methodology & Limitations**: [https://slopcodemonitor.ai/#risk-payload-methodology](https://slopcodemonitor.ai/#risk-payload-methodology)
- **Dataset (`CC-BY-4.0`)**: [Evan-Mercer-Dev/slopcodemonitor-oss-benchmark](https://huggingface.co/datasets/Evan-Mercer-Dev/slopcodemonitor-oss-benchmark)

## License

MIT License — Evan Mercer
