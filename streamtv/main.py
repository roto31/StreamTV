"""Main application entry point"""

import logging
import os
from typing import Optional
from fastapi import FastAPI, Request, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response, FileResponse
from fastapi.templating import Jinja2Templates
from fastapi.staticfiles import StaticFiles
from contextlib import asynccontextmanager
from pathlib import Path
from sqlalchemy.orm import Session
from slowapi import Limiter, _rate_limit_exceeded_handler
from slowapi.util import get_remote_address
from slowapi.errors import RateLimitExceeded

from .config import config
from .database import init_db, get_db
from .api import api_router, iptv_router_instance, docs_router, logs_router
from .hdhomerun import (
    hdhomerun_router,
    SSDPServer,
    HDHomeRunDiscoveryServer,
    ensure_stable_device_id,
)
from .runtime_lock import acquire_instance_lock, InstanceLockError
from .utils.logging_setup import setup_logging, log_system_info

# Configure comprehensive logging to console and ~/Library/Logs/StreamTV/
setup_logging(
    log_level=config.logging.level,
    log_to_console=True,
    log_to_file=True
)

logger = logging.getLogger(__name__)

# Log system information at startup
log_system_info()

# Persist a stable DeviceID before any discovery advertisement
config.hdhomerun.device_id = ensure_stable_device_id(config.hdhomerun.device_id)

# Global discovery servers
ssdp_server: SSDPServer = None
hdhr_discovery_server: HDHomeRunDiscoveryServer = None

