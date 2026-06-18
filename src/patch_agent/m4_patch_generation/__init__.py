"""M4 — Stage 3: Patch Generation (ROADMAP M4 / plan.md §7).

Render the managed region (pinctrl group + node override), electrical props via
the §7.5 priority cascade, apply to a board-file copy.
Writes to output/generated/: stm32mp257f-ev1.generated.dts, generated.patch,
structured_edits.json, generation_report.json.
Planned entry: generate(validated_ir, resolution, index) -> GeneratedArtifacts.
Status: TODO.
"""
