# Benchmark datasets

Generate a synthetic dataset in a **new** directory, from the project root:

```sh
uv run python -m benchmarks.dataset small-1000 /tmp/cloudsync-benchmark-small
```

The destination must not already exist. The generator creates a `data/`
directory containing the files and a separate `manifest.json` listing paths,
byte sizes and SHA-256 hashes. Synchronize **only `data/`** when measuring the
file count and payload size. A failed or interrupted generation may leave an
incomplete output directory; inspect and remove it yourself before retrying.
The generator never removes or replaces an existing destination.

| Profile | Files | Bytes per file | Payload |
| --- | ---: | ---: | ---: |
| `small-1000` | 1,000 | 4,096 | 3.91 MiB |
| `small-10000` | 10,000 | 4,096 | 39.06 MiB |
| `medium-100` | 100 | 1,048,576 | 100 MiB |
| `large-1` | 1 | 134,217,728 | 128 MiB |

Names and content are deterministic across runs. They include nested folders
and Unicode names; the data is generated from a fixed seed and is intended to
be difficult to compress. Each file has a fixed modification time of
2024-01-01 UTC. The manifest is outside the payload and its own modification
time is not fixed. Use the same profile and preserve file times when comparing
clients; record the actual system, filesystem, network, engines and versions.

Use a dedicated test account and a separate remote folder for each run. These
inputs do not perform synchronization, introduce conflicts, rename or delete
files, simulate network interruptions, measure resources, or establish
performance results; those scenarios need separate controlled procedures.
