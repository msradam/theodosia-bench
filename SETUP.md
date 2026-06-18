# ITBench Live SRE Environment Setup Attempt

Time-boxed, best-effort attempt to stand up ITBench's live Kubernetes SRE
environment on a Mac Mini. This is a firsthand record of how far the install
got and exactly where it failed. The attempt was not expected to fully
succeed, and it did not. The benchmark uses the supported offline path
instead (see Workaround).

## What was attempted

**Target machine** (SSH `msradam@192.168.1.237`):

- Apple M4, arm64, 16 GB RAM, macOS 26.4 (build 25E246)
- 10 logical CPUs, ~293 GB free disk
- Starting state: no Homebrew, no Go, no Podman/Docker, no kubectl/helm/kind.
  `uv` 0.11.21 and Node 24 were already present in `~/.local/bin`. An
  `ollama serve` process was running.

**Target stack.** ITBench's local `kind` path (`vendor/ITBench/clusters/kind/`).
Its own resource check playbook (`playbooks/check_machine_resources.yaml`)
recommends **8 CPU / 16 GB** for the `single-cluster` target. The kind config
`configs/simple.yaml` provisions a **3-node** cluster (1 control-plane + 2
workers). On top of that the SRE scenario (`scenarios/sre/Makefile` + Ansible)
deploys the OpenTelemetry Demo app, Istio, Chaos Mesh, Prometheus, Jaeger,
ClickHouse, and OpenSearch across roughly 8 namespaces, with many amd64-first
images emulated on arm64. A 16 GB host has no headroom for this once macOS
takes its share.

**Install path chosen and why.** The very first check was sudo:

```
$ ssh msradam@192.168.1.237 'sudo -n true && echo SUDO_OK || echo SUDO_NEEDS_PASSWORD'
SUDO_NEEDS_PASSWORD
sudo: a password is required
```

Sudo needs a password, so Homebrew (which writes to `/opt/homebrew` and runs
privileged steps) and the official Podman `.pkg` installer (which drops signed
helper binaries into `/opt/podman` and registers them) were both off the
table. The path taken was **user-space binaries only**: download release
tarballs into `~/.local/bin` (already on the user's PATH via
`~/.local/bin/env` sourced from `~/.profile`) and run Podman's `applehv` VM,
which uses Apple's native Virtualization framework and needs no root.

## Step-by-step log

### 1. Sudo / environment probe

- `sudo -n true` -> `SUDO_NEEDS_PASSWORD`. Recorded; switched to user-space path.
- `hw.memsize` = 17179869184 (16 GiB), `hw.logicalcpu` = 10.
- Baseline memory before any install: `PhysMem: 15G used (1396M wired), 452M unused`.
  `memory_pressure -Q` reported 89% free (most of "15G used" is reclaimable
  cache/wired). ollama was idle (~24 MB RSS, model not loaded).

### 2. CLI binaries (all succeeded)

Downloaded into `~/.local/bin` for darwin/arm64:

| Tool    | Version                  | Source                                            |
|---------|--------------------------|---------------------------------------------------|
| podman  | 5.8.3 (client)           | `podman-remote-release-darwin_arm64.zip`          |
| kind    | 0.30.0                   | `kind.sigs.k8s.io/dl/v0.30.0/kind-darwin-arm64`   |
| kubectl | v1.36.2                  | `dl.k8s.io` stable                                |
| helm    | v3.18.4 (+gd80839c)      | `get.helm.sh/helm-v3.18.4-darwin-arm64.tar.gz`    |
| uv      | 0.11.21 (pre-existing)   | already in `~/.local/bin`                         |

The Podman `podman-remote-release` zip ships only `podman` and
`podman-mac-helper`. It does **not** include the VM provider binaries
(`gvproxy`, `vfkit`) that the official `.pkg`/brew install would place under
`/opt/podman/libexec`.

### 3. Podman machine init (succeeded)

```
$ podman machine init --cpus 6 --memory 12288 itbench
Looking up Podman Machine image at quay.io/podman/machine-os:5.8 ...
Machine init complete
```

VM type `applehv`, 6 CPU / 12 GiB / 100 GiB disk. Deliberately undersized
from ITBench's 16 GiB Podman-machine default to leave room for macOS on a
16 GiB host. (A later retry used 4 CPU / 8 GiB; same outcome, see below.)

### 4. Podman machine start (first blocker, then second blocker)

First start failed immediately on a missing helper:

```
$ podman machine start itbench
Error: could not find "gvproxy" in one of [.../libexec/podman /opt/homebrew/...].
To resolve this error, set the helper_binaries_dir key ...
```

Fixed by fetching the missing user-space helpers and pointing Podman at them:

- `gvproxy` v0.8.9 (`gvproxy-darwin`) -> `~/.local/libexec/podman/`
- `vfkit` v0.6.3 -> `~/.local/libexec/podman/`
- cleared `com.apple.quarantine` xattr on both
- wrote `~/.config/containers/containers.conf`:
  ```
  [engine]
  helper_binaries_dir = ["/Users/msradam/.local/libexec/podman"]
  ```

