# BLENDER 3D & TECHNICAL QA PIPELINE — Existing Engine + Phase 2 Expansion Spec

> **Current Reality:** Headless **Blender `5.3.0`** (`--background --disable-autoexec` target hardening) is already live, automating geometry build/import, scale grounding, Quadriflow retopology, PBR Cycles baking, URP MaskMap packing, LODs, colliders, turnaround previews, and QA validation.

---

## 1. Existing Verified Stage Flow (`src/studio3d/blender_engine/` + `src/studio3d/qa/validators.py`)

```text
[Input: Parametric Recipe OR External/AI Mesh (.glb / .obj / .fbx)]
       |
       v
[1] Sandboxed Import & Hierarchy Normalization
       - Preserve existing AI UVs when mode=="import" (never overwrite textured AI UVs!)
       - Parent top-level nodes cleanly under <ASSET>_Root
       - Center XY and ground strictly at min_z_m == 0.0 (QA checks |min_z| <= 0.02m)
       |
       v
[2] Retopology & Smooth Geometry Cleanup (`common.py`)
       - Untagged/untextured AI `.obj` (0 materials) runs `quad_remesh_meshes()` (`bpy.ops.object.quadriflow_remesh`)
       - Applies smooth normals (`apply_smooth_shading`) & ensures fallback base material if missing
       |
       v
[3] PBR Baking & Unity 6 URP MaskMap Packing (`textures.py`)
       - Bakes Albedo/Metallic/AO/Roughness maps constrained to Power-of-Two (POT) <= budget max
       - Packs Unity 6 URP Lit Mask Map: R=Metallic, G=AO, B=0, A=Smoothness (1 - Roughness)
       |
       v
[4] Multi-LOD & Collision Generation
       - Decimates LOD0 -> LOD1 -> LOD2 (with `DISSOLVE` planar fallback if Collapse stalls)
       - Generates convex collision proxy meshes
       - Exports `.blend`, `.fbx`, `.glb`, plus 4 turnaround PNG renders (`side`, `front_3q`, `rear_3q`, `top_3q`)
       |
       v
[5] Automated Technical & Android Budget QA (`validate_blender_output`)
```

---

## 2. Verified Target Technical Budgets (`config/default_config.json`)

| Category Key | `LOD0` Max Tris | `LOD1` Max Tris | `LOD2` Max Tris | Max Texture Size | Max Materials | Required Hierarchy Checks |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **`vehicle`** (`VEH`) | `8,000` | `3,500` | `1,200` | `1024 px` *(POT)* | `4` | Exact rolling/steering sub-parts & wheel axle pivots (`BIKE`, `SCOOTER`, `AUTO`, `CAR`, `BUS`, `TRUCK`, `TRAIN`) |
| **`building`** (`BLD`) | `12,000` | `5,000` | `1,500` | `1024 px` *(POT)* | `4` | `House_Structure` / normalized `Root` |
| **`environment`** (`ENV`) | `6,000` | `2,500` | `900` | `1024 px` *(POT)* | `3` | `Road_Segment` / `Tree_Mesh` |
| **`prop`** (`PROP`/`GEN`) | `2,500` | `1,000` | `400` | `512 px` *(POT)* | `3` | `Chair_Mesh` / normalized `Root` |
| **`character`** (`CHAR`) | `7,000` | `3,000` | `1,100` | `1024 px` *(POT)* | `3` | `NPC_Body` |
| **`animal`** (`ANIM`) | `5,000` | `2,200` | `800` | `512 px` *(POT)* | `3` | `Animal_Body` |

*(Plus default `AssetBudget` fallback in `validators.py`: `8000 / 3500 / 1200`, `1024 px`, `3` materials.)*

---

## 3. Phase 2 Expansion Gaps Required for Public SaaS & Ultra-Output Quality

While existing Phase 4/9 Blender automation handles parametric builds + Quadriflow cleanup + URP baking well, **5 capabilities remain incomplete/missing** against Phase 2 of the Master Control Center:

1. **Non-Manifold & Mesh Auto-Repair Report (`TSK-PH2-MANIFOLD`):**
   - Add `bmesh` validation metrics to QA reports: `non_manifold_edges`, `loose_vertices`, `degenerate_faces`, `flipped_normals_fixed`, plus automatic `bmesh.ops.recalc_face_normals` and hole-fill limits.
2. **Texture & UV Inspector Inside Web Viewport (`TSK-PH2-TEXINSPECT`):**
   - Let users inspect extracted `Albedo`, `Metallic/Smoothness (MaskMap)`, `Normal`, `AO`, and wireframe UV seam health directly inside the Studio UI instead of only downloading PNGs.
3. **Interactive Rigging & Animation Pipeline (`TSK-PH2-RIGANIM`):**
   - Currently `rigs/` subdir exists in `asset_library.py`, **but zero automated armature/humanoid-or-quadruped auto-rigging or animation clip baking exists** yet (marked `NOT_STARTED`). Plan: Blender Mixamo-compatible Rigify/bone template pass + optional Tripo auto-rig integration.
4. **Web & Mobile GLB Compression (`TSK-PH2-MOBILEGLB`):**
   - Enforce Draco mesh compression + WebP/resized texture profile for public SaaS Three.js viewer delivery (`target < 3 MB` per preview GLB) so mobile phones do not hit WebGL OOM crashes.
5. **Hardened Security Flags (`TSK-PH2-SANDBOX`):**
   - Ensure `BlenderRunner` always passes `--disable-autoexec`, sanitizes file extensions/magic headers before import, and enforces timeout/RAM isolation when processing public customer uploads.
