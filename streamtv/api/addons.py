"""Optional add-on APIs (AI Ops, Tunarr Remote Streams)."""

from __future__ import annotations

import asyncio
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from ..addons import ai_ops, tunarr_remote

router = APIRouter(prefix="/addons", tags=["Add-ons"])


class WireBody(BaseModel):
    hosts: List[str] = Field(default_factory=lambda: ["cursor"])
    mode: str = Field(default="apply", description="apply | remove | emit")
    profile: str = Field(default="observe", description="observe | heal")


class ApplyWindowBody(BaseModel):
    minutes: int = Field(default=30, ge=1, le=240)
    reason: str = Field(default="operator")


class WatcherBody(BaseModel):
    notify: bool = False
    preview_heals: bool = True


class TunarrRemoteSyncBody(BaseModel):
    tunarr_url: str = Field(default=tunarr_remote.DEFAULT_TUNARR_URL)
    channel_numbers: Optional[List[str]] = None
    dry_run: bool = True
    use_lan_url: bool = False
    mode: str = Field(default="origin", description="origin | live")


@router.get("/ai-ops/status", operation_id="addons_ai_ops_status")
async def ai_ops_status():
    st = ai_ops.status()
    try:
        st["apply_window"] = ai_ops.apply_window_status()
    except Exception as exc:  # noqa: BLE001
        st["apply_window"] = {"error": str(exc)}
    return st


@router.post("/ai-ops/enable", operation_id="addons_ai_ops_enable")
async def ai_ops_enable(body: WireBody):
    """Ensure ops venv + wire selected AI hosts to the Ops MCP."""
    import os

    if body.profile in ("observe", "heal"):
        os.environ["STREAMTV_OPS_PROFILE"] = body.profile
    result = ai_ops.wire_hosts(
        body.hosts, mode=body.mode if body.mode in ("apply", "emit") else "apply"
    )
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error") or result)
    return result


@router.post("/ai-ops/disable", operation_id="addons_ai_ops_disable")
async def ai_ops_disable(body: WireBody):
    result = ai_ops.wire_hosts(body.hosts or list(ai_ops.EXPECTED_HOSTS), mode="remove")
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result.get("error") or result)
    return result


@router.post("/ai-ops/apply-window/open", operation_id="addons_ai_ops_apply_window_open")
async def ai_ops_apply_window_open(body: ApplyWindowBody):
    return {"ok": True, **ai_ops.open_apply_window(minutes=body.minutes, reason=body.reason)}


@router.post("/ai-ops/apply-window/close", operation_id="addons_ai_ops_apply_window_close")
async def ai_ops_apply_window_close():
    return {"ok": True, **ai_ops.close_apply_window()}


@router.post("/ai-ops/watcher/once", operation_id="addons_ai_ops_watcher_once")
async def ai_ops_watcher_once(body: Optional[WatcherBody] = None):
    opts = body or WatcherBody()
    try:
        return await ai_ops.run_watcher_once(
            notify=opts.notify, preview_heals=opts.preview_heals
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/ai-ops/build-app", operation_id="addons_ai_ops_build_app")
async def ai_ops_build_app():
    result = ai_ops.build_local_app()
    if not result.get("ok"):
        raise HTTPException(status_code=500, detail=result)
    return result


@router.post("/ai-ops/install-app", operation_id="addons_ai_ops_install_app")
async def ai_ops_install_app():
    result = ai_ops.install_app()
    if not result.get("ok"):
        raise HTTPException(status_code=503, detail=result)
    return result


@router.get("/tunarr-remote/status", operation_id="addons_tunarr_remote_status")
async def tunarr_remote_status(tunarr_url: str = tunarr_remote.DEFAULT_TUNARR_URL):
    state = tunarr_remote.load_state()
    return {
        "addon": "tunarr-remote",
        "mode": state.get("mode") or "origin",
        "tunarr": tunarr_remote.tunarr_status(tunarr_url),
        "loopback_base_url": tunarr_remote.loopback_base_url(),
        "lan_base_url": tunarr_remote.lan_base_url(),
        "xmltv_url": tunarr_remote.xmltv_url(),
        "mappings": state.get("mappings") or [],
        "last_sync": state.get("last_sync"),
    }


@router.get("/tunarr-remote/channels", operation_id="addons_tunarr_remote_channels")
async def tunarr_remote_channels(enabled_only: bool = True):
    return tunarr_remote.inventory(enabled_only=enabled_only)


@router.post("/tunarr-remote/sync", operation_id="addons_tunarr_remote_sync")
async def tunarr_remote_sync(body: Optional[TunarrRemoteSyncBody] = None):
    opts = body or TunarrRemoteSyncBody()
    return await asyncio.to_thread(
        tunarr_remote.publish_channels,
        tunarr_url=opts.tunarr_url,
        channel_numbers=opts.channel_numbers,
        dry_run=opts.dry_run,
        use_lan_url=opts.use_lan_url,
        mode=opts.mode if opts.mode in {"origin", "live"} else "origin",
    )


@router.get(
    "/tunarr-remote/item/{media_item_id}",
    operation_id="addons_tunarr_remote_item_get",
)
async def tunarr_remote_item_get(media_item_id: int, request: Request):
    return await tunarr_remote.serve_item(media_item_id, request)


@router.head(
    "/tunarr-remote/item/{media_item_id}",
    operation_id="addons_tunarr_remote_item_head",
)
async def tunarr_remote_item_head(media_item_id: int, request: Request):
    return await tunarr_remote.serve_item(media_item_id, request)


@router.get("/tunarr-remote/xmltv.xml", operation_id="addons_tunarr_remote_xmltv")
async def tunarr_remote_xmltv():
    try:
        body = await asyncio.to_thread(tunarr_remote.addon_xmltv)
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return Response(content=body, media_type="application/xml")
