# Studio3D — Universal AI-Powered 3D Production & Asset Management System

A permanent, ₹0 free-first 3D asset production pipeline combining **Blender 5.3 automation**, **pluggable free AI/procedural generation**, a **permanent SHA-256 versioned Asset Vault**, **Unity 6 URP / Android integration**, a **local Full-Stack Control Dashboard**, and an exportable **GitHub Pages 3D Visual Asset Catalog**.

---

## Where Everything Lives & How to Search Visually

| Surface | Purpose | How to Open |
| :--- | :--- | :--- |
| **Live Control Website** | Create assets, run Blender 5.3, search vault, preview 3D GLB, export Unity packages, manage backups | Double-click **`Launch_Studio3D_Dashboard.bat`** (opens `http://127.0.0.1:8765`) |
| **GitHub Pages Visual Catalog (`docs/`)** | Online searchable 3D asset showcase (interactive `.glb` 3D viewer, turnaround renders, polycounts, tags) | Hosted on GitHub Pages (`/docs`), or locally at `http://127.0.0.1:8765/catalog/` |
| **Permanent Asset Vault** | Immutable master `.blend`, `.fbx`, `.glb`, PBR/URP textures, LODs, colliders, SQLite DB & backups | Stored on `D:\3DAssetVault` (outside OneDrive to save `C:\` space) |
| **Unity Project Integration** | Isolated `PF_*` prefabs + sandbox test scenes for `NelloreExpress` | `D:\NelloreGame\Assets\_Project\Studio3D_Imported\` |

---

## Quick Start (Local Windows Setup)

1. **Launch the Live Visual Dashboard:**
   - Double-click **`Launch_Studio3D_Dashboard.bat`**, or run:
     ```powershell
     .\.venv\Scripts\studio3d.exe dashboard
     ```
   - Open `http://127.0.0.1:8765` in your browser.

2. **Common CLI Commands:**
   ```powershell
   .\.venv\Scripts\studio3d.exe health
   .\.venv\Scripts\studio3d.exe asset search --query motorcycle
   .\.venv\Scripts\studio3d.exe generate produce --category VEH --subtype AUTO --name "Nellore Auto"
   .\.venv\Scripts\studio3d.exe unity integrate VEH-BIKE-000001 --verify
   .\.venv\Scripts\studio3d.exe vault audit
   .\.venv\Scripts\studio3d.exe web export-catalog
   ```

---

## Publishing to GitHub & Enabling the Visual Website (GitHub Pages)

> **Why two websites?**  
> GitHub Pages is a free static website host—it cannot run Blender 5.3 or Unity 6 on GitHub's servers. Therefore:
> - You **create & refine** assets locally on the **Live Control Website** (`Launch_Studio3D_Dashboard.bat`).
> - Whenever you add/approve new assets, click **"Build GitHub Pages Catalog (docs/)"** (or run `studio3d web export-catalog`) and push to GitHub so your **online searchable 3D Catalog website** updates automatically at ₹0!

### Publish Steps
1. Create an empty repository on GitHub (e.g., `studio3d-asset-system`).
2. Link and push this repository:
   ```powershell
   git remote add origin https://github.com/NlrLokesh/studio3d-asset-system.git
   git push -u origin main
   ```
3. On GitHub, go to **Settings → Pages → Build and deployment**:
   - **Source:** `Deploy from a branch`
   - **Branch:** `main` / Folder: **`/docs`** → click **Save**.
4. Within 1–2 minutes, your live searchable 3D website will be available at:  
   `https://nlrlokesh.github.io/studio3d-asset-system/`

---

## Architecture & Documentation
- [PROJECT-CONTEXT.md](./PROJECT-CONTEXT.md)
- [SYSTEM-ARCHITECTURE.md](./SYSTEM-ARCHITECTURE.md)
- [ASSET-LIBRARY-SPECIFICATION.md](./ASSET-LIBRARY-SPECIFICATION.md)
- [DEVELOPMENT-ROADMAP.md](./DEVELOPMENT-ROADMAP.md)
- [DECISION-LOG.md](./DECISION-LOG.md)
- [TEST-REPORT.md](./TEST-REPORT.md)
- [CHANGELOG.md](./CHANGELOG.md)
