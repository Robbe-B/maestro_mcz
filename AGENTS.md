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
clear that BLE is an experimental read-only ambient-temperature, current-mode, limited-current-state and alarm pilot, not local
controls or verified hardware support. Capture actual Home Assistant UI in its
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
  DTOs/addresses, BLE registers, concrete transport imports, HA enums and mutable live state.
  `feature_mappings.py` is transport-aware assembly: separate typed Cloud and BLE
  bindings sit beside each other for the same semantic definition, without a
  combined transport record in shared feature contracts. Source/generation/alias
  interpretation remains Cloud-owned; spans/decoding remain BLE-owned.
  New transports add their mappings, implementation and composition wiring,
  not slots or branches in shared feature contracts, existing readers or platforms.
  Other Cloud bindings retain their matching order; absent mappings grant no support.
  `cloud\feature_bindings.py` and `ble\feature_bindings.py` own their ordered
  transport collections. They reference the assembled mappings without copies
  or a second lookup registry; each transport's `binding_types.py` owns its types.
- `features\catalogue.py` defines `StoveFeatures`, ordered typed
  `ResolvedFeature` entries and deferral explanations. Each entry holds its
  actual operation, not a declaration needing a later registry lookup.
  Lists preserve alternatives and repeated instances sharing a semantic key.
  `presentation_key` is an opaque reference into consumer-owned descriptions;
  optional `identity_suffix` preserves an existing instance's registry identity.
  Neither is a command address, support rule or HA type.
- `cloud\model_features.py` interprets the Cloud-origin model once for both fresh
  and validated saved data. It builds configured feature entries with their
  limits, options, identities and honest unavailable operations. Cloud setup
  attaches concrete operations directly to those entries through private command
  references. `CloudModelFeatures` holds only that parsing/binding state; it is
  not a second feature API. Do not reintroduce declaration/operation catalogues,
  numbered joins, feature-source layers or transport factories.
- `features\installation.py` keeps confirmed installation facts and support
  checks; family modules keep their own capabilities. Raw installation fields
  stay in Cloud. Equal models and confirmed facts must yield equal model-derived
  identities, options and static bounds regardless of transport. A declared
  control, an observed value, current permission and implemented writes are not
  interchangeable. Missing required limits/options defer the control; never
  invent generic bounds, probes, firmware or operating modes. Preserve valid zero.
- `cloud\binding_types.py` declares Cloud binding types.
  `cloud\feature_bindings.py` holds ordered supported/legacy alternatives, aliases,
  command groups and generation-specific access rules. These are server model
  restrictions, not evidence that BLE supports a feature.
- `cloud\model_matching.py` matches those bindings to the server's model.
  Preserve first-match priority, M2-before-M1 aliases, group case/whitespace
  handling, and sensor case handling without trimming sensor names.
  Its `get_ble_model_eligibility`/`BleModelEligibility` policy is shared by
  onboarding and cached association eligibility: require matching model/sensor
  metadata and affirmative M2 evidence. The legacy `get_model_generation`
  fallback to M2_PLUS is not proof of BLE support.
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

# Stove and transport ownership

The implemented dependency direction is:

```text
Home Assistant platforms
  -> entity_setup.py: prepared operations + HA descriptions/lifecycle policy
    -> MaestroStove: physical identity + configured features
      -> feature operation -> its transport's controller
         Cloud operations; experimental read-only BLE ambient temperature, current mode, limited current state and alarm

Fresh OR validated saved Cloud model
  -> cloud/model_features.py -> the stove's configured feature entries
     Cloud implementations attach through private command references
     Missing implementation leaves explicit unavailable operations

Separate, explicit BLE onboarding check (not a stove runtime connection):
  -> ble/controller/controller.py identification helpers -> MczBleClient -> GATT
Explicit per-stove runtime policy in coordinator.py:
  -> serial-verified MaestroBleController -> MczBleClient -> GATT
  -> ble/readings.py declared standalone room-temperature, current-mode, current-state and alarm operations
Mocked BLE register access (not attached to the stove runtime):
  -> MockedBleController -> diagnostics recordings (no physical client)
```

