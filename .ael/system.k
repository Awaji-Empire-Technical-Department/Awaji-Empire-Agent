import ael
import ael.impl
import ael.ref

# ---------------------------------------------------------------------------
# Containers (docs/ARCHITECTURE.md §2): two Python processes (bot.py, webapp.py)
# and the Rust database_bridge, talking over HTTP on localhost:7878.
# ---------------------------------------------------------------------------

ael.Component("database_bridge") {
    title = "Database bridge"
    statement = "Rust Axum service on 127.0.0.1:7878 that is the only process holding a MariaDB connection."
}

ael.Component("bridge_api") {
    parent = ref.component("database_bridge")
    title = "Bridge HTTP API"
    statement = "Axum router, HTTP handlers and the lobby WebSocket that translate JSON requests into repository calls."
    implements = [ref.interface("bridge_http_api")]
    uses = [ael.Use(ref.component("bridge_db")) { purpose = "Handlers call repositories and models for every read and write." }]
}

ael.Component("bridge_db") {
    parent = ref.component("database_bridge")
    title = "Bridge repositories"
    statement = "sqlx repositories, row models and the connection pool; the place where SQL is built and executed."
    forbids = [
        ael.Forbid(ref.component("bridge_api")) { reason = "Repositories build and run SQL only; HTTP request handling stays in handlers (ARCHITECTURE.md §3 layer table)." }
        ael.Forbid(ref.component("bridge_runtime")) { reason = "Repositories must not depend on process startup or telemetry setup." }
    ]
}

ael.Component("bridge_runtime") {
    parent = ref.component("database_bridge")
    title = "Bridge runtime"
    statement = "Process entrypoint: loads env, creates the pool, runs migrations, starts the server and OpenTelemetry."
    uses = [
        ael.Use(ref.component("bridge_api")) { purpose = "Builds the router served on 127.0.0.1:7878." }
        ael.Use(ref.component("bridge_db")) { purpose = "Creates the pool, health-checks it and runs migrations before serving." }
    ]
}

ael.Component("discord_bot") {
    title = "Python application"
    statement = "discord.py bot process and Quart web dashboard sharing one Python package."
}

ael.Component("bot_process") {
    parent = ref.component("discord_bot")
    title = "Discord bot process"
    statement = "bot.py and its cogs: gateway event handlers, scheduled tasks and slash commands."
    uses = [
        ael.Use(ref.component("services")) { purpose = "Bridge access, permission repair, Discord notifications and channel writes." }
        ael.Use(ref.component("common")) { purpose = "Time-window and survey helpers." }
    ]
    forbids = [ael.Forbid(ref.component("py_db_driver")) { reason = "Python never connects to MariaDB directly; all DB access goes through the bridge (ARCHITECTURE.md §3, ADR-003)." }]
    preserves = [ref.invariant("off_stream_comment_lock"), ref.invariant("overwrite_merge_keeps_unmanaged")]
}

ael.Component("webapp") {
    parent = ref.component("discord_bot")
    title = "Web dashboard"
    statement = "Quart app, Discord OAuth login, route blueprints, templates and browser JS."
    uses = [
        ael.Use(ref.component("services")) { purpose = "Every route reaches the bridge through a service." }
        ael.Use(ref.component("common")) { purpose = "Calendar links, ICS and survey question parsing." }
        ael.Use(ref.component("app_telemetry")) { purpose = "OpenTelemetry setup at startup." }
    ]
    consumes = [ref.interface("bridge_http_api")]
    forbids = [ael.Forbid(ref.component("py_db_driver")) { reason = "Python never connects to MariaDB directly; all DB access goes through the bridge (ARCHITECTURE.md §3, ADR-003)." }]
    preserves = [ref.invariant("oauth_state_single_use"), ref.invariant("ws_requires_login")]
}

ael.Component("services") {
    parent = ref.component("discord_bot")
    title = "Python services"
    statement = "Business logic shared by the bot and the dashboard, plus the HTTP client to the bridge."
    consumes = [ref.interface("bridge_http_api")]
    forbids = [
        ael.Forbid(ref.component("webapp")) { reason = "Services sit below routes (Route -> Service -> BridgeClient, ARCHITECTURE.md §3) and are shared with the bot." }
        ael.Forbid(ref.component("bot_process")) { reason = "Services are shared by both processes and must not import cogs or bot.py." }
        ael.Forbid(ref.component("py_db_driver")) { reason = "Python never connects to MariaDB directly; all DB access goes through the bridge (ARCHITECTURE.md §3, ADR-003)." }
    ]
    preserves = [ref.invariant("bridge_failure_split"), ref.invariant("overwrite_merge_keeps_unmanaged")]
}

