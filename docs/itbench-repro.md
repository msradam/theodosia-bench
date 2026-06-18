# ITBench harness: fetching the external dependencies

The ITBench harness (`itbench/`) depends on two upstream repos and one dataset that
are large and are not committed to this repo. Fetch them at the pinned commits below.

## External clones (into `vendor/`, gitignored)

```
git clone https://github.com/itbench-hub/ITBench vendor/ITBench
git -C vendor/ITBench checkout e1d8a6de751e2368b1b6323c955e1ac766a45c7e

git clone https://github.com/itbench-hub/ITBench-CISO-SRE-FinOps-Agent vendor/ITBench-Agent
git -C vendor/ITBench-Agent checkout 30673b23a7166fc53162b2e6c23a364e7c5f0197
git -C vendor/ITBench-Agent submodule update --init ITBench-Evaluations
# ITBench-Evaluations pinned at ab2aac2f96a06ac32320ab4d53a25d2eb266351c
```

`vendor/ITBench-Agent/sre_tools` provides the offline observability tools both arms
use. `itbench/tools.py` imports them by path and shims an upstream NameError in
`k8s_specs/change_analyzer.py` (see RESULTS.md, bug 3).

## Snapshot data (into `.itbench-data/`, gitignored)

```
source .venv-itbench/bin/activate
uv run hf download ibm-research/ITBench-Lite --repo-type dataset \
  --include "snapshots/sre/v0.2-*/Scenario-2/*" \
  --include "snapshots/sre/v0.2-*/Scenario-5/*" \
  --include "snapshots/sre/v0.2-*/Scenario-12/*" \
  --include "snapshots/sre/v0.2-*/Scenario-17/*" \
  --include "snapshots/sre/v0.2-*/Scenario-21/*" \
  --local-dir .itbench-data/ITBench-Lite
```

Each snapshot is 600 MB to 1 GB. Snapshot set used: `v0.2-B96DF826-4BB2-4B62-97AB-6D84254C53D7`.

## Environment

```
uv venv --python 3.12 .venv-itbench
source .venv-itbench/bin/activate
uv pip install theodosia claude-agent-sdk anthropic "pandas>=2" numpy scipy drain3 \
  "mcp>=1.0" opentelemetry-proto pyyaml burr fastmcp huggingface_hub
```

The agents run `claude-haiku-4-5` through the Claude Agent SDK, which uses the local
Claude Code subscription (no `ANTHROPIC_API_KEY`, no API billing).
