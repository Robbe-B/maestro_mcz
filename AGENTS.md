# Architecture and ownership

Keep one physical `MaestroStove`, one set of Home Assistant entities and one
feature-access API: `stove.features`. Reading or enumerating features must not
fetch data, rebuild the catalogue or construct a transport.

Simplify end-to-end consumer paths, not just class names. The same supported
semantic feature uses the same entity implementation, meaning, units, rounding,
availability contract, identity, presentation and cumulative semantics across
transports. Acquisition timing belongs to transports and the coordinator;
missing or unsupported observations must not fabricate equivalence.

**Concrete Cloud mappings belong in Cloud; concrete BLE mappings belong in BLE.
Keep `maestro/feature_mappings.py` as the transport-independent prepared-operation
assembly point, not a home for either transport's declarations. Shared feature
contracts know neither.**

Ownership-table paths are relative to `custom_components/maestro_mcz/`.
Elsewhere, `cloud/`, `ble/` and `features/` refer to subdirectories of `maestro/`.

| Owner | Responsibility |
|---|---|
| `maestro/features/definitions.py` | Stable semantic feature keys, value types and units. |
| `maestro/features/types.py` and family modules | Typed operations, bounds, composite capabilities and shared semantic request validation; no wire metadata, concrete transports, HA enums or mutable live state. |
| `maestro/features/catalogue.py` | Ordered `ResolvedFeature` declarations and operations, normalized choice/numeric/fan/climate/clock capabilities, shared semantic-instance matching, `StoveFeatures` and deferrals; no second lookup catalogue. |
| `maestro/cloud/feature_bindings.py` | Construct ordered Cloud field/command mappings, sources, aliases, generation and installation restrictions using Cloud-owned types. |
| `maestro/ble/feature_bindings.py` | Construct ordered BLE register/span/decoder/encoder mappings using BLE-owned types. |
| Each transport's `binding_types.py` | Its own mapping types and protocol decoders/encoders; never require another transport's interface. |
| Each transport's `features.py` | Prepare its implemented operations from declarations and retained sources; no other transport's implementations or composition state. |
| Each transport's `operations/` | Concrete implementations of shared operation contracts, grouped by readings, settings and implemented composite/action families; not one module per HA entity. |
| `maestro/feature_mappings.py` | Join prepared readings, settings and composites by semantic instance, retaining operations with a supplied active-source selector; no concrete transport imports, slots, construction or policy phases. |
| `maestro/cloud/model_features.py` | Decode fresh or validated saved models into normalized declarations, capabilities and Cloud binding references; runtime preparation belongs in `cloud/features.py`. |
| `maestro/stove.py` | Physical identity, configured features and injected connection views; no Cloud DTOs, transport construction or HA presentation. |
| `coordinator.py` | Runtime composition, eligibility, native HA acquisition, polling, explicit failover execution, post-command refresh and device-registry synchronization. |
| `runtime/source.py`, `runtime/cloud.py` and `runtime/ble.py` | Retained per-device source ownership: controller lifecycle, prepared contribution, acquisition/task/subscription lifetime and confirmed release. No selection policy or duplicate backend state. |
| `entity_setup.py` and `entity_descriptions.py` | Pair prepared operations with HA presentation and lifecycle rules. Platforms consume those pairs. |

Both transport mappings reference the **same `FeatureDefinition`** for a logical
feature through the binding's keyword-only `feature` field; the shared reading
operation still exposes `definition`. Equivalent ordered reading collections
are `SENSOR_READINGS` and `BINARY_READINGS`; keep distinct supported/legacy control
groups separate. Use the same terminology and comparable module layout for equal
responsibilities across transports (`binding_types`, `feature_bindings`,
`operations/readings`, `operations/settings`). Keep concrete operation
implementations under each transport's `operations/`; bindings, preparation,
model decoding, acquisition and controllers retain their separate owners.
Operation packages have descriptive `__init__.py` files without re-exports.
Name family-specific preparation explicitly; transport prefixes on
classes clarify ownership. Named mappings need no transport suffix inside their
owner. Both transports prepare operations in `features.py`; Cloud-only model
decoding stays in `model_features.py`. Comparable jobs need clear names, not
artificially identical signatures or parallel abstractions.
The coordinator wires implemented transports and adapts policy to a source selector;
adding a transport must not require changes in `feature_mappings.py`. Transport
owners prepare and retain their readers, commands and freshness rules. Generic
assembly selects one caller-named source, never infers eligibility from a Cloud
implementation or reroutes a failed write. Catalogue eligibility remains explicit.
Normalized model capabilities belong to the resolved declaration, not an executable
Cloud source or unavailable-operation sentinel. Changing model metadata updates
that declaration; missing implementations never erase declared choices or numeric
limits. Transport implementations consume the same normalized declaration.
Validate declared choices and finite in-range numbers once at the concrete setting
using shared semantic helpers, before encoding. Integer settings reject fractions;
decimal settings preserve them. Codecs own wire representation, not duplicate
semantic constraints. Generic composition selects once without revalidating or
replaying; transport-specific availability and command permission remain distinct.
Cloud scalar and fan operations prepare their commands inside per-stove Cloud
admission; BLE live/information acquisition and commands share lifecycle admission.
Cancel and join acquisitions before taking admission for a policy reset or unload,
but let admitted commands finish. Fan numeric limits, named presets and explicit
Off are independent declarations: missing numeric bounds never authorize positive
levels or remove otherwise supported Off/preset commands.
Composition must not construct Cloud fields/source/alias/generation rules or BLE
addresses/spans/decoders. Transports must not import their declarations back from assembly.
Generic consumers must not branch on sensor identity or interpret wire metadata.

