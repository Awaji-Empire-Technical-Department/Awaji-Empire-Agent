# ADR-039: 配信外の #配信コメント を自動でロックする

- **ステータス**: 提案中
- **作成日**: 2026-12-12
- **作成者**: Wanyaldee
- **ブランチ**: `Wanyaldee/ban-automod`

---

## 背景 (Context)

Issue #154 の 1 番。Discord では一人の違反投稿でサーバー全体が処分され、投稿していない参加者までアカウントを制限された例が出ている（2026 年 12 月、約 2 万人規模のサーバー。出典: https://kai-you.net/article/97389 ）。違反投稿をあとから消すのではなく、そもそも投稿されない仕組みに切り替える。サーバーオーナーの了承は Issue 作成時に得ている。

`#配信コメント` には「配信外コメント禁止」のルールがあるが、これまでは人が守るだけで、仕組みでは止めていなかった。

これまで、`#配信コメント` の `@everyone` の `send_messages` は、2 か所で常に許可に固定されていた。

- `stream_comment_reset` の `CHANNEL_OVERWRITES_SPEC`（月次リセットでチャンネルを作り直すときの overwrite）
- `mass_mute` の `SEND_OK_OVERWRITE`。本番では `MUTE_ONLY_CHANNEL_NAMES=配信コメント` が設定されている。`on_guild_channel_update`、`on_guild_channel_create`、毎日の定時チェックで、`@everyone` の overwrite をこの値で丸ごと置き換える。

Issue では Self Heal（`stream_comment_reset` の `on_guild_channel_update`）がロックを外すと書いたが、実際には違った。Self Heal は Bot メンバーの overwrite しか直さないので、ロックとはぶつからない。ぶつかるのは `mass_mute` のほうで、ロックした直後に `on_guild_channel_update` で開けてしまう。

## 決定事項 (Decision)

1. `TARGET_USER_ID`（配信者）が VC に入ったら、`#配信コメント` の `@everyone` の `send_messages` を許可する。VC は区別しない。サーバーにある VC は配信用だけなので、区別してもしなくても同じになる。
2. 配信者が VC から出たら `STREAM_LOCK_DELAY_SECONDS`（既定 300 秒）待つ。それでも戻っていなければ `send_messages` を拒否する。
3. `/stream_comments action:open|close` で手動で開け閉めできる（`管理者` ロールのみ）。退室後に自動ロックを待っている最中なら、その待ちは取り消す。
4. Bot の `on_ready`（起動時・再接続時）と月次リセットの後に、ロック状態を配信者の在室に合わせる。`TARGET_USER_ID` が未設定なら合わせない。
5. `CHANNEL_OVERWRITES_SPEC` の `@everyone` は `send_messages` を既定で拒否にする。月次リセットで作り直すときに配信中なら、許可した状態で作る。
6. `mass_mute` の `SEND_OK_OVERWRITE` から `send_messages` を外す（None = 関知しない）。`PermissionService` の書き込みは、現在の overwrite に、期待値のうち None でない権限だけを重ねる形に変える。
7. ロックを切り替えたら `#bot-log` に報告する。

チャンネル説明欄の案内（YouTube・ツイキャスはそれぞれのコメント欄を使う）は、Discord の画面から手で設定する。月次リセットは `topic` を引き継ぐので、一度書けば残る。

## 理由 (Reason)

### 退室後の猶予と再確認

```python
async def _lock_after_delay(self, guild: discord.Guild) -> None:
    await asyncio.sleep(STREAM_LOCK_DELAY_SECONDS)
    if StreamCommentResetLogic.is_host_in_vc(guild, TARGET_USER_ID):
        return
    await StreamCommentResetLogic.set_comment_lock(guild, locked=True, reason="配信終了（ホスト退室）")
```

- 退室したらすぐロックするのではなく、猶予をおいてから在室を確認し直す。回線が一瞬落ちて VC から外れただけでロックすると、配信中に視聴者が書けなくなるため。
- 300 秒は VoiceKeeper の `AFK_TIMEOUT_SECONDS` の既定値と同じ。「配信者が 5 分戻らなければ配信終了」という判断をそろえた。
- 入室したときは `_cancel_lock_task()` で待ちを取り消す。取り消さないと、出てすぐ戻った場合でも 5 分後に `is_host_in_vc` を見てロックしない、という分岐に頼ることになる。それでも動くが、待ちのタスクを残す理由がない。

