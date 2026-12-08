---
name: studio3d-creator
description: Connect and operate Studio3D's full 3D factory, real-world CC0 asset comparison, Blender 5.3 pipeline, QA engine, permanent asset vault, and Unity 6 exporter natively through the studio3d MCP server or CLI.
---

# Studio3D Creator & Antigravity Control Bridge

Use this skill whenever the user asks Studio3D or Antigravity to analyze a photo, compare against free real-world assets/specs, generate a realistic 3D model, import a Poly Haven/TRELLIS model, or manage `D:\3DAssetVault` and `NelloreExpress`.

## Capabilities Available via MCP (`studio3d`) & CLI

1. **Real-World Free Comparison First (`studio3d_real_world_compare`):**
   - Query `Poly Haven` (free CC0 `.gltf`), `ambientCG` (CC0 PBR materials), `Wikipedia` (real-world dimensions & engineering specs), `Sketchfab` (CC0/CC-BY metadata), and local `D:\3DAssetVault`.
   - If a direct CC0 match exists on Poly Haven, import it immediately via `studio3d_import_polyhaven_asset` and let Blender 5.3 normalize scale, generate Android LODs, bake PBR + URP MaskMap, and commit.
2. **Photo-to-3D Input Rules:**
   - Supported formats: `PNG`, `JPG`, `WEBP` (`256px+`, clean single object on uniform studio backdrop works best).
   - Multi-view turnaround sheets (`Side / Front / Back / Top`) are automatically cropped to the richest colored profile/3Q panel (`prepare_reference_image`), skipping gray wireframes and bottom caption pills.
   - Blueprint diagrams with callout arrows & spec numbers: extract real dimensions (e.g., `2145 mm`, `1390 mm` wheelbase) and visual design cues directly (`classic_cruiser`, black/gold pinstripes, peashooter exhaust, round headlamp, twin rear shocks) into `params` + `target_length_m` or crop a clean panel for `hf_zerogpu`.
3. **Never Accept Generic Blocky Fallback Without Disclosure:**
   - When `preferred_backend="hf_zerogpu"`, fail cleanly rather than returning a primitive template.
   - Keep `D:\3DAssetVault` clean with `studio3d_delete_asset(asset_id, confirm=True)`.
4. **Full End-to-End Verification:**
   - Always inspect rendered `preview_*.png` images visually after `studio3d_produce_asset` before declaring any asset ready for NelloreExpress.
