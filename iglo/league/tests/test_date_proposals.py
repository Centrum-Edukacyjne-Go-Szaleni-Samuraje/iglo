import datetime

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from accounts.factories import UserFactory
from accounts.models import UserRole
from league.models import (
    GameDateProposal,
    GameDateProposalStatus,
    SeasonState,
    WinType,
)
from league.services.date_proposals import (
    DateProposalError,
    accept_proposal,
    cancel_proposal,
    keep_default_date,
    propose_or_update_dates,
)
from league.tasks import mark_overdue_games_as_unplayed
from league.tests.factories import (
    GameFactory,
    GroupFactory,
    MemberFactory,
    PlayerFactory,
    SeasonFactory,
)


@override_settings(DEBUG=False, ENABLE_AUTO_MARK_UNPLAYED_GAMES=True)
class GameDateProposalTests(TestCase):
    def setUp(self):
        today = datetime.date.today()
        self.season = SeasonFactory(
            number=50,
            state=SeasonState.IN_PROGRESS,
            start_date=today - datetime.timedelta(days=14),
            end_date=today + datetime.timedelta(days=28),
        )
        self.group = GroupFactory(season=self.season, name="A")
        self.user_b = UserFactory(email="black@example.com")
        self.user_w = UserFactory(email="white@example.com")
        self.player_b = PlayerFactory(nick="black_p", user=self.user_b)
        self.player_w = PlayerFactory(nick="white_p", user=self.user_w)
        self.member_b = MemberFactory(group=self.group, player=self.player_b)
        self.member_w = MemberFactory(group=self.group, player=self.player_w)
        self.default_date = datetime.datetime.combine(today + datetime.timedelta(days=7), datetime.time(16, 0))
        self.game = GameFactory(
            group=self.group,
            black=self.member_b,
            white=self.member_w,
            date=self.default_date,
            win_type=None,
            winner=None,
        )

    def _proposal_url(self):
        return reverse(
            "game-date-proposal",
            kwargs={
                "season_number": self.season.number,
                "group_name": self.group.name,
                "black_player": self.player_b.nick,
                "white_player": self.player_w.nick,
            },
        )

    def test_propose_update_and_accept_flow(self):
        d1 = self.default_date - datetime.timedelta(days=2)
        d2 = self.default_date - datetime.timedelta(days=1)

        prop, kind = propose_or_update_dates(self.game, self.member_b, [d1, d2], note="wieczorem")
        self.assertEqual(kind, "created")
        self.assertEqual(prop.status, GameDateProposalStatus.PENDING)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(mail.outbox[0].to, ["white@example.com"])

        # Same proposer updates their open proposal instead of creating a duplicate
        d3 = self.default_date + datetime.timedelta(days=1)
        prop_updated, kind2 = propose_or_update_dates(self.game, self.member_b, [d1, d3], note="zmiana")
        self.assertEqual(kind2, "updated")
        self.assertEqual(prop_updated.id, prop.id)
        self.assertEqual(GameDateProposal.objects.filter(game=self.game).count(), 1)
        self.assertEqual(prop_updated.proposed_dates, [d1, d3])

        # Opponent accepts d3 -> game.date updates and both players get emailed
        mail.outbox.clear()
        accept_proposal(prop_updated, self.member_w, d3)
        self.game.refresh_from_db()
        prop_updated.refresh_from_db()
        self.assertEqual(self.game.date, d3)
        self.assertEqual(prop_updated.status, GameDateProposalStatus.ACCEPTED)
        self.assertEqual(prop_updated.accepted_date, d3)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(set(mail.outbox[0].to), {"black@example.com", "white@example.com"})

        # After ACCEPTED, a player can still propose a new reschedule (game.date stays d3 until accepted)
        d4 = self.default_date + datetime.timedelta(days=2)
        prop_new, kind3 = propose_or_update_dates(self.game, self.member_w, [d4], note="wypadło mi coś")
        self.assertEqual(kind3, "created")
        self.assertEqual(prop_new.status, GameDateProposalStatus.PENDING)
        self.game.refresh_from_db()
        self.assertEqual(self.game.date, d3)

    def test_counter_proposal_marks_previous_as_countered(self):
        d1 = self.default_date - datetime.timedelta(days=2)
        d2 = self.default_date + datetime.timedelta(days=2)

        p1, _ = propose_or_update_dates(self.game, self.member_b, [d1])
        p2, kind = propose_or_update_dates(self.game, self.member_w, [d2], note="wolę później")

        p1.refresh_from_db()
        self.assertEqual(kind, "countered")
        self.assertEqual(p1.status, GameDateProposalStatus.COUNTERED)
        self.assertEqual(p2.status, GameDateProposalStatus.PENDING)
        self.assertEqual(p2.proposed_by_id, self.member_w.id)

    def test_keep_default_date_responds_and_prevents_unanswered_walkover(self):
        d1 = self.default_date - datetime.timedelta(days=2)
        prop, _ = propose_or_update_dates(self.game, self.member_b, [d1])

        keep_default_date(prop, self.member_w, response_note="tylko niedziela 16:00")
        prop.refresh_from_db()
        self.game.refresh_from_db()

        self.assertEqual(prop.status, GameDateProposalStatus.KEPT_DEFAULT)
        self.assertEqual(prop.response_note, "tylko niedziela 16:00")
        self.assertEqual(self.game.date, self.default_date)
        self.assertIsNone(self.game.resolve_unanswered_proposal_winner())

    def test_overdue_game_awards_walkover_when_unanswered_proposal_sent_3_plus_days_early(self):
        overdue_date = datetime.datetime.now() - datetime.timedelta(days=8)
        self.game.date = overdue_date
        self.game.save(update_fields=["date"])

        prop = GameDateProposal.objects.create(
            game=self.game,
            proposed_by=self.member_b,
            proposed_dates=[overdue_date - datetime.timedelta(days=1)],
            status=GameDateProposalStatus.PENDING,
            target_game_date=overdue_date,
        )
        # Sent 4 days before overdue_date -> gives >= 3-day response window
        sent_time = overdue_date - datetime.timedelta(days=4)
        GameDateProposal.objects.filter(id=prop.id).update(created_at=sent_time, updated_at=sent_time)

        mark_overdue_games_as_unplayed()
        self.game.refresh_from_db()
        self.assertEqual(self.game.win_type, WinType.NOT_PLAYED)
        self.assertEqual(self.game.winner_id, self.member_b.id)

    def test_overdue_game_does_not_award_walkover_when_proposal_sent_within_3_days(self):
        overdue_date = datetime.datetime.now() - datetime.timedelta(days=8)
        self.game.date = overdue_date
        self.game.save(update_fields=["date"])

        prop = GameDateProposal.objects.create(
            game=self.game,
            proposed_by=self.member_b,
            proposed_dates=[overdue_date - datetime.timedelta(days=1)],
            status=GameDateProposalStatus.PENDING,
            target_game_date=overdue_date,
        )
        # Sent only 2 days before overdue_date -> < 3 days, does not shift walkover
        sent_time = overdue_date - datetime.timedelta(days=2)
        GameDateProposal.objects.filter(id=prop.id).update(created_at=sent_time, updated_at=sent_time)

        mark_overdue_games_as_unplayed()
        self.game.refresh_from_db()
        self.assertEqual(self.game.win_type, WinType.NOT_PLAYED)
        self.assertIsNone(self.game.winner_id)

    def test_cancel_proposal_and_permissions(self):
        d1 = self.default_date - datetime.timedelta(days=1)
        prop, _ = propose_or_update_dates(self.game, self.member_b, [d1])

        with self.assertRaises(DateProposalError):
            cancel_proposal(prop, self.member_w)

        cancel_proposal(prop, self.member_b)
        prop.refresh_from_db()
        self.assertEqual(prop.status, GameDateProposalStatus.CANCELLED)

    def test_view_post_propose_and_accept_and_referee_visibility(self):
        self.client.force_login(self.user_b)
        d1 = (self.default_date - datetime.timedelta(days=1)).replace(second=0, microsecond=0)
        resp = self.client.post(
            self._proposal_url(),
            data={
                "action-propose-dates": "",
                "date_1": d1.strftime("%Y-%m-%d %H:%M"),
                "note": "pasuje?",
            },
        )
        self.assertEqual(resp.status_code, 302)
        prop = self.game.active_date_proposal
        self.assertIsNotNone(prop)

        # Referee can view proposal history on game_detail
        referee = UserFactory(roles=[UserRole.REFEREE])
        self.client.force_login(referee)
        detail_resp = self.client.get(self.game.get_absolute_url())
        self.assertEqual(detail_resp.status_code, 200)
        self.assertTrue(detail_resp.context["can_view_proposals"])
        self.assertFalse(detail_resp.context["can_propose_date"])
        self.assertEqual(len(detail_resp.context["proposal_history"]), 1)

        # Opponent accepts via POST
        self.client.force_login(self.user_w)
        resp2 = self.client.post(
            self._proposal_url(),
            data={
                "action-accept-proposal": "",
                "proposal_id": prop.id,
                "chosen_date_index": 0,
            },
        )
        self.assertEqual(resp2.status_code, 302)
        self.game.refresh_from_db()
        self.assertEqual(self.game.date, d1)