### 状態が変わるときだけ書き込む

```python
overwrite = channel.overwrites_for(guild.default_role)
if overwrite.send_messages is (not locked):
    return True
overwrite.send_messages = not locked
```

- `is` で比べるので、`None`（未設定で継承）は「ロック済み」にも「解除済み」にも当たらない。導入直後のチャンネル（今の overwrite が `True`、またはカテゴリから継承）も確実にロックできる。
- 同じ状態なら API を呼ばず、`#bot-log` にも報告しない。配信者が VC 間を移ったり、`on_ready` が再接続のたびに来たりしても、報告が流れ続けない。
- `overwrites_for` で今の overwrite を取り、`send_messages` だけを変える。`view_channel` や、`mass_mute` が付ける `mention_everyone=False` などは残る。
- 入室時と `/stream_comments` では `force=True` を渡し、同じ状態に見えても必ず書き込む。理由は次の流れが起きうるため（レビューでの指摘）。
  1. 猶予が切れて `_lock_after_delay` がロックを書き込んでいる最中に、配信者が入室する。
  2. 入室処理がタスクを cancel しても、Discord 側ではロックが適用されうる。
  3. このときキャッシュはまだ `send_messages=True` のままなので、「すでに開いている」と判断して何も書かない。
  4. 結果として、配信中なのにロックが残る。

  自動の退室ロックと `on_ready` には `force` を渡さない。報告が流れ続けないようにするため。

### mass_mute とぶつからないようにする

```python
SEND_OK_OVERWRITE = discord.PermissionOverwrite(
    read_messages=True,
    mention_everyone=False,
    manage_webhooks=False,
)

def merge_with_current(channel, role, expected):
    merged = discord.PermissionOverwrite.from_pair(*channel.overwrites_for(role).pair())
    merged.update(**{perm: value for perm, value in expected if value is not None})
    return merged
```

- `SEND_OK_OVERWRITE` の `send_messages` を None にするだけでは足りない。`set_permissions(role, overwrite=...)` は overwrite を丸ごと置き換えるので、None の権限は「未設定」として書き込まれ、拒否が消えてしまう。だから書き込みを「重ねる」形に変えた。
- 判定の `needs_repair` は、もともと None の権限を比べない（`if value is not None`）。書き込みも同じ考え方にそろえた。
- `from_pair(*...pair())` で写しを作る。`overwrites_for` が返した値をそのまま書き換えないため。
- MUTE_ONLY の他のチャンネル（あれば）も、`send_messages` を強制で許可しなくなる。これまで許可されていたチャンネルは overwrite が `True` のまま残るので、挙動は変わらない。
- 重ねる形にしたことで、今後 `@everyone` に付ける他の拒否（Issue #154 の 2 番の `attach_files` など）も、`mass_mute` が消さなくなる。

### 起動時の同期

```python
@commands.Cog.listener()
async def on_ready(self):
    ...
    await StreamCommentResetLogic.set_comment_lock(guild, locked=not in_vc, reason="Bot 起動時の同期")
```

- 導入直後は、今のチャンネルが開いている。デプロイした時点で閉じるには、起動時に合わせるのがいちばん簡単。
- 退室後の待ちはメモリ上のタスクなので、その最中に Bot が再起動すると消える。起動時の同期で、閉じ忘れを拾う。
- `cog_load` でなく `on_ready` にしたのは、`cog_load` はログイン前に呼ばれ、ギルドとメンバーの状態がまだ無いため。
- 手動で開けたあとに Bot が再起動すると、在室に合わせて閉じる。安全側に倒した。
- 月次リセットの後にも同じ同期（`_sync_lock`）を呼ぶ。`execute_reset(unlocked=...)` の値は削除の前に一度決まるだけなので、旧チャンネルの削除から新チャンネルの作成までの間に配信者が入室すると、入室側の解除はチャンネルが見つからず空振りし、新チャンネルはロックされたままになる。
- `TARGET_USER_ID == 0` の判定は `_sync_lock` に置く。未設定の環境で `is_host_in_vc` が常に False を返し、チャンネルが二度と開かなくなるのを防ぐ。

## 選択肢 (Alternatives Considered)