Real and mocked controllers are alternatives, not successive layers. Mocked BLE
reads diagnostics recordings without using the physical client. The live BLE
pilot implements only standalone ambient temperature, current mode, limited current state and alarm, not control writes,
thermostat probe selection or other feature families. No diagram arrow grants
support for a feature or firmware that has not been implemented.

`maestro\stove.py` contains `MaestroStove`: one physical identity and typed
configured features. `stove.features` is the single feature-access API and owns
the interpreted model controls, available observations and deferral reasons.
Reading it does not rebuild or fetch anything. Runtime composition in
`coordinator.py` supplies and updates these features before platform setup and
after cached model/fact changes. Preserve operation instances across enumeration
and temporarily missing readings; a genuinely changed model or composite
capability set requires updated operations, not stale retained metadata.
The stove imports no concrete transport, Cloud DTO or HA implementation. Keep
feature contracts generic for future transports such as local WebSockets:
new implementations must not require changing model-defined controls or HA
platforms. Do not encode a Cloud-versus-BLE choice in the shared execution API
or add speculative transport placeholders, routers or registries.
Its `.cloud` and `.ble` connection views are equal peers
using `maestro\connection.py`'s `TransportConnectionStatus`: `configured` means
confirmed configuration, and `connected` means an owned end-to-end live link.
Composition injects their sources; both slots use exactly the same type and
neither is implicitly preferred by the facade. `service_connected`
(HA-to-service) and `stove_connected` (stove-to-service) describe real service
hops when applicable; direct BLE leaves both `None`, not fabricated false links.
New transports reuse this boundary, not arbitrary stove flags
or parallel status providers/registries. Controllers own actual connection
lifecycle; Cloud's existing per-stove provider retains its service assessments
because its account controller is shared. Keep real/mocked wire interfaces
separate; symmetry does not mean HTTP and registers share an API.
The stove does not construct transports, fetch models, expose
raw Cloud DTOs, or build HA metadata. `maestro\__init__.py` preserves historical
Cloud client imports; new code imports the actual owner module directly.