Both controller interfaces expose `lifecycle_for(StoveIdentity)`, retaining one
shared lifecycle contract per physical stove. Cloud controllers own per-stove
admission and request draining; their provider/model objects consume that owner.
BLE controllers reject another stove's scope and return their physical lifecycle.
Each transport's `controller/lifecycle.py` owns actual admission and release;
controllers retain account discovery or physical identification, not a second gate.
Real and recorded BLE controllers use the same `BleDeviceLifecycle` admission and
release policy. Their register resources supply cleanup and actual connection
ownership; recorded lookup owns no external connection and has no admission flag.
Per-device source runtimes retain those controller references, transport-owned
operation contributions and native acquisition handles. Shared runtime release
joins the registered source work; failover policy does not own those resources.
Keep ordinary subscription cleanup with the source, not a second coordinator
dictionary. A third source implements the same runtime contribution and release
boundary; setup and selection policy remain explicit. Independently dated history
retains its specialized consumer discovery and native schedule. Its acquisition
handle still belongs to the source, so a pending history request is joined before
request admission can drain; the consumer view is derived, not another owner.
The history acquisition owns its initial background request and native schedule
resumption. Inactive queued work stops before HA changes dated cache/error state;
platform discovery subscribes but does not start source acquisition.
The shared handover boundary closes source admission, joins runtime-owned
acquisitions, then awaits confirmed source release. Cloud drains per-stove
requests without closing the shared account client; BLE settles physical-client
cleanup. Connection readiness is not release completion. Keep those resource
details at the source, not in generic policy or entities.
Cached start readiness belongs to the controller and performs no connection or
scan. Check it before releasing a healthy source; an absent candidate schedules
normal backoff without withdrawing that source. Readiness never confirms release
or a working link. Actual start resolves again after exclusive handover, and any
unresolved old ownership still blocks fallback.
BLE runtime resolves current HA scanner paths as well as retained device history.
Use public connector readiness and known local capacity without reserving a slot;
unknown local capacity remains attemptable. One usable alternative is sufficient.

Use existing `ResolvedFeature`, `StoveFeatures` and reading contracts. Preserve
ordered alternatives and repeated instances sharing a semantic key:
`presentation_key` is an opaque consumer-owned reference, and `identity_suffix`
preserves an instance's registry identity. Neither grants support or is a command
address. A semantic key is not a Home Assistant registry suffix.
Use shared ordered semantic/suffix matching for declaration pairing, including an
unspecified candidate suffix. Presentation participates in retained source
identity, not cross-transport matching. Consume each instance once; binding
equality remains a separate, transport-owned cache identity.

Preserve operation instances across enumeration, failover and temporarily missing
readings. A genuinely changed model or composite capability set must update
operations and metadata rather than retain stale ranges/options. Keep
`CloudModelFeatures` as parsing/binding state, not a second feature API.

`coordinator.stoves` is a side-effect-free retained mapping. Reconcile model,
account and installation changes explicitly before publishing ordinary listeners.
Cloud decodes changed models and projects normalized requirements; normal polls
must not decode a model merely to enumerate features.
`BleOperations` in `ble/features.py` retains BLE implementations and publishes or
invalidates their complete live/information captures. Never recover that inventory
from generic composition. During same-session acquisition, keep the previous
complete capture usable only while it remains fresh; failure and session changes
revoke it, and command admission still waits for acquisition to finish.

Ordinary platforms use `async_watch_features` and their existing unique-ID guard
for late discovery. Register the watcher synchronously before initial emission.
Model recovery must not unload/reload platforms; only independently dated history
retains specialized discovery and native acquisition subscriptions.

Before implementing, map the feature to its existing operation contract and owner,
then reuse them. New bindings of an existing operation kind require no shared
composition or entity changes. Prepare families at the transport owner and use
the single typed `join_prepared_features` boundary; do not expand coordinator
family wiring. New transports need owner implementation and runtime connection/
policy wiring, not transport slots/branches in shared contracts or platforms.
Genuinely new operation contracts may extend the typed boundary once.
Do not add speculative routers, managers, feature-source
layers, factories, registries, mutable metadata bags, universal dispatchers,
duplicate entity hierarchies or one forwarding file per concept. Add files for
real owners and consumers.

Explain non-obvious design choices once at their owning class or helper. Prefer
clear names and simple code; avoid unexplained new concepts, repeated boilerplate
and comments that merely restate the code.

## Transport responsibilities

- `cloud/provider.py` owns per-stove ping sequences, live requests, cached
  State/Status, connection tracking and command dispatch. `cloud/stove.py` owns
  model loading, retained device metadata and historical client accessors.
  `cloud/controller/controller.py` owns account authentication, HTTP requests
  and transport retries.
- Cloud operation modules interpret values, permissions, sentinels, legacy presets
  and write/calendar encodings. Static capabilities and model-update metadata use
  the decoder helpers in `cloud/model_features.py`; execution classes must not
  derive separate ranges/options. Keep callbacks only where cached readings,
  changing metadata or timezone genuinely require them. Runtime injects timezone.
- `cloud/account.py` owns account discovery, linked stoves and account-wide
  refresh failures. Live refresh never fetches history or lifetime counters.
  M2 firmware metadata also uses independent native acquisition, daily and on
  explicit entity refresh, with the same Cloud admission and joined cancellation.
  `cloud/operations/updates.py` reads the provider's complete cached board/panel
  snapshot through the ordinary `stove.features.updates` family. Versions and
  translated release descriptions are read-only; no installation, confirmation
  endpoint or BLE fallback is implemented. Do not equate API panel firmware with
  the connection-module diagnostic or infer semantic version ordering.
  A per-stove native HA counter acquisition coordinator owns hourly scheduling,
  debounce, retries and errors without blocking live updates or commands. It only
  fetches into Cloud's provider cache and has one publication bridge to the main
  coordinator's ordinary sensor listeners. Cloud's provider retains replies, success
  and capture time. `cloud/operations/readings.py` reads all cached Cloud sources
  through `cloud/model_value_reader.py`; COUNTERS uses its own success/cache, never fresh
  State/Status as evidence of counter freshness. Ordered field alternatives and
  unit divisors remain Cloud binding metadata.
  Counters use `stove.features.readings`, normal sensor discovery and retained
  operations, not a separate entity, collection, reader or wiring engine.
  Acquisition does not construct features or trigger a live refresh.
  History retains its independently dated cache and schedule.
