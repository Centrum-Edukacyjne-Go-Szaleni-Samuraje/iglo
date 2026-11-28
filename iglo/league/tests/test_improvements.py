from django.contrib.admin.sites import AdminSite
from django.core import mail
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from accounts.factories import UserFactory
from league.admin import PlayerModelAdmin
from league.igor import estimate_igor_from_gor
from league.models import Player, SeasonState, WinType
from league.services.walkover_autojoin import disable_autojoin_for_walkovers
from league.tests.factories import (
    GameFactory,
    GroupFactory,
    MemberFactory,
    PlayerFactory,
    SeasonFactory,
)


class PlayerAdminTests(TestCase):
    def test_igor_fields_are_readonly_and_empty_country_is_valid(self):
        player = PlayerFactory(
            first_name="Jan",
            last_name="Kowalski",
            igor=1650,
            igor_history=[None, None, 1600, 1650],
            country="",
        )
        admin_user = UserFactory(is_admin=True)
        request = RequestFactory().get("/")
        request.user = admin_user

        model_admin = PlayerModelAdmin(Player, AdminSite())
        self.assertIn("igor", model_admin.get_readonly_fields(request, player))
        self.assertIn("igor_history", model_admin.get_readonly_fields(request, player))

        form_class = model_admin.get_form(request, obj=player)
        self.assertNotIn("igor", form_class.base_fields)
        self.assertNotIn("igor_history", form_class.base_fields)

        form_data = {
            "nick": player.nick,
            "first_name": "UpdatedName",
            "last_name": player.last_name,
            "rank": player.rank,
            "auto_join": False,
            "country": "",
            "club": "",
            "availability": "",
            "egd_approval": False,
            "is_supporter": False,
        }
        form = form_class(data=form_data, instance=player)
        self.assertTrue(form.is_valid(), form.errors)
        saved_player = form.save()
        saved_player.refresh_from_db()
        self.assertEqual(saved_player.first_name, "UpdatedName")
        self.assertFalse(saved_player.auto_join)
        self.assertEqual(saved_player.igor, 1650)
        self.assertEqual(saved_player.igor_history, [None, None, 1600, 1650])
        self.assertEqual(str(saved_player.country), "")


