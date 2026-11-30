# Documentation

Keep the README user-facing and edit it only when the user explicitly requests
a README update. Do not update it automatically for implementation, setup,
usage, or user-visible behavior changes.

The README and user guides are for nontechnical users. Assume no programming
or knowledge of the integration's internals. Keep explanations short, practical,
and in plain language: what to do, what to expect, and any relevant limitations.
Describe the controls users see, not how the code chooses commands. Avoid
internal identifiers, protocol details, and implementation history.

Keep the installation shortcut and shortest setup path prominent in the README.
Make detailed guides available when needed rather than required reading before
installation. Include technical details only when they help the reader complete
a task or understand a limitation; explain unfamiliar terms when needed.

Keep documentation readable as plain Markdown as well as when rendered. Prefer
short paragraphs and use headings, lists, and tables where they genuinely help.
Avoid duplicated instructions, exhaustive internal details, and unnecessary
sections. Update the relevant guide instead of appending technical notes to
user-facing pages.

When entity behavior, default names, availability, generation/transport support
or visible controls change, update `docs/entities/<feature>/README.md` and its
grouped `docs/entities.md` links. Keep each logical feature's screenshots beside
its page. Review them whenever names, controls, presets/options or displayed
behavior changes; replace affected captures when their appearance or meaning
changes, not for unrelated backend edits. Remove superseded images.
Keep generation and binding alternatives for the same function on one page,
not separate pages for internal configurations. Describe only current behavior:
what users see, can do and need to know about limits. Keep pages short and
nontechnical; no changelogs, migration narratives or implementation history.
Give every logical entity page a meaningful, correctly named screenshot.
Use a consistent reading order: purpose and entity type, visible AIR/HYDRO
applicability, example, usage when needed, then support and relevant limits.
Use descriptive headings without empty or repetitive template sections.
Use GitHub NOTE/TIP/WARNING callouts only for useful clarification or real risks;
avoid decorative emoji, raw color styling and warnings on trivial readings.
Keep the grouped index easy to browse; link detailed recovery or installation
explanations in troubleshooting instead of expanding the index.
Use small ✅/❌ support tables with nearby model/equipment conditions and make
clear that BLE is not implemented. Capture actual Home Assistant UI in its
default dark theme, not drawn approximations. Use neutral sample data and
truthful supported capabilities; include more-info and expanded option menus
where useful. Label images as Home Assistant dark-theme examples with sample data. Follow the
recapture instructions in `docs/maintaining-docs.md`; keep capture procedures
out of user entity pages. Link shared explanations instead of repeating them;
keep local links and image alt text accurate.
Do not include register details or internal configuration dumps.
In `maestro/cloud/feature_bindings.py` only, keep concise
`# Docs: docs/entities/<feature>/README.md` references beside binding
definitions. Alternatives and repeated instances must point to the same logical
guide; update references when pages or definitions move. Do not add these
references to platform or other modules.

Preserve valuable technical background in issue artifacts, not the README or
user guides. Keep agent instructions in this file rather than technical analyses.

# Publishing a release

1. Merge the changes to release, including `.github/workflows/release.yml`, before
   creating the release tag. Use `1.7.0` format without a prefix; pre-release suffixes
   such as `b1` and `rc1` are also supported.
2. Publish a GitHub release for that tag. Publishing a tag alone or saving a
   draft release does not build the download.
3. Wait for **Package release** in GitHub Actions to finish and confirm that
   **maestro_mcz.zip** appears in the release assets. If packaging or upload
   fails, correct the cause and rerun the workflow.

The workflow checks out the released tag and sets `manifest.json` to the tag's
version only in the packaging workspace. Do not make a
manual manifest version-bump commit for a release. The archive contains the
integration files at its root, ready for HACS and Marketplace. Rerunning the
workflow replaces the release's existing archive.

Direct branch downloads and GitHub's source archives retain the repository's
manifest version. Older releases without the ZIP asset are not repackaged
automatically; enabling ZIP downloads does not add assets to existing releases.

# Home Assistant quality

