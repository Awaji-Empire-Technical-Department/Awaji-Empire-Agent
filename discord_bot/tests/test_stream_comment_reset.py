# tests/test_stream_comment_reset.py
# StreamCommentReset のユニットテスト
# - should_fallback_run: 毎月21日以降 True
# - check_already_reset_this_month: DB照会結果の伝播
# - Cog.cog_load: DB照会結果によるインメモリ冪等性状態の復元
import sys
import os
import asyncio
from datetime import datetime, timezone, timedelta
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, MagicMock, patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from cogs.stream_comment_reset.logic import StreamCommentResetLogic
from cogs.stream_comment_reset.cog import StreamCommentResetCog

JST = timezone(timedelta(hours=9))


class TestShouldFallbackRun(IsolatedAsyncioTestCase):
    """StreamCommentResetLogic.should_fallback_run のテスト"""

    def test_true_on_day21(self):
        now = datetime(2026, 8, 21, 6, 30, tzinfo=JST)
        self.assertTrue(StreamCommentResetLogic.should_fallback_run(now))

    def test_true_on_day_after_21(self):
        """21日を過ぎても月末までは補完実行できる（当日ミス時の翌日補完）。"""
        now = datetime(2026, 8, 25, 6, 0, tzinfo=JST)
        self.assertTrue(StreamCommentResetLogic.should_fallback_run(now))

    def test_true_regardless_of_hour(self):
        """時刻判定は tasks.loop(time=...) 側に一任し、ここでは二重ガードしない。"""
        now = datetime(2026, 8, 21, 7, 0, tzinfo=JST)
        self.assertTrue(StreamCommentResetLogic.should_fallback_run(now))

    def test_false_before_day21(self):
        now = datetime(2026, 8, 20, 6, 30, tzinfo=JST)
        self.assertFalse(StreamCommentResetLogic.should_fallback_run(now))


class TestCheckAlreadyResetThisMonth(IsolatedAsyncioTestCase):
    """StreamCommentResetLogic.check_already_reset_this_month のテスト"""

    async def test_delegates_to_service_with_year_month(self):
        now = datetime(2026, 8, 21, 6, 0, tzinfo=JST)
        with patch(
            "cogs.stream_comment_reset.logic.StreamCommentResetService.check_month_reset",
            new=AsyncMock(return_value=True),
        ) as mock_check:
            result = await StreamCommentResetLogic.check_already_reset_this_month(now)

        self.assertTrue(result)
        mock_check.assert_awaited_once_with(2026, 8)

    async def test_returns_false_when_not_reset(self):
        now = datetime(2026, 8, 21, 6, 0, tzinfo=JST)
        with patch(
            "cogs.stream_comment_reset.logic.StreamCommentResetService.check_month_reset",
            new=AsyncMock(return_value=False),
        ):
            result = await StreamCommentResetLogic.check_already_reset_this_month(now)

        self.assertFalse(result)


class TestCogLoad(IsolatedAsyncioTestCase):
    """StreamCommentResetCog.cog_load のテスト（Bot再起動直後の冪等性復元）"""

    def _make_cog(self):
        bot = MagicMock()
        bot.wait_until_ready = AsyncMock()
        cog = StreamCommentResetCog(bot=bot)
        self.addCleanup(cog.fallback_reset.cancel)
        return cog

    async def test_restores_last_reset_month_when_already_reset(self):
        cog = self._make_cog()
        with patch(
            "cogs.stream_comment_reset.cog.StreamCommentResetLogic.check_already_reset_this_month",
            new=AsyncMock(return_value=True),
        ):
            await cog.cog_load()

        self.assertEqual(cog._last_reset_month, datetime.now(JST).month)

    async def test_leaves_last_reset_month_none_when_not_reset(self):
        cog = self._make_cog()
        with patch(
            "cogs.stream_comment_reset.cog.StreamCommentResetLogic.check_already_reset_this_month",
            new=AsyncMock(return_value=False),
        ):
            await cog.cog_load()

        self.assertIsNone(cog._last_reset_month)


if __name__ == '__main__':
    import unittest
    unittest.main()


def _guild_with_channel(send_messages):
    """#配信コメント を持つ guild のモック。@everyone の send_messages を指定値にする。"""
    import discord
    guild = MagicMock()
    channel = MagicMock()
    channel.name = "配信コメント"
    channel.overwrites_for.return_value = discord.PermissionOverwrite(send_messages=send_messages)
    guild.text_channels = [channel]
    return guild, channel