@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan events"""
    global ssdp_server, hdhr_discovery_server
    
    # Startup
    logger.info("LIFESPAN: Starting lifespan function...")
    logger.info("Initializing StreamTV...")

    from streamtv.utils.ca_bundle import ensure_ca_bundle

    ca_status = ensure_ca_bundle()
    if ca_status.ok:
        logger.info("HTTPS CA bundle: %s", ca_status.detail)
    else:
        logger.warning("HTTPS CA bundle: %s", ca_status.detail)

    # Core dependency freshness (non-fatal, log-only) — Issue 73
    try:
        from streamtv.utils.dependency_freshness import log_freshness_at_startup

        log_freshness_at_startup(check_pypi=False)
    except Exception as e:
        logger.warning(f"Could not verify core dependency freshness: {e}")

    logger.info("LIFESPAN: About to call init_db()...")
    # Apply staged restore from macOS onboarding / Settings before opening the DB.
    try:
        from streamtv.backup.restore import apply_pending_restore

        restore_report = apply_pending_restore()
        if restore_report:
            logger.info("backup: pending restore applied: %s", restore_report.get("status"))
            try:
                config.reload_from_disk()
                logger.info("backup: config reloaded after restore")
            except Exception as reload_exc:
                logger.warning("backup: config reload after restore failed: %s", reload_exc)
    except Exception as e:
        logger.warning("backup: pending restore failed: %s", e, exc_info=True)

    init_db()
    logger.info("Database initialized")

    # Automatic configuration backups (non-fatal)
    try:
        from streamtv.backup.scheduler import start_scheduler

        start_scheduler(take_initial_if_missing=True)
        logger.info("backup: scheduler started")
    except Exception as e:
        logger.warning("backup: scheduler start failed: %s", e)
    
    # Start SSDP server for HDHomeRun discovery if enabled
    if config.hdhomerun.enabled and config.hdhomerun.enable_ssdp:
        try:
            ssdp_server = SSDPServer(
                device_id=config.hdhomerun.device_id,
                friendly_name=config.hdhomerun.friendly_name
            )
            ssdp_server.start()
            logger.info("HDHomeRun SSDP server started")
        except Exception as e:
            logger.warning(f"Failed to start HDHomeRun SSDP server: {e}")
            logger.info("HDHomeRun device can still be accessed manually at /hdhomerun/discover.json")
    elif config.hdhomerun.enabled:
        logger.info("HDHomeRun enabled (SSDP disabled). Use /hdhomerun/discover.json for manual setup.")

    # Native HDHomeRun UDP discovery (port 65001) — Plex's primary scan path
    if config.hdhomerun.enabled:
        try:
            hdhr_discovery_server = HDHomeRunDiscoveryServer(
                device_id=config.hdhomerun.device_id,
                base_url=config.server.base_url,
                tuner_count=config.hdhomerun.tuner_count,
            )
            hdhr_discovery_server.start()
            app.state.hdhr_discovery = hdhr_discovery_server
            logger.info(
                "HDHomeRun native discovery started (UDP 65001, DeviceID=%s)",
                config.hdhomerun.device_id,
            )
        except Exception as e:
            logger.warning(f"Failed to start HDHomeRun port-65001 discovery: {e}")
    
    # Start continuous streaming for all enabled channels (ErsatzTV-style)
    # This is needed for both HDHomeRun and IPTV endpoints (Plex can use IPTV directly)
    try:
        logger.info("Starting channel manager initialization...")
        from streamtv.streaming.channel_manager import ChannelManager
        from streamtv.database.session import SessionLocal
        # Pass the session factory (SessionLocal) to ChannelManager
        # SessionLocal is a sessionmaker that creates sessions when called
        logger.info("Creating ChannelManager instance...")
        channel_manager = ChannelManager(SessionLocal)
        logger.info("Starting all channels...")
        await channel_manager.start_all_channels()
        # Store in app state for access from endpoints
        app.state.channel_manager = channel_manager
        logger.info("Started continuous streaming for all enabled channels (ErsatzTV-style)")
    except Exception as e:
        logger.warning(f"Failed to start continuous channel streaming: {e}", exc_info=True)
        logger.info("Channels will start on-demand when clients connect")
        app.state.channel_manager = None

    # Plex keeps its own EPG SQLite across restarts — re-fetch merged guide after playout resumes.
    try:
        from streamtv.plex.guide_reload import schedule_startup_plex_guide_reload

        schedule_startup_plex_guide_reload()
        logger.info("Scheduled Plex reloadGuide ~45s after startup")
    except Exception as e:
        logger.debug("Plex startup guide reload schedule skipped: %s", e)

    # Start download-first cache system (if enabled)
    cache_retry_task = None
    if config.cache.enabled:
        import asyncio
        from pathlib import Path as _P

        from streamtv.utils.cache_startup import cache_volume_status, ensure_cache_dir

        async def _start_cache_system() -> None:
            from streamtv.database.session import SessionLocal
            from streamtv.cache import (
                CacheManager,
                DownloadQueue,
                DownloadScheduler,
                bind_runtime,
            )
            from streamtv.cache.playback_mode import playback_mode
            from .api.cache_files import configure_cache_serving, router as cache_files_router

            ensure_cache_dir(config.cache.cache_directory)
            cache_manager = CacheManager(SessionLocal)
            download_queue = DownloadQueue(cache_manager, SessionLocal)
            download_scheduler = DownloadScheduler(
                cache_manager, download_queue, SessionLocal
            )

            await download_queue.start()
            await download_scheduler.start()

            app.state.cache_manager = cache_manager
            app.state.download_queue = download_queue
            app.state.download_scheduler = download_scheduler
            bind_runtime(cache_manager, download_queue)

            _cache_dir = _P(config.cache.cache_directory).expanduser()
            configure_cache_serving(_cache_dir)
            if not getattr(app.state, "_cache_files_router_mounted", False):
                app.include_router(cache_files_router)
                app.state._cache_files_router_mounted = True

            logger.info(
                "Cache system started (playback_mode=%s) dir=%s",
                playback_mode(),
                _cache_dir,
            )
            logger.info("Cache file serving mounted at /cache/files → %s", _cache_dir)

        async def _cache_retry_loop() -> None:
            interval = float(os.environ.get("STREAMTV_CACHE_RETRY_SEC", "30"))
            while True:
                await asyncio.sleep(interval)
                if getattr(app.state, "cache_manager", None) is not None:
                    return
                ready, reason = cache_volume_status(config.cache.cache_directory)
                if not ready:
                    logger.error(
                        "CACHE RETRY: cache volume still unavailable (%s) — "
                        "next try in %.0fs",
                        reason,
                        interval,
                    )
                    continue
                try:
                    logger.info("CACHE RETRY: volume ready (%s) — starting cache", reason)
                    await _start_cache_system()
                    return
                except Exception as retry_exc:
                    logger.error(
                        "CACHE RETRY failed: %s", retry_exc, exc_info=True
                    )

        try:
            await _start_cache_system()
        except Exception as exc:
            ready, reason = cache_volume_status(config.cache.cache_directory)
            logger.error(
                "CACHE START FAILED — cache disabled until volume appears "
                "(ready=%s reason=%s): %s",
                ready,
                reason,
                exc,
                exc_info=True,
            )
            app.state.cache_manager = None
            app.state.download_queue = None
            app.state.download_scheduler = None
            cache_retry_task = asyncio.create_task(_cache_retry_loop())
            app.state.cache_retry_task = cache_retry_task
    else:
        app.state.cache_manager = None
        app.state.download_queue = None
        app.state.download_scheduler = None

    tunarr_sync_task = None
    try:
        from streamtv.addons.tunarr_remote import schedule_sync_loop

        tunarr_sync_task = asyncio.create_task(schedule_sync_loop())
        app.state.tunarr_sync_task = tunarr_sync_task
        logger.info("tunarr-remote: schedule sync loop started")
    except Exception as tunarr_exc:
        logger.warning("tunarr-remote: schedule sync loop failed to start: %s", tunarr_exc)

    logger.info(f"StreamTV started on {config.server.host}:{config.server.port}")
    yield
    
    # Shutdown
    logger.info("Shutting down StreamTV...")
    tunarr_sync = getattr(app.state, "tunarr_sync_task", None)
    if tunarr_sync is not None:
        tunarr_sync.cancel()
        await asyncio.gather(tunarr_sync, return_exceptions=True)
    try:
        from streamtv.backup.scheduler import stop_scheduler

        stop_scheduler()
    except Exception:
        pass
    cache_retry = getattr(app.state, "cache_retry_task", None) or cache_retry_task
    if cache_retry is not None:
        cache_retry.cancel()
        try:
            await cache_retry
        except Exception:
            pass
    if hasattr(app.state, 'channel_manager') and app.state.channel_manager:
        await app.state.channel_manager.stop_all_channels()
        logger.info("Stopped all continuous channel streams")
    if ssdp_server:
        ssdp_server.stop()
    if hdhr_discovery_server:
        hdhr_discovery_server.stop()
    if getattr(app.state, "download_queue", None):
        await app.state.download_queue.stop()
    if getattr(app.state, "download_scheduler", None):
        await app.state.download_scheduler.stop()
        logger.info("Cache system stopped")


# Create FastAPI app
def _app_version() -> str:
    try:
        return Path(__file__).resolve().parent.parent.joinpath("VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


app = FastAPI(
    title="StreamTV",
    description="macOS IPTV — Archive.org and YouTube to HDHomeRun / IPTV",
    version=_app_version(),
    lifespan=lifespan
)

# Initialize rate limiter
limiter = Limiter(key_func=get_remote_address)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

# Add CORS middleware with restricted origins
# Get allowed origins from environment or config, default to localhost only
cors_origins_env = os.getenv("CORS_ORIGINS", "")
if cors_origins_env:
    allowed_origins = [origin.strip() for origin in cors_origins_env.split(",") if origin.strip()]
else:
    # Default to localhost and the configured base_url
    allowed_origins = [
        "http://localhost:8410",
        "http://127.0.0.1:8410",
        config.server.base_url
    ]
    # Remove duplicates while preserving order
    allowed_origins = list(dict.fromkeys(allowed_origins))

app.add_middleware(
    CORSMiddleware,
    allow_origins=allowed_origins,  # Restricted to specific origins
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Requested-With", "X-CSRF-Token", "X-API-Key"],
)

# Add security middleware (order matters - add after CORS, before routes)
from .middleware.security import SecurityHeadersMiddleware, APIKeyMiddleware, CSRFProtectionMiddleware

# Security headers middleware (adds CSP, HSTS, etc.)
app.add_middleware(SecurityHeadersMiddleware)

# CSRF protection middleware (for web forms)
# Exempt API endpoints (they use API key auth) and IPTV endpoints
app.add_middleware(
    CSRFProtectionMiddleware,
    exempt_paths=[
        "/api/",
        "/iptv/",
        "/cache/files/",
        "/docs",
        "/redoc",
        "/openapi.json",
    ],
)

# API key authentication middleware
# Exempt paths that don't need API key (public endpoints, docs, IPTV streams)
exempt_api_paths = [
    "/api/auth/",  # Authentication endpoints
    "/api/health/",  # Health checks
    "/iptv/",  # IPTV endpoints (may use query param tokens)
    "/cache/files/",  # Cached media served to local FFmpeg / Plex
    "/docs",  # API documentation
    "/redoc",  # API documentation
    "/openapi.json",  # OpenAPI schema
]

# For API endpoints, allow query parameter tokens per docs/API.md specification
# This enables ?access_token=TOKEN support for all API endpoints
app.add_middleware(
    APIKeyMiddleware,
    token=config.security.access_token,
    required=config.security.api_key_required,
    exempt_paths=exempt_api_paths,
    allow_query_param=True  # Enable query param tokens per API specification
)

# Include routers
app.include_router(api_router)
app.include_router(iptv_router_instance)
from .api.player_preview import router as player_preview_router
app.include_router(player_preview_router)


@app.get("/xmltv.xml")
async def root_xmltv(
    access_token: Optional[str] = None,
    request: Request = None,
    plain: bool = True,
    db: Session = Depends(get_db),
):
    """Plex XMLTV clients often request /xmltv.xml at the HDHomeRun device root."""
    from .api.iptv import get_epg

    return await get_epg(
        access_token=access_token, request=request, plain=plain, db=db
    )


app.include_router(docs_router)
app.include_router(logs_router)

# Include HDHomeRun router if enabled
if config.hdhomerun.enabled:
    app.include_router(hdhomerun_router)
    logger.info("HDHomeRun emulation enabled")
    
    # Add root-level HDHomeRun endpoints for clients that expect them at root
    # (Some HDHomeRun clients look for these at /discover.json instead of /hdhomerun/discover.json)
    
    @app.get("/discover.json")
    async def root_discover(request: Request, db: Session = Depends(get_db)):
        """Root-level HDHomeRun discover endpoint"""
        from .hdhomerun.api import discover
        return await discover(request, db)
    
    @app.get("/lineup.json")
    async def root_lineup(request: Request, db: Session = Depends(get_db)):
        """Root-level HDHomeRun lineup endpoint"""
        from .hdhomerun.api import lineup
        return await lineup(request, db)
    
    @app.get("/lineup_status.json")
    async def root_lineup_status():
        """Root-level HDHomeRun lineup status endpoint"""
        from .hdhomerun.api import lineup_status
        return await lineup_status()

    @app.get("/auto/v{channel_number}")
    async def root_auto_stream(
        channel_number: str,
        request: Request,
        db: Session = Depends(get_db),
    ):
        """Root-level HDHomeRun tune endpoint (Plex expects /auto/vN at device root).

        Native full hold (re-hold on silence) is opt-in via
        STREAMTV_PLEX_VIDEO_HOLD_NATIVE=1 — Archive copy-mode often lacks a near
        IDR after a black-hold splice and freezes Apple TV on black.

        Default: no YouTube wait-phase hold (was causing Apple TV spinner/black
        while cold full-cache downloads deferred). Opt-in:
        STREAMTV_PLEX_VIDEO_HOLD_YOUTUBE=1. Full native re-hold remains
        STREAMTV_PLEX_VIDEO_HOLD_NATIVE=1. Archive CDN-first wraps when the
        on-air item has exact geometry and a matching hold asset.
        """
        from .hdhomerun.api import stream_channel
        from .tuners.video_hold import (
            maybe_wrap_mpegts_hold,
            maybe_wrap_wait_hold_async,
        )
        import os

        response = await stream_channel(channel_number, request, db)
        native = os.environ.get("STREAMTV_PLEX_VIDEO_HOLD_NATIVE", "0").strip().lower()
        if native in ("1", "true", "yes", "on"):
            return maybe_wrap_mpegts_hold(response, channel_number=channel_number)
        # Probe/encode work runs in a thread with a budget (never blocks the loop).
        return await maybe_wrap_wait_hold_async(response, channel_number, db)

# Setup templates with auto-escaping enabled for XSS protection
templates_dir = Path(__file__).parent / "templates"
_version_file = Path(__file__).parent.parent / "VERSION"
_app_version = _version_file.read_text(encoding="utf-8").strip() if _version_file.exists() else "0.0.0"
if templates_dir.exists():
    # Jinja2Templates enables auto-escaping by default for security
    templates = Jinja2Templates(directory=str(templates_dir))
    templates.env.globals["app_version"] = _app_version
else:
    templates = None

# Mount static files for channel icons
channel_icons_dir = Path(__file__).parent.parent / "data" / "channel_icons"
channel_icons_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static/channel_icons", StaticFiles(directory=str(channel_icons_dir)), name="channel_icons")

# Cached guide thumbnails for Channel Creator (§5.9.3 / D18)
thumbnails_dir = Path(__file__).parent.parent / "data" / "thumbnails"
thumbnails_dir.mkdir(parents=True, exist_ok=True)
app.mount("/static/thumbnails", StaticFiles(directory=str(thumbnails_dir)), name="thumbnails")

# App branding (favicon / touch icon); fallback to repo branding/ if static copy missing
_branding_static = Path(__file__).parent / "static" / "branding"
_branding_repo = Path(__file__).parent.parent / "branding" / "app-icon"
if _branding_static.is_dir():
    app.mount("/static/branding", StaticFiles(directory=str(_branding_static)), name="branding")

# UI design system (CSS, fonts, icon + shell scripts) served from streamtv/static/ui
_ui_static = Path(__file__).parent / "static" / "ui"
if _ui_static.is_dir():
    app.mount("/static/ui", StaticFiles(directory=str(_ui_static)), name="ui_static")


def _branding_file(*names: str) -> Optional[Path]:
    for base in (_branding_static, _branding_repo):
        for name in names:
            candidate = base / name
            if candidate.is_file():
                return candidate
    return None


# Channel Builder SPA (built assets from frontend/builder/dist)
builder_dist = Path(__file__).parent.parent / "frontend" / "builder" / "dist"
if builder_dist.exists():
    app.mount("/builder/assets", StaticFiles(directory=str(builder_dist / "assets")), name="builder_assets")


@app.get("/", response_class=HTMLResponse)
async def root(request: Request):
    """Root endpoint - Web interface

    Always show the dashboard, which will display authentication status
    and allow users to configure authentication if needed.
    """
    if not templates:
        # Fallback to JSON if templates not available
        return {
            "name": "StreamTV",
            "version": "1.0.0",
            "description": "Efficient Online Media Streamer",
            "endpoints": {
                "api": "/api",
                "iptv_playlist": "/iptv/channels.m3u",
                "epg": "/iptv/xmltv.xml",
                "docs": "/docs"
            }
        }

    # LaunchAgent-only first-run fallback (app users use native onboarding).
    # Existing installs (DB already present) are treated as setup-complete.
    try:
        from .setup.first_run_state import is_setup_done, write_setup_done

        if not is_setup_done():
            db_path = Path("streamtv.db")
            if db_path.is_file() and db_path.stat().st_size > 0:
                write_setup_done(extra={"migrated_existing_install": True})
            else:
                from fastapi.responses import RedirectResponse

                return RedirectResponse(url="/setup", status_code=302)
    except Exception:
        pass

    return templates.TemplateResponse(request, "index.html")


@app.get("/setup", response_class=HTMLResponse, operation_id="setup_first_run_page")
async def setup_first_run_page(request: Request):
    """WebUI first-run wizard (LaunchAgent / server-only fallback)."""
    if templates:
        return templates.TemplateResponse(request, "setup_first_run.html")
    return HTMLResponse("<h1>Setup</h1><p>Templates unavailable. Use /api/setup/status</p>")


@app.get("/auth/setup", response_class=HTMLResponse)
async def auth_setup_page(request: Request):
    """Explicit authentication setup page (Archive.org + YouTube)"""
    if templates:
        return templates.TemplateResponse(request, "auth_setup.html")
    else:
        return HTMLResponse("<h1>Authentication Setup</h1><p>Templates not available. Use /api/auth/archive-org and /api/auth/youtube</p>")


@app.get("/channels", response_class=HTMLResponse)
async def channels_page(request: Request):
    """Channels management page"""
    if templates:
        return templates.TemplateResponse(request, "channels.html")
    else:
        return HTMLResponse("<h1>Channels Management</h1><p>Templates not available. Use API at /api/channels</p>")


@app.get("/plex-logs", response_class=HTMLResponse, operation_id="ui_plex_logs_page")
async def ui_plex_logs_page(request: Request):
    """Plex server logs viewer page"""
    if templates:
        return templates.TemplateResponse(request, "plex_logs.html")
    else:
        return HTMLResponse("<h1>Plex Server Logs</h1><p>Templates not available. Use API at /api/plex/logs</p>")


@app.get("/test-stream", response_class=HTMLResponse)
async def test_stream_page(request: Request):
    """Test stream page"""
    if templates:
        return templates.TemplateResponse(request, "test_stream.html")
    else:
        return HTMLResponse("<h1>Test Stream</h1><p>Templates not available.</p>")


@app.get("/player", response_class=HTMLResponse)
async def player_page(request: Request):
    """IPTV player page — browser preview via mpegts.js (Tunarr-style live TS)."""
    if not templates:
        return HTMLResponse("<h1>IPTV Player</h1><p>Templates not available.</p>")
    response = templates.TemplateResponse(request, "player.html")
    # Set CSP before SecurityHeadersMiddleware setdefault so workers/CDN work for preview.
    nonce = getattr(request.state, "csp_nonce", None) or ""
    nonce_src = f"'nonce-{nonce}'" if nonce else "'none'"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; "
        "style-src 'self' 'unsafe-inline' https://cdn.jsdelivr.net https://unpkg.com; "
        "font-src 'self' data: https://fonts.googleapis.com https://fonts.gstatic.com; "
        f"script-src 'self' {nonce_src} https://cdn.jsdelivr.net https://unpkg.com; "
        "img-src 'self' data: blob: https:; "
        "media-src 'self' blob:; "
        "connect-src 'self'; "
        "worker-src 'self' blob:; "
        "frame-src 'self'; "
        "frame-ancestors 'none'; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "form-action 'self'"
    )
    return response


@app.get("/media", response_class=HTMLResponse)
async def media_page(request: Request):
    """Media library page"""
    if templates:
        return templates.TemplateResponse(request, "media.html")
    else:
        return HTMLResponse("<h1>Media Library</h1><p>Templates not available. Use API at /api/media</p>")


@app.get("/collections", response_class=HTMLResponse)
async def collections_page_retired(request: Request):
    """Collections UI retired (ErsatzTV/Tunarr parity). Sources in parked/collections-ui/."""
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/media", status_code=302)


@app.get("/playlists", response_class=HTMLResponse)
async def playlists_page(request: Request):
    """Playlists management page"""
    if templates:
        return templates.TemplateResponse(request, "playlists.html")
    else:
        return HTMLResponse("<h1>Playlists</h1><p>Templates not available. Use API at /api/playlists</p>")


@app.get("/settings", response_class=HTMLResponse)
async def settings_index_page(request: Request):
    """Settings overview hub"""
    if templates:
        from .addons import ai_ops

        ai_ops_available = (ai_ops.package_dir() / "main.py").is_file() or ai_ops.app_bundle_path().is_dir()
        return templates.TemplateResponse(request, "settings.html", {"ai_ops_available": ai_ops_available})
    return HTMLResponse("<h1>Settings</h1><p>Templates not available.</p>")


@app.get("/settings/auth", response_class=HTMLResponse)
async def settings_auth_hub_page(request: Request):
    """Source authentication hub"""
    if templates:
        return templates.TemplateResponse(request, "settings_auth.html")
    return HTMLResponse("<h1>Source Authentication</h1><p>Templates not available.</p>")


@app.get("/settings/backup", response_class=HTMLResponse)
async def settings_backup_page(request: Request):
    """Backup and restore settings page"""
    if templates:
        return templates.TemplateResponse(request, "settings_backup.html")
    return HTMLResponse(
        "<h1>Backup &amp; Restore</h1>"
        "<p>Templates not available. Use API at /api/backup/status</p>"
    )


@app.get("/settings/updates", response_class=HTMLResponse, operation_id="settings_updates_page")
async def settings_updates_page(request: Request):
    """In-app Updates (version, release notes, agree-and-apply, DMG)."""
    if templates:
        return templates.TemplateResponse(request, "settings_updates.html")
    return HTMLResponse(
        "<h1>Updates</h1><p>Templates not available. Use API at /api/updates/status</p>"
    )


@app.get("/settings/tunarr-remote", response_class=HTMLResponse, operation_id="settings_tunarr_remote_page")
async def settings_tunarr_remote_page(request: Request):
    """Tunarr Remote Streams: finite programs, item URLs, and XMLTV."""
    if templates:
        return templates.TemplateResponse(request, "settings_tunarr_remote.html")
    return HTMLResponse(
        "<h1>Tunarr Remote Streams</h1><p>Templates not available. Use API at /api/addons/tunarr-remote/channels</p>"
    )


@app.get("/settings/ai-ops", response_class=HTMLResponse, operation_id="settings_ai_ops_page")
async def settings_ai_ops_page(request: Request):
    """Optional AI Ops add-on (observe MCP + future signed app)."""
    if templates:
        return templates.TemplateResponse(request, "settings_ai_ops.html")
    return HTMLResponse(
        "<h1>AI Ops</h1><p>Templates not available. Use API at /api/addons/ai-ops/status</p>"
    )


@app.get(
    "/settings/troubleshooting",
    response_class=HTMLResponse,
    operation_id="settings_troubleshooting_page",
)
async def settings_troubleshooting_page(request: Request):
    """Troubleshooting scripts for diagnostics and playback recovery."""
    if templates:
        return templates.TemplateResponse(request, "settings_troubleshooting.html")
    return HTMLResponse(
        "<h1>Troubleshooting</h1><p>Templates not available. "
        "Use API at /api/scripts/list</p>"
    )


@app.get("/cache", response_class=HTMLResponse)
async def cache_status_page(request: Request):
    """Cache operator status page"""
    if templates:
        return templates.TemplateResponse(request, "cache.html")
    return HTMLResponse("<h1>Cache</h1><p>Templates not available. Use API at /api/cache/stats</p>")


@app.get("/settings/ffmpeg", response_class=HTMLResponse)
async def settings_ffmpeg_page(request: Request):
    """FFmpeg settings page"""
    if templates:
        return templates.TemplateResponse(request, "settings_ffmpeg.html")
    else:
        return HTMLResponse("<h1>FFmpeg Settings</h1><p>Templates not available. Use API at /api/settings/ffmpeg</p>")


@app.get("/settings/hdhr", response_class=HTMLResponse)
async def settings_hdhr_page(request: Request):
    """HDHomeRun settings page"""
    if templates:
        return templates.TemplateResponse(request, "settings_hdhr.html")
    else:
        return HTMLResponse("<h1>HDHomeRun Settings</h1><p>Templates not available. Use API at /api/settings/hdhr</p>")


@app.get("/settings/playout", response_class=HTMLResponse)
async def settings_playout_page(request: Request):
    """Playout settings page"""
    if templates:
        return templates.TemplateResponse(request, "settings_playout.html")
    else:
        return HTMLResponse("<h1>Playout Settings</h1><p>Templates not available. Use API at /api/settings/playout</p>")


@app.get("/settings/plex", response_class=HTMLResponse)
async def settings_plex_page(request: Request):
    """Plex API integration settings page"""
    if templates:
        return templates.TemplateResponse(request, "settings_plex.html")
    else:
        return HTMLResponse("<h1>Plex API Integration</h1><p>Templates not available. Use API at /api/settings/plex</p>")


@app.get("/settings/resolutions", response_class=HTMLResponse)
async def settings_resolutions_page_retired(request: Request):
    """Resolutions UI retired — remux at source resolution (see parked/resolutions/)."""
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/settings/ffmpeg", status_code=302)


@app.get("/settings/ffmpeg-profiles", response_class=HTMLResponse)
async def settings_ffmpeg_profiles_page(request: Request):
    """FFmpeg profiles (Transcoding hub)."""
    if templates:
        return templates.TemplateResponse(request, "settings_ffmpeg_profiles.html")
    else:
        return HTMLResponse("<h1>FFmpeg Profiles</h1><p>Templates not available. Use API at /api/ffmpeg-profiles</p>")


@app.get("/settings/transcoding", response_class=HTMLResponse)
async def settings_transcoding_hub(request: Request):
    """Transcoding hub: global FFmpeg + channel profiles."""
    if templates:
        return templates.TemplateResponse(request, "settings_transcoding.html")
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/settings/ffmpeg", status_code=302)


@app.get("/settings/watermarks", response_class=HTMLResponse)
async def settings_watermarks_page_retired(request: Request):
    """Watermarks UI retired (see parked/watermarks/)."""
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/settings", status_code=302)


@app.get("/import", response_class=HTMLResponse)
async def import_page(request: Request):
    """Channel import page"""
    if templates:
        return templates.TemplateResponse(request, "import.html")
    else:
        return HTMLResponse("<h1>Import Channels</h1><p>Templates not available. Use API at /api/import/channels/yaml</p>")


@app.get("/builder")
@app.get("/builder/{path:path}")
async def builder_spa(path: str = ""):
    """Channel Builder React SPA."""
    from fastapi.responses import FileResponse

    index = Path(__file__).parent.parent / "frontend" / "builder" / "dist" / "index.html"
    if index.exists():
        return FileResponse(index)
    return HTMLResponse(
        "<h1>Channel Builder</h1>"
        "<p>Frontend not built. Run: <code>cd frontend/builder && npm install && npm run build</code></p>"
        "<p>API is available at <a href='/docs#/Channel%20Builder'>/api/builder</a></p>",
        status_code=200,
    )


@app.get("/schedules", response_class=HTMLResponse)
async def schedules_page(request: Request):
    """Schedules management page"""
    if templates:
        return templates.TemplateResponse(request, "schedules.html")
    else:
        return HTMLResponse("<h1>Schedules</h1><p>Templates not available.</p>")


@app.get("/schedules/{schedule_id}/items", response_class=HTMLResponse)
async def schedule_items_page_retired(request: Request, schedule_id: int):
    """Schedule-items editor retired — YAML schedules are authority."""
    from fastapi.responses import RedirectResponse

    return RedirectResponse(url="/schedules", status_code=302)


@app.get("/playouts", response_class=HTMLResponse)
async def playouts_page(request: Request):
    """Playouts management page"""
    if templates:
        return templates.TemplateResponse(request, "playouts.html")
    else:
        return HTMLResponse("<h1>Playouts</h1><p>Templates not available.</p>")


@app.get("/logs", response_class=HTMLResponse)
async def logs_page(request: Request):
    """Streaming logs viewer page"""
    if templates:
        return templates.TemplateResponse(request, "logs.html")
    else:
        return HTMLResponse("<h1>Streaming Logs</h1><p>Templates not available. Use API at /api/logs/entries</p>")


@app.get("/health")
async def health(request: Request):
    """Simple health check endpoint - use /api/health/detailed for comprehensive check"""
    from .utils.clock import utc_now_naive
    discovery = getattr(request.app.state, "hdhr_discovery", None)
    from .streaming.loop_lag import loop_lag_monitor
    import time as _health_time

    payload = {
        "status": "healthy",
        "timestamp": utc_now_naive().isoformat(),
        "device_id": config.hdhomerun.device_id,
        "loop_paused_recent": loop_lag_monitor.paused_within(_health_time.monotonic(), 30.0),
    }
    if discovery is not None:
        payload["hdhr_discovery"] = discovery.status
    return payload


@app.get("/health-check", response_class=HTMLResponse)
async def health_check_page(request: Request):
    """Health check page"""
    if templates:
        return templates.TemplateResponse(request, "health_check.html")
    else:
        return HTMLResponse("<h1>Health Check</h1><p>Templates not available. Use API at /api/health/detailed</p>")


@app.get("/favicon.ico")
async def favicon():
    """Serve StreamTV favicon when branding assets are present."""
    path = _branding_file("favicon.ico", "favicon-32.png")
    if path is None:
        return Response(status_code=204)
    media = "image/x-icon" if path.suffix.lower() == ".ico" else "image/png"
    return FileResponse(path, media_type=media)


@app.get("/apple-touch-icon.png")
@app.get("/apple-touch-icon-precomposed.png")
async def apple_touch_icon():
    """Serve StreamTV Apple touch icon when branding assets are present."""
    path = _branding_file("apple-touch-icon.png", "StreamTV-app-icon-1024.png")
    if path is None:
        return Response(status_code=204)
    return FileResponse(path, media_type="image/png")


if __name__ == "__main__":
    import uvicorn
    import os
    from pathlib import Path as _Path

    # Refuse a second instance before binding (Errno 48 / mid-stream drops)
    _pidfile = _Path(os.getenv("STREAMTV_PIDFILE", ".streamtv.pid"))
    try:
        acquire_instance_lock(
            pidfile=_pidfile,
            host=config.server.host,
            port=config.server.port,
        )
    except InstanceLockError as exc:
        logger.error("%s", exc)
        raise SystemExit(1) from exc

    # Disable reload by default to avoid multiprocessing spawn issues on macOS
    # Set STREAMTV_RELOAD=1 environment variable to enable reload
    use_reload = os.getenv("STREAMTV_RELOAD") == "1"
    uvicorn.run(
        "streamtv.main:app",
        host=config.server.host,
        port=config.server.port,
        reload=use_reload,
        reload_excludes=["venv/*", "*.pyc", "__pycache__/*", ".git/*", "data/*", "*.db"] if use_reload else None,
        reload_dirs=["./streamtv"] if use_reload else None,  # Only watch streamtv directory
        log_config=None  # Use our custom logging configuration
    )
