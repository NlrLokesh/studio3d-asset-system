"""Stdio Model Context Protocol (MCP) server connecting Antigravity directly to Studio3D."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

from studio3d.core.config import find_repo_root, load_config
from studio3d.core.models import StudioConfig
from studio3d.core.pipeline import ProductionPipeline
from studio3d.generation.backends import HuggingFaceZeroGPUBackend
from studio3d.generation.intake import AssetRequest
from studio3d.generation.real_world_matcher import (
    compare_real_world_assets,
    download_polyhaven_gltf,
)
from studio3d.generation.router import GenerationRouter
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage
from studio3d.unity_bridge.packager import UnityPackageExporter
from studio3d.web.catalog_exporter import export_static_catalog


def _services(cfg: StudioConfig) -> tuple[AssetLibrary, VaultStorage, ProductionPipeline]:
    storage = VaultStorage(cfg.vault_root)
    db = DatabaseManager(storage.db_path)
    storage.initialize_vault()
    db.initialize()
    return AssetLibrary(storage, db), storage, ProductionPipeline(cfg)


def _tool_definitions() -> list[dict[str, Any]]:
    return [
        {
            "name": "studio3d_health",
            "description": "Check permanent 3D asset vault health, asset count, Blender/Unity status, and audit state.",
            "inputSchema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "studio3d_list_backends",
            "description": "List available local/free-cloud 3D generation backends and remaining daily HF ZeroGPU quota.",
            "inputSchema": {"type": "object", "properties": {}, "required": []},
        },
        {
            "name": "studio3d_search_assets",
            "description": "Search permanent Studio3D vault assets by keyword, category, or status.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "category": {"type": "string"},
                    "limit": {"type": "integer", "default": 25},
                },
            },
        },
        {
            "name": "studio3d_get_asset",
            "description": "Retrieve full metadata, SHA-256 verified files, dimensions, and preview paths for an asset ID.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "asset_id": {"type": "string"},
                    "version_tag": {"type": "string"},
                },
                "required": ["asset_id"],
            },
        },
        {
            "name": "studio3d_real_world_compare",
            "description": "Compare a 3D request against Poly Haven CC0 models, ambientCG materials, Wikipedia specs, Sketchfab free refs, and local Vault.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "category": {"type": "string", "default": ""},
                },
                "required": ["query"],
            },
        },
        {
            "name": "studio3d_import_polyhaven_asset",
            "description": "Download a free CC0 model from Poly Haven and run it through Blender 5.3 LOD/PBR/QA into the Vault.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "polyhaven_id": {"type": "string"},
                    "category": {"type": "string", "default": "PROP"},
                    "subtype": {"type": "string", "default": "CC0"},
                    "name": {"type": "string"},
                    "target_length_m": {"type": "number"},
                },
                "required": ["polyhaven_id", "name"],
            },
        },
        {
            "name": "studio3d_produce_asset",
            "description": "Generate or import a 3D asset, refine/bake/LOD/QA in Blender 5.3, and commit to the permanent Vault.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "category": {"type": "string"},
                    "subtype": {"type": "string"},
                    "name": {"type": "string"},
                    "description": {"type": "string", "default": ""},
                    "reference_images": {"type": "array", "items": {"type": "string"}},
                    "external_model_path": {"type": "string"},
                    "external_model_source": {"type": "string"},
                    "preferred_backend": {"type": "string"},
                    "allow_cloud": {"type": "boolean", "default": True},
                    "target_length_m": {"type": "number"},
                    "params": {"type": "object"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["category", "subtype", "name"],
            },
        },
        {
            "name": "studio3d_delete_asset",
            "description": "Permanently delete a vault asset (requires confirm=true).",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "asset_id": {"type": "string"},
                    "confirm": {"type": "boolean", "default": False},
                },
                "required": ["asset_id", "confirm"],
            },
        },
        {
            "name": "studio3d_export_unity",
            "description": "Export an approved asset as a Unity 6 URP package for NelloreExpress.",
            "inputSchema": {
                "type": "object",
                "properties": {
                    "asset_id": {"type": "string"},
                    "project_name": {"type": "string", "default": "NelloreExpress"},
                },
                "required": ["asset_id"],
            },
        },
        {
            "name": "studio3d_export_catalog",
            "description": "Export sanitized docs/ GitHub Pages catalog from all approved Vault assets.",
            "inputSchema": {"type": "object", "properties": {}, "required": []},
        },
    ]


def handle_mcp_request(
    req: dict[str, Any],
    config_path: Optional[Path] = None,
) -> Optional[dict[str, Any]]:
    """Process one JSON-RPC 2.0 MCP message and return response dict (or None for notifications)."""
    req_id = req.get("id")
    method = req.get("method", "")
    params = req.get("params") or {}

    if method == "notifications/initialized" or req_id is None:
        return None

    if method == "initialize":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "protocolVersion": "2024-11-05",
                "capabilities": {"tools": {}},
                "serverInfo": {"name": "studio3d-mcp", "version": "0.9.5"},
            },
        }

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": _tool_definitions()}}

    if method != "tools/call":
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "error": {"code": -32601, "message": f"Method not found: {method}"},
        }

    tool_name = str(params.get("name", ""))
    args = params.get("arguments") or {}
    cfg = load_config(config_path)

    def _run_tool() -> Any:
        lib, storage, pipeline = _services(cfg)
        if tool_name == "studio3d_health":
            return {"audit": lib.audit_vault(), "vault_root": str(cfg.vault_root)}
        if tool_name == "studio3d_list_backends":
            router = GenerationRouter(cfg)
            hf = HuggingFaceZeroGPUBackend()
            return {
                "backends": router.list_backend_status(),
                "hf_zerogpu_remaining_sec": hf.get_remaining_quota_sec(cfg),
            }
        if tool_name == "studio3d_search_assets":
            found = lib.search_assets(
                query=args.get("query"),
                category=args.get("category"),
                limit=int(args.get("limit", 25)),
            )
            return {"count": len(found), "assets": [a.model_dump() for a in found]}
        if tool_name == "studio3d_get_asset":
            return lib.retrieve_asset(
                args["asset_id"],
                version_tag=args.get("version_tag"),
                verify_checksums=True,
            )
        if tool_name == "studio3d_real_world_compare":
            return compare_real_world_assets(
                args["query"],
                category=args.get("category", ""),
                config=cfg,
            )
        if tool_name == "studio3d_import_polyhaven_asset":
            dl_dir = storage.allocate_job_staging(f"PH-{args['polyhaven_id']}")
            gltf_path = download_polyhaven_gltf(args["polyhaven_id"], dl_dir)
            return pipeline.produce_asset(
                AssetRequest(
                    category=args.get("category", "PROP"),
                    subtype=args.get("subtype", "CC0"),
                    name=args["name"],
                    description=f"Imported CC0 real-world model from Poly Haven ({args['polyhaven_id']})",
                    external_model_path=gltf_path,
                    external_model_source=f"PolyHaven:{args['polyhaven_id']}",
                    external_model_license="CC0",
                    target_length_m=args.get("target_length_m"),
                    tags=["polyhaven", "cc0", str(args["polyhaven_id"]).lower()],
                )
            )
        if tool_name == "studio3d_produce_asset":
            return pipeline.produce_asset(
                AssetRequest(
                    category=args["category"],
                    subtype=args["subtype"],
                    name=args["name"],
                    description=args.get("description", ""),
                    reference_images=[Path(p) for p in (args.get("reference_images") or [])],
                    external_model_path=Path(args["external_model_path"]) if args.get("external_model_path") else None,
                    external_model_source=args.get("external_model_source"),
                    preferred_backend=args.get("preferred_backend") or None,
                    allow_cloud=bool(args.get("allow_cloud", True)),
                    target_length_m=args.get("target_length_m"),
                    params=dict(args.get("params") or {}),
                    tags=list(args.get("tags") or []),
                )
            )
        if tool_name == "studio3d_delete_asset":
            return lib.delete_asset(args["asset_id"], confirm=bool(args.get("confirm", False)))
        if tool_name == "studio3d_export_unity":
            proj = args.get("project_name", "NelloreExpress")
            bundle = lib.retrieve_asset(args["asset_id"], verify_checksums=False)
            ver_tag = bundle["version"]["version_tag"]
            dest = storage.exports_dir / proj / f"{args['asset_id']}_{ver_tag}"
            manifest = UnityPackageExporter(lib).export_unity_package(
                asset_id=args["asset_id"],
                dest_dir=dest,
                project_name=proj,
            )
            return {"package_dir": str(dest), "manifest": str(manifest)}
        if tool_name == "studio3d_export_catalog":
            return export_static_catalog(lib, find_repo_root() / "docs")
        raise ValueError(f"Unknown MCP tool: {tool_name}")

    try:
        out = _run_tool()
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {"content": [{"type": "text", "text": json.dumps(out, indent=2, default=str)}]},
        }
    except Exception as exc:
        return {
            "jsonrpc": "2.0",
            "id": req_id,
            "result": {
                "isError": True,
                "content": [{"type": "text", "text": f"ERROR: {exc}"}],
            },
        }


def run_mcp_stdio_server(config_path: Optional[Path] = None) -> int:
    """Run blocking line-delimited JSON-RPC MCP server on stdin/stdout."""
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = {
                "jsonrpc": "2.0",
                "id": None,
                "error": {"code": -32700, "message": f"Parse error: {exc}"},
            }
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
            continue

        resp = handle_mcp_request(msg, config_path=config_path)
        if resp is not None:
            sys.stdout.write(json.dumps(resp) + "\n")
            sys.stdout.flush()
    return 0
