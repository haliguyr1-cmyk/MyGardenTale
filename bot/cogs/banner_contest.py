"""
cogs/banner_contest.py - Queens Discord Banner Competition

A guild-wide banner design contest tied to a specific announcement thread
(e.g. "Banner picture submissions" under #queens-announcements).

Flow:
  1. Admin runs !bannercontest setup #thread          -> binds contest + posts the
     submission announcement with a "Click Here to Submit" button.
  2. Admin runs !bannercontest open                   -> opens the submission phase.
     Deadlines default to "next Friday 11:59 PM UTC" (submissions close) and
     "the following Sunday 12:00 PM UTC" (voting closes) but can be overridden.
  3. Members click the button -> bot DMs them instructions to submit via
     !bannersubmit (DM only, image attached).
  4. Admin runs !bannercontest review at any time      -> posts every pending
     submission (with Approve/Reject instructions) so mod team can screen for
     clean/appropriate content BEFORE voting opens.
  5. When the submission deadline passes (checked automatically every 5 min,
     or forced early with !bannercontest close_submissions), the bot posts every
     APPROVED banner into the thread with a Vote button and flips to voting phase.
     Submitter identity is hidden during voting — posts show "Submission #N" only.
  6. When the voting deadline passes (automatic, or forced with
     !bannercontest finish_voting), the bot tallies votes, reveals who made each
     banner, locks the vote buttons, and announces the winner.

Commands (admin - requires Manage Server):
  !bannercontest setup <#thread>          - bind contest to a thread + post submit button
  !bannercontest open [fri_dt] [sun_dt]   - open submissions (optional explicit deadlines)
  !bannercontest review                   - list all PENDING submissions for moderation
  !bannercontest approve <id>             - approve a submission for voting
  !bannercontest reject <id> [reason]     - reject a submission (won't go to voting)
  !bannercontest addlate <@member>        - add a banner that was never processed correctly
                                             (any phase, skips review, bypasses submitfor)
  !bannercontest close_submissions        - force-close submissions early & start voting
  !bannercontest finish_voting            - force-end voting early & announce winner
  !bannercontest resume_voting [hours]    - reopen voting (even after it finished) to post
                                             late-approved banners; default reopen window 24h
  !bannercontest post_approved            - manually post all approved-but-unposted banners
                                             right now (opens voting if needed, no phase fuss)
  !bannercontest status                   - show phase, deadlines, submission counts
  !bannercontest results                  - show current vote tally
  !bannercontest reset                    - wipe everything and start fresh

Commands (players):
  !bannersubmit  <attach image>  - DM this to the bot to submit your banner design
"""

import os
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

import discord
from discord.ext import commands, tasks
import aiosqlite

logger = logging.getLogger("gardentales.banner_contest")

# ─────────────────────────────────────────────
#  Contest-specific settings
# ─────────────────────────────────────────────

STORAGE_DIR = "data/banner_submissions"
MAX_FILE_MB = 10
ALLOWED_EXT = (".png", ".jpg", ".jpeg")

BANNER_SIZE_TEXT = (
    "🖼️ **Recommended banner specs**\n"
    "• Recommended: **1920×1080px** (sharpest on large screens)\n"
    "• Minimum accepted: **960×540px**\n"
    "• Aspect ratio: **16:9**\n"
    "• Format: PNG or JPG, under **10MB**\n"
    "• Keep important art centered vertically — Discord crops the top/bottom "
    "of the banner on smaller windows, and your important content should live "
    "in the middle ~⅓ of the image.\n"
    "• No text needed — the server name is overlaid near the top."
)

# Default deadlines, matching the original announcement:
#   Submissions close Friday 11:59 PM UTC
#   Voting closes the following Sunday 12:00 PM UTC
SUBMISSION_DEADLINE_WEEKDAY = 4   # Friday (Mon=0)
SUBMISSION_DEADLINE_HOUR = 23
SUBMISSION_DEADLINE_MINUTE = 59
VOTING_DEADLINE_WEEKDAY = 6       # Sunday
VOTING_DEADLINE_HOUR = 12
VOTING_DEADLINE_MINUTE = 0

# ─────────────────────────────────────────────
#  DB schema (self-contained, no models.py)
# ─────────────────────────────────────────────

CREATE_CONTESTS = """
CREATE TABLE IF NOT EXISTS banner_contests (
    guild_id            INTEGER PRIMARY KEY,
    thread_id           INTEGER NOT NULL,
    announce_message_id INTEGER,
    phase               TEXT NOT NULL DEFAULT 'idle',
    submission_deadline TEXT,
    voting_deadline     TEXT,
    winner_submission_id INTEGER,
    created_at          TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

CREATE_SUBMISSIONS = """
CREATE TABLE IF NOT EXISTS banner_submissions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    guild_id        INTEGER NOT NULL,
    user_id         INTEGER NOT NULL,
    display_name    TEXT,
    file_path       TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'pending',  -- pending / approved / rejected
    reject_reason   TEXT,
    vote_message_id INTEGER,
    submitted_at    TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(guild_id, user_id)
);
"""

CREATE_VOTES = """
CREATE TABLE IF NOT EXISTS banner_votes (
    guild_id      INTEGER NOT NULL,
    voter_id      INTEGER NOT NULL,
    submission_id INTEGER NOT NULL,
    voted_at      TEXT NOT NULL DEFAULT (datetime('now')),
    PRIMARY KEY (guild_id, voter_id)
);
"""


async def _db(bot) -> aiosqlite.Connection:
    return bot.db.connection


def _next_weekday_utc(weekday: int, hour: int, minute: int, after: datetime) -> datetime:
    """Next occurrence of `weekday` (Mon=0..Sun=6) at hour:minute UTC, strictly after `after`."""
    days_ahead = weekday - after.weekday()
    if days_ahead < 0 or (days_ahead == 0 and (after.hour, after.minute, after.second) >= (hour, minute, 0)):
        days_ahead += 7
    return (after + timedelta(days=days_ahead)).replace(
        hour=hour, minute=minute, second=0, microsecond=0
    )


def _parse_override(dt_str: Optional[str]) -> Optional[datetime]:
    """Parse an admin-supplied override like '2026-07-24 23:59' as UTC."""
    if not dt_str:
        return None
    dt = datetime.strptime(dt_str, "%Y-%m-%d %H:%M")
    return dt.replace(tzinfo=timezone.utc)


def _ts(dt_iso: str) -> int:
    """ISO string -> unix timestamp for Discord's <t:...> formatting."""
    return int(datetime.fromisoformat(dt_iso).timestamp())