| 選択肢 | 理由 |
|--------|------|
| 配信外のコメントを自動で全部消す | 消すまでのあいだ投稿が残る。ロックなら最初から投稿されない（Issue #154）。 |
| `MUTE_ONLY_CHANNEL_NAMES` から `配信コメント` を外す | `mention_everyone`・`manage_webhooks` の拒否まで外れる。 |
| `mass_mute` で `配信コメント` だけ特別扱いする | 機能同士が名前で結びつく。重ねる形にすれば特別扱いは要らない。 |
| 特定の VC の ID だけを見る | サーバーの VC は配信用だけなので挙動は変わらない。既存の `is_host_in_vc` をそのまま使う。 |
| 新しい Cog を作る | 同じチャンネルの権限を 2 つの Cog が別々に持つことになる。`stream_comment_reset` に足した。 |

## 影響 (Consequences)

### ポジティブ

- 配信外の `#配信コメント` には、`管理者` など権限の上位者と Bot しか書けない。
- `mass_mute` が `@everyone` の、管理対象でない権限を消さなくなった。

### ネガティブ・トレードオフ

- ロックの状態は Discord の overwrite だけで持つ。DB には記録しない。手動で開けても、Bot の再起動、配信者の入退室、月次リセット（チャンネルを作り直すので overwrite も消える）で上書きされる。
- 配信者が VC を出てから最長 5 分間は書き込める。
- `@everyone` の拒否はロールの overwrite で上書きされる。`send_messages` を許可するロール overwrite が他にあれば、そのロールの人はロック中も書ける（Bot ロールは意図的に許可している）。
- 配信者が VC にいれば、配信していなくても開く（例: VC で作業しているだけ）。
- `#配信コメント` 以外の MUTE_ONLY チャンネルでは、`@everyone` の `send_messages` が拒否にされても、`mass_mute` は自動で戻さなくなった。本番の `MUTE_ONLY_CHANNEL_NAMES` が `配信コメント` だけなら影響はない（本番の値は未確認）。
- `mass_mute` の書き込み（`daily_mute_check` など）とロックの切り替えがほぼ同時に起きると、`mass_mute` がキャッシュ上の古い `send_messages` を書き戻すことがある。`mass_mute` は `send_messages` を指定しないが、重ねる元の現在値が古いため。毎日 1 回の定時チェックと退室後のロックがミリ秒単位で重なる必要があり、起きても次の入退室・`on_ready`・手動操作で直るので、対策はしない。

## 検証 (Verification)

`cd discord_bot && uv run --with pytest pytest tests -q`（exit 0）:

```
.......................................................                  [100%]
=============================== warnings summary ===============================
.venv/lib/python3.12/site-packages/discord/player.py:30
  /home/subgo/orca/workspaces/Awaji-Empire-Agent/ban-automod/discord_bot/.venv/lib/python3.12/site-packages/discord/player.py:30: DeprecationWarning: 'audioop' is deprecated and slated for removal in Python 3.13
    import audioop

-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
60 passed, 1 warning in 2.15s
```

追加したテスト:

- `TestBuildOverwritesLock`: 既定はロック、`unlocked=True` で許可
- `TestSetCommentLock`: 開→閉、継承（None）→閉、同じ状態なら書き込まない、閉→開
- `TestSetCommentLock.test_force_writes_even_if_cache_says_same_state`: `force=True` ならキャッシュ上で同じ状態でも書き込む
- `TestVoiceStateLock`: 入室で開けて（`force=True`）待ちを取り消す、退室直後はロックせず猶予後にロック、猶予中に戻ればロックしない
- `TestSyncLock`: `on_ready` で不在ならロック・在室なら解除・`TARGET_USER_ID` 未設定なら何もしない、リセット中に入室したらリセット後に解除
- `TestApplyPermission.test_apply_keeps_unspecified_permissions`: `mass_mute` の適用で `send_messages=False`・`attach_files=False` が残る

### 未検証

- 本番の Discord サーバーでの動作（入退室での開閉、`/stream_comments`、月次リセット後の状態、`mass_mute` の修復が走ってもロックが残ること）。デプロイ後に確認する。
- `/stream_comments` は `/reset_stream_comments` と同じく `default_permissions()` で全員から隠している。サーバー側のアプリ連携の設定で、`管理者` ロールに表示を許可する必要がある。

## 関連ドキュメント

- Issue: #154
- 仕様書: [`docs/features/FEATURE_STREAM_COMMENT_RESET.md`](../../features/FEATURE_STREAM_COMMENT_RESET.md)
- 関連: [`docs/features/FEATURE_MASS_MUTE.md`](../../features/FEATURE_MASS_MUTE.md)