`maestro\cloud\provider.py` owns per-stove cloud ping sequences, live requests,
cached State/Status replies, connection tracking, and command dispatch.
`cloud\stove.py` owns Cloud model loading, retained device
metadata and compatibility accessors for the historical client API. Cloud
feature modules (`readings`, `settings`, `climate`, `fan`, `water_heater`, `clock`, `actions`) interpret
raw values, check current permissions and encode writes; static model capability
interpretation belongs in `cloud\model_features.py`. Keep sentinels,
legacy presets, payload types and calendar encoding out of HA platforms.
`cloud\model_features.py` also attaches existing Cloud operations and adds genuine
Cloud-only readings. Private command-to-entry references retain operations when
installation facts change; there is no parallel operation registry. Keep cached
reading, changing-metadata and timezone callbacks where genuinely needed, not
callback chains for assembling catalogues. Model-update metadata uses the same
decoder helpers; execution classes must not derive separate ranges/options.
Runtime injects the timezone; platforms do not construct clocks.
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
it reads `MaestroStove.features`, attaches HA presentation/lifecycle rules and
owns configuration-driven feature discovery. It must not import Cloud/BLE
implementations or bindings, match model addresses, construct transport features,
or populate stove registries as a side effect of platform enumeration.
`entity_descriptions.py` joins opaque presentation references without Cloud
types, command metadata or alias interpretation. Platform files consume only prepared
semantic operations and HA descriptions: no Cloud/BLE imports, transport-name
branches, connection-field dispatch or association-entry listeners. Adding a
transport must not require transport-specific changes in any platform.
`features\types.py`'s immutable `CachedReading` adapts already-owned cached state
without fetching. `StoveEntityDescription.requires_coordinator_success` defaults
to `True`; independently observable diagnostics can opt out while their reading
owns its precise availability. All booleans use `MczBinarySensorEntity`, including
connection diagnostics supplied by `connection_features`; composition's
`async_watch_binary_features` supplies newly eligible operations through the same
platform ID guard. `consumption_feature` prepares dated history and source
availability; history/counter coordinators retain their independent schedules
and platform listeners without transport selection.
The deliberate HA-boundary exceptions are connection availability policy
(coordinator success combined with the stove's generic connection views) and
independently scheduled statistics/history. `cloud\counters.py` resolves cached
counter operations when `MczCountersCoordinator` is constructed; HA composition
only attaches descriptions. Neither statistics nor feature resolution fetches
through the live provider or starts requests while enumerating entities.
Runtime construction, onboarding, model persistence and raw diagnostics export
may access concrete transport types for their own responsibilities; they must
not become a second path for entity feature access around `MaestroStove`.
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
Control bounds retain their original JSON number, text or null representation.
Validate metadata representation separately from usable feature limits: preserve
optional blank/textual fields and incomplete or reversed bounds unchanged.
The shared model decoder defers controls without finite, ordered limits or usable
options. Reject native nonfinite numbers, booleans and invalid field/container
types, and keep independently confirmed identity fields nonempty.
Saved-field errors identify structural
positions without including private identifiers or payload contents.
Snapshots contain no credentials, live readings or installation/probe facts.

Saved models use the same model-to-feature interpretation, without attaching
live operations. There is no saved-model-specific feature hierarchy or second
control-discovery loop. `SavedModelDefinition` retains association and fetch-time
provenance; diagnostics pair it with the stove's own deferrals, not another
saved-feature registry.
Composition injects resolved features into the physical stove before platforms run.
`async_setup_saved_model_stoves` in the composition root provides explicit,
account-free setup for these definitions; it does not add a config-flow mode.
The ordinary platform classes are reused. Metadata does not implement a reading,
command, current permission or freshness. Unknown readings remain unknown and
all metadata-only commands reject explicitly. Metadata alone constructs or polls
no transport; an eligible association, explicit runtime mode and enabled Labs
may independently attach the read-only BLE implementation.

HYDRO installation/probe-dependent entities remain deferred without confirmed
installation facts. A model-only rule, such as M1 heating-water eligibility,
can establish an unavailable entity without inventing probes. Standalone readings,
firmware diagnostics and statistics
also require evidence absent from the model. Fan identities can be created,
but mode-dependent active speed/preset controls await confirmed operating mode;
mode-independent declarations need no guessed mode. M1 climate presets
also await the bootloader version. Report these limitations and metadata age in
diagnostics rather than inventing eligibility. A supplied saved definition and
Cloud implementation share one physical stove; existing Cloud discovery wins
unchanged, with no duplicate entities or implicit Cloud-only cached-data fallback.
Explicit BLE modes can bootstrap from validated saved metadata during an outage.
Do not put entity selection or model storage inside a transport
provider or make BLE emulate Cloud live responses.

# Shared transport direction

Cloud supplies the existing full feature implementations. BLE has a hardened
read-only controller and standalone room-temperature, current-mode, current-state and alarm readings.
The experimental failover policy uses the existing composition/controller owners;
do not add feature-source, router, manager, registry or duplicate stove layers.
Composition attaches stable cached operations to declared reading entries and
chooses the active implementation beneath the HA boundary. Other
Cloud operations become unavailable and reject writes while Cloud is inactive.

User-confirmed hardware constraint: only M2 stoves support BLE; M1 stoves remain
Cloud-only. Future BLE association/setup must establish M2 eligibility and the
physical stove identity. Shared model/feature contracts do not establish BLE
support for M1. Keep model eligibility at the stove/setup boundary, not in the
feature-neutral register client. This does not mean every M2 device has been
tested.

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
units, scaling or support.
`ble\controller\controller.py` owns temporary identification and
`MaestroBleController`, which resolves a current HA device, verifies the exact
serial and owns one read-only session. It supplies timestamped unsigned register
blocks; writes explicitly raise `NotImplementedError`.
`feature_mappings.py` assembles separate Cloud/BLE bindings for ambient temperature,
current mode, current state and alarm beside their shared semantic definitions. BLE binding types
and span decoding live in `ble\binding_types.py`; generic feature contracts
import no transports and enumerate no transport slots.
`ble\readings.py` applies live availability to these bindings over a cached batch;
it performs no I/O. The coordinator acquires and validates one status block before
sharing that capture with its ordered configured readings. Composition and
diagnostics use each binding's definition and opaque presentation reference, not
sensor-name branches or per-feature requests. Missing BLE mappings create no
BLE operation. The ambient-temperature binding decodes
word 806, signed big-endian 16-bit, divided by ten. This standalone source is
not the active thermostat probe. Each update reads one block at word 800, count
67; ambient temperature uses offset six. Current mode at word 814, offset fourteen,
is unsigned 16-bit: 0 manual, 1 auto, 2 overnight, 3 comfort, 4 turbo.
Unknown mode codes return None and log once per distinct code; only the mode
reading becomes unavailable, with the raw diagnostic evidence retained.
The decoder contract permits None; generic availability rejects unknown values.
Alarm uses the low byte of word 802, code 4; it is not a safety system.
Current state declares the complete 800..803 span. Word 802's low-byte categories
0..6 mean power-on, off, standby, working, alarm, cold-test and feed-screw-loading.
Word 800's low/high bytes supply phase/subphase. Phase 4 selects cooling-down;
otherwise category 4 selects word 803's low-byte recognized A-number.
Normal categories 0/3 are refined by phase 1's subphases 0..6: check, cleaning,
loading, start-1, start-2, stabilization and anti-condensation, or generic turning-on
for unknown detail. Phase 2 refines those normal categories to on.
Phase 3 refines categories 0/1/3 to turning-off (subphase 0/1 supplies shutdown
phase 1/2). Standby, cold-test and feed-screw-loading remain distinct categories,
not invented startup phases. Other shutdown subphases keep the generic shutdown label.
Unknown phase details do not discard a known coarse category; unmapped categories or alarm
numbers return None, logging once per distinct phase/state/code combination.
Alarm remains an independent warning even when cooling takes display priority.
Phase 0 alone does not mean Off: category 2 still means Standby.
This bounded detail rule does not claim literal equality with Cloud state selection.
Do not infer power levels, hot/cold variants, special cleaning, safety-alarm-wait
or hypercombustion from plausible flags without confirmed state-selection semantics.
Cloud's richer states, original State source and aliases stay unchanged.
Scope BLE Current state parity to established M2 applicability. Shared translations
and Cloud aliases do not prove a label applies to M2; uncertain labels are neither
confirmed M2 gaps nor proven M1-only states. Preserve shared Cloud functionality.
Bindings declare a positive word_count and decode only that complete captured
slice. Missing or split/incomplete spans remain unavailable; no missing words
are filled or requested by readers. All scalar and binary readings share one batch.
Mode observation does not establish preset or write support. Larger-read hardware support and
firmware sentinel/source validity remain provisional hardware-test assumptions.
Do not invent a numeric cutoff.
`async_read_serial_number` reads the verified serial register block and decodes
low-byte-first ASCII. `async_identify_stove` owns explicit connect/identify/disconnect,
including failed/cancelled setup cleanup; it enables no feature or ongoing session.
Config flows never own register addresses, word packing or serial decoding.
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

`ble\data.py` owns the immutable cached measurement batch: actual register blocks,
their local capture times, generic register lookup and supplied-binding decoding.
It has no named sensor properties. Live operations and diagnostics use the same
configured bindings and capture; export keys come from their semantic definitions.
Identity exchanges stay outside
the measurement batch. Retain the complete collected status block without
interpreting other words, manufacturing uncollected words or confusing retained
evidence with current entity availability.

# Diagnostics formats and replay

Export only the current organized format. `maestro\diagnostics_formats.py` retains
concrete definitions/readers for each supported file shape, normalizing the HA
envelope and version once without transport types or a schema registry.
The released unversioned baseline is tag `1.9.0`,
commit `c8c44e05ec016173059e8b5a37d2050bddf8a79e`: its
`coordinator.stove_data` contains full State, Status and Model, with optional
consumption/counters alongside it. Keep those existing files loadable unchanged.
Format versions describe incompatible file shapes, not integration releases;
retain old definitions when introducing a new version and reject unknown versions.
The separate `maestro_ble_registers` version 1 recording remains supported.

The current schema has this reading order, without duplicate legacy aliases:

```text
schema_version: 1
captured_at                     local export time, not stove freshness
configuration: entry, options
devices:
  display label:
    identity
    model: definition, source, fetched_at, deferred_features
    connection: selected_preference, effective_mode, active_transport,
                connection_phase, recovery evidence/assumptions
    cloud: connection, original State/Status, consumption, counters
    ble: connection, snapshot (registers, decoded state, original capture times)
```

Missing sources/observations are explicit nulls, never assert-dependent failures
or fabricated successful replies. Preserve raw Cloud field names/types/content
apart from redaction; its reported BLE/online flags are not local connection truth.
Full model definitions appear once. Export reads cached data only.
Never copy private diagnostics content into source, tests, fixtures or docs,
including real dates, filenames, entry IDs, stove/account names, serials, addresses
or network details. Use neutral invented fixtures and fixed synthetic timestamps.
Private reports stay local/session-only; runtime downloads retain their real times.
Retain credential/network redaction after nesting, redact saved associations and
membership, and never leak serial-register words through a wider raw block.
BLE replay requires independently matching, unredacted physical identity;
redacted reports must fail explicitly rather than substitute the caller's identity.
Preserve per-block recording timestamps; a replayed range spanning captures uses
the oldest included timestamp, never a new host time. Mocked data is not live.

# BLE pairing and failover

Use straightforward, responsibility-based names consistently. Use `mocked` for
controllers and operation backed by saved diagnostics, for both Cloud and BLE.
Describe saved files as diagnostics recordings; do not imply their values are live.
Keep existing serialized/configuration keys unchanged when renaming internal code.

Discovery/config flows use HA-provided connectable devices for temporary identity
checks; eligible runtime policy uses the same resolution boundary, never scanning
privately or treating an address as physical identification.
Native Home Assistant Labs owns the `bluetooth_pairing` preview, declared in the
manifest and all translations. It is off by default and persists in HA's Labs
storage. Use `async_is_preview_feature_enabled` and
`async_subscribe_preview_feature`; no code flag, custom options or parallel
feature-flag framework. It gates discovery/pairing and experimental read-only
failover; physical compatibility and recovery assumptions remain unverified.
Enabling reconsiders matching cached advertisements through HA's already-running
Bluetooth manager. Disabling cancels open BLE flows and awaits temporary-client
cleanup, without deleting associations. Modes permitting Cloud may resume it only
after BLE cleanup succeeds; BLE-only stays unavailable without Cloud fallback.
Subscriptions belong to the component or flow lifecycle and must be released.
Disabled discovery aborts before a form, Cloud calls, adapter setup or BLE activity.
The manifest matcher is not the gate. Bluetooth adapters are an optional
`after_dependencies` ordering hint, set up explicitly only after the enabled
flow validates M2 metadata and the user requests connection, or runtime has an
eligible verified association, non-Cloud-only choice and enabled Labs. Do not initialize
Bluetooth for ordinary Cloud accounts just to support an experiment.
Labs is a manifest dependency; Bluetooth adapters remain optional and are only
initialized after those model, identity and user opt-in checks. Do not
modify HA-generated Labs files or claim BLE hardware verification.

The flow requires Cloud onboarding first, even for a newly discovered stove.
One unambiguous cached Cloud BLE-address match may reuse its existing account
and stove after confirmation, skipping redundant account/stove selection.
Multiple matching accounts remain a manual choice. Discovery makes no new
Cloud requests or BLE connections for matching. Revalidate the cached match,
credentials and current Cloud membership before proceeding, and reject stale
matches before saving. Address matching never replaces model/serial checks.
It preserves existing account entry identity/credentials/options and persists
`ble_associations`, keyed by confirmed Cloud unique code, only after M2 metadata,
the exact BLE serial and user confirmation agree. No model or feature inference
may replace physical identification. Failed/cancelled flows must not leave a
partial account, stored association or temporary BLE connection.
An association confirms configuration, not a feature implementation. Missing
preference means Cloud-only, exactly the original Cloud behavior, with no BLE
fallback or automatic connection.
After identification has disconnected, show the native expanded single-choice
connection-preference selector: Cloud-only (default), Cloud with BLE failover,
BLE with Cloud failover, or BLE-only with Cloud for initial metadata. Store its validated
`connection_preference` alongside that stove's association only on final save.
Keep the draft within the flow, preserve legacy associations without migration,
and keep Labs-off cancellation effective on the preference and review screens.
Existing explicit saved choices activate when Labs is enabled; never rewrite
them to the new default. Native options selects the stove and atomically changes
only that association's mode, preserving concurrent other-stove edits and
discovery/account fields. Explain activation and read-only limits in all locales.
Active BLE suppresses normal stove Cloud publications and official-app remote
status/control; deliberately do not poll Cloud concurrently to infer recovery.

`transport_failover.py`'s standalone `TransportFailover` owns per-stove selection,
transition state, retry/backoff decisions and provisional recovery rules. It
consumes cached observations and time, without HA imports or client calls.
Use `checking_cloud` for its recovery phase and `check_cloud` for requested work:
neither is a third transport or a physical temperature probe. Diagnostics keep
that phase separate from the actual active transport.
`coordinator.py` retains native scheduling/lifecycle and composition-only physical
resources; controllers retain actual connect/read/disconnect. Ordinary Cloud-only
does not create or evaluate a failover policy. Do not duplicate its decisions
back into composition or add a router/manager hierarchy.
There is one active path, serialized Cloud request admission/draining, one BLE
owner and bounded scheduling. Per-stove Cloud gating includes live reads, writes,
history, counters and post-command refresh requests; other account stoves keep
their own Cloud policy. No command replay or cross-transport write fallback.
Keep the policy constants isolated: polling 10 seconds, BLE retry 30 seconds
with exponential backoff capped at 300 seconds; Cloud-first releases BLE every
300 seconds for a 60-second recovery window. Provisional Cloud staleness is
60 seconds without candidate advance. Recovery requires reported connection
and two distinct advances of Status.LastSTDT beyond the pre-disconnect baseline.
Identical replies, HTTP success and host clocks are not proof of recovery.
This is a user-authorized heuristic for hardware testing, not verified freshness.
Protocol/identity violations block automatic BLE retries until explicit policy
or Labs reconsideration; transient failures use backoff. Preserve account
reauthentication/server backoff without disabling healthy BLE readings.
Keep client ownership on failed disconnect and refuse unload rather than open
overlapping clients. Serialize Labs/mode/unload cancellation; no private scans.

Use the display names **Integration to cloud connection**, **Stove to cloud
connection**, and **Integration to stove BLE connection**. They distinguish
the integration's latest authenticated Maestro Cloud update for each stove,
Maestro's reported stove-to-Cloud link, and an owned direct Bluetooth link.
Avoid "Home Assistant cloud" names that imply Nabu Casa. Preserve the existing
Cloud diagnostic unique IDs and translation keys when clarifying display names.
Only confirmed saved M2 associations expose the Bluetooth diagnostic. All three
entities read the shared stove's scoped connection views, not concrete transports.
The runtime BLE controller supplies the actual verified connection source, even
during Cloud outages; Cloud-only and Labs-off do not open it. Association
metadata, advertisements and temporary config-flow clients are not connections.
Do not start a controller, scan or poll merely to populate this diagnostic.

Keep Bluetooth discovery keys on the account entry even though its unique ID
is the username and the discovery flow uses the BLE address. Permitted device
removal clears only that stove's association and discovery key, then requests
targeted rediscovery through HA's already running Bluetooth manager. Account
removal uses HA's discovery-key lifecycle, with targeted fallback for older
associations lacking keys. Preserve links owned by other accounts; do not
initialize Bluetooth or bypass the Labs setting to rediscover.

Describe operation as **failover**, not concurrent transports:
the saved preference chooses Cloud-only, Cloud-first, BLE-first or BLE-only, with
one active live path at a time. BLE suppresses
normal Cloud processing/publications while connected; deliberate MQTT or Wi-Fi
disconnection has not been established. Do not claim seamless recovery or
complete local control. Never resend a potentially executed command after a
timeout, including over the other transport.
Offline startup for explicit BLE modes uses strictly validated associated saved models and cached
account membership metadata, never saved readings or fabricated Cloud replies.
Ordinary Cloud-only cache/save failure semantics remain unchanged.
An unrelated Cloud stove's missing optional model must not block verified BLE.
Model recovery refreshes ordinary HA platform presentation without replacing
the coordinator, stove, retained feature operations or physical BLE ownership.
Diagnostics are cached/read-only, including missing Cloud replies and saved-only
setup: selected/default preference, effective mode, actual transport, owned
transition reason/time, reading/candidate ages, recovery baseline/advances and
provisional rules. Do not perform requests or expose additional identifiers.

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