class TestBuildOverwritesLock(IsolatedAsyncioTestCase):
    """build_overwrites: 既定はロック、unlocked=True で書き込み可"""

    def _everyone(self, unlocked):
        guild = MagicMock()
        guild.roles = []  # Bot ロール無し（@everyone だけ検証する）
        overwrites = StreamCommentResetLogic.build_overwrites(guild, unlocked=unlocked)
        return overwrites[guild.default_role]

    def test_locked_by_default(self):
        ow = self._everyone(unlocked=False)
        self.assertIs(ow.send_messages, False)
        self.assertIs(ow.view_channel, True)

    def test_unlocked_allows_send(self):
        self.assertIs(self._everyone(unlocked=True).send_messages, True)


class TestSetCommentLock(IsolatedAsyncioTestCase):
    """set_comment_lock: 状態が変わるときだけ書き換える"""

    async def _run(self, current, locked):
        guild, channel = _guild_with_channel(current)
        with patch(
            "cogs.stream_comment_reset.logic.StreamCommentResetService.set_everyone_overwrite",
            new=AsyncMock(return_value=True),
        ) as mock_set, patch(
            "cogs.stream_comment_reset.logic.StreamCommentResetService.send_admin_report",
            new=AsyncMock(return_value=True),
        ):
            ok = await StreamCommentResetLogic.set_comment_lock(guild, locked=locked, reason="t")
        return ok, mock_set

    async def test_locks_open_channel(self):
        ok, mock_set = await self._run(current=True, locked=True)
        self.assertTrue(ok)
        self.assertIs(mock_set.await_args.args[1].send_messages, False)

    async def test_locks_inherited_channel(self):
        """導入時の既存チャンネル（未設定=継承）もロックする。"""
        ok, mock_set = await self._run(current=None, locked=True)
        mock_set.assert_awaited_once()

    async def test_noop_when_already_in_state(self):
        ok, mock_set = await self._run(current=False, locked=True)
        self.assertTrue(ok)
        mock_set.assert_not_awaited()

    async def test_unlocks(self):
        ok, mock_set = await self._run(current=False, locked=False)
        self.assertIs(mock_set.await_args.args[1].send_messages, True)


class TestVoiceStateLock(IsolatedAsyncioTestCase):
    """ホストの VC 入退室による自動開閉"""

    HOST = 42

    async def asyncSetUp(self):
        p = patch("cogs.stream_comment_reset.cog.TARGET_USER_ID", self.HOST)
        p.start()
        self.addCleanup(p.stop)
        bot = MagicMock()
        bot.wait_until_ready = AsyncMock()
        self.cog = StreamCommentResetCog(bot=bot)
        self.addCleanup(self.cog.fallback_reset.cancel)
        self.addCleanup(self.cog._cancel_lock_task)
        self.member = MagicMock(id=self.HOST)

    def _state(self, in_vc):
        return MagicMock(channel=MagicMock() if in_vc else None)

    async def test_join_unlocks_and_cancels_pending_lock(self):
        pending = asyncio.create_task(asyncio.sleep(60))
        self.cog._lock_task = pending
        with patch(
            "cogs.stream_comment_reset.cog.StreamCommentResetLogic.set_comment_lock",
            new=AsyncMock(return_value=True),
        ) as mock_lock:
            await self.cog.on_voice_state_update(self.member, self._state(False), self._state(True))
        await asyncio.sleep(0)
        self.assertTrue(pending.cancelled())
        self.assertFalse(mock_lock.await_args.kwargs["locked"])

    async def test_leave_locks_after_delay_if_host_still_away(self):
        with patch("cogs.stream_comment_reset.cog.STREAM_LOCK_DELAY_SECONDS", 0), patch(
            "cogs.stream_comment_reset.cog.StreamCommentResetLogic.is_host_in_vc",
            return_value=False,
        ), patch(
            "cogs.stream_comment_reset.cog.StreamCommentResetLogic.set_comment_lock",
            new=AsyncMock(return_value=True),
        ) as mock_lock:
            await self.cog.on_voice_state_update(self.member, self._state(True), self._state(False))
            mock_lock.assert_not_awaited()  # 退室直後にはロックしない
            await self.cog._lock_task
        self.assertTrue(mock_lock.await_args.kwargs["locked"])

    async def test_leave_does_not_lock_if_host_returned(self):
        with patch("cogs.stream_comment_reset.cog.STREAM_LOCK_DELAY_SECONDS", 0), patch(
            "cogs.stream_comment_reset.cog.StreamCommentResetLogic.is_host_in_vc",
            return_value=True,
        ), patch(
            "cogs.stream_comment_reset.cog.StreamCommentResetLogic.set_comment_lock",
            new=AsyncMock(return_value=True),
        ) as mock_lock:
            await self.cog.on_voice_state_update(self.member, self._state(True), self._state(False))
            await self.cog._lock_task
        mock_lock.assert_not_awaited()