- Each transport's real and mocked controllers implement its own
  `controller_interface.py`. Real and mocked are alternatives, not successive
  layers. BLE does not implement HTTP or manufacture Cloud responses.
  Controller package `__init__.py` files are descriptive only, without re-exports
  or initialization. Cloud request/response formats and cached-response readers
  stay under `cloud/`, outside `cloud/controller/`.
- Import the actual owner directly. `maestro/__init__.py` retains historical
  Cloud client imports only for compatibility. Keep dependencies acyclic; import
  coordinators from `coordinator.py`, not integration `__init__.py`, and shared
  constants from `const.py`, not setup/config-flow modules.

# Model interpretation and saved metadata

## Matching and support

Preserve Cloud first-match priority, M2-before-M1 aliases, group case/whitespace
handling and sensor case handling **without trimming sensor names**.
`cloud/model_value_reader.py` reads the declared field from the selected cached
State/Status response; it performs no HTTP requests.

Keep installation facts and support checks in `features/installation.py`, with
raw fields in Cloud. Declare optional rules in bindings and reuse shared checks,
not platform configuration logic. Equal models and confirmed facts must yield
equal model-derived identities, options and static bounds regardless of transport.
Use "HYDRO installation configuration" for HYDRO-specific rules; keep water-heater
operations in `features/water_heater.py` and `cloud/operations/water_heater.py`.

A declared control, observed value, current permission and implemented write are
different facts. Omit unsupported entries at discovery, reflect support loss in
availability and reject unsupported writes. Entries without rules retain their
behavior. Thermostat installations may expose targets without measured tank
temperatures. Missing required limits/options defer controls; preserve valid zero
and never invent generic bounds, probes, firmware or operating modes.

Keep those decisions at their existing owners: declarations describe model
support/capabilities and enabled/visible permission; `ModelRequirement` evaluates
installation eligibility; source operations decide whether their observations are
readable. Request validators and transport lifecycle admission together determine
whether a particular command can execute. Existing `supported`, `available` and
`writable` contracts combine the relevant decisions, not interchangeable evidence.
Do not homogenize source observation requirements or add parallel status layers.

Only M2 stoves are BLE eligible; M1 remains Cloud-only. Onboarding and cached
association eligibility must share `get_ble_model_eligibility`/
`BleModelEligibility`: require matching model/sensor metadata and affirmative M2
evidence. The legacy `get_model_generation` fallback to M2_PLUS proves neither
BLE eligibility nor tested hardware support. Keep eligibility at setup/stove
composition, not in the feature-neutral register client. Model declarations
never prove a transport implements a reading or write.

## Storage and offline setup

- `model_cache.py` saves complete definitions only after confirmed live Cloud
  fetches, never mocked data. Loading requires a confirmed stove/model/sensor-set
  association and HA's supported storage version.
- Validate every persisted field through `cloud/model_metadata.py`, never the
  permissive mocked-response parser. Preserve full definitions and original fetch
  time. Snapshots contain no credentials, live readings or installation/probe facts.
- Preserve bounds' original JSON number/text/null representation, optional
  blank/text fields and incomplete/reversed bounds. Representation validation is
  separate from usable limits: defer controls without finite ordered limits or
  usable options. Reject native nonfinite numbers, booleans in numeric fields and
  invalid field/container types; confirmed identity fields must be nonempty.
  Errors identify structural positions, not private identifiers or payloads.
- Saved models use the same interpretation and ordinary platforms, with explicit
  unavailable operations, not a saved-feature hierarchy or second discovery loop.
  `SavedModelDefinition` retains association/fetch-time provenance; diagnostics
  pair it with the stove's own deferrals.
- `async_setup_saved_model_stoves` provides explicit account-free composition
  before platform setup, not a config-flow mode. Metadata implements no reading,
  command, permission or freshness: unknown stays unknown, commands reject
  explicitly, and metadata alone constructs/polls no transport.

Without confirmed installation facts, defer HYDRO/probe-dependent entities.
Model-only rules may establish an unavailable entity, such as M1 heating-water
eligibility, without inventing probes. Standalone readings, firmware diagnostics
and statistics need evidence beyond the model. Fan identities may exist while
mode-dependent speed/preset controls await an observed mode; mode-independent
declarations need no guessed mode. M1 climate presets await the bootloader
version. Report limitations and metadata age in diagnostics.

Saved and Cloud implementations share one physical stove; existing Cloud
discovery wins without duplicate entities or implicit Cloud-only cached fallback.
Explicit BLE modes may bootstrap during an outage from validated associated
models and cached account membership, never saved readings or fabricated replies.
Preserve ordinary Cloud-only cache/save failure semantics. An unrelated Cloud
stove's missing optional model must not block verified BLE. Model recovery updates
ordinary platform presentation without replacing the coordinator, stove, retained
operations or physical BLE ownership. Providers must not own entity selection or
model storage.

# Home Assistant boundary and identity

`entity_setup.py` reads `stove.features` and adds descriptions/lifecycle policy.
It must not import concrete transports/bindings, match addresses, construct
transport features or populate registries during enumeration.
`entity_descriptions.py` interprets only opaque presentation references, not Cloud
types, commands or aliases. Platforms must not import transports, select by
transport name, dispatch on connection fields or listen for association edits.