class EmailBaseUrlAndTimezoneTests(TestCase):
    @override_settings(DOMAIN="iglo.szalenisamuraje.org", BASE_URL="https://iglo.go.art.pl")
    def test_legacy_prod_domain_maps_to_iglo_go_art_pl(self):
        from utils.emails import get_email_base_url

        self.assertEqual(get_email_base_url(), "https://iglo.go.art.pl")

    @override_settings(DOMAIN="dev.iglo.szalenisamuraje.org", BASE_URL="https://iglo.go.art.pl")
    def test_dev_domain_is_preserved(self):
        from utils.emails import get_email_base_url

        self.assertEqual(get_email_base_url(), "https://dev.iglo.szalenisamuraje.org")

    def test_timezone_tags_handle_cet_and_cest(self):
        from utils.templatetags.timezone_tags import local_datetime, warsaw_datetime, warsaw_iso, warsaw_tz

        winter_dt = datetime.datetime(2026, 12, 19, 17, 0)
        summer_dt = datetime.datetime(2026, 7, 15, 17, 0)

        self.assertEqual(warsaw_tz(winter_dt), "CET")
        self.assertEqual(warsaw_datetime(winter_dt), "19/12/2026 17:00 CET")
        self.assertEqual(warsaw_iso(winter_dt), "2026-12-19T17:00:00+01:00")
        self.assertIn('datetime="2026-12-19T17:00:00+01:00"', local_datetime(winter_dt))

        self.assertEqual(warsaw_tz(summer_dt), "CEST")
        self.assertEqual(warsaw_datetime(summer_dt), "15/07/2026 17:00 CEST")
        self.assertEqual(warsaw_iso(summer_dt), "2026-07-15T17:00:00+02:00")