ael.Component("common") {
    parent = ref.component("discord_bot")
    title = "Common utilities"
    statement = "Pure helper functions: calendar links, ICS, survey question parsing, time windows."
    forbids = [
        ael.Forbid(ref.component("services")) { reason = "common/ is pure-function utilities (ARCHITECTURE.md §3 layer table)." }
        ael.Forbid(ref.component("webapp")) { reason = "common/ is pure-function utilities (ARCHITECTURE.md §3 layer table)." }
        ael.Forbid(ref.component("bot_process")) { reason = "common/ is pure-function utilities (ARCHITECTURE.md §3 layer table)." }
        ael.Forbid(ref.component("py_db_driver")) { reason = "common/ is pure-function utilities with no I/O." }
    ]
}

ael.Component("app_telemetry") {
    parent = ref.component("discord_bot")
    title = "Python telemetry"
    statement = "OpenTelemetry setup shared by bot.py and webapp.py."
}

impl.Bind(ref.component("bridge_api")) {
    owns = [
        impl.glob("database_bridge/src/api/**")
        impl.glob("database_bridge/src/bot/**")
        impl.glob("database_bridge/src/lobby/**")
        impl.glob("database_bridge/src/webapp/**")
    ]
}

impl.Bind(ref.component("bridge_db")) {
    owns = [impl.glob("database_bridge/src/db/**")]
}

impl.Bind(ref.component("bridge_runtime")) {
    owns = [
        impl.glob("database_bridge/src/main.rs")
        impl.glob("database_bridge/src/lib.rs")
        impl.glob("database_bridge/src/telemetry.rs")
    ]
}

impl.Bind(ref.component("bot_process")) {
    owns = [impl.glob("discord_bot/bot.py"), impl.glob("discord_bot/cogs/**")]
}

impl.Bind(ref.component("webapp")) {
    owns = [
        impl.glob("discord_bot/webapp.py")
        impl.glob("discord_bot/routes/**")
        impl.glob("discord_bot/static/**")
    ]
}

impl.Bind(ref.component("services")) {
    owns = [impl.glob("discord_bot/services/**")]
}

impl.Bind(ref.component("common")) {
    owns = [impl.glob("discord_bot/common/**")]
}

impl.Bind(ref.component("app_telemetry")) {
    owns = [impl.glob("discord_bot/telemetry.py")]
}

# ---------------------------------------------------------------------------
# Python <-> Rust boundary (ADR-002, ADR-003, docs/ARCHITECTURE.md §3)
# ---------------------------------------------------------------------------

ael.Component("py_db_driver") {
    external = True
    title = "Python MariaDB driver"
    statement = "Any Python package that opens a MariaDB connection directly."
}

impl.Bind(ref.component("py_db_driver")) {
    packages = ["mysql", "mysql.connector", "aiomysql", "pymysql", "MySQLdb", "asyncmy"]
}

ael.Interface("bridge_http_api") {
    mechanism = "api"
    title = "Bridge HTTP API"
    statement = "JSON over HTTP and the /ws/hyouibana WebSocket on 127.0.0.1:7878; every Python DB read and write goes through it."
    compatibility = "Unversioned. Python callers and Rust handlers change in the same PR; there is no compatibility window between them."
    delivery = "Synchronous request/response; the Python client gives up after a 10 s timeout and does not retry."
    preserves = [ref.invariant("bridge_failure_split")]
}

ael.Decision("http_ipc_bridge") {
    title = "HTTP loopback IPC to a Rust bridge"
    statement = "Python delegates all DB work to the separate Rust database_bridge process over loopback HTTP."
    rationale = "asyncio (discord.py) and tokio (sqlx) run in separate processes, so neither runtime can block or deadlock the other, and Python only needs httpx (ADR-003)."
    governs = [ref.interface("bridge_http_api"), ref.component("database_bridge"), ref.component("services")]
    rejected_alternatives = {
        pyo3_ffi = "Same process, but resolving the asyncio/tokio runtime clash is complex (ADR-003 candidate A)."
        grpc = "Protobuf definition and code generation cost is excessive for single-host communication (ADR-003 candidate C)."
    }
}

