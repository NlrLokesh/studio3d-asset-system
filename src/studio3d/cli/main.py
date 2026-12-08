"""Command-line entrypoint for Studio3D foundation and asset library operations."""

from __future__ import annotations

import argparse
import json
import shutil
import sys
from pathlib import Path
from typing import Optional

from studio3d.core.config import load_config
from studio3d.core.exceptions import Studio3DError
from studio3d.core.jobs import JobManager
from studio3d.core.logging_setup import configure_logging
from studio3d.core.models import LifecycleState
from studio3d.core.pipeline import ProductionPipeline
from studio3d.generation.intake import AssetRequest
from studio3d.generation.router import GenerationRouter
from studio3d.registry.asset_library import AssetLibrary
from studio3d.registry.backup import BackupManager
from studio3d.registry.database import DatabaseManager
from studio3d.registry.storage import VaultStorage
from studio3d.unity_bridge.integrator import UnityIntegrator
from studio3d.unity_bridge.packager import UnityPackageExporter


def _build_library(config_path: Optional[Path]) -> tuple[AssetLibrary, VaultStorage, DatabaseManager]:
    cfg = load_config(config_path)
    configure_logging(cfg.log_dir, cfg.log_level, console=False)
    storage = VaultStorage(cfg.vault_root)
    db = DatabaseManager(storage.db_path)
    return AssetLibrary(storage, db), storage, db


def cmd_init(config_path: Optional[Path]) -> int:
    cfg = load_config(config_path)
    configure_logging(cfg.log_dir, cfg.log_level, console=False)
    storage = VaultStorage(cfg.vault_root)
    created = storage.initialize_vault()
    db = DatabaseManager(storage.db_path)
    schema_ver = db.initialize()
    print(
        json.dumps(
            {
                "status": "ok",
                "vault_root": str(cfg.vault_root),
                "db_path": str(storage.db_path),
                "schema_version": schema_ver,
                "created_dirs": [str(p) for p in created],
            },
            indent=2,
        )
    )
    return 0


def cmd_health(config_path: Optional[Path]) -> int:
    cfg = load_config(config_path)
    storage = VaultStorage(cfg.vault_root)
    db = DatabaseManager(storage.db_path)

    db_exists = storage.db_path.is_file()
    db_ok = db.integrity_check() if db_exists else False

    vault_free_gb = None
    if cfg.vault_root.exists():
        usage = shutil.disk_usage(cfg.vault_root)
        vault_free_gb = round(usage.free / (1024**3), 2)

    report = {
        "project_name": cfg.project_name,
        "vault_root": str(cfg.vault_root),
        "vault_exists": cfg.vault_root.exists(),
        "vault_free_gb": vault_free_gb,
        "db_exists": db_exists,
        "db_integrity_ok": db_ok,
        "blender_exists": cfg.blender_exe.is_file(),
        "unity_exists": cfg.unity_exe.is_file(),
        "unity_project_exists": cfg.unity_project_path.exists(),
        "allow_paid_apis": cfg.generation.allow_paid_apis,
    }
    print(json.dumps(report, indent=2))
    return 0


def cmd_backup_create(config_path: Optional[Path], label: str) -> int:
    cfg = load_config(config_path)
    configure_logging(cfg.log_dir, cfg.log_level, console=False)
    storage = VaultStorage(cfg.vault_root)
    db = DatabaseManager(storage.db_path)
    mgr = BackupManager(storage, db, max_snapshots=cfg.backup.max_snapshots_to_keep)
    snap = mgr.create_snapshot(label=label)
    ok = mgr.verify_snapshot(snap)
    print(json.dumps({"status": "ok", "snapshot": str(snap), "verified": ok}, indent=2))
    return 0


def cmd_backup_verify(config_path: Optional[Path], snapshot_dir: Path) -> int:
    cfg = load_config(config_path)
    storage = VaultStorage(cfg.vault_root)
    db = DatabaseManager(storage.db_path)
    mgr = BackupManager(storage, db)
    ok = mgr.verify_snapshot(snapshot_dir)
    print(json.dumps({"status": "ok", "snapshot": str(snapshot_dir), "verified": ok}, indent=2))
    return 0