Runtime construction, onboarding, persistence and raw diagnostics may use
concrete transport types for their responsibilities, never as a second entity
feature-access path. Deliberate HA-boundary exceptions are connection availability
using generic stove views and independently scheduled history/statistics.
`consumption_feature` supplies dated history and source availability.
The acquisition bridge attaches first counter sources before ordinary account
listeners publish. Use native hourly intervals and server-requested retries,
not main-owned task/due-time scheduling. Manual entity refresh submits a native
debounced counter request without waiting for totals. Hourly acquisition remains
independent of the live polling switch; the owning entry still supplies task,
reauthentication and unload lifecycle. Cloud-inactive/BLE-only stoves make no
counter requests. Native shutdown stops timers, not an active fetch: explicitly
track, cancel and join that fetch before BLE takeover or unloading.
Never replace their original successful capture time with a live-update time.

Use `MczBinarySensorEntity` for all booleans, including `connection_features`.
`async_watch_binary_features` supplies newly eligible operations through the same
platform unique-ID guard. Keep the first definition and warn on later collisions,
including deferred batches; identical IDs on different platforms are allowed.
`requires_coordinator_success` defaults to `True`; independent diagnostics may
opt out only when their reading owns precise availability. `CachedReading`
adapts cached state and performs no fetch.

Preserve entity IDs, unique IDs, customized names, options and automation-facing
state values independently of internal binding IDs. Climate remains composite;
room temperature and room setpoint are distinct. `device.py` builds DeviceInfo;
`coordinator.command_errors()` translates errors and requests reauthentication.
Cloud must not raise HA exceptions or own entry callbacks.

Use translations for default names, never hardcoded overrides. Use sentence case
with acronyms/proper names intact. Keep HA presentation, `strings.json` and **all
shipped locales** aligned whenever text/keys change, including placeholders.

# BLE protocol and acquisition

BLE is experimental: implemented observations and settings are declared in
`ble/feature_bindings.py`, not implied by captured words or model metadata.
No reading grants control writes, thermostat probe selection or another family.
Eco Start / stop, existing-schedule Timer enable, Manual power levels and
model-supported room fans, the existing room climate, Tones, room/eco and eligible
HYDRO hysteresis and water targets, pump-on minimum temperature, standby-entry/exit
delays, Alarm reset and the existing Date & time / explicit time-sync controls
have implemented writes.
Their ordinary entity identities remain unchanged; schedule editing is not
implemented. `BleSettingBinding[T]`
declares independent read/write addresses and typed codecs.
`ble/operations/settings.py` reuses one cached setting/acknowledged word-command
implementation. Boolean
bindings encode 0/1; choice bindings encode their own wire values. The thin choice
setting validates declared option membership, never power-specific encoding.
Numeric settings validate normalized model bounds once before their binding
checks representable wire precision. Tones use word 1010 (0 silent, 1 normal,
2 high); ambient negative/positive hysteresis use 1011/1012 and eco
negative/positive hysteresis use 1013/1014 as signed tenths. These reuse the
Operational settings batch, not extra reads. Sub-tenth requests fail explicitly;
the existing entity step and Cloud numeric validation are unchanged.
HYDRO heating-water margins use 1028/1029, domestic-water margins 1032/1033,
buffer margins 1040/1041, and pump-on minimum temperature 1027, all signed tenths
in the existing Operational settings block. Negative/positive name the margin
direction, not an instruction to negate values. Keep M2 hysteresis presentation
alternatives and their 0.1-degree steps; pump presentation retains its existing
one-degree step. Reuse declared installation eligibility: saved models alone
cannot establish HYDRO installation facts, and the pump gains no extra rule.
Alarm reset uses the shared `Action` contract and existing button identity. An
explicit request writes unsigned word 907=1 once with function 06, using current
model permission and owned BLE connection admission. No current-alarm allowlist,
extra read, 1-to-0 pulse or optimistic alarm/history clearing is implied.
Acknowledgment confirms the command, not fault clearance; hardware-specific
reset outcomes and timing remain unverified. Keep physical-intervention cautions.
Ignition/standby-exit and shutdown/standby-entry delays use unsigned whole seconds
at 1789 and 1790 respectively, with one function-06 write to the selected word.
Preserve model limits and the existing one-second step, not a five-minute UI step.
The clock uses one `BleClock` implementation for both existing identities and the
same cached Status exchange capture. Normalized `ClockCapabilities` describe
advertised components independently of executable sources; an atomic BLE commit
requires the complete calendar. Inject HA's configured timezone. Read 900..904
as packed day/month, full year, hour/minute, second/Monday-zero weekday and the
preserved format flag. Commit exactly those five words with one acknowledged
function-16 command including the calendar-set flag, never neighboring power or
reset words. The RTC's two-digit year encoding permits writes in 2000..2099.
Do not change display-format/daylight-saving settings or synthesize readback from
host time. The sync button captures host time only on an explicit press; no
automatic synchronization or schedule editing is implied.
Composition retains one `CachedSetting`, preserves model support and selects one
command path. Never retry or fall back after an uncertain write. Mode/unload
changes join the bounded command via the existing transport lifecycle lock.
Hardware, firmware source/sentinel validity and larger-read support remain
provisional; do not invent numeric cutoffs or claim verified compatibility.

Pellet level low reuses the ordinary cached binary reading. Digital input word
717 bit 7 means enough pellets, so the warning inverts it. Word 1023 must be
exactly 1 for the enabled probe (0 disabled; other codes unknown), and the model
must advertise its probe setting. Both words require fresh live captures from
the existing Live values and Operational settings batches. A binding's optional
`enabled_by` observation stays BLE-owned; missing equipment evidence never
becomes a healthy state or an inferred consumption estimate. No new acquisition
or probe-setting write is implied. Physical probe behavior remains unverified.

