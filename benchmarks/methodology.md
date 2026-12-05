# Benchmark methodology

This document defines a proposed method. **Only single `small-1000` upload and
download runs have been measured, for OneDrive, Google Drive and both
simultaneously; see the [measured comparison](results/comparison-2026-12-05.md).
No cross-application comparison exists.** The current local integration tests validate
tooling and synchronization behavior; their timings are not cloud benchmarks.
Real runs require dedicated test accounts and folders for every provider.

## Questions and scope

Measure each client separately for OneDrive and Google Drive where supported,
and CloudSync GUI with both services active. Compare clients only on scenarios
that each can perform under equivalent conditions. Record the versions of the
client and its synchronization engines: two graphical applications using the
same engine do not provide independent engine implementations. Mark an
unsupported or untested scenario accordingly; do not treat it as zero time or
zero resource use.

The project roadmap names OneDriveGUI, Next GDrive, Rclone Manager, Insync and
TuxInDrive as comparison candidates. Official clients may serve as functional
references where available. Availability, versions, supported platforms and
features must be verified when the comparison is performed. No advantage is
assumed in advance.

## Workloads

Use the reproducible profiles in [README.md](README.md): 1,000 and 10,000
small files, 100 medium files and one large file. The payload includes nested
directories and Unicode names; keep the manifest outside the synchronized
folder. Use the same profile, file contents and file times for each comparable
run. After an independent download into an initially empty directory, validate
paths and contents with `benchmarks.verify` outside the timed interval.

Upload, download and simultaneous transfers are separate scenarios. For the
simultaneous case, verify the two transfers actually overlap. A no-change
synchronization must be reported separately from an initial transfer: cached
state or already-existing remote files can otherwise make an apparent transfer
much faster. Changes, renames, conflicts, large deletions and offline recovery
need separately specified initial state, action and expected result; the
current dataset generator does not perform those actions.

See the prepared [OneDrive](onedrive.md), [Google Drive](google-drive.md) and
[simultaneous](simultaneous.md) procedures. Use separate remote folders and
local directories for each account and run. Do not mix benchmark data with
personal files or synchronize overlapping local directories.

## Control and record conditions

For each run, record at least:

- Date and time, machine model, CPU, memory, storage, filesystem, kernel,
  distribution, desktop environment and power mode.
- Client, application, engine and runtime versions; settings relevant to the
  workload, including synchronization direction, concurrency and limits.
- Provider and account type, network access method, observed connection
  conditions, region when known, and any throttling or provider errors.
- Dataset profile and manifest checksum; initial local and remote state,
  existing synchronization database, cache state, run order and other active
  workloads.
- Start and end events, measurement method, sampling interval, success or
  failure, verification result and relevant deviations.

Keep hardware, software settings and workload constant where practical.
Record uncontrolled differences such as cloud load, routing, provider rate
limits and network conditions. They prevent attributing every difference to
the client. Record whether caches and sync databases are fresh or reused;
do not call a run cold without establishing what was actually cleared. Do not
clear another account's data to prepare an experiment.

## Metrics and boundaries

- **Elapsed transfer time:** measure from a defined transfer-start event to a
  defined completion event for that provider. Record how each event was
  observed and clock precision. Sampler session time includes setup and idle
  time and must not be substituted for transfer duration.
- **Transferred bytes and rate:** record actual bytes transferred during the
  measured interval, their source and units. Compute bytes divided by elapsed
  seconds only if both values are known for the same interval. Dataset size is
  not proof of actual transfer volume; skipped or retried files matter. Use
  MiB and MiB/s for binary units and label them.
- **CPU and memory:** use the same sampling method and interval for all
  comparable runs. `benchmarks.resources` estimates CPU across the observed
  process tree and reports its peak summed RSS. The whole monitored command
  and its descendants are included, not just transfer time or one engine.
  Shared pages may be counted multiple times, short processes and peaks can be
  missed, and detached processes may escape observation. See the
  [sampler documentation](README.md#resource-sampling); do not compare it
  directly with PSS, system-wide CPU, or a differently scoped measurement.
- **Idle resources:** specify when a successfully initialized client is
  considered idle and sample for a fixed, recorded window. Keep this distinct
  from transfer resources.
- **Startup and account setup:** define the start and end events before a run,
  including whether the measured action is automated or timed manually. Do not
  include account secrets or authentication addresses in results. Setup time
  affected by human interaction must be labeled as such.
- **Behavior and usability:** assess multi-account isolation, offline recovery,
  conflicts, deletion protections, installation, removal, desktop
  integration and maintainability with explicit scenarios and observed
  outcomes. These are not inferred from transfer speed or resource usage.

## Repetition and reporting

Plan at least three independent runs for each measured condition, where the
account and available resources permit. Define the reset procedure and run
order in advance, and record deviations. Keep each run's raw result, including
failures and the sampler's original JSON, with a record of the measurement
window and verification result. Do not discard failed runs or outliers silently;
state the reason for any exclusion before computing summaries.

For successful comparable runs, report each observation, the number of runs,
median and range, with units. Treat the median and range as descriptive results,
not proof of statistical significance. Do not aggregate unrelated workload
profiles, cloud services or measurement methods into one score. Publish only
measurements actually obtained; leave untested cells explicitly unmeasured.
Review logs and artifacts for tokens, account identifiers, personal paths and
other sensitive information before sharing them.