def cmd_jobs_list(config_path: Optional[Path], limit: int) -> int:
    cfg = load_config(config_path)
    storage = VaultStorage(cfg.vault_root)
    db = DatabaseManager(storage.db_path)
    jm = JobManager(db)
    jobs = [j.model_dump() for j in jm.list_jobs(limit=limit)]
    print(json.dumps({"jobs": jobs}, indent=2))
    return 0


def cmd_asset_create(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    tags = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else []
    rec = lib.create_asset(
        category=args.category,
        subtype=args.subtype,
        name=args.name,
        description=args.description,
        tags=tags,
        derived_from_asset_id=args.derived_from,
    )
    print(json.dumps(rec.model_dump(), indent=2))
    return 0


def cmd_asset_commit(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    files: list[dict[str, str]] = []
    for item in args.file:
        if "=" not in item:
            raise ValueError(f"--file must be ROLE=PATH, got: {item}")
        role, path_str = item.split("=", 1)
        files.append({"role": role, "src_path": path_str})
    ver = lib.commit_version(
        asset_id=args.asset_id,
        generation_method=args.method,
        source_license=args.license,
        files=files,
        source_reference=args.reference,
        change_notes=args.notes,
    )
    print(json.dumps(ver.model_dump(), indent=2))
    return 0


def cmd_asset_qa(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    checks = json.loads(args.checks) if args.checks else {"manual_cli_check": args.passed}
    report_id = lib.record_qa_report(args.asset_id, args.version, args.passed, checks)
    print(json.dumps({"report_id": report_id, "passed": args.passed}, indent=2))
    return 0


def cmd_asset_approve(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    ver = lib.approve_version(args.asset_id, args.version)
    print(json.dumps(ver.model_dump(), indent=2))
    return 0


def cmd_asset_rollback(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    rec = lib.rollback_version(args.asset_id, args.version, reason=args.reason)
    print(json.dumps(rec.model_dump(), indent=2))
    return 0


def cmd_asset_search(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    state = LifecycleState(args.state) if args.state else None
    results = lib.search_assets(
        query=args.query,
        asset_id=args.asset_id,
        category=args.category,
        subtype=args.subtype,
        project=args.project,
        version=args.version,
        lifecycle_state=state,
        status=args.status,
    )
    print(json.dumps({"count": len(results), "assets": [r.model_dump() for r in results]}, indent=2))
    return 0


def cmd_asset_retrieve(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    bundle = lib.retrieve_asset(args.asset_id, version_tag=args.version, verify_checksums=True)
    print(json.dumps(bundle, indent=2))
    return 0


def cmd_asset_export(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    manifest = lib.export_version_files(
        asset_id=args.asset_id,
        dest_dir=args.dest,
        version_tag=args.version,
        project_name=args.project,
        require_approved=not args.allow_unapproved,
    )
    print(json.dumps({"status": "ok", "export_manifest": str(manifest)}, indent=2))
    return 0


def cmd_asset_history(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    events = lib.get_history(args.asset_id)
    print(json.dumps({"asset_id": args.asset_id, "events": events}, indent=2))
    return 0


def cmd_asset_delete(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    summary = lib.delete_asset(args.asset_id, confirm=args.confirm)
    print(json.dumps(summary, indent=2))
    return 0


def cmd_generate_backends(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    router = GenerationRouter(cfg)
    print(json.dumps(router.list_backend_status(), indent=2))
    return 0


def _request_from_args(args: argparse.Namespace) -> AssetRequest:
    tags = [t.strip() for t in args.tags.split(",") if t.strip()] if args.tags else []
    views = [v.strip() for v in args.views.split(",") if v.strip()] if args.views else []
    params = json.loads(args.params) if args.params else {}
    return AssetRequest(
        category=args.category,
        subtype=args.subtype,
        name=args.name,
        description=args.description,
        reference_images=list(args.image or []),
        view_angles=views,
        external_model_path=args.external_model,
        external_model_source=args.external_source,
        external_model_license=args.external_license,
        preferred_backend=args.backend,
        allow_cloud=not args.offline,
        target_length_m=args.length,
        params=params,
        tags=tags,
    )


def cmd_generate_analyze(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    router = GenerationRouter(cfg)
    req = _request_from_args(args)
    analysis = router.analyze(req)
    print(json.dumps(analysis.model_dump(mode="json"), indent=2))
    return 0


def cmd_generate_produce(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    configure_logging(cfg.log_dir, cfg.log_level, console=False)
    pipeline = ProductionPipeline(cfg)
    req = _request_from_args(args)
    result = pipeline.produce_asset(
        req,
        bake_resolution=args.bake_res,
        bake_samples=args.bake_samples,
        preview_size=args.preview_size,
    )
    print(json.dumps(result, indent=2))
    return 0


def cmd_unity_package(args: argparse.Namespace) -> int:
    lib, storage, _ = _build_library(args.config)
    exporter = UnityPackageExporter(lib)
    dest = args.dest
    if dest is None:
        bundle = lib.retrieve_asset(args.asset_id, version_tag=args.version, verify_checksums=False)
        ver_tag = bundle["version"]["version_tag"]
        dest = storage.exports_dir / args.project / f"{args.asset_id}_{ver_tag}"
    manifest = exporter.export_unity_package(
        asset_id=args.asset_id,
        dest_dir=dest,
        project_name=args.project,
        version_tag=args.version,
    )
    print(json.dumps({"status": "ok", "package_dir": str(dest), "manifest": str(manifest)}, indent=2))
    return 0


def cmd_unity_integrate(args: argparse.Namespace) -> int:
    cfg = load_config(args.config)
    configure_logging(cfg.log_dir, cfg.log_level, console=False)
    lib, _, _ = _build_library(args.config)
    integrator = UnityIntegrator(cfg, lib)
    staged = integrator.stage_isolated_integration(
        asset_id=args.asset_id,
        unity_project_path=args.project_path,
        version_tag=args.version,
    )
    report = None
    if args.verify:
        report = integrator.run_sandbox_verification(unity_project_path=args.project_path)
    print(
        json.dumps(
            {
                "status": "ok",
                "staged": {k: str(v) for k, v in staged.items()},
                "verification": report,
            },
            indent=2,
        )
    )
    return 0


def cmd_dashboard(args: argparse.Namespace) -> int:
    import uvicorn
    from studio3d.web.app import create_app

    app = create_app(config_path=args.config)
    uvicorn.run(app, host=args.host, port=args.port, log_level="info")
    return 0


def cmd_mcp(args: argparse.Namespace) -> int:
    from studio3d.mcp_server import run_mcp_stdio_server

    return run_mcp_stdio_server(args.config)


def cmd_vault_audit(args: argparse.Namespace) -> int:
    lib, _, _ = _build_library(args.config)
    report = lib.audit_vault()
    print(json.dumps(report, indent=2))
    return 0 if report["healthy"] else 3


def cmd_vault_reindex(args: argparse.Namespace) -> int:
    lib, storage, db = _build_library(args.config)
    storage.initialize_vault()
    db.initialize()
    res = lib.reindex_from_vault()
    print(json.dumps({"status": "ok", **res}, indent=2))
    return 0


def cmd_web_export_catalog(args: argparse.Namespace) -> int:
    from studio3d.core.config import find_repo_root
    from studio3d.web.catalog_exporter import export_static_catalog

    lib, _, _ = _build_library(args.config)
    dest = args.dest or (find_repo_root() / "docs")
    res = export_static_catalog(lib, dest, include_unapproved=args.include_unapproved)
    print(json.dumps({"status": "ok", **res}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="studio3d", description="Studio3D Asset Pipeline CLI")
    parser.add_argument("--config", type=Path, default=None, help="Optional path to config JSON")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("init", help="Initialize vault directories and SQLite schema")
    sub.add_parser("health", help="Report environment, database, and vault health")

    backup_p = sub.add_parser("backup", help="Manage vault snapshots")
    backup_sub = backup_p.add_subparsers(dest="backup_cmd", required=True)
    b_create = backup_sub.add_parser("create", help="Create and verify a snapshot")
    b_create.add_argument("--label", default="manual", help="Snapshot label")
    b_verify = backup_sub.add_parser("verify", help="Verify an existing snapshot")
    b_verify.add_argument("snapshot_dir", type=Path, help="Path to snapshot folder")

    jobs_p = sub.add_parser("jobs", help="Inspect tracked pipeline jobs")
    jobs_sub = jobs_p.add_subparsers(dest="jobs_cmd", required=True)
    j_list = jobs_sub.add_parser("list", help="List recent jobs")
    j_list.add_argument("--limit", type=int, default=20)

    asset_p = sub.add_parser("asset", help="Manage permanent 3D assets")
    asset_sub = asset_p.add_subparsers(dest="asset_cmd", required=True)

    a_create = asset_sub.add_parser("create", help="Register a new asset identity")
    a_create.add_argument("--category", required=True)
    a_create.add_argument("--subtype", required=True)
    a_create.add_argument("--name", required=True)
    a_create.add_argument("--description", default="")
    a_create.add_argument("--tags", default="")
    a_create.add_argument("--derived-from", default=None)

    a_commit = asset_sub.add_parser("commit", help="Commit a new immutable asset version")
    a_commit.add_argument("asset_id")
    a_commit.add_argument("--method", required=True)
    a_commit.add_argument("--license", required=True)
    a_commit.add_argument("--reference", default=None)
    a_commit.add_argument("--notes", default="")
    a_commit.add_argument("--file", action="append", required=True, help="ROLE=PATH (repeatable)")

    a_qa = asset_sub.add_parser("qa", help="Record QA report for a version")
    a_qa.add_argument("asset_id")
    a_qa.add_argument("version")
    a_qa.add_argument("--pass", dest="passed", action="store_true")
    a_qa.add_argument("--fail", dest="passed", action="store_false")
    a_qa.add_argument("--checks", default=None)
    a_qa.set_defaults(passed=True)

    a_approve = asset_sub.add_parser("approve", help="Approve a QA-passed version")
    a_approve.add_argument("asset_id")
    a_approve.add_argument("version")

    a_rollback = asset_sub.add_parser("rollback", help="Roll back approved version pointer")
    a_rollback.add_argument("asset_id")
    a_rollback.add_argument("version")
    a_rollback.add_argument("--reason", default="")

    a_search = asset_sub.add_parser("search", help="Search asset library")
    a_search.add_argument("--query", default=None)
    a_search.add_argument("--asset-id", default=None)
    a_search.add_argument("--category", default=None)
    a_search.add_argument("--subtype", default=None)
    a_search.add_argument("--project", default=None)
    a_search.add_argument("--version", default=None)
    a_search.add_argument("--state", default=None)
    a_search.add_argument("--status", default="ACTIVE")

    a_ret = asset_sub.add_parser("retrieve", help="Verify and retrieve an asset version")
    a_ret.add_argument("asset_id")
    a_ret.add_argument("--version", default=None)

    a_exp = asset_sub.add_parser("export", help="Export verified files for reuse in a project")
    a_exp.add_argument("asset_id")
    a_exp.add_argument("--dest", type=Path, required=True)
    a_exp.add_argument("--version", default=None)
    a_exp.add_argument("--project", default=None)
    a_exp.add_argument("--allow-unapproved", action="store_true")

    a_hist = asset_sub.add_parser("history", help="Show audit event history for an asset")
    a_hist.add_argument("asset_id")

    a_del = asset_sub.add_parser("delete", help="Permanently delete a vault asset (requires --confirm)")
    a_del.add_argument("asset_id")
    a_del.add_argument("--confirm", action="store_true", help="Explicitly confirm irreversible deletion")

    gen_p = sub.add_parser("generate", help="Analyze requests and run 3D generation pipeline")
    gen_sub = gen_p.add_subparsers(dest="gen_cmd", required=True)
    gen_sub.add_parser("backends", help="Show local/cloud generation backend status")

    def _add_req_flags(p: argparse.ArgumentParser) -> None:
        p.add_argument("--category", required=True)
        p.add_argument("--subtype", required=True)
        p.add_argument("--name", required=True)
        p.add_argument("--description", default="")
        p.add_argument("--image", type=Path, action="append", default=[])
        p.add_argument("--views", default="")
        p.add_argument("--external-model", type=Path, default=None)
        p.add_argument("--external-source", default=None)
        p.add_argument("--external-license", default="MIT")
        p.add_argument("--backend", default=None)
        p.add_argument("--offline", action="store_true")
        p.add_argument("--length", type=float, default=None)
        p.add_argument("--params", default=None)
        p.add_argument("--tags", default="")

    g_analyze = gen_sub.add_parser("analyze", help="Analyze reference views, missing surfaces, and method selection")
    _add_req_flags(g_analyze)

    g_prod = gen_sub.add_parser("produce", help="Run full generation -> Blender -> QA -> register pipeline")
    _add_req_flags(g_prod)
    g_prod.add_argument("--bake-res", type=int, default=512)
    g_prod.add_argument("--bake-samples", type=int, default=8)
    g_prod.add_argument("--preview-size", type=int, default=512)

    unity_p = sub.add_parser("unity", help="Export Unity 6 URP packages")
    unity_sub = unity_p.add_subparsers(dest="unity_cmd", required=True)
    u_pkg = unity_sub.add_parser("package", help="Export an approved asset as a Unity-ready package")
    u_pkg.add_argument("asset_id")
    u_pkg.add_argument("--project", default="NelloreExpress")
    u_pkg.add_argument("--version", default=None)
    u_pkg.add_argument("--dest", type=Path, default=None)

    u_int = unity_sub.add_parser("integrate", help="Stage isolated Unity integration and optionally verify in batchmode")
    u_int.add_argument("asset_id")
    u_int.add_argument("--project-path", type=Path, default=None)
    u_int.add_argument("--version", default=None)
    u_int.add_argument("--verify", action="store_true")

    dash_p = sub.add_parser("dashboard", help="Launch local Studio3D control dashboard")
    dash_p.add_argument("--host", default="127.0.0.1")
    dash_p.add_argument("--port", type=int, default=8765)

    sub.add_parser("mcp", help="Run stdio Model Context Protocol (MCP) server for Antigravity")

    vault_p = sub.add_parser("vault", help="Vault integrity audit and disk reindex recovery")
    vault_sub = vault_p.add_subparsers(dest="vault_cmd", required=True)
    vault_sub.add_parser("audit", help="Verify SHA-256 checksums across every stored asset version")
    vault_sub.add_parser("reindex", help="Rebuild SQLite index idempotently from on-disk JSON sidecars")

    web_p = sub.add_parser("web", help="Static GitHub Pages website export tools")
    web_sub = web_p.add_subparsers(dest="web_cmd", required=True)
    w_exp = web_sub.add_parser("export-catalog", help="Export static 3D search website into docs/ for GitHub Pages")
    w_exp.add_argument("--dest", type=Path, default=None)
    w_exp.add_argument("--include-unapproved", action="store_true")

    return parser


def main(argv: Optional[list[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            return cmd_init(args.config)
        if args.command == "health":
            return cmd_health(args.config)
        if args.command == "backup" and args.backup_cmd == "create":
            return cmd_backup_create(args.config, args.label)
        if args.command == "backup" and args.backup_cmd == "verify":
            return cmd_backup_verify(args.config, args.snapshot_dir)
        if args.command == "jobs" and args.jobs_cmd == "list":
            return cmd_jobs_list(args.config, args.limit)
        if args.command == "asset":
            dispatch = {
                "create": cmd_asset_create,
                "commit": cmd_asset_commit,
                "qa": cmd_asset_qa,
                "approve": cmd_asset_approve,
                "rollback": cmd_asset_rollback,
                "search": cmd_asset_search,
                "retrieve": cmd_asset_retrieve,
                "export": cmd_asset_export,
                "history": cmd_asset_history,
                "delete": cmd_asset_delete,
            }
            return dispatch[args.asset_cmd](args)
        if args.command == "generate":
            gen_dispatch = {
                "backends": cmd_generate_backends,
                "analyze": cmd_generate_analyze,
                "produce": cmd_generate_produce,
            }
            return gen_dispatch[args.gen_cmd](args)
        if args.command == "unity" and args.unity_cmd == "package":
            return cmd_unity_package(args)
        if args.command == "unity" and args.unity_cmd == "integrate":
            return cmd_unity_integrate(args)
        if args.command == "dashboard":
            return cmd_dashboard(args)
        if args.command == "mcp":
            return cmd_mcp(args)
        if args.command == "vault" and args.vault_cmd == "audit":
            return cmd_vault_audit(args)
        if args.command == "vault" and args.vault_cmd == "reindex":
            return cmd_vault_reindex(args)
        if args.command == "web" and args.web_cmd == "export-catalog":
            return cmd_web_export_catalog(args)
        parser.print_help()
        return 1
    except (Studio3DError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