## BLE completeness boundaries

Use the [central BLE limits](docs/configuration.md#ble-support-and-limits) and
[entity support inventory](docs/entities.md#reading-the-support-tables) when
assessing parity. Keep intentional exclusions separate from unconfirmed
capabilities and remaining implementation work:

- M1 lacks BLE hardware and is intentionally Cloud-only, not unfinished BLE work.
- Dated consumption history, including yesterday's consumption, is intentionally
  Cloud-only. Lifetime counters are different. Do not invent local consumption
  estimates or include history in required BLE parity.
- `wifi_probe_temperature` reads Cloud `STATUS.sondaWifi`. Its M2 applicability
  and a distinct BLE equivalent are unconfirmed, not proven impossible. The M1
  Wi-Fi accessory and newer Bluetooth thermostat remote are not interchangeable
  evidence. Word 806 is ambient temperature (`temp_amb_install`); never alias it
  to this separate feature. Reconsider with a real M2 `sondaWifi` observation and
  known probe/input configuration, or authoritative equivalent field/dataflow.
- Installed firmware-version readings exist over BLE. Available-update discovery
  is intentionally Cloud-only, with no BLE equivalent; do not track it as a
  missing BLE implementation. Firmware installation and
  schedule editing are not implemented Cloud features and are not BLE parity
  obligations.
- Last alarm code uses the newest stored BLE ring insertion, not the greatest
  timestamp, current alarm at 803 or saved operational context at 2769.
  Independent information acquisition reads header 2026, the selected four-word
  record from 2028 onward, then confirms the header without retrying a changed
  ring. It runs on connection and hourly, not in live measurement batches.
  Empty, inconsistent or unsupported records remain unavailable; recognized
  full-width codes use A-code formatting without truncation or inferred meanings.
  Stored code 100 is displayed as A100 without an inferred meaning; it does not
  extend Current state's translated active-alarm vocabulary.
  A reset acknowledgment never changes the cached history. Correspondence to
  raw Cloud `State.last_alarm`, including empty/reset behavior, and physical
  compatibility remain unverified; this is source-specific behavior, not proven
  literal parity.
- Established M2 Current state enum and phase mappings are implemented.
  Exhaustive literal Cloud/BLE state-value equality across model/firmware
  transitions remains unverified. Hot/cold/power distinctions are not confirmed
  missing M2 states, nor are they proven M1-only. Keep unknown-value handling and
  canonical shutdown behavior; do not invent state refinements.
- HYDRO readings and target controls are implemented but await physical HYDRO
  validation. Initial Cloud account/model/identity setup remains required;
  completeness does not promise fully local onboarding.

## Client and controller lifecycle

- `ble/ble_client.py` owns explicit connect, encrypted MCZ Modbus exchanges and
  disconnect. Keep its protocol explanation accurate: GATT roles, envelope byte
  order, AES/padding/CRC, register encoding, fragments and error/session policy.
- Resolve a fresh connectable HA `BLEDevice` for every connect; never scan
  privately or pass a raw address. HA owns discovery/adapters/proxies; the
  controller owns physical identity, interpretation and lifecycle. Use a new
  underlying client each connection, bounded establishment retries and at least
  a ten-second connection timeout. Cancellation must clean the tracked client.
- Serialize exchanges and validate exact reads, write echoes and Modbus
  exceptions. **Never retry an exchange or resend an uncertain command**, including
  on another transport. Timeout, cancellation, malformed reply or transport error
  discards the session and closes GATT before another explicit connection.
  Session callbacks ignore stale notifications/disconnects; the response counter
  relationship is not a verified transaction-ID guarantee.
- Bound submission, response, subscription and disconnect time. Cleanup must be
  cancellation-safe; expose failures and retain ownership rather than allow
  overlapping physical clients. Respect negotiated write-without-response limits;
  there is no verified outbound fragmentation protocol, so do not invent splitting.
- `MaestroBleController` verifies the exact serial and owns one session;
  writes use the existing serialized client and exact function-06 echo.
  Mocked controllers still reject writes. `BleRegisterValues` contains unsigned words,
  address, capture time and origin, not feature meanings, units or support.
  `async_read_serial_number` owns the serial span/low-byte-first ASCII decoding.
  `async_identify_stove` owns temporary connect/identify/disconnect and failed or
  cancelled cleanup; it grants no ongoing session. Config flows own no register
  addresses, packing or serial decoding.

## Cached batches and decoding

`ble/data.py` owns immutable captures and named acquisition blocks: **Status state
registers 800/count67**, **Live values 700/count30**, **Operational settings
1000/count48** and **Status exchange 900/count11**, distinct from Cloud
State/Status endpoints.
The only approved narrow exception to confirmed whole-block acquisition is
**Standby delays 1789/count2**, covering only standby exit/entry in unsigned
seconds. It supplies authoritative readback outside Operational settings; this
does not authorize other guessed or expanded reads.
Read all five once per update at the existing cadence;
bindings select exact slices, never additional requests. Keep block definitions
separate from semantic features. `BleData` has generic lookup/supplied-binding
decoding, not named sensor properties; `ble/operations/readings.py` applies live
availability without I/O.
Eco readback is word 1022, with writes at the same address. Timer readback is
word 818 bit 6 in the low-word-first flags span; writes enable the stored schedule
at word 2766. No schedule or clock blocks are acquired for this switch.
Manual power reads and writes the unscaled requested level at word 1003 within
Operational settings. Its ordinary `ChoiceSetting` retains string options from
the model, not a universal 1..5 range. BLE writes one acknowledged unsigned word;
unknown or undeclared levels remain unavailable. Shared composition preserves
dynamic options, and model changes update the existing select entity.
Room fans use requested levels at 1018..1020, not actual speed indices. Silent
commands request global 1004; active Silent is flags word 818 bit 5. Leaving
Silent and setting a fan is one lifecycle-locked sequence of acknowledged words,
never a fan-register -1 alias, replay or rollback after a partial failure.
Room climate retains normalized declaration capabilities, including the selected
room-setpoint definition; model metadata never identifies an arbitrary probe.
Installation ambient temperature is 806, selected targets are 1015..1017 in signed
tenths and mode requests are 1001. Power requests toggle with acknowledged word
906=1 only for a known different heating state. No status-exchange acquisition
is needed for that write; power/activity come from the existing 800 batch.
Acknowledgements do not fabricate observed startup, shutdown or mode changes.

Component information **108/count92** and database information **1991/count8**
use the same verified BLE controller, acquired at connection and hourly while BLE
owns the stove. `MczInformationAcquisitionCoordinator` is auxiliary native HA
acquisition, alongside Cloud counter acquisition and dated consumption; it creates
no entity or feature API. Its one publication bridge updates ordinary system-info
operations/device metadata. Join its active acquisition before releasing BLE;
native shutdown alone cancels timers, not an in-flight exchange.
Keep information captures and their original times separate from recurring live
measurements. Only publish complete information acquisitions; information readings
require the owned live connection but do not use the 30-second measurement expiry.
Scalar and system-information discovery use the same source-evidence retention:
discover only supported, observed readings, then retain them through missing values
or transport changes. Evaluate eligibility on concrete Cloud candidates before
retaining consumer operations, never on a selected-transport wrapper's value.
Real support loss removes the retained source; changed models attach fresh sources.
Decode text as low-byte-first pairs through the first NUL, preserving version
characters; motherboard application name/version also supply physical software
metadata. Blank or malformed text is unknown, not a live-update failure.
The whole component block contains private serial words at 150..157 and must be
redacted on export; also protect any capture overlapping motherboard serial
100..107 or physical identity 2780/count8. Retain the actual captures internally,
never fabricate replayable zeros. The existing Panel firmware entity reads the
connection-module application version 190..197, matching Cloud `mc_vs_app`
verbatim; it does not describe remote-controller `mdc_vs_app` at 240..247.
Other component fields do not become supported entities merely because their
information words were captured.

Validate exact address/count, publish one complete batch to all scalar/binary
readings, and invalidate the whole live update on any failed, malformed or
cancelled block. Controllers may retain successful disjoint captures for
diagnostics with original per-block times, but partial or retained evidence is
never live. Retain all collected words without interpreting unrelated values;
identity exchanges remain outside measurement batches.

Bindings require positive `word_count` and the complete captured span. Missing,
split or incomplete spans stay unavailable: never fill words, fetch from a reader
or infer support from a neighbouring register. Live readings and diagnostics use
the same bindings/capture; export keys come from semantic definitions.

Lifetime counters and maintenance use complete low-word-first spans in the
existing state batch, never a redundant counter-page request. Preserve confirmed
whole-hour conversion, valid zero and signed overdue maintenance; do not conflate
lifetime, resettable service or session totals or invent rollover correction.
Counter entities retain their cumulative state class; maintenance remains a
countdown measurement. Cloud unit/source priority stays unchanged.

Keep proven conversions, byte extraction and Current state precedence in
`ble/binding_types.py` and their regression scenarios, not a duplicate catalogue
here. Preserve valid zero, signed temperatures, unscaled **actual** equipment
speeds and the distinction from requested speed/output. Ambient temperature is
standalone, not the active thermostat probe; mode observation grants no presets
or writes. Unknown values return `None`, warn once per distinct mode code or
phase/state/alarm combination and affect only the corresponding reading.

Current state retains proven coarse categories and startup/shutdown detail;
unknown phase detail must not discard a known coarse category. Alarm is an
independent warning even when cooling takes display priority, not a safety
system. Do not infer power/hot-cold/special-cleaning/safety-wait/over-firing states
from plausible flags. Preserve Cloud's richer states, original State source and
aliases. Assess parity only for established M2 applicability: shared translations
prove neither an M2 gap nor an M1-only state; full parity remains unverified.

# BLE pairing and user opt-in

Native HA Labs owns the off-by-default `bluetooth_pairing` preview and storage.
Declare it in the manifest and all locales; use
`async_is_preview_feature_enabled` and `async_subscribe_preview_feature`, not
custom options, code flags or another flag framework. Do not edit HA-generated
Labs files. Subscriptions belong to component/flow lifecycle and must be released.

- Disabled discovery aborts before forms, Cloud calls, adapter setup or BLE
  activity; the manifest matcher alone is not the gate. Enabling reconsiders
  cached advertisements through HA's running Bluetooth manager.
- Labs is a manifest dependency. Adapters are optional `after_dependencies`,
  initialized only after enabled-flow M2 validation and user-requested connection,
  or eligible runtime association, non-Cloud-only choice and enabled Labs.
  Do not initialize Bluetooth for ordinary Cloud accounts or rediscovery.
- Disabling cancels open BLE setup/options flows and persistently resets every
  account's explicit stove preference to Cloud-only, including BLE-only, without
  deleting verified associations or metadata. Apply this also at startup with
  Labs off. Cloud resumes only after confirmed physical cleanup; uncertain
  release still blocks it. Re-enabling never restores the old modes.
- Cloud onboarding is required first. One unambiguous cached BLE-address match
  may reuse its account/stove after confirmation; multiple accounts require manual
  choice. Matching makes no new Cloud requests or BLE connections. Revalidate
  match, credentials and membership, rejecting stale matches before saving.
- Address matching never replaces M2 metadata and exact BLE serial verification.
  Save `ble_associations`, keyed by confirmed Cloud unique code, only after these
  and user confirmation agree. Preserve account identity/credentials/options.
  Failed/cancelled flows leave no partial account, association or temporary client.
- After identification disconnects, use the native expanded single-choice
  preference selector: Cloud-only (default), Cloud with BLE failover, BLE with
  Cloud failover, or BLE-only with Cloud for initial metadata. Keep the draft
  within the flow; validate/store `connection_preference` only on final save.
  Legacy associations need no migration; a missing preference means original
  Cloud-only behavior with no BLE connection/fallback. While Labs remains enabled,
  preserve explicit choices; disabling resets them as described above.
- Native options atomically changes only the selected stove's preference,
  preserving concurrent other-stove edits and discovery/account fields. Explain
  activation and the limited readings/switches in all locales. With Labs off,
  show only a translated disabled explanation, not stove/mode selectors. Keep
  the native Configure action; do not mutate HA's private options-support cache.
- Keep discovery keys on the account entry despite username entry identity and
  address discovery identity. Permitted device removal clears only that stove's
  association/key, then requests targeted rediscovery through HA's running manager.
  Account removal uses HA's key lifecycle, with targeted fallback for legacy
  associations lacking keys. Preserve other accounts' links; never bypass Labs.

# Failover and connection reporting

`transport_failover.py` owns selection, transitions, backoff and provisional
recovery decisions using cached observations/time, without direct HA imports or
client calls. The coordinator executes decisions and owns scheduling/resources;
controllers own connect/read/disconnect. Ordinary Cloud-only use neither creates
nor evaluates a failover policy. Do not duplicate policy decisions in composition.

Keep **one active path**, serialized Cloud admission/draining and one BLE owner.
Per-stove Cloud gating covers reads, writes, history, counters and post-command
refresh; unrelated account stoves retain their policy. Healthy BLE-backed
readings survive Cloud auth/server failures; other Cloud operations are
unavailable and reject writes when Cloud is inactive. Preserve reauthentication
and server backoff. Protocol/identity violations block automatic BLE retries until
explicit policy/Labs reconsideration; transient failures back off.

Keep the isolated policy constants: polling 10 seconds; BLE retry 30 seconds,
exponentially capped at 300. Only a previously fully acquired and published
BLE-only session may schedule one prompt new-session reconnect after confirmed
release. Its failed candidate starts timed backoff at 30 seconds, then
60/120/240/300 seconds; retain the spent prompt until complete success so that
the initial failure does not consume or reset the timed-backoff sequence.
Startup, preflight, commands and uncertain cleanup never earn prompt retries.
Reset this budget only after complete initial live and information acquisition.
Failover modes prioritize Cloud recovery without this prompt attempt.
Cloud-first releases BLE every 300 seconds for a 60-second recovery window.
Provisional staleness is 60 seconds without candidate
advance. Recovery needs reported connection and **two distinct Status.LastSTDT
advances beyond the pre-disconnect baseline**. Identical replies, HTTP success
and host clocks prove no recovery/freshness. Use `checking_cloud` for the recovery
phase and `check_cloud` for requested work, not a third transport or temperature
probe; diagnostics distinguish phase from actual active transport.

Serialize Labs/mode/unload cancellation. Failed disconnect retains ownership and
refuses unload rather than open an overlapping client. BLE suppresses normal
stove Cloud processing/publications and official-app remote status/control;
do not poll Cloud concurrently to infer recovery. Describe **failover**, not
concurrent transport use, seamless recovery, complete local control or proven
MQTT/Wi-Fi disconnection. These recovery assumptions require hardware testing.

The stove's `.cloud` and `.ble` views use the same `TransportConnectionStatus`.
`configured` means confirmed configuration; `connected` means an owned end-to-end
live link. Inject sources without implicitly preferring a view. `service_connected`
and `stove_connected` describe real service hops; direct BLE leaves both `None`,
not fabricated false links. Cloud's per-stove provider retains its assessments
because the account controller is shared. Reuse this boundary, not arbitrary
stove flags or parallel status providers.

Use translated display names **Integration to cloud connection**, **Stove to cloud
connection**, and **Integration to stove BLE connection**, preserving Cloud
unique IDs/translation keys. These mean authenticated per-stove integration
update, Maestro-reported stove link, and owned direct Bluetooth link respectively;
avoid names implying Nabu Casa. Only confirmed saved M2 associations expose the
BLE diagnostic. All three read generic scoped views. Associations, advertisements
and temporary flow clients are not live links; do not connect/scan/poll solely to
populate diagnostics, including Cloud-only or Labs-off operation.

Separate BLE status and Cloud status diagnostics use the shared `ConnectionState`
vocabulary and ordinary sensor presentation. Derive their values and safe
attributes from retained coordinator policy, acquisition ownership and connection
views, never another state machine or timer. Sources expose only established
evidence; BLE Connecting includes the complete initial acquisition. Keep existing
binary connection meanings, identities and availability unchanged.

# Diagnostics, privacy and recordings

Export cached data only, in the current organized format, without duplicate legacy
aliases: `schema_version`, local `captured_at`, `configuration`, then `devices`
with `identity`, `model`, `connection`, `cloud` and `ble` evidence. Keep model
definition once, source/fetch-time/deferrals, preference/default/effective mode,
actual transport, owned transition reason/time, reading/candidate ages, recovery
baseline/advances and assumptions. Missing replies/observations are explicit
nulls, not asserts or fabricated successes. Export time is not stove freshness.

Preserve raw Cloud field names/types/content apart from redaction; reported
online/BLE flags are not local link truth. Diagnostics must perform no requests
or expose extra identifiers, including saved-only setup.

`maestro/diagnostics_formats.py` owns concrete supported shapes and normalizes
the HA envelope/version once, without a schema registry or transport types.
Versions describe incompatible formats, not integration releases; retain old
readers and reject unknown versions. Preserve the unversioned `1.9.0` baseline
(`c8c44e05ec016173059e8b5a37d2050bddf8a79e`):
`coordinator.stove_data` contains full State/Status/Model, with optional
consumption/counters. Keep `maestro_ble_registers` version 1 loadable.

Never copy private diagnostics into source/tests/fixtures/docs: real dates,
filenames, entry IDs, names, serials, addresses or network details. Use neutral
invented fixtures and fixed synthetic timestamps. Private reports stay
local/session-only; runtime downloads keep real capture times. Preserve nested
credential/network redaction, saved association/membership redaction, and serial
word redaction even in wider raw captures.

Use `mocked` for both transports' diagnostics-backed controllers/operations and
keep serialized/configuration keys stable when renaming internals. Describe files
as diagnostics recordings, never live values. BLE mocked controllers validate
versioned, nonoverlapping address/unsigned-word captures against independently
matching **unredacted** physical identity; reject redacted reports explicitly,
never substitute the caller's identity.

Load/validate recordings off the event loop and expose file/validation errors.
Separate wire evidence, decoded words and HA snapshots. Replacing a controller
must not change its register-operation consumer. Preserve per-block timestamp/
origin; a replay spanning captures uses the oldest included time, never a new host
time. Missing ranges raise explicit errors, never zero-fill or derive words from
opaque evidence. Mocked controllers open no physical client, claim no fresh live
availability and cannot write.

Keep BLE controller tests independent of Cloud bindings/implementations/fixtures.
Cross-transport physical-identity scenarios belong in integration tests.

# Python validation and test readability

Aim for Platinum-quality Home Assistant changes. Consult the current
[Integration Quality Scale](https://contributors.home-assistant.io/core/quality-scale/)
when implementing/reviewing; claim no tier without meeting every required rule.

Use existing lint/format tooling on changed Python files and strict typing across
**all production modules**, including the bundled client. From the repository root:

```text
python -m mypy --config-file tests/pyproject.toml
```

Keep this check enforced in CI. Fix errors instead of weakening rules, excluding
modules, blanket suppressions or unrelated reformatting. Run the smallest relevant
regressions and broaden when ownership/runtime changes require it; preserve
behavior, meaningful assertions and coverage.

Tests are plain-English scenarios: each docstring states the goal and why it
matters. Use short numbered comments for starting situation, action and expected
outcome, not every line. Prefer descriptive names, named results and separate
assertions over chained expressions or deeply nested mock access. Explain
non-obvious fixtures/helpers. Apply this to new and changed tests.

# User documentation

**Edit the root README only when explicitly requested.** Implementation, setup,
usage or visible behavior changes do not authorize automatic README edits.
When requested, keep the installation shortcut/shortest setup path prominent;
detailed guides are optional, not a prerequisite to install.

README and user guides are for nontechnical users: briefly explain what to do,
what to expect and relevant limits using visible controls, not internal names,
protocol/register details, configuration dumps or implementation history.
Technical detail belongs only where needed to complete a task; explain unfamiliar
terms. Preserve valuable technical background in issue artifacts, not user guides
or this contributor file.

- For changed entity behavior, names, availability, generation/transport support
  or controls, update `docs/entities/<feature>/README.md` and grouped links in
  `docs/entities.md`. Keep generation/binding alternatives for one function on one
  page. Describe current behavior only, not changelogs/migrations.
- Use purpose/entity type, AIR/HYDRO applicability, example, optional usage, then
  support/limits as the reading order. Keep headings descriptive and pages short.
  Use small ✅/❌ support tables with nearby model/equipment conditions; BLE is an
  experimental pilot with the declared observations, eco/Timer switches, Manual
  power dropdown, model-supported room fans and room climate, not complete local control or
  verified hardware support.
- Give each logical entity page a meaningful, correctly named screenshot beside
  it. Review captures when names/controls/options/presets/display behavior change;
  replace affected ones, not unrelated backend captures, and remove superseded
  images. Capture actual HA default dark-theme UI, never drawn approximations,
  with neutral sample data and truthful capabilities. Include more-info/expanded
  menus when useful; label images as dark-theme examples with sample data.
  Follow [maintaining-docs](docs/maintaining-docs.md); keep procedures out of entity
  pages and maintain accurate alt text/local links.
- Keep plain and rendered Markdown readable. Avoid duplicate instructions,
  exhaustive internals, empty sections, decorative emoji/raw styling and trivial
  warnings. Use NOTE/TIP/WARNING callouts only for useful clarification or risks.
  Link shared explanations; keep the grouped index browsable and put detailed
  recovery/installation links in troubleshooting.
- Only `maestro/cloud/feature_bindings.py` carries concise
  `# Docs: docs/entities/<feature>/README.md` references beside binding definitions.
  Repeated instances/alternatives reference the same logical guide; update moved
  references. Do not add them to platform or other modules.

# Publishing a release

1. Merge release changes, including `.github/workflows/release.yml`, **before**
   creating the tag. Use unprefixed versions such as `1.7.0`; `b1`/`rc1`
   pre-release suffixes are supported.
2. Publish a GitHub release for the tag. A tag alone or draft release does not
   build the download.
3. Wait for **Package release** to succeed and confirm **maestro_mcz.zip** in
   release assets. Fix packaging/upload failures and rerun the workflow.

The workflow checks out the released tag and sets `manifest.json` to that version
only in the packaging workspace. **Do not commit a manual manifest version bump.**
The ZIP has integration files at its root for HACS/Marketplace; reruns replace the
existing asset. Branch downloads and source archives retain the repository
manifest version. Older releases without ZIPs are not automatically repackaged,
and enabling ZIP downloads does not add assets to them.
