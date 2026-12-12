import os
import asyncio
import secrets
import aiohttp
import httpx
from quart import Quart, render_template, request, redirect, url_for, session, current_app, websocket, abort
from dotenv import load_dotenv

# routes/* のモジュール読込時に DISCORD_TOKEN 等を参照するため、
# ブループリント import より前に .env を読み込む（ADR-023）。
load_dotenv()

from routes.survey import survey_bp
from routes.lobby import lobby_bp
from routes.tournament import tournament_bp
from routes.lounge import lounge_bp
from routes.event import event_bp
from services.lobby_service import LobbyService
from services.tournament_service import TournamentService
from services.lounge_service import LoungeService
from services.bridge_client import BridgeUnavailableError
from services.survey_service import SurveyService
from services.log_service import LogService
from telemetry import setup_telemetry

ADMIN_USER_ID = os.getenv("ADMIN_USER_ID", "")

class Config:
    # SECRET_KEY はセッションCookieの署名鍵。既知の固定値へフォールバックすると
    # Cookie偽造による管理者なりすまし（認証バイパス）が可能になるため、
    # 未設定なら起動時に停止させる（ADR-025）。
    SECRET_KEY = os.environ['SECRET_KEY']
    CLIENT_ID = os.getenv('DISCORD_CLIENT_ID')
    CLIENT_SECRET = os.getenv('DISCORD_CLIENT_SECRET')
    REDIRECT_URI = os.getenv('DISCORD_REDIRECT_URI')
    TARGET_GUILD_ID = os.getenv('DISCORD_GUILD_ID')
    CLOUDFLARE_ACCOUNT_ID = os.getenv('CLOUDFLARE_ACCOUNT_ID')
    CLOUDFLARE_API_TOKEN = os.getenv('CLOUDFLARE_API_TOKEN')

app = Quart(__name__, static_folder='static', static_url_path='/static')
app.secret_key = Config.SECRET_KEY

# トレースの送信（OTEL_EXPORTER_OTLP_ENDPOINT が無ければ何もしない。ADR-036）
setup_telemetry(app)

# Blueprintの登録
app.register_blueprint(survey_bp)
app.register_blueprint(lobby_bp)
app.register_blueprint(tournament_bp)
app.register_blueprint(lounge_bp)
app.register_blueprint(event_bp)

# --- WebSocket プロキシ (Rust Bridge → ブラウザ) ---
BRIDGE_WS_URL = "ws://127.0.0.1:7878/ws/hyouibana"

@app.websocket('/ws/hyouibana')
async def ws_proxy():
    """ブラウザのWSリクエストをRust Bridgeへ中継する。"""
    # Why: 接続元ページ（ラウンジ・大会・ロビー）はすべてログイン必須なので、
    #      WS も未ログインなら accept 前に 401 で拒否する（ADR-032）。
    if not session.get('discord_user'):
        abort(401)
    async with aiohttp.ClientSession() as sess:
        try:
            async with sess.ws_connect(BRIDGE_WS_URL) as bridge_ws:

                async def bridge_to_client():
                    async for msg in bridge_ws:
                        if msg.type == aiohttp.WSMsgType.TEXT:
                            await websocket.send(msg.data)
                        elif msg.type in (aiohttp.WSMsgType.CLOSED, aiohttp.WSMsgType.ERROR):
                            break

                async def client_to_bridge():
                    while True:
                        try:
                            data = await websocket.receive()
                            await bridge_ws.send_str(data)
                        except Exception:
                            break

                await asyncio.gather(bridge_to_client(), client_to_bridge())

        except Exception as e:
            current_app.logger.warning(f"WS proxy error: {e}")


# --- ライフサイクル ---
@app.before_serving
async def startup():
    """サーバー起動時の処理 (現在は Rust Bridge があるため何もしない)"""
    app.logger.info("Webapp starting (Bridge IPC enabled)")

@app.after_serving
async def shutdown():
    """サーバー終了時の処理"""
    app.logger.info("Webapp shutting down")

# --- コンテキストプロセッサ ---
@app.context_processor
def inject_static_versions():
    """静的ファイルのmtimeをキャッシュバスターとして返す。"""
    def _mtime(rel_path):
        try:
            return int(os.path.getmtime(os.path.join(app.static_folder, rel_path)))
        except Exception:
            return 1
    return dict(
        css_ver=_mtime('style.css'),
        js_ver=_mtime('js/lounge.js'),
    )