Second start got further. `vfkit` launched (confirmed in `ps`, with
`--cpus 6 --memory 12288`, rosetta install for amd64 emulation, virtio-fs
mounts of `/Users`, gvproxy networking). But the VM never finished booting:

```
$ podman machine ls
NAME       VM TYPE   LAST UP             CPUS  MEMORY  DISK SIZE
itbench*   applehv   Currently starting  6     12GiB   100GiB

$ podman info
Cannot connect to Podman ... unable to connect to Podman socket:
failed to connect: dial tcp 127.0.0.1:49280: connect: connection refused
```

Stuck on "Currently starting" indefinitely. The VM serial console log
(`/var/folders/.../T/podman/itbench.log`) stayed at **0 bytes** through 30+
polls over 6+ minutes: the guest kernel never produced any console output, so
the machine image never booted and the vsock/ignition handshake never
completed.

### 5. Isolating the cause (memory vs. provider)

To rule out memory pressure: killed `ollama serve`, removed the machine, and
re-initialized a smaller VM (`--cpus 4 --memory 8192 itbench2`). During this
retry the host showed 1.0-1.3 GB unused and `memory_pressure` 89% free.

Result was identical: 14 polls, serial log stayed at 0 bytes, `podman info`
never connected. Shrinking the VM and freeing memory changed nothing, so the
blocker is the VM provider, not the RAM ceiling.

### 6. kind (cannot proceed without a runtime)

```
$ kind create cluster --name probe
enabling experimental podman provider
ERROR: failed to create cluster: failed to get podman info ... exit status 125
Cannot connect to Podman ...
```

kind fails at the runtime check because no Podman machine is up. The chain
stops here; no Kubernetes cluster, so no Prometheus/OTel slice was deployable.

## Where it failed and why

The concrete blocker is the **container runtime**: a hand-assembled,
user-space Podman `applehv` machine will not boot.

1. **Sudo wall (root cause of the whole path).** `sudo` requires a password,
   so neither Homebrew nor the official Podman `.pkg` could install. The
   `.pkg` is what normally installs signed, correctly located `gvproxy`/`vfkit`
   helpers and registers the machine provider.

2. **VM boot failure (the hard stop).** With manually downloaded `gvproxy`
   and `vfkit` and a `containers.conf` override, `vfkit` launches but the
   `applehv` guest never boots. Evidence: the serial console log stayed at
   **0 bytes** across every poll, and `podman info` returned
   `connection refused` on the machine socket for the entire window, at both
   12 GiB and 8 GiB VM sizes.

3. **Memory was not the immediate cause but is the structural one.** Even when
   freed (89% free per `memory_pressure`), the VM would not boot. Separately,
   even if it had booted, ITBench's own spec (8 CPU / 16 GB for just the kind
   cluster, before the ~8-namespace observability stack) does not fit a 16 GB
   host that must also run macOS. The full SRE stack was never reachable.

## Conclusion

The live ITBench SRE environment is **not feasible** on this 16 GB M4 Mac Mini
under the available constraints. Two independent walls, either of which is
sufficient:

- **No privileged install.** `sudo` needs a password; the supported install
  route (Homebrew / Podman `.pkg`) is blocked. The user-space workaround got
  all four CLIs installed (podman 5.8.3, kind 0.30.0, kubectl v1.36.2,
  helm v3.18.4) but could not produce a booting Podman VM, so there is no
  container runtime and therefore no cluster.

- **Resource ceiling.** ITBench specifies 8 CPU / 16 GB for the kind cluster
  alone; the SRE scenario then layers OTel Demo + Istio + Chaos Mesh +
  Prometheus + Jaeger + ClickHouse + OpenSearch (amd64-emulated) across ~8
  namespaces. A 16 GB host running macOS has no room for this even before the
  runtime problem.

This matches ITBench's published hardware guidance. The verdict is firsthand
and evidence-backed, not assumed.

## Workaround (what the benchmark uses instead)

The benchmark does **not** require a live cluster. It uses **ITBench-Lite
offline snapshots** with the `offline_incident_analysis` tools, ITBench's own
supported offline path. These run against captured telemetry snapshots and
need no Podman, no kind, and no Kubernetes, so the runtime and resource walls
above do not apply.

## Machine left-state

- Stuck `vfkit`/`podman machine` processes killed; both test machines removed
  (`podman machine ls` is empty).
- `ollama serve` restarted (box returned to how it was found).
- Download scratch dir `~/itbench-tmp` removed.
- Left in place: the `~/.local/bin` CLIs, `~/.local/libexec/podman` helpers,
  `~/.config/containers/containers.conf`, and ~880 MB of pulled machine-image
  cache under `~/.local/share/containers`.
