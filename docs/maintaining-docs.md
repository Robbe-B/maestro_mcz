# Contributing to the documentation

[Documentation home](README.md) | [Repository home](../README.md)

These guides help people install and use Maestro MCZ. Contributions that make them clearer or more accurate are welcome.

## Where information belongs

| File | Covers |
|---|---|
| `README.md` | Project introduction, quick start, and support links |
| `docs/README.md` | Guide directory and navigation |
| `docs/installation.md` | Requirements, installation methods, updates, and removal |
| `docs/configuration.md` | Account setup, options, and connection behavior |
| `docs/entities.md` | Grouped entity index and shared support explanations |
| `docs/entities/<feature>/README.md` | One page per logical entity or repeated function, with support conditions |
| `docs/entities/<feature>/*.png` | Real Home Assistant dark-theme examples with neutral sample data |
| `docs/troubleshooting.md` | Common problems, recovery steps, logs, and diagnostics |

Update the guide that owns the topic. Keep the README concise and link to detailed instructions instead of duplicating them.

## Keep instructions accurate

When a change affects how people install or use the integration, update the relevant guide in the same contribution. Check instructions and feature descriptions against the current integration and Home Assistant interface. Explain when behavior depends on a stove model or its configuration; do not imply that every stove exposes every feature.

Use the guides to describe supported, user-visible behavior. Avoid documenting development plans or presenting unverified behavior as available.

Keep different model or generation bindings for the same feature on the same
page. A composite climate control stays one feature, not a page for each
internal capability. Distinguish target controls from temperature measurements.
Each feature page needs a small M1/M2 by Cloud/BLE support table using ✅ and
❌, with a short explanation of its conditions. A checkmark is not a promise
for every model. Explain that ❌ for BLE means **not implemented** until it
actually exists; an app feature alone is not evidence of integration support.

Keep each feature's text and screenshots together. Review affected screenshots
when names, controls, presets/options or displayed behavior changes; replace
those whose appearance or meaning is no longer accurate. Unrelated backend
changes do not require new pictures. Keep `# Docs:` references in
`maestro/models/model_definitions.py` pointing to the same logical guide;
these references are not needed in platform or other modules.

Make pages easy to scan: explain the purpose and entity type, show AIR/HYDRO
applicability, include a real UI example, then explain any actions and support
conditions. Use short descriptive headings, not empty sections for a template.
Simple sensors need less explanation than a climate control. Keep the grouped
index focused on finding features; link detailed troubleshooting or installation
tables rather than repeating them.

Every logical entity page needs a meaningful screenshot with its correct name,
unit and controls. Repeated functions can use one clearly identified example,
such as Fan 1 or operating time at power 1. Do not relabel or reuse a tank image
for a different circuit. Use GitHub **NOTE**, **TIP** or **WARNING** callouts
where they help explain a limitation or risk. Keep color to the rendered callouts
and support symbols; avoid decorative emoji or warnings on every simple sensor.

## Capturing Home Assistant examples

Use the real frontend, not drawn or generated lookalikes. The current captures
use Home Assistant Core **2026.11.0**, frontend **20261028.4**, and Edge automated
with Playwright. The preview configuration and capture helpers are temporary;
the documentation has no screenshot framework or extra dependency.

1. Start a separate local Home Assistant instance with a temporary configuration
   folder and an unused loopback port, such as `127.0.0.1:18124`. Do not mount
   your normal configuration, load an MCZ account or connect a real stove.
2. Select the **default theme** and **Dark** in the profile. Publish neutral
   sample entities in this isolated instance, either through **Developer tools
   → States** or a temporary local state publisher. Match the integration's
   actual names, translations, state attributes and supported features.
3. Open the entity's real **more-info** dialog for detailed controls, or use a
   standard **Entities** card for a simple reading, switch or button. For climate
   and fans, also capture relevant power or preset menus open, without selecting
   an action. Show representative supported choices, not every possible feature
   combined into an imaginary model.
4. Take PNG screenshots using the browser or Playwright. Crop to the card or
   dialog, including the **whole floating menu** when expanded. Do not redraw
   controls, alter the theme with CSS or include browser chrome or personal data.
5. Save an `overview.png` beside every logical feature's `README.md`, with
   additional files such as `modes.png` and `presets.png` where useful.
   Replace affected images, remove superseded
   files, and check relative links, readable text and descriptive alt text.
   Label them as **Home Assistant dark-theme examples with sample data**.
6. Stop the temporary instance and browser helpers after capturing. Keep all
   preview configuration, sample-state code and tooling out of the integration.

For example, the **Heating water** sample uses state `on` and these attributes.
Only target-temperature adjustment is advertised; do not add independent power
or operating-mode controls to make a screenshot:

```json
{
  "friendly_name": "Heating water",
  "current_temperature": 55,
  "temperature": 60,
  "min_temp": 50,
  "max_temp": 80,
  "target_temp_step": 1,
  "temperature_unit": "°C",
  "supported_features": 1
}
```

These are sample values and bounds, not defaults or guarantees for a stove.
For other domains, match their current Home Assistant feature flags and the
capabilities actually exposed by the integration. A missing tank probe must
not become an invented current-temperature reading.

## Writing and review checklist

- Use plain language and headings that help readers find a task or answer.
- Prefer short paragraphs and clear numbered steps for procedures.
- Keep each instruction in one primary location; link to it elsewhere.
- Use relative links between repository pages and descriptive alt text for images.
- Check that links, heading anchors, and image paths work.
- Review screenshots and examples for credentials or other private information before adding them.
- Preview the Markdown on GitHub and confirm the result is readable.

The documentation is plain Markdown and does not require a separate build step.
