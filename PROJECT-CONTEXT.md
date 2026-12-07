# PROJECT CONTEXT

> **Project Name:** Universal AI-Powered 3D Production & Asset Management System  
> **First Target Integration:** `NelloreExpress` (Unity 6 Android Game at `D:\NelloreGame`)  
> **Operating Budget:** ₹0 (Free & Open-Source First Priority)  
> **Current Phase:** Phases 0–9 Complete & Verified — Pending Final Founder Sign-off (**G8 / G9**)

---

## 1. Mission & Core Workflow

Build a permanent, reusable, modular 3D asset production ecosystem—not a one-off Blender script or throwaway generator—supporting the full lifecycle:

`REFERENCE IMAGE / TEXT REQUEST -> ASSET ANALYSIS -> GENERATION METHOD SELECTION -> 3D MODEL GENERATION -> BLENDER REFINEMENT -> MATERIALS & TEXTURES -> RIGGING / ANIMATION -> OPTIMIZATION -> QUALITY VALIDATION -> UNIQUE ASSET REGISTRATION -> PERMANENT STORAGE -> SEARCH & REUSE -> VERSION MANAGEMENT -> EXPORT -> UNITY INTEGRATION -> GAME TESTING`

### Target Asset Categories (Expandable Without Rebuilds)
1. Motorcycles and scooters *(first production target)*
2. Cars, auto-rickshaws, buses, trucks, and other vehicles
3. Buildings and houses
4. Roads and infrastructure
5. Trees, plants, and natural environments
6. Furniture and everyday props
7. Characters and NPCs
8. Animals and wildlife
9. Game environments
10. General 3D assets

---

## 2. Verified Hardware, OS & Storage Environment

| Component | Verified / Stated Specification | Impact on Architecture |
| :--- | :--- | :--- |
| **OS** | Windows | PowerShell / Python subprocess automation |
| **CPU** | Intel Core i5-1235U (12th Gen, 12 logical processors verified) | Good for Blender CPU automation, SQLite, local web server; slow for CPU neural inference |
| **RAM** | 16 GB (user-stated; WMI blocked in sandbox) | Limits concurrent heavy Blender remeshing + Unity Editor; cap texture bakes at 1K–2K |
| **GPU** | Intel Iris Xe integrated graphics (no NVIDIA CUDA) | **Blocks local CUDA-only AI 3D models** (TRELLIS.2, Hunyuan3D, Step1X-3D, Meshroom MVS) |
| **C:\ Drive** | 262.03 GB total, **24.44 GB free** | Workspace is on `C:\` inside OneDrive; **cannot** hold large asset vaults |
| **D:\ Drive** | 213.00 GB total, **189.73 GB free** | Designated home for `D:\3DAssetVault` (outside OneDrive) |

---

## 3. Verified Installed Software & Existing Game Context

| Tool / Path | Verified Version / Details | Notes |
| :--- | :--- | :--- |
| **Blender** | `5.3.0` (`C:\Program Files\Blender Foundation\Blender 5.3\blender.exe`) | Bundles Python `3.13.13`; `--background` verified; Cycles, FBX, glTF export verified; not in `PATH` |
| **Python** | `3.10.7` (`C:\Users\nello\AppData\Local\Programs\Python\Python310\python.exe`) | `pip 22.2.2`, `SQLite 3.37.2` with `FTS5` verified; system `python` in `PATH` is a broken WindowsApps stub |
| **Unity** | `6000.3.29f1` (`D:\Unity\Editors\6000.3.29f1\Editor\Unity.exe`) | `AndroidPlayer` (SDK, NDK, OpenJDK, Gradle) and `windowsstandalonesupport` verified |
| **Git / Node** | `Git 2.55.0.windows.5`, `Node.js v24.19.0`, `npm 11.17.0` | Available for version control and frontend/viewer tooling if needed |
| **Existing Game** | `D:\NelloreGame` (`NelloreExpress`) | Uses URP (`URPProjectSettings.asset`); existing `Art\Vehicles\`, `Prefabs\Vehicles\`, `Scripts\Vehicles\` (`VehicleController.cs`, `TrafficVehicleAgent.cs`), `Tools\Blender\`, `Builds\NelloreExpress_Android.apk` |

---

## 4. Founder Constraints & Non-Negotiables

1. **Free-First Always (₹0 Budget):** Never make a paid API, credit pack, or subscription mandatory. Every core path must work with genuinely free/open-source tools.
2. **Hardware Realism:** Never assume 24 GB VRAM models run locally on Intel Iris Xe.
3. **Storage Safety:** Code and documentation live in `c:\Users\nello\OneDrive\Desktop\doubt anti grav`; heavy permanent asset files, `.blend` projects, SQLite database, and backups live on **`D:\3DAssetVault`** (founder-approved at **G0**).
4. **Game Preservation:** Never overwrite or restructure `D:\NelloreGame` scenes, prefabs, or scripts without explicit Phase 7 inspection and approval.
5. **No Fake Completeness:** Every asset must pass technical, visual, and Unity checks before approval; dashboard controls (Phase 8) must map strictly to real implemented operations.