Aim for Platinum-quality Home Assistant changes. Consult the current
[Integration Quality Scale](https://contributors.home-assistant.io/core/quality-scale/)
when implementing or reviewing changes. Do not claim a tier unless the whole
integration meets its requirements.

# Python linting

Keep Python linting and formatting in mind while writing code. Use existing
tooling and configuration, and run available checks on changed Python files
before finishing. Fix issues introduced by the change without weakening rules,
adding blanket suppressions, or reformatting unrelated code.

# Python typing

Maintain strict typing across all production modules, including the bundled
Maestro client. After relevant Python changes, run
`python -m mypy --config-file tests/pyproject.toml` from the repository root.
Keep this check enforced in CI. Fix typing errors rather than weakening checks,
excluding modules, or adding blanket suppressions.

# Imports

Keep module dependencies acyclic. Import coordinators and their shared types
from `coordinator.py`, not the integration's `__init__.py`. Keep shared constants
in `const.py` so coordinators and platforms do not depend on setup or config-flow
modules.

# Feature and model architecture

Within `custom_components\maestro_mcz\maestro`:

- `features\definitions.py` declares stable feature keys, value types and units.
  `features\types.py` and the small family modules declare typed cached readings,
  settings, actions, bounds and composite capabilities. Keep them free of Cloud
  DTOs/addresses, BLE registers, HA enums and mutable live state.
- `features\installation.py` evaluates normalized installation facts. Bind raw
  installation fields in Cloud, not in this shared policy.
- `cloud\binding_types.py` declares Cloud binding types.
  `cloud\feature_bindings.py` holds ordered supported/legacy alternatives, aliases,
  command groups and generation-specific access rules. These are server model
  restrictions, not evidence that BLE supports a feature.
- `cloud\model_matching.py` matches those bindings to the server's model.
  Preserve first-match priority, M2-before-M1 aliases, group case/whitespace
  handling, and sensor case handling without trimming sensor names.
- `cloud\model_value_reader.py` reads the declared field from the selected cached
  State/Status response; it does not fetch HTTP responses.

Declare optional installation support rules in feature bindings and reuse shared
support checks rather than duplicating configuration logic in platforms.
Omit unsupported entries at discovery; reflect support loss in availability
and reject unsupported writes. Entries without rules keep existing behavior.
Keep control eligibility distinct from measured-temperature eligibility:
thermostat installations can expose controls without measured tank temperatures.
Use "HYDRO installation configuration" for HYDRO-specific rules. Keep installation
support checks transport-neutral and cached Cloud field access in the reader.

Use the shared discovery guard for entity unique IDs within each platform.
Keep the first definition and warn about later collisions, including across
deferred discovery batches. Identical IDs on different platforms are allowed.

# Live communication

`maestro\stove.py` contains `MaestroStove`: one physical identity and typed
resolved feature access. It does not construct transports, fetch models, expose
raw Cloud DTOs, or build HA metadata. `maestro\__init__.py` preserves historical
Cloud client imports; new code imports the actual owner module directly.

`maestro\cloud\provider.py` owns per-stove cloud ping sequences, live requests,
cached State/Status replies, connection tracking, and command dispatch.
`cloud\stove.py` owns Cloud model loading, retained device
metadata and compatibility accessors for the historical client API. Cloud
feature modules (`readings`, `settings`, `climate`, `fan`, `water_heater`, `clock`, `actions`) interpret
raw values, resolve command capabilities and encode writes. Keep sentinels,
legacy presets, payload types and calendar encoding out of HA platforms.
`cloud\controller\controller.py` owns account authentication, HTTP requests,
and retries. Its interface and saved-report client live alongside it in
`cloud\controller`. Import directly from those modules; the controller package's
`__init__.py` is descriptive only, with no re-exports or initialization logic.
Request/response formats and the cached-response reader remain directly under
`cloud`, outside the controller package. These are not transport-neutral
contracts and BLE must not be made to implement them.

`maestro\cloud\account.py` owns Cloud account discovery, the linked-stove collection,
and account-wide refresh failure policy. `coordinator.py` owns Home Assistant
polling, post-command refresh scheduling, and device-registry synchronization.
Consumption history and lifetime statistics remain separate from live readings;
the live provider must not fetch them. `cloud\counters.py` reads the independently
cached lifetime counters. Keep water-heater operations in `features\water_heater.py`
and `cloud\water_heater.py`; use HYDRO for broader installation rules, not as a
catch-all name for temperature controls.

Home Assistant setup constructs the runtime. `entity_setup.py` pairs
feature operations with `entity_descriptions.py`/`entity_description.py` metadata;
platform classes consume those semantic operations, not Cloud DTOs/addresses.
The semantic key is not the HA registry suffix. Preserve existing entity IDs,
unique IDs, names, options and states independently of internal binding IDs.
Climate remains composite; room temperature and room setpoint are distinct.
`device.py` builds HA DeviceInfo. `coordinator.command_errors()` translates
feature/transport failures to HA service errors and requests reauthentication;
Cloud code must not raise HA exceptions or own entry callbacks.

`model_cache.py` saves complete model definitions only after confirmed live
Cloud fetches; mocked data must not populate this storage. Its explicit load
path requires a confirmed stove/model/sensor-set association and HA's supported
storage version. `cloud\model_metadata.py` validates every persisted field before
constructing model metadata; never use the permissive mocked-response parser
on unchecked storage data. Preserve the original fetch time and full definitions.
Snapshots contain no credentials, live readings or installation/probe facts.

`model_entities.py` assembles model-declared controls using shared unavailable
operations from `features\unavailable.py` and the existing HA descriptions.
`async_setup_saved_model_stoves` in the composition root provides explicit,
account-free setup for these definitions; it does not add a config-flow mode.
The ordinary platform classes are reused. Metadata does not implement a reading,
command, current permission or freshness. Unknown readings remain unknown and
all commands reject explicitly. No transport is constructed or polled.

HYDRO installation/probe-dependent entities remain deferred without confirmed
installation facts. A model-only rule, such as M1 heating-water eligibility,
can establish an unavailable entity without inventing probes. Standalone readings,
firmware diagnostics and statistics
also require evidence absent from the model. Fan identities can be created,
but active speed/preset controls await the operating mode; M1 climate presets
also await the bootloader version. Report these limitations and metadata age in
diagnostics rather than inventing eligibility. A supplied saved definition and
Cloud implementation share one physical stove; existing Cloud discovery wins
unchanged, with no duplicate entities or automatic cached-data fallback during
Cloud outages. Do not put entity selection or model storage inside a transport
provider or make BLE emulate Cloud live responses.

# Shared transport direction

Cloud is the only live runtime transport. Shared feature contracts have working
Cloud implementations; BLE has parallel controller structure and mocked diagnostics,
plus an explicit low-level GATT client, but no working hardware controller.

- Keep one physical stove identity and one set of Home Assistant entities,
  preserving unique IDs and existing automation-facing behavior.
- Shared operations should describe feature meanings, not Cloud payloads.
  Keep Cloud and BLE bindings separate; do not manufacture Cloud responses in
  BLE or duplicate the entity-facing feature hierarchy for each transport.
- Distinguish reading support from command support. Future availability and
  routing must be per feature; working BLE readings must not imply supported
  writes, and Cloud failure must not disable healthy BLE-backed features.
- Do not automatically resend a command over another transport when its
  outcome is uncertain.

Both `cloud\controller\` and `ble\controller\` contain `controller_interface.py`,
`controller.py` and `mocked_controller.py`. Real and mocked controllers implement
their transport's own interface; do not make BLE implement HTTP operations.
The package `__init__.py` is descriptive only, with no re-exports.

`ble\ble_client.py` owns `MczBleClient`: explicit connect, encrypted MCZ Modbus
register exchanges and disconnect. Keep its colocated protocol explanation,
verified GATT roles, envelope byte order, AES/padding/CRC, register encoding,
notification fragment format and error/session policy accurate as code changes.
The client accepts a freshly resolved connectable `BLEDevice` at each connect;
HA discovery/adapters/proxies belong to the future HA composition boundary,
while physical identity, register-to-feature decoding and lifecycle policy
belong to the controller. Never start a private scanner or pass a raw address.
Use a new underlying client per connection, bounded connector establishment
retries and at least a ten-second connection timeout. The tracked underlying
client must be cleaned up even when establishment is cancelled.

Serialize exchanges and validate exact reads, write echoes and Modbus exceptions.
Never retry an exchange, especially a potentially executed write. A timeout,
cancellation, invalid reply or transport error discards the session and closes
GATT before another explicit connection can be used; session-scoped callbacks
must ignore stale notifications/disconnects. The response counter relationship
is unconfirmed, not a transaction-ID guarantee. Bound submission, response,
subscription and disconnect time. Keep cleanup cancellation-safe and expose
failed cleanup rather than allowing a second overlapping physical client.
Respect the characteristic's negotiated write-without-response limit; there
is no verified outbound fragment protocol. Do not invent packet splitting.

`ble\controller\controller_interface.py` defines register reads/writes and the
controller lifecycle. `BleRegisterValues` carries unsigned register words,
their starting address, capture time and origin; it assigns no feature meanings,
units, scaling or support. BLE has no feature implementations/adapters yet.
`ble\controller\controller.py` owns `MaestroBleController`, an explicitly
unimplemented hardware boundary: start, stop and register operations raise
`NotImplementedError`; it must not claim completed requests or a connection.
`ble\controller\mocked_controller.py` validates
versioned `maestro_ble_registers` diagnostics against the physical stove identity
and supplies saved unsigned words through that same controller interface.
Recordings contain timestamped, nonoverlapping address/value blocks, not
feature-shaped state or fabricated wire exchanges. Its async diagnostics-file factory
loads and validates recordings off the event loop; file and validation errors
must remain visible. Keep raw transport evidence
separate from decoded register words and Home Assistant display snapshots.
Replacing a controller must not change its register-operation consumer.
Recorded timestamps/origin must remain explicit;
mocked controllers must never claim a physical connection, fresh live availability or
successful writes. Missing register ranges raise an explicit error; never fill
them with zero or derive them from opaque raw evidence. Mocked writes are unsupported.
Keep BLE controller tests independent of Cloud bindings, implementations and
fixtures. Cross-transport physical-identity checks belong in integration tests,
without introducing BLE features or presenting recorded data as live.

Use straightforward, responsibility-based names consistently. Use `mocked` for
controllers and operation backed by saved diagnostics, for both Cloud and BLE.
Describe saved files as diagnostics recordings; do not imply their values are live.
Keep existing serialized/configuration keys unchanged when renaming internal code.

The low-level client is intentionally not called by setup or the real controller.
Do not enable BLE discovery, pairing, setup-time connections, automatic polling,
entity writes, onboarding, always-on reconnect or hybrid routing as part of this
structure. No verified BLE feature-register bindings
or full diagnostics capture/import UI exist yet. BLE suppresses normal Cloud
processing/publication while connected, so future hybrid operation must not
assume simultaneous freshness.

Keep extension points small and evidence-grounded: explicit typed operations
and errors, no universal action dispatcher, arbitrary feature flags, mutable
metadata bags, duplicate entity hierarchies or speculative provider frameworks.
Add files for real owners/consumers, not one forwarding layer per concept.

# Entity naming

- Use Home Assistant translations for default entity names, not hardcoded overrides.
- Use sentence case, preserving acronyms and proper names.
- Keep HA presentation names and `strings.json` aligned. When user-facing text or
  translation keys are added, removed, or changed, update `strings.json` and all
  shipped locale files in the same change, preserving matching keys and
  placeholders.
- Preserve internal keys, existing entity IDs/unique IDs, customized names, and
  automation-facing state and option values when changing display names.

# Test readability

Write and maintain tests as clear scenarios that a nontechnical reader can
follow. Each test's docstring must explain its goal and why the behavior matters
in plain English.

Use short, numbered comments to describe the starting situation, the action,
and the expected outcome. Explain the story, not every line of Python.

Prefer descriptive names, named intermediate results, and separate assertions
over compact expressions, chained assertions, and deeply nested mock access.
Keep shared fixtures and helpers understandable, explaining non-obvious setup.

Preserve meaningful assertions, test cases, and coverage when improving
readability. Apply this style to both new tests and changes to existing tests.