# --- 認証ルート (Auth) ---
@app.route('/login')
async def login():
    scope = "identify email guilds"
    # Why: OAuth2 の state で、自分が開始していない認可フローの callback を拒否する
    #      （ログインCSRF対策, ADR-032）。
    state = secrets.token_urlsafe(32)
    session['oauth_state'] = state
    discord_auth_url = (
        f"https://discord.com/api/oauth2/authorize?client_id={Config.CLIENT_ID}"
        f"&redirect_uri={Config.REDIRECT_URI}&response_type=code&scope={scope}"
        f"&state={state}"
    )
    return await render_template('login.html', auth_url=discord_auth_url)

@app.route('/callback')
async def callback():
    expected_state = session.pop('oauth_state', None)
    state = request.args.get('state', '')
    # bytes で比較: str の compare_digest は非ASCII入力で TypeError (→500) になるため
    if not expected_state or not secrets.compare_digest(state.encode(), expected_state.encode()):
        return "Error: Invalid OAuth state. Please log in again.", 400

    code = request.args.get('code')
    if not code:
        return "Error: No code provided.", 400

    token_url = 'https://discord.com/api/oauth2/token'
    payload = {
        'client_id': Config.CLIENT_ID,
        'client_secret': Config.CLIENT_SECRET,
        'grant_type': 'authorization_code',
        'code': code,
        'redirect_uri': Config.REDIRECT_URI
    }
    headers = {'Content-Type': 'application/x-www-form-urlencoded'}

    # タイムアウト設定付きのクライアントを使用
    async with httpx.AsyncClient(timeout=20.0) as client:
        try:
            # 1. アクセストークン取得 (非同期)
            r = await client.post(token_url, data=payload, headers=headers)
            
            if r.status_code != 200:
                return f"Auth Failed: {r.text}", 400
            
            token_data = r.json()
            access_token = token_data.get("access_token")
            auth_header = {'Authorization': f'Bearer {access_token}'}

            # 2. ギルドチェック (必要な場合のみ)
            # Why: フォーム回答フロー (/form/<id>) は集計用途のため、ギルド未加入でも
            #      回答可能とする。オフ会参加者は概ねギルド加入済みだが、最悪のケース
            #      （未加入者の回答）を取りこぼさないための救済措置。
            #      回答以外の管理系画面は従来通りギルド加入を必須とする。
            next_url = session.get('next_url', '') or ''
            is_form_answer = '/form/' in next_url
            # 加入状態を判定してセッションに保持する。
            # Why: フォーム回答フローはギルド未加入でもログインを許可する（ADR-024）が、
            #      その結果ダッシュボード(index)へ素通りできてしまう不具合があった。
            #      未加入フラグをセッションに残し、回答フロー以外の画面（ダッシュボード等）
            #      では従来通りアクセスを拒否することで根本対処する。
            is_guild_member = True
            if Config.TARGET_GUILD_ID:
                r_guilds = await client.get('https://discord.com/api/users/@me/guilds', headers=auth_header)
                if r_guilds.status_code == 200:
                    guilds = r_guilds.json()
                    # ID比較は文字列同士で行う
                    guild_ids = [str(g['id']) for g in guilds]
                    is_guild_member = str(Config.TARGET_GUILD_ID) in guild_ids
                    if not is_guild_member and not is_form_answer:
                        return await render_template('access_denied.html'), 403
                else:
                    return f"Failed to fetch guilds: {r_guilds.status_code}", 500
            session['is_guild_member'] = is_guild_member

            # 3. ユーザー情報取得
            r_user = await client.get('https://discord.com/api/users/@me', headers=auth_header)
            if r_user.status_code != 200:
                return f"Failed to fetch user data: {r_user.status_code}", 500
                
            user_data = r_user.json()

            # セッション保存 (Quartでは代入で自動処理されるが、念のためデータ構造を確定)
            session['discord_user'] = {
                'id': user_data['id'],
                'name': user_data['username'],
                'avatar_url': f"https://cdn.discordapp.com/avatars/{user_data['id']}/{user_data['avatar']}.png"
            }
            
            # --- Cloudflare WARP IP Sync ---
            user_email = user_data.get('email')
            display_name = user_data.get('global_name') or user_data.get('username')
            virtual_ip = None
            
            if user_email and Config.CLOUDFLARE_ACCOUNT_ID and Config.CLOUDFLARE_API_TOKEN:
                cf_url = f"https://api.cloudflare.com/client/v4/accounts/{Config.CLOUDFLARE_ACCOUNT_ID}/devices?per_page=100"
                cf_headers = {
                    "Authorization": f"Bearer {Config.CLOUDFLARE_API_TOKEN}",
                    "Content-Type": "application/json"
                }
                try:
                    r_cf = await client.get(cf_url, headers=cf_headers, timeout=10.0)
                    if r_cf.status_code == 200:
                        cf_data = r_cf.json()
                        if cf_data.get("success"):
                            devices = cf_data.get("result", [])
                            for device in devices:
                                if device.get("user", {}).get("email") == user_email:
                                    last_seen_str = device.get("last_seen")
                                    if last_seen_str:
                                        from datetime import datetime, timezone
                                        try:
                                            last_seen_str = last_seen_str.replace("Z", "+00:00")
                                            last_seen = datetime.fromisoformat(last_seen_str)
                                            now = datetime.now(timezone.utc)
                                            # 10分(600秒)以内の通信があればアクティブとみなす
                                            if (now - last_seen).total_seconds() <= 600:
                                                virtual_ip = device.get("ip")
                                        except Exception as e:
                                            current_app.logger.warning(f"Error parsing last_seen: {e}")
                                            virtual_ip = device.get("ip") # fallback
                                    else:
                                        virtual_ip = device.get("ip")
                                    break
                except Exception as e:
                    current_app.logger.error(f"Failed to fetch CF devices: {e}")

            # Rust Bridge へユーザー情報を同期
            discord_id = int(user_data['id'])
            try:
                await LobbyService.sync_user(
                    discord_id=discord_id,
                    email=user_email or "",
                    username=display_name,
                    virtual_ip=virtual_ip
                )
            except BridgeUnavailableError:
                current_app.logger.warning("Failed to sync user: Bridge unavailable")
            except Exception as e:
                current_app.logger.error(f"Failed to sync user: {e}")
            
            # リダイレクト
            next_url = session.pop('next_url', None)
            if next_url:
                return redirect(next_url)
            return redirect(url_for('index'))

        except httpx.TimeoutException:
            return "Discord API request timed out.", 504
        except Exception as e:
            current_app.logger.error(f"Callback Error: {e}")
            return f"Internal Error: {e}", 500