@override_settings(DEBUG=False)
class WalkoverAutojoinTests(TestCase):
    def test_season_finish_disables_autojoin_and_sends_email_for_two_or_more_walkovers(self):
        season = SeasonFactory(number=42, state=SeasonState.IN_PROGRESS)
        group = GroupFactory(season=season)

        p_two_losses = PlayerFactory(nick="two_losses", auto_join=True, user=UserFactory(email="two_losses@example.com"))
        p_mixed = PlayerFactory(nick="mixed_wo", auto_join=True, user=UserFactory(email="mixed@example.com"))
        p_won_wo = PlayerFactory(nick="won_wo", auto_join=True, user=UserFactory(email="won_wo@example.com"))
        p_already_off = PlayerFactory(nick="already_off", auto_join=False, user=UserFactory(email="off@example.com"))

        m_two_losses = MemberFactory(group=group, player=p_two_losses)
        m_mixed = MemberFactory(group=group, player=p_mixed)
        m_won_wo = MemberFactory(group=group, player=p_won_wo)
        m_already_off = MemberFactory(group=group, player=p_already_off)

        # m_two_losses loses 2 walkovers (to m_won_wo)
        GameFactory(group=group, black=m_two_losses, white=m_won_wo, winner=m_won_wo, win_type=WinType.NOT_PLAYED)
        GameFactory(group=group, black=m_won_wo, white=m_two_losses, winner=m_won_wo, win_type=WinType.NOT_PLAYED)

        # m_mixed has 1 lost walkover + 1 unplayed (win_type=None -> becomes mutual NOT_PLAYED on finish())
        GameFactory(group=group, black=m_mixed, white=m_won_wo, winner=m_won_wo, win_type=WinType.NOT_PLAYED)
        GameFactory(group=group, black=m_mixed, white=m_already_off, winner=None, win_type=None)

        # m_already_off gets a second mutual unplayed game
        GameFactory(group=group, black=m_already_off, white=m_won_wo, winner=None, win_type=WinType.NOT_PLAYED)
        # Note: m_won_wo has 3 WON walkovers + 1 mutual no-show -> total_walkovers == 1 (< 2)

        season.finish()

        for p in (p_two_losses, p_mixed, p_won_wo, p_already_off):
            p.refresh_from_db()

        self.assertFalse(p_two_losses.auto_join)
        self.assertFalse(p_mixed.auto_join)
        self.assertTrue(p_won_wo.auto_join)
        self.assertFalse(p_already_off.auto_join)

        self.assertEqual(len(mail.outbox), 2)
        recipients = {msg.to[0] for msg in mail.outbox}
        self.assertEqual(recipients, {"two_losses@example.com", "mixed@example.com"})
        for msg in mail.outbox:
            self.assertIn("#42", msg.subject)
            self.assertIn("auto-join", msg.body.lower())

    def test_disable_autojoin_handles_player_without_user(self):
        season = SeasonFactory(state=SeasonState.FINISHED)
        group = GroupFactory(season=season)
        p_no_user = PlayerFactory(auto_join=True, user=None)
        p_other = PlayerFactory(auto_join=True)
        m1 = MemberFactory(group=group, player=p_no_user)
        m2 = MemberFactory(group=group, player=p_other)

        GameFactory(group=group, black=m1, white=m2, winner=m2, win_type=WinType.NOT_PLAYED)
        GameFactory(group=group, black=m2, white=m1, winner=m2, win_type=WinType.NOT_PLAYED)

        affected = disable_autojoin_for_walkovers(season=season)

        p_no_user.refresh_from_db()
        self.assertEqual([p.id for p in affected], [p_no_user.id])
        self.assertFalse(p_no_user.auto_join)
        self.assertEqual(len(mail.outbox), 0)


class EstimateIgorTests(TestCase):
    def test_returns_none_when_no_players_with_igor(self):
        PlayerFactory(rank=1500, igor=None)
        self.assertIsNone(estimate_igor_from_gor(1500))

    def test_estimates_from_players_in_similar_gor_range_minus_100(self):
        PlayerFactory(rank=1450, igor=1400, igor_history=[1400])
        PlayerFactory(rank=1550, igor=1600, igor_history=[1600])
        PlayerFactory(rank=2000, igor=2100, igor_history=[2100])  # outside +-100

        # avg(1400, 1600) - 100 = 1500 - 100 = 1400
        self.assertEqual(estimate_igor_from_gor(1500), 1400)

    def test_prefers_established_players_over_newly_registered(self):
        PlayerFactory(rank=1500, igor=1600, igor_history=[1600])
        # Newly registered player with estimated igor and empty igor_history
        PlayerFactory(rank=1500, igor=1500, igor_history=[])

        # Should use only the established player (1600 - 100 = 1500), not average with 1500
        self.assertEqual(estimate_igor_from_gor(1500), 1500)

    def test_falls_back_to_nearest_players_when_none_in_window(self):
        PlayerFactory(rank=1000, igor=1050, igor_history=[1050])
        PlayerFactory(rank=1100, igor=1150, igor_history=[1150])

        # For gor=1800, no players in [1700, 1900], uses nearest players avg(1050, 1150) - 100 = 1000
        self.assertEqual(estimate_igor_from_gor(1800), 1000)

    def test_registration_view_sets_estimated_igor(self):
        PlayerFactory(rank=1500, igor=1600, igor_history=[1600])

        response = self.client.post(
            reverse("accounts:registration"),
            data={
                "nick": "newplayer",
                "first_name": "Jan",
                "last_name": "Kowalski",
                "rank": 1520,
                "email": "newplayer@example.com",
                "password": "VeryStrongPassword123!",
                "agreement": True,
            },
        )
        self.assertEqual(response.status_code, 302)
        player = Player.objects.get(nick="newplayer")
        self.assertEqual(player.rank, 1520)
        self.assertEqual(player.igor, 1500)