# ─────────────────────────────────────────────
#  Persistent button views
# ─────────────────────────────────────────────

class SubmitButtonView(discord.ui.View):
    """Posted once in the announcement thread. Never expires (timeout=None)."""

    def __init__(self, cog: "BannerContest"):
        super().__init__(timeout=None)
        self.cog = cog

    @discord.ui.button(
        label="📤 Click Here to Submit Your Banner",
        style=discord.ButtonStyle.success,
        custom_id="banner_contest_submit_btn",
    )
    async def submit_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.handle_submit_click(interaction)


class VoteButtonView(discord.ui.View):
    """One instance per submission, posted during the voting phase."""

    def __init__(self, cog: "BannerContest", submission_id: int):
        super().__init__(timeout=None)
        self.cog = cog
        self.submission_id = submission_id
        self.vote_button.custom_id = f"banner_vote_{submission_id}"

    @discord.ui.button(label="🗳️ Vote for this Banner", style=discord.ButtonStyle.primary)
    async def vote_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self.cog.handle_vote_click(interaction, self.submission_id)


# ─────────────────────────────────────────────
#  Cog
# ─────────────────────────────────────────────

class BannerContest(commands.Cog, name="Banner Contest"):
    """Queens Discord Banner Competition."""

    def __init__(self, bot):
        self.bot = bot
        self.checker.start()

    def cog_unload(self):
        self.checker.cancel()

    async def cog_load(self):
        conn = await _db(self.bot)
        await conn.executescript(CREATE_CONTESTS + CREATE_SUBMISSIONS + CREATE_VOTES)
        await conn.commit()
        os.makedirs(STORAGE_DIR, exist_ok=True)
        logger.info("Banner contest tables ensured.")

        # Re-register persistent views so buttons keep working across restarts
        self.bot.add_view(SubmitButtonView(self))
        conn = await _db(self.bot)
        async with conn.execute(
            "SELECT id, vote_message_id FROM banner_submissions WHERE vote_message_id IS NOT NULL"
        ) as cur:
            rows = await cur.fetchall()
        for sub_id, msg_id in rows:
            self.bot.add_view(VoteButtonView(self, sub_id), message_id=msg_id)
        logger.info(f"Re-registered {len(rows)} vote button view(s).")

    # ── DB helpers ─────────────────────────────

    async def _get_contest(self, guild_id: int) -> Optional[dict]:
        conn = await _db(self.bot)
        async with conn.execute(
            """SELECT guild_id, thread_id, announce_message_id, phase,
                      submission_deadline, voting_deadline, winner_submission_id
               FROM banner_contests WHERE guild_id = ?""",
            (guild_id,),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        keys = ["guild_id", "thread_id", "announce_message_id", "phase",
                "submission_deadline", "voting_deadline", "winner_submission_id"]
        return dict(zip(keys, row))

    async def _upsert_contest(self, guild_id: int, **fields):
        contest = await self._get_contest(guild_id)
        conn = await _db(self.bot)
        if not contest:
            cols = ", ".join(["guild_id"] + list(fields.keys()))
            placeholders = ", ".join(["?"] * (len(fields) + 1))
            await conn.execute(
                f"INSERT INTO banner_contests ({cols}) VALUES ({placeholders})",
                (guild_id, *fields.values()),
            )
        else:
            set_clause = ", ".join(f"{k}=?" for k in fields)
            await conn.execute(
                f"UPDATE banner_contests SET {set_clause} WHERE guild_id=?",
                (*fields.values(), guild_id),
            )
        await conn.commit()

    async def _get_submission(self, sub_id: int) -> Optional[dict]:
        conn = await _db(self.bot)
        async with conn.execute(
            """SELECT id, guild_id, user_id, display_name, file_path, status,
                      reject_reason, vote_message_id
               FROM banner_submissions WHERE id = ?""",
            (sub_id,),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        keys = ["id", "guild_id", "user_id", "display_name", "file_path", "status",
                "reject_reason", "vote_message_id"]
        return dict(zip(keys, row))

    async def _get_user_submission(self, guild_id: int, user_id: int) -> Optional[dict]:
        conn = await _db(self.bot)
        async with conn.execute(
            """SELECT id, guild_id, user_id, display_name, file_path, status,
                      reject_reason, vote_message_id
               FROM banner_submissions WHERE guild_id=? AND user_id=?""",
            (guild_id, user_id),
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return None
        keys = ["id", "guild_id", "user_id", "display_name", "file_path", "status",
                "reject_reason", "vote_message_id"]
        return dict(zip(keys, row))

    async def _get_submissions(self, guild_id: int, status: Optional[str] = None) -> list[dict]:
        conn = await _db(self.bot)
        query = """SELECT id, guild_id, user_id, display_name, file_path, status,
                          reject_reason, vote_message_id
                   FROM banner_submissions WHERE guild_id=?"""
        params = [guild_id]
        if status:
            query += " AND status=?"
            params.append(status)
        query += " ORDER BY id"
        async with conn.execute(query, params) as cur:
            rows = await cur.fetchall()
        keys = ["id", "guild_id", "user_id", "display_name", "file_path", "status",
                 "reject_reason", "vote_message_id"]
        return [dict(zip(keys, r)) for r in rows]

    async def _vote_counts(self, guild_id: int) -> dict[int, int]:
        conn = await _db(self.bot)
        async with conn.execute(
            "SELECT submission_id, COUNT(*) FROM banner_votes WHERE guild_id=? GROUP BY submission_id",
            (guild_id,),
        ) as cur:
            rows = await cur.fetchall()
        return {sub_id: count for sub_id, count in rows}

    async def _reset_contest(self, guild_id: int):
        conn = await _db(self.bot)
        await conn.execute("DELETE FROM banner_votes WHERE guild_id=?", (guild_id,))
        await conn.execute("DELETE FROM banner_submissions WHERE guild_id=?", (guild_id,))
        await conn.execute("DELETE FROM banner_contests WHERE guild_id=?", (guild_id,))
        await conn.commit()

    # ─────────────────────────────────────────
    #  ADMIN commands  (!bannercontest ...)
    # ─────────────────────────────────────────

    @commands.group(name="bannercontest", invoke_without_command=True)
    @commands.has_permissions(manage_guild=True)
    async def bannercontest(self, ctx: commands.Context):
        await ctx.send(
            "🎏 **Banner Contest** — admin commands:\n"
            "`!bannercontest setup #thread` — bind contest to a thread & post submit button\n"
            "`!bannercontest open [YYYY-MM-DD HH:MM] [YYYY-MM-DD HH:MM]` — open submissions "
            "(optional explicit UTC deadlines: submission close, voting close)\n"
            "`!bannercontest review` — list pending submissions for moderation\n"
            "`!bannercontest approve <id>` / `!bannercontest reject <id> [reason]`\n"
            "`!bannercontest submitfor @member` — submit a banner on someone's behalf "
            "(attach the image to this message)\n"
            "`!bannercontest addlate @member` — add a banner that was never processed correctly, "
            "in ANY phase, no review needed (attach the image)\n"
            "`!bannercontest close_submissions` — force-close early & start voting\n"
            "`!bannercontest finish_voting` — force-end voting early & announce winner\n"
            "`!bannercontest resume_voting [hours]` — reopen voting (even after it finished) "
            "to post late-approved banners; default reopen window 24h\n"
            "`!bannercontest post_approved` — manually post all approved-but-unposted banners "
            "right now (opens voting if needed)\n"
            "`!bannercontest status` / `!bannercontest results` / `!bannercontest reset`"
        )

    @bannercontest.command(name="setup")
    @commands.has_permissions(manage_guild=True)
    async def bc_setup(self, ctx: commands.Context, thread: discord.Thread):
        """Bind the contest to a thread and post the submission announcement."""
        embed = discord.Embed(
            title="🎨 Queens Discord Banner Competition!",
            description=(
                "Every Queens member may submit **one** banner design for our new "
                "server banner (unlocked at Boost Level 2!).\n\n"
                f"{BANNER_SIZE_TEXT}\n\n"
                "Click the button below and I'll DM you exactly how to submit. "
                "Please keep it clean, respectful, and non-offensive — submissions "
                "are reviewed by the mod team before voting opens."
            ),
            color=0x667eea,
        )
        embed.set_footer(text="Submissions close Friday 11:59 PM UTC · Voting ends Sunday 12:00 PM UTC")
        msg = await thread.send(embed=embed, view=SubmitButtonView(self))

        await self._upsert_contest(
            ctx.guild.id,
            thread_id=thread.id,
            announce_message_id=msg.id,
            phase="idle",
        )
        await ctx.send(f"✅ Banner contest bound to {thread.mention}. Run `!bannercontest open` when ready!")

    @bannercontest.command(name="open")
    @commands.has_permissions(manage_guild=True)
    async def bc_open(self, ctx: commands.Context, submission_close: Optional[str] = None,
                       voting_close: Optional[str] = None):
        """Open the submission phase. Optional overrides: 'YYYY-MM-DD HH:MM' (UTC) for each deadline."""
        contest = await self._get_contest(ctx.guild.id)
        if not contest:
            return await ctx.send("❌ No contest set up yet. Run `!bannercontest setup #thread` first.")
        if contest["phase"] not in ("idle",):
            return await ctx.send("⚠️ A contest is already running. Use `!bannercontest reset` to start over.")

        now = datetime.now(timezone.utc)
        sub_deadline = _parse_override(submission_close) or _next_weekday_utc(
            SUBMISSION_DEADLINE_WEEKDAY, SUBMISSION_DEADLINE_HOUR, SUBMISSION_DEADLINE_MINUTE, now
        )
        vote_deadline = _parse_override(voting_close) or _next_weekday_utc(
            VOTING_DEADLINE_WEEKDAY, VOTING_DEADLINE_HOUR, VOTING_DEADLINE_MINUTE, sub_deadline
        )

        await self._upsert_contest(
            ctx.guild.id,
            phase="submission",
            submission_deadline=sub_deadline.isoformat(),
            voting_deadline=vote_deadline.isoformat(),
        )

        thread = ctx.guild.get_thread(contest["thread_id"]) or self.bot.get_channel(contest["thread_id"])
        sub_ts = int(sub_deadline.timestamp())
        vote_ts = int(vote_deadline.timestamp())
        await ctx.send(
            f"✅ Submissions are now **open** in {thread.mention if thread else contest['thread_id']}!\n"
            f"📅 Submissions close: <t:{sub_ts}:F> (<t:{sub_ts}:R>)\n"
            f"🗳️ Voting closes: <t:{vote_ts}:F> (<t:{vote_ts}:R>)"
        )

    @bannercontest.command(name="review")
    @commands.has_permissions(manage_guild=True)
    async def bc_review(self, ctx: commands.Context):
        """List all pending submissions so the mod team can screen them."""
        pending = await self._get_submissions(ctx.guild.id, status="pending")
        if not pending:
            return await ctx.send("✅ No pending submissions — everything's been reviewed!")

        await ctx.send(f"🔎 **{len(pending)} pending submission(s)** — review below:")
        for sub in pending:
            embed = discord.Embed(
                title=f"Submission #{sub['id']} — {sub['display_name']}",
                description=(
                    f"Submitted by <@{sub['user_id']}>\n\n"
                    f"Approve: `!bannercontest approve {sub['id']}`\n"
                    f"Reject: `!bannercontest reject {sub['id']} <reason>`"
                ),
                color=0xf39c12,
            )
            file = discord.File(sub["file_path"], filename=os.path.basename(sub["file_path"]))
            embed.set_image(url=f"attachment://{os.path.basename(sub['file_path'])}")
            await ctx.send(embed=embed, file=file)

    @bannercontest.command(name="approve")
    @commands.has_permissions(manage_guild=True)
    async def bc_approve(self, ctx: commands.Context, submission_id: int):
        """Approve a submission — it will be eligible for the voting round.

        If voting has ALREADY started (e.g. the submission deadline passed
        and the auto-transition already fired before you got to review
        everything), this also posts the banner into the voting thread
        immediately with its own vote button, so late approvals aren't
        silently left out of the round.
        """
        sub = await self._get_submission(submission_id)
        if not sub or sub["guild_id"] != ctx.guild.id:
            return await ctx.send("❌ Submission not found.")
        conn = await _db(self.bot)
        await conn.execute("UPDATE banner_submissions SET status='approved' WHERE id=?", (submission_id,))
        await conn.commit()

        contest = await self._get_contest(ctx.guild.id)
        if contest and contest["phase"] == "voting" and not sub["vote_message_id"]:
            thread = ctx.guild.get_thread(contest["thread_id"]) or self.bot.get_channel(contest["thread_id"])
            if thread:
                sub = await self._get_submission(submission_id)  # re-fetch with status='approved'
                await self._post_submission_for_voting(thread, sub)
                await ctx.send(
                    f"✅ Submission #{submission_id} approved and posted into the **already-open** "
                    f"voting round in {thread.mention}."
                )
                return
            else:
                await ctx.send(
                    f"✅ Submission #{submission_id} approved, but I couldn't find the voting thread "
                    f"to post it into — please check it manually."
                )
                return

        await ctx.send(f"✅ Submission #{submission_id} approved for voting.")

    @bannercontest.command(name="reject")
    @commands.has_permissions(manage_guild=True)
    async def bc_reject(self, ctx: commands.Context, submission_id: int, *, reason: str = "Not appropriate for voting."):
        """Reject a submission — it will NOT go to voting."""
        sub = await self._get_submission(submission_id)
        if not sub or sub["guild_id"] != ctx.guild.id:
            return await ctx.send("❌ Submission not found.")
        conn = await _db(self.bot)
        await conn.execute(
            "UPDATE banner_submissions SET status='rejected', reject_reason=? WHERE id=?",
            (reason, submission_id),
        )
        await conn.commit()
        await ctx.send(f"🚫 Submission #{submission_id} rejected ({reason}).")

        member = ctx.guild.get_member(sub["user_id"])
        if member:
            try:
                await member.send(
                    f"Hey {member.display_name}, your banner submission for the Queens contest "
                    f"wasn't approved for voting. Reason: {reason}\n"
                    f"Feel free to submit a new one with `!bannersubmit` before submissions close!"
                )
            except discord.Forbidden:
                pass

    @bannercontest.command(name="submitfor")
    @commands.has_permissions(manage_guild=True)
    async def bc_submitfor(self, ctx: commands.Context, member: discord.Member):
        """Submit a banner on someone else's behalf. Attach the image to this message."""
        success = await self._intake_submission(ctx, ctx.guild, member, allow_confirm=True)
        if not success:
            return
        await ctx.send(
            f"✅ Submitted a banner on behalf of **{member.display_name}** (#{(await self._get_user_submission(ctx.guild.id, member.id))['id']}) "
            f"— it'll go through the normal moderation review before voting."
        )
        try:
            await member.send(
                f"🎨 An admin submitted a banner design on your behalf for the Queens banner contest! "
                f"It'll be reviewed by the mod team before voting opens. If you'd like to replace it "
                f"yourself, DM me `!bannersubmit` with a new image before the deadline."
            )
        except discord.Forbidden:
            pass

    @bannercontest.command(name="addlate")
    @commands.has_permissions(manage_guild=True)
    async def bc_addlate(self, ctx: commands.Context, member: discord.Member):
        """
        Add a banner on someone's behalf that never got processed correctly
        (e.g. `submitfor` was tried while submissions were already closed).
        Attach the image to this message.

        Unlike `submitfor`, this ignores the submission phase/deadline
        entirely, marks the banner as already-approved (no pending review
        step), and — if voting is currently open — posts it straight into
        the thread with a vote button.
        """
        success = await self._intake_submission(
            ctx, ctx.guild, member,
            allow_confirm=True,
            require_submission_phase=False,
            initial_status="approved",
        )
        if not success:
            return

        sub = await self._get_user_submission(ctx.guild.id, member.id)
        contest = await self._get_contest(ctx.guild.id)

        if contest and contest["phase"] == "voting":
            thread = ctx.guild.get_thread(contest["thread_id"]) or self.bot.get_channel(contest["thread_id"])
            if thread:
                await self._post_submission_for_voting(thread, sub)
                await ctx.send(
                    f"✅ Added **{member.display_name}**'s banner (#{sub['id']}) and posted it "
                    f"into the open voting round in {thread.mention}."
                )
                return
            await ctx.send(
                f"✅ Added **{member.display_name}**'s banner (#{sub['id']}) as approved, but I "
                f"couldn't find the voting thread to post it — check it manually."
            )
            return

        await ctx.send(
            f"✅ Added **{member.display_name}**'s banner (#{sub['id']}) as approved. Contest phase "
            f"is currently `{contest['phase'] if contest else 'unknown'}` — run "
            f"`!bannercontest resume_voting` when you're ready to open/reopen voting and it'll be "
            f"posted then."
        )

    @bannercontest.command(name="close_submissions")
    @commands.has_permissions(manage_guild=True)
    async def bc_close_submissions(self, ctx: commands.Context):
        """Force-close submissions early and post approved banners for voting."""
        contest = await self._get_contest(ctx.guild.id)
        if not contest or contest["phase"] != "submission":
            return await ctx.send("❌ Submissions aren't currently open.")
        await self._start_voting(ctx.guild)
        await ctx.send("🔒 Submissions closed early — voting has started!")

    @bannercontest.command(name="finish_voting")
    @commands.has_permissions(manage_guild=True)
    async def bc_finish_voting(self, ctx: commands.Context):
        """Force-end voting early and announce the winner."""
        contest = await self._get_contest(ctx.guild.id)
        if not contest or contest["phase"] != "voting":
            return await ctx.send("❌ Voting isn't currently open.")
        await self._finish_voting(ctx.guild)
        await ctx.send("🏁 Voting closed early — winner announced!")

    @bannercontest.command(name="resume_voting")
    @commands.has_permissions(manage_guild=True)
    async def bc_resume_voting(self, ctx: commands.Context, hours: Optional[int] = 24):
        """
        Reopen voting after it already finished (or already started) so that
        newly-approved banners can be posted and voted on.

        Use this when submissions/voting closed before you finished
        reviewing everything: approve the late submissions first with
        `!bannercontest approve <id>`, THEN run this to post them and
        (re)open the voting window.

        Usage: !bannercontest resume_voting [hours=24]
          hours - how many hours from now the (re)opened voting window
                  should stay open for. Ignored if voting is already open
                  and its existing deadline hasn't passed.
        """
        contest = await self._get_contest(ctx.guild.id)
        if not contest:
            return await ctx.send("❌ No contest configured.")
        if contest["phase"] not in ("voting", "done"):
            return await ctx.send(
                f"❌ This only works from `voting` or `done` phase (current phase: `{contest['phase']}`)."
            )

        thread = ctx.guild.get_thread(contest["thread_id"]) or self.bot.get_channel(contest["thread_id"])
        if not thread:
            return await ctx.send("❌ Couldn't find the contest thread.")

        approved = await self._get_submissions(ctx.guild.id, status="approved")
        unposted = [s for s in approved if not s["vote_message_id"]]

        new_deadline = datetime.now(timezone.utc) + timedelta(hours=hours)
        fields = {"phase": "voting", "voting_deadline": new_deadline.isoformat()}
        if contest["phase"] == "done":
            fields["winner_submission_id"] = None
        await self._upsert_contest(ctx.guild.id, **fields)

        if unposted:
            await thread.send(
                f"🗳️ **Voting is (re)opened!** {len(unposted)} newly-approved banner(s) below — "
                f"voting now closes <t:{int(new_deadline.timestamp())}:F> "
                f"(<t:{int(new_deadline.timestamp())}:R>)."
            )
            for sub in unposted:
                await self._post_submission_for_voting(thread, sub)
        else:
            await thread.send(
                f"🗳️ **Voting is (re)opened** — closes <t:{int(new_deadline.timestamp())}:F> "
                f"(<t:{int(new_deadline.timestamp())}:R>). No new banners to add right now."
            )

    @bannercontest.command(name="post_approved", aliases=["postapproved"])
    @commands.has_permissions(manage_guild=True)
    async def bc_post_approved(self, ctx: commands.Context):
        """
        Manually post every APPROVED submission that isn't already posted
        into the voting thread, right now — no waiting on deadlines.

        Unlike `resume_voting`, this doesn't touch the current phase or the
        voting deadline. If the contest is still in `submission` phase or
        the voting deadline hasn't been set/opened, it opens voting now
        with a default 24h window; if voting is already running it just
        adds the new banners into the existing round.
        """
        contest = await self._get_contest(ctx.guild.id)
        if not contest:
            return await ctx.send("❌ No contest configured.")

        thread = ctx.guild.get_thread(contest["thread_id"]) or self.bot.get_channel(contest["thread_id"])
        if not thread:
            return await ctx.send("❌ Couldn't find the contest thread.")

        approved = await self._get_submissions(ctx.guild.id, status="approved")
        unposted = [s for s in approved if not s["vote_message_id"]]

        if not unposted:
            return await ctx.send("ℹ️ No approved submissions are waiting to be posted — everything's already up.")

        now = datetime.now(timezone.utc)
        needs_open = (
            contest["phase"] != "voting"
            or not contest["voting_deadline"]
            or datetime.fromisoformat(contest["voting_deadline"]) <= now
        )
        if needs_open:
            new_deadline = now + timedelta(hours=24)
            await self._upsert_contest(ctx.guild.id, phase="voting", voting_deadline=new_deadline.isoformat())
            await thread.send(
                f"🗳️ **Voting is open!** Posting {len(unposted)} approved banner(s) below — "
                f"voting closes <t:{int(new_deadline.timestamp())}:F> (<t:{int(new_deadline.timestamp())}:R>)."
            )
        else:
            await thread.send(f"🗳️ Posting {len(unposted)} newly-approved banner(s) for voting:")

        for sub in unposted:
            await self._post_submission_for_voting(thread, sub)

        await ctx.send(f"✅ Posted {len(unposted)} approved submission(s) into {thread.mention} for voting.")

    @bannercontest.command(name="status")
    @commands.has_permissions(manage_guild=True)
    async def bc_status(self, ctx: commands.Context):
        contest = await self._get_contest(ctx.guild.id)
        if not contest:
            return await ctx.send("ℹ️ No contest configured. Run `!bannercontest setup #thread` to begin.")

        phase_labels = {
            "idle": "🔵 Idle (not started)",
            "submission": "📥 Accepting Submissions",
            "voting": "🗳️ Voting Open",
            "done": "🏆 Contest Complete",
        }
        submissions = await self._get_submissions(ctx.guild.id)
        pending = sum(1 for s in submissions if s["status"] == "pending")
        approved = sum(1 for s in submissions if s["status"] == "approved")
        rejected = sum(1 for s in submissions if s["status"] == "rejected")

        embed = discord.Embed(title="📊 Banner Contest Status", color=0x3498db)
        embed.add_field(name="Phase", value=phase_labels.get(contest["phase"], contest["phase"]), inline=True)
        embed.add_field(name="Thread", value=f"<#{contest['thread_id']}>", inline=True)
        embed.add_field(name="Submissions", value=f"⏳{pending} ✅{approved} 🚫{rejected}", inline=True)
        if contest["submission_deadline"]:
            embed.add_field(name="Submissions close", value=f"<t:{_ts(contest['submission_deadline'])}:F>", inline=False)
        if contest["voting_deadline"]:
            embed.add_field(name="Voting closes", value=f"<t:{_ts(contest['voting_deadline'])}:F>", inline=False)
        await ctx.send(embed=embed)

    @bannercontest.command(name="results")
    @commands.has_permissions(manage_guild=True)
    async def bc_results(self, ctx: commands.Context):
        """Show current vote tally."""
        approved = await self._get_submissions(ctx.guild.id, status="approved")
        if not approved:
            return await ctx.send("ℹ️ No approved submissions yet.")
        contest = await self._get_contest(ctx.guild.id)
        reveal = bool(contest and contest["phase"] == "done")
        counts = await self._vote_counts(ctx.guild.id)
        ranked = sorted(approved, key=lambda s: counts.get(s["id"], 0), reverse=True)

        if reveal:
            lines = [f"**#{s['id']}** {s['display_name']} — {counts.get(s['id'], 0)} vote(s)" for s in ranked]
        else:
            lines = [f"**Submission #{s['id']}** — {counts.get(s['id'], 0)} vote(s)" for s in ranked]
            lines.append("\n*Submitter names are hidden until voting closes.*")
        embed = discord.Embed(title="🗳️ Current Vote Tally", description="\n".join(lines), color=0x2ecc71)
        await ctx.send(embed=embed)

    @bannercontest.command(name="reset")
    @commands.has_permissions(manage_guild=True)
    async def bc_reset(self, ctx: commands.Context):
        await self._reset_contest(ctx.guild.id)
        await ctx.send("🗑️ Banner contest data wiped. Run `!bannercontest setup #thread` to start a new round.")

    # ─────────────────────────────────────────
    #  Button handlers
    # ─────────────────────────────────────────

    async def handle_submit_click(self, interaction: discord.Interaction):
        guild = interaction.guild
        contest = await self._get_contest(guild.id) if guild else None
        if not contest or contest["phase"] != "submission":
            return await interaction.response.send_message(
                "❌ Submissions aren't open right now.", ephemeral=True
            )

        prefix = self.bot.config.PREFIX if hasattr(self.bot, "config") else "!"
        sub_ts = _ts(contest["submission_deadline"])
        try:
            await interaction.user.send(
                f"🎨 **How to submit your Queens banner design:**\n\n"
                f"1️⃣ DM me `{prefix}bannersubmit` with your image **attached** (right here in this DM).\n"
                f"2️⃣ You can submit **one** banner — replying again before the deadline lets you replace it.\n"
                f"3️⃣ The mod team reviews all submissions for appropriateness before voting opens.\n\n"
                f"{BANNER_SIZE_TEXT}\n\n"
                f"⏰ Submissions close <t:{sub_ts}:F> (<t:{sub_ts}:R>)."
            )
            await interaction.response.send_message(
                "📬 Sent you a DM with submission instructions!", ephemeral=True
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "⚠️ I couldn't DM you — please enable DMs from server members and try again.",
                ephemeral=True,
            )

    async def handle_vote_click(self, interaction: discord.Interaction, submission_id: int):
        guild = interaction.guild
        contest = await self._get_contest(guild.id) if guild else None
        if not contest or contest["phase"] != "voting":
            return await interaction.response.send_message("❌ Voting isn't open right now.", ephemeral=True)

        sub = await self._get_submission(submission_id)
        if not sub or sub["status"] != "approved":
            return await interaction.response.send_message("❌ This submission isn't eligible.", ephemeral=True)

        conn = await _db(self.bot)
        await conn.execute(
            """INSERT INTO banner_votes (guild_id, voter_id, submission_id) VALUES (?, ?, ?)
               ON CONFLICT(guild_id, voter_id) DO UPDATE SET submission_id=excluded.submission_id,
                                                              voted_at=datetime('now')""",
            (guild.id, interaction.user.id, submission_id),
        )
        await conn.commit()
        await interaction.response.send_message(
            f"✅ Your vote for **Submission #{submission_id}** has been recorded! "
            f"You can change it any time before voting closes.",
            ephemeral=True,
        )
        await self._refresh_vote_labels(guild)

    async def _refresh_vote_labels(self, guild: discord.Guild):
        """Update the vote-count shown on every posted submission message."""
        contest = await self._get_contest(guild.id)
        counts = await self._vote_counts(guild.id)
        approved = await self._get_submissions(guild.id, status="approved")
        thread = guild.get_thread(contest["thread_id"]) or self.bot.get_channel(contest["thread_id"])
        if not thread:
            return
        for sub in approved:
            if not sub["vote_message_id"]:
                continue
            try:
                msg = await thread.fetch_message(sub["vote_message_id"])
            except (discord.NotFound, discord.Forbidden):
                continue
            view = VoteButtonView(self, sub["id"])
            view.vote_button.label = f"🗳️ Vote ({counts.get(sub['id'], 0)})"
            await msg.edit(view=view)

    # ─────────────────────────────────────────
    #  Shared submission intake (used by both !bannersubmit and admin submitfor)
    # ─────────────────────────────────────────

    async def _intake_submission(self, ctx: commands.Context, guild: discord.Guild,
                                  member: discord.abc.User, *, allow_confirm: bool = True,
                                  require_submission_phase: bool = True,
                                  initial_status: str = "pending") -> bool:
        """
        Validate the attachment on ctx.message, download it, and store it as
        `member`'s submission in `guild`. Sends its own error messages to ctx.
        Returns True on success, False otherwise.

        require_submission_phase=False / initial_status='approved' is used by
        the `addlate` admin command to slot in a banner that was never
        properly submitted, even after the submission window has closed —
        skipping the phase/deadline checks and the normal pending-review step
        since an admin is adding it directly.
        """
        contest = await self._get_contest(guild.id)
        if require_submission_phase:
            if not contest or contest["phase"] != "submission":
                await ctx.send("❌ Submissions aren't open for that server right now.")
                return False

            deadline = datetime.fromisoformat(contest["submission_deadline"])
            if datetime.now(timezone.utc) >= deadline:
                await ctx.send("⌛ Sorry, the submission deadline has passed!")
                return False
        else:
            if not contest:
                await ctx.send("❌ No contest is configured for that server.")
                return False

        image_attachments = [
            a for a in ctx.message.attachments
            if a.content_type and a.content_type.startswith("image/")
        ]
        if not image_attachments:
            await ctx.send("📎 Please attach the banner image to this message!")
            return False

        attachment = image_attachments[0]
        if attachment.size > MAX_FILE_MB * 1024 * 1024:
            await ctx.send(f"⚠️ That file is too large — please keep it under {MAX_FILE_MB}MB.")
            return False
        ext = os.path.splitext(attachment.filename)[1].lower()
        if ext not in ALLOWED_EXT:
            await ctx.send("⚠️ Please submit a PNG or JPG image.")
            return False

        existing = await self._get_user_submission(guild.id, member.id)
        if existing and allow_confirm:
            await ctx.send(
                f"✋ **{member.display_name}** already has a submission! Reply `yes` to replace it "
                f"with this new one, or `no` to keep the original."
            )

            def check(m):
                return (m.author.id == ctx.author.id and m.channel.id == ctx.channel.id
                        and m.content.strip().lower() in ("yes", "y", "no", "n"))

            try:
                reply = await self.bot.wait_for("message", check=check, timeout=60)
            except Exception:
                await ctx.send("⌛ No response received — the original submission is unchanged.")
                return False
            if reply.content.strip().lower() in ("no", "n"):
                await ctx.send("👍 Keeping the original submission unchanged.")
                return False

        # ── Download & store the image ──
        guild_dir = os.path.join(STORAGE_DIR, str(guild.id))
        os.makedirs(guild_dir, exist_ok=True)
        file_path = os.path.join(guild_dir, f"{member.id}{ext}")
        await attachment.save(file_path)

        conn = await _db(self.bot)
        await conn.execute(
            """INSERT INTO banner_submissions (guild_id, user_id, display_name, file_path, status)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT(guild_id, user_id) DO UPDATE SET
                   file_path=excluded.file_path, status=excluded.status,
                   reject_reason=NULL, submitted_at=datetime('now')""",
            (guild.id, member.id, member.display_name, file_path, initial_status),
        )
        await conn.commit()
        return True

    # ─────────────────────────────────────────
    #  PLAYER commands
    # ─────────────────────────────────────────

    @commands.command(name="bannersubmit")
    async def bannersubmit(self, ctx: commands.Context):
        """DM this to the bot with your banner image attached to submit it."""
        if ctx.guild is not None:
            try:
                await ctx.message.delete()
            except (discord.Forbidden, discord.NotFound):
                pass
            return await ctx.author.send(
                "🔒 Please **DM me** this command with your image attached, instead of "
                "posting it in the server channel!"
            )

        # Find the guild with an open submission phase this user belongs to.
        conn = await _db(self.bot)
        async with conn.execute(
            "SELECT guild_id FROM banner_contests WHERE phase='submission'"
        ) as cur:
            open_contests = await cur.fetchall()

        target_guild = None
        for (guild_id,) in open_contests:
            g = self.bot.get_guild(guild_id)
            if g and g.get_member(ctx.author.id):
                target_guild = g
                break

        if not target_guild:
            return await ctx.send("❌ There's no open banner contest for you to submit to right now.")

        success = await self._intake_submission(ctx, target_guild, ctx.author)
        if success:
            await ctx.send(
                "✅ Your banner submission has been received! It'll be reviewed by the mod team "
                "before voting opens. Good luck! 🎨"
            )

    # ── error handler ──────────────────────────

    @bannercontest.error
    async def bannercontest_error(self, ctx: commands.Context, error):
        if isinstance(error, commands.MissingPermissions):
            await ctx.send("❌ You need **Manage Server** permission for that.", delete_after=8)
        elif isinstance(error, commands.ChannelNotFound) or isinstance(error, commands.BadArgument):
            await ctx.send("❌ Couldn't find that thread — mention it like `#banner-submissions`.")
        else:
            logger.error(f"Banner contest error: {error}", exc_info=error)
            await ctx.send("⚠️ Something went wrong. Please try again.", delete_after=8)

    # ─────────────────────────────────────────
    #  Phase transitions
    # ─────────────────────────────────────────

    async def _start_voting(self, guild: discord.Guild):
        contest = await self._get_contest(guild.id)
        thread = guild.get_thread(contest["thread_id"]) or self.bot.get_channel(contest["thread_id"])
        approved = await self._get_submissions(guild.id, status="approved")

        pending = await self._get_submissions(guild.id, status="pending")

        await self._upsert_contest(guild.id, phase="voting")

        if thread:
            await thread.send(
                f"🔒 **Submissions are closed!** {len(approved)} banner(s) made it through review "
                f"and are now up for a vote below. Voting closes "
                f"<t:{_ts(contest['voting_deadline'])}:F> (<t:{_ts(contest['voting_deadline'])}:R>)."
            )
            if pending:
                await thread.send(
                    f"⚠️ **Heads up:** {len(pending)} submission(s) are still **pending review** and "
                    f"were NOT included in this vote. Run `!bannercontest approve <id>` on any of "
                    f"them and they'll be added into this voting round automatically."
                )
            for sub in approved:
                await self._post_submission_for_voting(thread, sub)

    async def _post_submission_for_voting(self, thread, sub: dict):
        """Posts a single approved submission into the voting thread with a
        vote button, and records its vote_message_id. Used both when voting
        first opens (_start_voting) and when a submission is approved LATE —
        i.e. after voting has already started (see bc_approve below).

        Submitter identity is intentionally hidden here — titles stay
        anonymous ("Submission #N") for the whole voting phase, and only get
        revealed (via _reveal_submissions) once voting finishes."""
        embed = discord.Embed(
            title=f"🎨 Anonymous Banner Submission #{sub['id']}",
            color=0x9b59b6,
        )
        filename = os.path.basename(sub["file_path"])
        file = discord.File(sub["file_path"], filename=filename)
        embed.set_image(url=f"attachment://{filename}")
        view = VoteButtonView(self, sub["id"])
        view.vote_button.label = "🗳️ Vote (0)"
        msg = await thread.send(embed=embed, file=file, view=view)

        conn = await _db(self.bot)
        await conn.execute(
            "UPDATE banner_submissions SET vote_message_id=? WHERE id=?",
            (msg.id, sub["id"]),
        )
        await conn.commit()

    async def _reveal_submissions(self, guild: discord.Guild, approved: list[dict]):
        """Edits every posted submission message to reveal who made it, and
        disables its vote button. Called once voting has finished — before
        this, all posts stay anonymous (see _post_submission_for_voting)."""
        contest = await self._get_contest(guild.id)
        thread = guild.get_thread(contest["thread_id"]) or self.bot.get_channel(contest["thread_id"])
        if not thread:
            return
        counts = await self._vote_counts(guild.id)
        for sub in approved:
            if not sub["vote_message_id"]:
                continue
            try:
                msg = await thread.fetch_message(sub["vote_message_id"])
            except (discord.NotFound, discord.Forbidden):
                continue
            embed = msg.embeds[0] if msg.embeds else discord.Embed(color=0x9b59b6)
            embed.title = f"🎨 Banner #{sub['id']} — by {sub['display_name']}"
            view = VoteButtonView(self, sub["id"])
            view.vote_button.label = f"🗳️ Final: {counts.get(sub['id'], 0)} vote(s)"
            view.vote_button.disabled = True
            try:
                await msg.edit(embed=embed, view=view)
            except discord.HTTPException:
                pass

    async def _finish_voting(self, guild: discord.Guild):
        contest = await self._get_contest(guild.id)
        thread = guild.get_thread(contest["thread_id"]) or self.bot.get_channel(contest["thread_id"])
        approved = await self._get_submissions(guild.id, status="approved")
        counts = await self._vote_counts(guild.id)

        await self._upsert_contest(guild.id, phase="done")

        if not approved:
            if thread:
                await thread.send("🏁 Voting has closed, but there were no approved submissions.")
            return

        # Reveal who made each banner now that voting is over, and lock the buttons.
        await self._reveal_submissions(guild, approved)

        top_votes = max((counts.get(s["id"], 0) for s in approved), default=0)
        winners = [s for s in approved if counts.get(s["id"], 0) == top_votes]
        winner = winners[0]

        await self._upsert_contest(guild.id, winner_submission_id=winner["id"])

        if thread:
            if len(winners) > 1:
                names = ", ".join(f"#{w['id']} {w['display_name']}" for w in winners)
                await thread.send(
                    f"🏁 **Voting has closed!** It's a tie at {top_votes} vote(s) between: {names}\n"
                    f"An admin should pick the final winner with a tiebreaker."
                )
            else:
                embed = discord.Embed(
                    title="🏆 We have a winner!",
                    description=(
                        f"**{winner['display_name']}**'s banner design won with **{top_votes} vote(s)**!\n\n"
                        f"This will become the new Queens Discord server banner — thanks to "
                        f"everyone who submitted and voted! 🎉"
                    ),
                    color=0xf1c40f,
                )
                filename = os.path.basename(winner["file_path"])
                file = discord.File(winner["file_path"], filename=filename)
                embed.set_image(url=f"attachment://{filename}")
                await thread.send(embed=embed, file=file)

    # ─────────────────────────────────────────
    #  Background task: auto phase transitions
    # ─────────────────────────────────────────

    @tasks.loop(minutes=5)
    async def checker(self):
        conn = await _db(self.bot)
        async with conn.execute(
            "SELECT guild_id, phase, submission_deadline, voting_deadline FROM banner_contests"
        ) as cur:
            rows = await cur.fetchall()

        now = datetime.now(timezone.utc)
        for guild_id, phase, sub_deadline, vote_deadline in rows:
            guild = self.bot.get_guild(guild_id)
            if not guild:
                continue
            try:
                if phase == "submission" and sub_deadline and now >= datetime.fromisoformat(sub_deadline):
                    logger.info(f"Auto-closing banner submissions for guild {guild_id}")
                    await self._start_voting(guild)
                elif phase == "voting" and vote_deadline and now >= datetime.fromisoformat(vote_deadline):
                    logger.info(f"Auto-finishing banner voting for guild {guild_id}")
                    await self._finish_voting(guild)
            except Exception:
                import traceback
                logger.error(f"Banner contest auto-transition failed for guild {guild_id}:\n{traceback.format_exc()}")

    @checker.before_loop
    async def before_checker(self):
        await self.bot.wait_until_ready()


# ─────────────────────────────────────────────
#  Setup
# ─────────────────────────────────────────────

async def setup(bot):
    await bot.add_cog(BannerContest(bot))