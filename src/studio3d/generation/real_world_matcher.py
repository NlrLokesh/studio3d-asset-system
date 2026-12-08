"""Free real-world 3D asset, PBR material, and engineering spec comparison engine (INR 0)."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Optional

from studio3d.core.exceptions import JobExecutionError
from studio3d.core.logging_setup import get_logger
from studio3d.core.models import StudioConfig
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage

logger = get_logger("generation.real_world_matcher")

USER_AGENT = "Studio3D-AssetSystem/1.0"
DIM_RE = re.compile(r"(\d[\d,\.]*)\s*(mm|cm|m)\b", re.IGNORECASE)

STOPWORDS = {
    "the", "and", "for", "with", "real", "world", "3d", "model", "asset",
    "nellore", "style", "custom", "new", "view", "side", "front", "back",
}


def _http_json(url: str, timeout: float = 8.0) -> Any:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8", errors="ignore"))


def _tokenize(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    return [w for w in words if len(w) >= 2 and w not in STOPWORDS]


def _search_polyhaven_models(tokens: list[str], category: str = "", limit: int = 5) -> list[dict[str, Any]]:
    if not tokens:
        return []
    cat_upper = category.strip().upper()
    banned_cats_by_target = {
        "VEH": {"weapons", "firearms", "food", "drinks", "nature", "plants"},
        "ANIM": {"weapons", "firearms", "industrial", "furniture"},
        "CHAR": {"weapons", "firearms", "food"},
    }
    banned = banned_cats_by_target.get(cat_upper, set())
    catalog = _http_json("https://api.polyhaven.com/assets?t=models", timeout=8.0)
    scored: list[tuple[int, str, dict[str, Any]]] = []
    for asset_id, meta in catalog.items():
        cats = {c.lower() for c in (meta.get("categories") or [])}
        if cats & banned:
            continue
        id_l = asset_id.lower()
        name_l = str(meta.get("name", "")).lower()
        haystack = " ".join([id_l, name_l, " ".join(cats), " ".join(meta.get("tags", [])).lower()])
        score = sum(3 if (t in id_l or t in name_l) else 1 for t in tokens if t in haystack)
        if score >= 2 or (score >= 1 and any(t in name_l for t in tokens)):
            scored.append((score, asset_id, meta))
    scored.sort(key=lambda item: (-item[0], item[1]))
    results: list[dict[str, Any]] = []
    for score, aid, meta in scored[:limit]:
        results.append({
            "source": "PolyHaven",
            "id": aid,
            "name": meta.get("name", aid),
            "categories": meta.get("categories", []),
            "tags": meta.get("tags", [])[:8],
            "license": "CC0",
            "direct_import_supported": True,
            "url": f"https://polyhaven.com/a/{aid}",
            "match_score": score,
        })
    return results


def _search_ambientcg_materials(tokens: list[str], limit: int = 4) -> list[dict[str, Any]]:
    q = " ".join(tokens[:3])
    if not q:
        return []
    url = (
        "https://ambientcg.com/api/v2/full_json?type=Material&limit="
        f"{limit}&q={urllib.parse.quote_plus(q)}"
    )
    data = _http_json(url, timeout=8.0)
    items = data.get("foundAssets", []) or []
    return [
        {
            "source": "ambientCG",
            "id": item.get("assetId"),
            "category": item.get("category"),
            "license": "CC0",
            "tags": (item.get("tags") or [])[:6],
            "url": f"https://ambientcg.com/view?id={item.get('assetId')}",
        }
        for item in items[:limit]
        if item.get("assetId")
    ]


def _search_wikipedia_specs(query: str) -> dict[str, Any] | None:
    clean_q = query.strip()
    if not clean_q:
        return None
    s_url = (
        "https://en.wikipedia.org/w/api.php?action=query&list=search"
        f"&srsearch={urllib.parse.quote_plus(clean_q)}&format=json&srlimit=1"
    )
    s_data = _http_json(s_url, timeout=8.0)
    hits = (s_data.get("query") or {}).get("search") or []
    if not hits:
        return None
    title = hits[0]["title"]
    sum_url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{urllib.parse.quote(title.replace(' ', '_'))}"
    summary = _http_json(sum_url, timeout=8.0)
    extract = str(summary.get("extract", ""))
    dims = [f"{m.group(1)} {m.group(2)}" for m in DIM_RE.finditer(extract)][:6]
    return {
        "source": "Wikipedia",
        "title": summary.get("title", title),
        "description": summary.get("description", ""),
        "summary": extract[:500],
        "detected_dimensions": dims,
        "url": ((summary.get("content_urls") or {}).get("desktop") or {}).get("page"),
    }


def _search_sketchfab_free(tokens: list[str], limit: int = 4) -> list[dict[str, Any]]:
    q = " ".join(tokens[:4])
    if not q:
        return []
    url = (
        "https://api.sketchfab.com/v3/search?type=models&downloadable=true"
        f"&licenses=cc0,by&q={urllib.parse.quote_plus(q)}&count={limit}"
    )
    data = _http_json(url, timeout=4.5)
    out: list[dict[str, Any]] = []
    for item in (data.get("results") or [])[:limit]:
        out.append({
            "source": "Sketchfab",
            "id": item.get("uid"),
            "name": item.get("name"),
            "face_count": item.get("faceCount"),
            "license": (item.get("license") or {}).get("label", "CC"),
            "direct_import_supported": False,
            "url": item.get("viewerUrl"),
        })
    return out


def compare_real_world_assets(
    query: str,
    category: str = "",
    config: Optional[StudioConfig] = None,
    allow_network: bool = True,
) -> dict[str, Any]:
    """Compare query against local Vault assets and free CC0/public real-world 3D & spec sources."""
    tokens = _tokenize(f"{query} {category}")
    local_matches: list[dict[str, Any]] = []
    if config is not None and Path(config.vault_root, "db", "asset_library.sqlite").is_file():
        storage = VaultStorage(config.vault_root)
        db = DatabaseManager(storage.db_path)
        lib = AssetLibrary(storage, db)
        for rec in lib.search_assets(query=query.strip() or None, category=category.strip() or None, limit=5):
            local_matches.append({
                "asset_id": rec.asset_id,
                "name": rec.name,
                "category": rec.category,
                "subtype": rec.subtype,
                "approved_version": rec.approved_version,
            })

    report: dict[str, Any] = {
        "query": query,
        "tokens": tokens,
        "local_vault_matches": local_matches,
        "polyhaven_cc0_models": [],
        "ambientcg_cc0_materials": [],
        "sketchfab_free_references": [],
        "wikipedia_reference": None,
        "errors": [],
    }
    if not allow_network:
        return report

    for key, fn in (
        ("polyhaven_cc0_models", lambda: _search_polyhaven_models(tokens, category=category)),
        ("ambientcg_cc0_materials", lambda: _search_ambientcg_materials(tokens)),
        ("wikipedia_reference", lambda: _search_wikipedia_specs(query)),
        ("sketchfab_free_references", lambda: _search_sketchfab_free(tokens)),
    ):
        try:
            report[key] = fn()
        except Exception as exc:
            logger.debug("Real-world source '%s' lookup skipped: %s", key, exc)
            report["errors"].append(f"{key}: {exc}")

    return report


def download_polyhaven_gltf(polyhaven_id: str, dest_dir: Path) -> Path:
    """Download a CC0 glTF asset and its companion .bin/textures from Poly Haven."""
    clean_id = re.sub(r"[^A-Za-z0-9_\-]", "", polyhaven_id.strip())
    if not clean_id:
        raise JobExecutionError(f"Invalid Poly Haven asset id: '{polyhaven_id}'")

    files_meta = _http_json(f"https://api.polyhaven.com/files/{clean_id}", timeout=12.0)
    gltf_res = files_meta.get("gltf") or {}
    chosen = gltf_res.get("1k") or gltf_res.get("2k") or next(iter(gltf_res.values()), None)
    if not chosen or "gltf" not in chosen:
        raise JobExecutionError(f"Poly Haven asset '{clean_id}' does not provide a glTF download")

    root_entry = chosen["gltf"]
    dest_dir.mkdir(parents=True, exist_ok=True)
    main_gltf = dest_dir / f"{clean_id}.gltf"
    req = urllib.request.Request(root_entry["url"], headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30.0) as resp:
        main_gltf.write_bytes(resp.read())

    includes = root_entry.get("include") or {}
    for rel_subpath, dep_meta in includes.items():
        safe_rel = Path(*[part for part in Path(rel_subpath).parts if part not in ("..", ".", "")])
        target = dest_dir / safe_rel
        target.parent.mkdir(parents=True, exist_ok=True)
        dep_req = urllib.request.Request(dep_meta["url"], headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(dep_req, timeout=30.0) as d_resp:
            target.write_bytes(d_resp.read())

    return main_gltf
