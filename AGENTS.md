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
In `maestro/models/model_definitions.py` only, keep concise
`# Docs: docs/entities/<feature>/README.md` references beside catalogue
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

# Model architecture

Within `custom_components\maestro_mcz\maestro`:

- `models\models_types.py` declares configuration dataclasses, schema fields,
  enums, and genuinely generic defaults.
- `models\model_definitions.py` holds the supported and legacy feature catalogue,
  concrete API field/control bindings, and feature-specific configuration.
- `cloud\model_value_reader.py` reads the declared field from the selected cached
  State/Status response; it does not fetch HTTP responses.

Declare optional installation eligibility in catalogue entries and reuse shared
support checks across platforms, rather than duplicating configuration logic.
Omit unsupported entries at discovery; reflect support loss in availability
and reject unsupported writes. Entries without rules keep existing behavior.
Keep control eligibility distinct from measured-temperature eligibility:
thermostat installations can expose controls without measured tank temperatures.
Use "HYDRO installation configuration" for HYDRO-specific rules. Keep scalar
eligibility policy transport-neutral and cached Cloud field access in the reader.

Use the shared discovery guard for entity unique IDs within each platform.
Keep the first definition and warn about later collisions, including across
deferred discovery batches. Identical IDs on different platforms are allowed.

# Live communication

`maestro\stove.py` contains `MaestroStove`: identity, model loading/matching,
entity-facing behavior, and device metadata interpretation. Import it directly
from new code; `maestro\__init__.py` only preserves existing public stove imports.

`maestro\cloud\provider.py` owns per-stove cloud ping sequences, live requests,
cached State/Status replies, connection tracking, and command dispatch.
`cloud\controller\controller.py` owns account authentication, HTTP requests,
and retries. Its interface and saved-report client live alongside it in
`cloud\controller`. Import directly from those modules; the controller package's
`__init__.py` is descriptive only, with no re-exports or initialization logic.
Request/response formats and the cached-response reader remain directly under
`cloud`, outside the controller package. These are not transport-neutral
contracts and BLE must not be made to implement them.

`maestro\account.py` owns Cloud account discovery, the linked-stove collection,
and account-wide refresh failure policy. `coordinator.py` owns Home Assistant
polling, post-command refresh scheduling, and device-registry synchronization.
Consumption history and lifetime statistics remain separate from live readings;
the live provider must not fetch them.

Home Assistant setup, platforms, coordinators, and model storage stay at the
integration root. `model_cache.py` only saves complete model definitions after
confirmed live Cloud fetches; replay data must not populate this storage.
Snapshots contain no credentials or live readings and are not currently read
as an offline startup or runtime fallback. Do not put entity selection or model
storage inside a transport provider.

# Shared transport direction

The current stove API still uses Cloud response and command formats. The folder
layout separates responsibilities but does not yet provide transport-neutral
operations or BLE support.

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

Introduce shared provider contracts and a BLE package when implementing their
behavior, not as empty scaffolding. Establish shared operations through the
working Cloud path before implementing the corresponding BLE operations.

# Entity naming

- Use Home Assistant translations for default entity names, not hardcoded overrides.
- Use sentence case, preserving acronyms and proper names.
- Keep catalogue names and `strings.json` aligned. When user-facing text or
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