ael.Constraint("bridge_loopback_only") {
    category = "security"
    title = "Bridge listens on loopback only"
    statement = "database_bridge binds 127.0.0.1:7878 and has no authentication of its own; its only protection is that nothing outside the host can reach it."
    description = "Exposing the port (0.0.0.0 bind, tunnel, published Docker port) would give unauthenticated read/write access to the whole database. The webapp's /ws/hyouibana proxy does the login check before relaying (ADR-032)."
    scope = [ref.component("bridge_runtime"), ref.interface("bridge_http_api")]
}

ael.Constraint("migrations_append_only") {
    category = "compatibility"
    title = "Applied migrations are never edited"
    statement = "A file in database_bridge/migrations/ that has been applied is never changed; schema changes go in a new numbered file."
    rationale = "sqlx records each migration's checksum in _sqlx_migrations; an edited file makes startup fail and the bridge exits (docs/ARCHITECTURE.md §7.3)."
    scope = [ref.component("bridge_runtime"), ref.component("bridge_db")]
}

ael.Invariant("bridge_failure_split") {
    category = "consistency"
    title = "Bridge down vs. API error"
    statement = "BridgeClient.request raises BridgeUnavailableError only on an httpx.RequestError (connect error, timeout, read error and the like); an HTTP 4xx/5xx returns None, 204 returns True, other 2xx return the JSON body, and any other exception (such as a non-JSON body) is logged and returns None."
    rationale = "Routes catch BridgeUnavailableError to show the maintenance page; raising it for an ordinary API error would take the dashboard down for one bad request."
    scope = [ref.component("services")]
}

ael.Operation(ref.component("services"), "bridge_request") {
    interface = ref.interface("bridge_http_api")
    title = "Bridge request"
    statement = "Sends one HTTP request to the bridge and maps the outcome to dict, True, None or BridgeUnavailableError."
    effects = ["io"]
    errors = {
        BridgeUnavailableError = "Bridge unreachable or timed out (10 s). Callers in routes must catch it and render the maintenance page."
    }
    post = ["Never raises for an HTTP error status; returns None after logging it."]
    preserves = [ref.invariant("bridge_failure_split")]
}

ael.Operation(ref.component("bridge_runtime"), "startup") {
    title = "Bridge startup"
    statement = "Creates the pool, runs a health check, applies pending migrations, then serves the router on 127.0.0.1:7878."
    effects = ["io"]
    post = ["The server accepts requests only after every migration has been applied."]
    errors = {
        exit_1 = "Pool creation, the health check or a migration fails; the process exits with status 1 and systemd restarts it."
    }
}

# ---------------------------------------------------------------------------
# #配信コメント off-stream lock and mass_mute (ADR-011, ADR-014, ADR-039)
# ---------------------------------------------------------------------------

ael.Config(ref.component("bot_process"), "stream_lock_delay_seconds") {
    set_at = "boot"
    default = "300"
    title = "Stream lock delay"
    statement = "STREAM_LOCK_DELAY_SECONDS: seconds to wait after the streamer leaves VC before locking #配信コメント."
}

ael.Config(ref.component("bot_process"), "target_user_id") {
    set_at = "boot"
    title = "Streamer user ID"
    statement = "TARGET_USER_ID: the streamer whose VC presence opens and closes #配信コメント. When unset, the lock is never synced."
}

ael.Invariant("off_stream_comment_lock") {
    category = "safety"
    title = "#配信コメント is locked off stream"
    statement = "While TARGET_USER_ID is set, @everyone send_messages on #配信コメント is allowed while the streamer is in a VC and denied once they have been out of VC for STREAM_LOCK_DELAY_SECONDS; a return before the delay cancels the pending lock."
    rationale = "One violating post can get the whole server and its members restricted by Discord; posts must be impossible off stream rather than deleted afterwards (ADR-039, Issue #154)."
    description = "Holds through bot restarts and the monthly reset because the cog calls _sync_lock from on_ready and after every successful monthly reset. Roles with their own send_messages allow (the bot role, admins) can still write."
    scope = [ref.component("bot_process")]
}

ael.Invariant("overwrite_merge_keeps_unmanaged") {
    category = "safety"
    title = "Permission repair only touches managed permissions"
    statement = "PermissionService writes a channel overwrite as the current overwrite with only the non-None fields of the expected overwrite applied, so permissions a feature does not manage (send_messages on #配信コメント) survive mass_mute repairs."
    rationale = "set_permissions(overwrite=...) replaces the whole overwrite; before ADR-039 mass_mute reopened the channel right after the lock closed it."
    scope = [ref.component("services"), ref.component("bot_process")]
}

