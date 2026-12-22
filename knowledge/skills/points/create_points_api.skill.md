---
name: create_points_api
tbc_versions: ["2026.10"]
category: points
description: "Create many points quickly through the SDK (create_points tool or Point.CreatePoint in a script)."
requires_write: true
parameters: [{"name": "points", "type": "array", "required": true, "description": "name?, easting, northing, elevation?, feature_code?, layer?"}]
verified: "2026-10-13 - 3D and 2D points created, read back exactly, deleted"
---

> Verified on TBC 2026.10. If something here does not work on a newer TBC release, ADD a section '## TBC <release>' (tbc_skills action=append_version_section) with what changed - never delete or rewrite the 2026.10 information.

## When to use

Bulk point creation without feature codes. One call = one undo step.
When any point has a `feature_code`, `create_points` types all of them into TBC's Create Point panel instead (~1 s and
one undo step per point), because the SDK can't set codes.

## Tool form

`create_points points=[{"name": "1001", "easting": 20500, "northing": 10500, "elevation": 6.5, "layer": "Points"}]`
(display units by default; omit `name` for the next free number, `elevation` for 2D; the layer is created if missing).

## Code template (execute_python / saved script)

```python
f = bridge.factor(prj)                       # meters -> display
pt = TbcPoint.CreatePoint(prj, "1001")
pt.AddPosition(Point3D(20500 / f, 10500 / f, 6.5 / f))   # model units are meters
pt.Layer = Layer.FindOrCreateLayer(prj, "Points").SerialNumber
result = int(pt.SerialNumber)
```

## Gotchas

- Feature codes cannot be set in code (`Point.FeatureCode` is read-only): give `create_points` a `feature_code`, or see
  create_point_via_panel.
- In code, duplicate names are allowed silently (no popup), unlike the Create Point panel. The `create_points` tool
  refuses an ID that already exists or is given twice in the call, unless `allow_duplicates=true`.
- With feature codes the tool stops at a TBC error report or a license popup: `stopped` says where. Check with
  `list_points` before going on.