@app.route('/logout')
async def logout():
    session.clear()
    return redirect(url_for('login'))

# --- ダッシュボード (Index) ---
@app.route('/')
async def index():
    user = session.get('discord_user')
    if not user:
        return redirect(url_for('login'))

    # ギルド未加入者はフォーム回答のみ許可されており、ダッシュボードへは入れない（ADR-024）。
    if Config.TARGET_GUILD_ID and not session.get('is_guild_member', True):
        return await render_template('access_denied.html'), 403

    try:
        # SurveyService 経由で取得 (Rust Bridge を利用)
        # 自分が作成したフォーム + スタッフとして共有されたフォームをまとめて表示する。
        surveys = await SurveyService.get_surveys_by_owner(None, user['id'])
        shared_surveys = await SurveyService.get_shared_surveys(user['id'])
        surveys = list(surveys) + list(shared_surveys)
        
        # LogService 経由で取得 (Rust Bridge を利用)
        logs = await LogService.get_recent_logs(None, limit=30)
        
        lobbies = await LobbyService.get_active_rooms()
        games = await TournamentService.list_game_titles()
        lounge_sessions = await LoungeService.list_active_sessions()
        lounge_player = await LoungeService.get_player(int(user['id']))

        is_admin = bool(ADMIN_USER_ID) and str(user.get("id")) == str(ADMIN_USER_ID)
        return await render_template('dashboard.html', user=user, surveys=surveys, logs=logs, lobbies=lobbies, games=games, lounge_sessions=lounge_sessions, lounge_player=lounge_player, is_admin=is_admin)
        
    except BridgeUnavailableError:
        current_app.logger.warning("Bridge unavailable on index: rendering maintenance page")
        return await render_template('maintenance.html'), 503
    except Exception as e:
        current_app.logger.error(f"Error in Index Dashboard: {e}")
        return f"System Error: {e}", 500

if __name__ == '__main__':
    # 本番は nginx (127.0.0.1:80) 経由でのみ受ける。Docker ではポート公開のため WEBAPP_HOST=0.0.0.0 を渡す
    app.run(host=os.getenv('WEBAPP_HOST', '127.0.0.1'), port=5000)