ael.Operation(ref.component("bot_process"), "set_comment_lock") {
    title = "Set comment lock"
    statement = "Sets @everyone send_messages on #配信コメント to deny (locked) or allow (unlocked) and reports the change to #bot-log."
    calls = [ref.component("services").operation("set_everyone_overwrite")]
    effects = ["io"]
    pre = ["force=True whenever the guild cache may be stale (streamer join, manual /stream_comments)."]
    post = ["Returns True only when the channel is in the requested state; a no-op if it already is and force is False."]
    errors = {
        channel_missing = "Returns False and logs a warning; nothing is written."
        write_failed = "Returns False and posts a failure report to #bot-log."
    }
    preserves = [ref.invariant("off_stream_comment_lock")]
}

ael.Operation(ref.component("bot_process"), "on_streamer_voice_change") {
    title = "Streamer joins or leaves VC"
    statement = "On streamer join: cancel any pending lock and unlock. On leave: schedule a lock after STREAM_LOCK_DELAY_SECONDS that re-checks presence before locking."
    calls = [ref.component("bot_process").operation("set_comment_lock")]
    preserves = [ref.invariant("off_stream_comment_lock")]
}

ael.Operation(ref.component("bot_process"), "sync_lock") {
    title = "Sync lock to presence"
    statement = "On on_ready and after the monthly reset, locks or unlocks #配信コメント to match whether the streamer is in VC; skipped when TARGET_USER_ID is unset."
    calls = [ref.component("bot_process").operation("set_comment_lock")]
    preserves = [ref.invariant("off_stream_comment_lock")]
}

ael.Operation(ref.component("services"), "set_everyone_overwrite") {
    title = "Write @everyone overwrite"
    statement = "Writes the @everyone overwrite of one channel for the comment lock."
    effects = ["io"]
    post = ["Returns False instead of raising when Discord refuses the write."]
}

ael.Operation(ref.component("services"), "apply_permission") {
    title = "Apply permission overwrite"
    statement = "Repairs one channel's role overwrite for mass_mute by merging the expected non-None permissions onto the current overwrite."
    effects = ["io"]
    post = ["Permissions left None in the expected overwrite keep their current value."]
    errors = {
        Forbidden = "Returned as a failed PermissionResult, not raised."
    }
    preserves = [ref.invariant("overwrite_merge_keeps_unmanaged")]
}

ael.Decision("lock_lives_in_stream_comment_reset") {
    title = "Lock lives in stream_comment_reset; mass_mute stays generic"
    statement = "The off-stream lock is part of the stream_comment_reset cog, and mass_mute leaves send_messages unset on MUTE_ONLY channels (READ_ONLY channels still deny it) and merges instead of replacing."
    rationale = "One cog owns #配信コメント's permissions; merging removes the conflict without naming the channel inside mass_mute (ADR-039)."
    governs = [ref.invariant("off_stream_comment_lock"), ref.invariant("overwrite_merge_keeps_unmanaged")]
    rejected_alternatives = {
        delete_off_stream_posts = "Posts stay visible until deleted; a lock prevents them from being posted at all."
        drop_from_mute_only_list = "Removing 配信コメント from MUTE_ONLY_CHANNEL_NAMES also drops the mention_everyone and manage_webhooks denies."
        special_case_in_mass_mute = "Couples two features by channel name; merging makes the special case unnecessary."
        new_cog = "Two cogs would each own the same channel's permissions."
    }
}

# ---------------------------------------------------------------------------
# Web dashboard auth (ADR-026, ADR-027, ADR-032)
# ---------------------------------------------------------------------------

ael.Invariant("oauth_state_single_use") {
    category = "security"
    title = "OAuth state is checked and single use"
    statement = "/callback accepts a Discord OAuth code only if the state query matches the one /login stored in the session, compared in constant time, and pops it so it cannot be replayed."
    scope = [ref.component("webapp")]
}

ael.Invariant("ws_requires_login") {
    category = "security"
    title = "WebSocket proxy requires login"
    statement = "/ws/hyouibana rejects a connection with 401 before relaying to the bridge unless the session holds discord_user."
    rationale = "The bridge has no auth (bridge_loopback_only); the webapp proxy is the only gate in front of its WebSocket."
    scope = [ref.component("webapp")]
}

ael.Operation(ref.component("webapp"), "oauth_callback") {
    title = "OAuth callback"
    statement = "Validates state, exchanges the code with Discord and stores the user in the session."
    effects = ["io"]
    errors = {
        invalid_state = "HTTP 400; the session state is consumed either way."
    }
    preserves = [ref.invariant("oauth_state_single_use")]
}

ael.Operation(ref.component("webapp"), "ws_proxy") {
    interface = ref.interface("bridge_http_api")
    title = "WebSocket proxy"
    statement = "Relays a logged-in browser WebSocket to ws://127.0.0.1:7878/ws/hyouibana."
    effects = ["io"]
    preserves = [ref.invariant("ws_requires_login")]
}

# ---------------------------------------------------------------------------
# Bindings for the risky paths
# ---------------------------------------------------------------------------

impl.Bind(ref.component("bridge_api")) {
    code = [impl.symbol("create_router")]
}

impl.Bind(ref.component("bridge_db")) {
    code = [impl.symbol("create_pool")]
}

impl.Bind(ref.component("bridge_runtime").operation("startup")) {
    code = [impl.symbol("main", file="database_bridge/src/main.rs")]
}

impl.Bind(ref.component("services").operation("bridge_request")) {
    code = [impl.symbol("BridgeClient::request"), impl.symbol("BridgeUnavailableError")]
}

impl.Bind(ref.invariant("bridge_failure_split")) {
    verified_by = [
        impl.symbol("TestBridgeClientUnavailable::test_connect_error_raises_bridge_unavailable")
        impl.symbol("TestBridgeClientUnavailable::test_timeout_raises_bridge_unavailable")
        impl.symbol("TestBridgeClientAPIError::test_500_returns_none_not_unavailable")
        impl.symbol("TestBridgeClientAPIError::test_204_returns_true")
    ]
}

impl.Bind(ref.component("bot_process").config("stream_lock_delay_seconds")) {
    code = [impl.symbol("STREAM_LOCK_DELAY_SECONDS")]
}

impl.Bind(ref.component("bot_process").config("target_user_id")) {
    code = [impl.symbol("TARGET_USER_ID")]
}

impl.Bind(ref.component("bot_process").operation("set_comment_lock")) {
    code = [impl.symbol("StreamCommentResetLogic::set_comment_lock"), impl.symbol("CHANNEL_OVERWRITES_SPEC")]
}

impl.Bind(ref.component("bot_process").operation("on_streamer_voice_change")) {
    code = [
        impl.symbol("StreamCommentResetCog::on_voice_state_update")
        impl.symbol("StreamCommentResetCog::_lock_after_delay")
        impl.symbol("StreamCommentResetCog::_cancel_lock_task")
    ]
}

impl.Bind(ref.component("bot_process").operation("sync_lock")) {
    code = [impl.symbol("StreamCommentResetCog::_sync_lock")]
}

impl.Bind(ref.invariant("off_stream_comment_lock")) {
    verified_by = [
        impl.symbol("TestBuildOverwritesLock::test_locked_by_default")
        impl.symbol("TestSetCommentLock::test_locks_inherited_channel")
        impl.symbol("TestVoiceStateLock::test_join_unlocks_and_cancels_pending_lock")
        impl.symbol("TestVoiceStateLock::test_leave_locks_after_delay_if_host_still_away")
        impl.symbol("TestVoiceStateLock::test_leave_does_not_lock_if_host_returned")
        impl.symbol("TestSyncLock::test_resyncs_after_reset")
    ]
}

impl.Bind(ref.component("services").operation("set_everyone_overwrite")) {
    code = [impl.symbol("StreamCommentResetService::set_everyone_overwrite")]
}

impl.Bind(ref.component("services").operation("apply_permission")) {
    code = [impl.symbol("PermissionService::apply_permission"), impl.symbol("PermissionService::merge_with_current")]
}

impl.Bind(ref.invariant("overwrite_merge_keeps_unmanaged")) {
    verified_by = [
        impl.symbol("TestApplyPermission::test_apply_keeps_unspecified_permissions")
        impl.symbol("TestNeedsRepair::test_no_repair_when_none_fields_ignored")
    ]
}

impl.Bind(ref.component("webapp").operation("oauth_callback")) {
    code = [impl.symbol("callback"), impl.symbol("login")]
}

impl.Bind(ref.component("webapp").operation("ws_proxy")) {
    code = [impl.symbol("ws_proxy")]
}

impl.Bind(ref.invariant("oauth_state_single_use")) {
    verified_by = [
        impl.symbol("test_callback_rejects_missing_or_wrong_state")
        impl.symbol("test_callback_rejects_when_login_was_not_started")
        impl.symbol("test_callback_state_is_single_use")
    ]
}

impl.Bind(ref.invariant("ws_requires_login")) {
    verified_by = [impl.symbol("test_ws_rejects_unauthenticated_connection")]
}
