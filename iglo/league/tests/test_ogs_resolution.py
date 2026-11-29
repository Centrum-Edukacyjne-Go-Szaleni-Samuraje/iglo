from unittest import mock

import requests
from django.contrib.admin.sites import AdminSite
from django.test import RequestFactory, TestCase
from django.urls import reverse

from accounts.factories import UserFactory
from accounts.models import UserRole
from league.admin import MissingOgsIdFilter, PlayerModelAdmin
from league.forms import PlayerUpdateForm
from league.models import Player, SeasonState
from league.tests.factories import PlayerFactory, SeasonFactory
from league.utils.ogs import (
    OGSException,
    OGSPlayerNotFoundError,
    extract_player_id_from_url,
    get_player_data,
)


class OGSUtilsTests(TestCase):
    def test_extract_player_id_from_url(self):
        self.assertEqual(extract_player_id_from_url("https://online-go.com/player/12345"), 12345)
        self.assertEqual(extract_player_id_from_url("https://online-go.com/player/12345/"), 12345)
        self.assertEqual(extract_player_id_from_url("http://www.online-go.com/user/view/98765"), 98765)
        self.assertIsNone(extract_player_id_from_url("xingyuze"))
        self.assertIsNone(extract_player_id_from_url("https://online-go.com/game/12345"))

    @mock.patch("league.utils.ogs.requests.get")
    def test_get_player_data_by_username_trims_and_disambiguates(self, mock_get):
        search_resp = mock.Mock(status_code=200)
        search_resp.json.return_value = {
            "count": 2,
            "results": [
                {"id": 111, "username": "xingyuze2"},
                {"id": 222, "username": "XingYuze"},
            ],
        }
        detail_resp = mock.Mock(status_code=200)
        detail_resp.json.return_value = {
            "id": 222,
            "username": "XingYuze",
            "ratings": {"overall": {"rating": 2150.5, "deviation": 60.2}},
        }
        mock_get.side_effect = [search_resp, detail_resp]

        data = get_player_data("  xingyuze  ")

        self.assertEqual(data["id"], 222)
        self.assertEqual(data["username"], "XingYuze")
        self.assertEqual(data["rating"], 2150.5)
        self.assertEqual(data["deviation"], 60.2)
        mock_get.assert_any_call(
            "https://online-go.com/api/v1/players",
            params={"username": "xingyuze"},
            timeout=10,
        )

    @mock.patch("league.utils.ogs.requests.get")
    def test_get_player_data_by_profile_url(self, mock_get):
        detail_resp = mock.Mock(status_code=200)
        detail_resp.json.return_value = {
            "id": 54321,
            "username": "Valerii K",
            "ratings": {"overall": {"rating": 2400.0, "deviation": 50.0}},
        }
        mock_get.return_value = detail_resp

        data = get_player_data("https://online-go.com/player/54321")

        self.assertEqual(data["id"], 54321)
        self.assertEqual(data["username"], "Valerii K")
        mock_get.assert_called_once_with("https://online-go.com/api/v1/players/54321", timeout=10)

    @mock.patch("league.utils.ogs.requests.get")
    def test_get_player_data_not_found_raises_specific_error(self, mock_get):
        search_resp = mock.Mock(status_code=200)
        search_resp.json.return_value = {"count": 0, "results": []}
        mock_get.return_value = search_resp

        with self.assertRaises(OGSPlayerNotFoundError):
            get_player_data("nonexistent_player_xyz")

    @mock.patch("league.utils.ogs.requests.get")
    def test_get_player_data_network_error_raises_ogs_exception(self, mock_get):
        mock_get.side_effect = requests.ConnectionError("timeout")

        with self.assertRaises(OGSException) as ctx:
            get_player_data("xingyuze")
        self.assertNotIsInstance(ctx.exception, OGSPlayerNotFoundError)


class PlayerUpdateFormOGSTests(TestCase):
    def _base_form_data(self, player, **overrides):
        data = {
            "nick": player.nick,
            "first_name": player.first_name or "Jan",
            "last_name": player.last_name or "Kowalski",
            "rank": player.rank or 1500,
            "ogs_username": player.ogs_username or "",
            "kgs_username": player.kgs_username or "",
            "auto_join": player.auto_join,
            "egd_pin": player.egd_pin or "",
            "egd_approval": player.egd_approval,
            "country": str(player.country) if player.country else "",
            "club": player.club or "",
            "availability": player.availability or "",
        }
        data.update(overrides)
        return data

    @mock.patch("league.forms.get_player_data")
    def test_resolves_ogs_id_when_username_added(self, mock_get_player_data):
        player = PlayerFactory(ogs_username=None, ogs_id=None)
        mock_get_player_data.return_value = {
            "id": 9999,
            "username": "xingyuze",
            "rating": 2300.0,
            "deviation": 55.0,
        }

        form = PlayerUpdateForm(data=self._base_form_data(player, ogs_username="xingyuze"), instance=player)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        saved.refresh_from_db()

        self.assertEqual(saved.ogs_username, "xingyuze")
        self.assertEqual(saved.ogs_id, 9999)
        self.assertEqual(saved.ogs_rating, 2300.0)
        self.assertEqual(saved.ogs_deviation, 55.0)

    @mock.patch("league.forms.get_player_data")
    def test_resolves_ogs_profile_url_to_canonical_username(self, mock_get_player_data):
        player = PlayerFactory(ogs_username=None, ogs_id=None)
        mock_get_player_data.return_value = {
            "id": 7777,
            "username": "Valerii K",
            "rating": 2500.0,
            "deviation": 45.0,
        }

        form = PlayerUpdateForm(
            data=self._base_form_data(player, ogs_username="https://online-go.com/player/7777"),
            instance=player,
        )
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        saved.refresh_from_db()

        self.assertEqual(saved.ogs_username, "Valerii K")
        self.assertEqual(saved.ogs_id, 7777)

    @mock.patch("league.forms.get_player_data")
    def test_skips_api_when_username_unchanged_and_id_exists(self, mock_get_player_data):
        player = PlayerFactory(ogs_username="existing", ogs_id=1234)

        form = PlayerUpdateForm(data=self._base_form_data(player, ogs_username="existing"), instance=player)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()

        mock_get_player_data.assert_not_called()
        self.assertEqual(saved.ogs_id, 1234)

    @mock.patch("league.forms.get_player_data")
    def test_resolves_id_when_username_unchanged_but_id_missing(self, mock_get_player_data):
        player = PlayerFactory(ogs_username="xingyuze", ogs_id=None)
        mock_get_player_data.return_value = {
            "id": 8888,
            "username": "xingyuze",
            "rating": 2100.0,
            "deviation": 60.0,
        }

        form = PlayerUpdateForm(data=self._base_form_data(player, ogs_username="xingyuze"), instance=player)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()

        mock_get_player_data.assert_called_once_with("xingyuze")
        self.assertEqual(saved.ogs_id, 8888)

    @mock.patch("league.forms.get_player_data")
    def test_clearing_ogs_username_clears_ogs_fields(self, mock_get_player_data):
        player = PlayerFactory(ogs_username="old_nick", ogs_id=1234, ogs_rating=1800.0, ogs_deviation=70.0)

        form = PlayerUpdateForm(data=self._base_form_data(player, ogs_username=""), instance=player)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()

        mock_get_player_data.assert_not_called()
        self.assertEqual(saved.ogs_username, "")
        self.assertIsNone(saved.ogs_id)
        self.assertIsNone(saved.ogs_rating)
        self.assertIsNone(saved.ogs_deviation)

    @mock.patch("league.forms.get_player_data")
    def test_nonexistent_ogs_username_adds_validation_error(self, mock_get_player_data):
        player = PlayerFactory(ogs_username=None, ogs_id=None)
        mock_get_player_data.side_effect = OGSPlayerNotFoundError("not found")

        form = PlayerUpdateForm(data=self._base_form_data(player, ogs_username="typo_nick"), instance=player)
        self.assertFalse(form.is_valid())
        self.assertIn("ogs_username", form.errors)

    @mock.patch("league.forms.get_player_data")
    def test_temporary_ogs_api_error_does_not_block_saving(self, mock_get_player_data):
        player = PlayerFactory(ogs_username="old_nick", ogs_id=1234, ogs_rating=1800.0, ogs_deviation=70.0)
        mock_get_player_data.side_effect = OGSException("OGS down")

        form = PlayerUpdateForm(data=self._base_form_data(player, ogs_username="new_nick"), instance=player)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()

        self.assertEqual(saved.ogs_username, "new_nick")
        self.assertIsNone(saved.ogs_id)


class SeasonFinishTasksTriggerTests(TestCase):
    @mock.patch("league.views.tasks.update_ogs_data.delay")
    @mock.patch("league.views.tasks.update_gor.delay")
    def test_finish_season_triggers_gor_and_ogs_updates(self, mock_update_gor, mock_update_ogs):
        season = SeasonFactory(number=99, state=SeasonState.IN_PROGRESS)
        referee = UserFactory(email="ref@example.com", roles=[UserRole.REFEREE])
        self.client.force_login(referee)

        response = self.client.post(
            reverse("season-detail", kwargs={"number": season.number}),
            data={"action-finish-season": ""},
        )

        self.assertEqual(response.status_code, 200)
        season.refresh_from_db()
        self.assertEqual(season.state, SeasonState.FINISHED)
        mock_update_gor.assert_called_once_with(triggering_user_email="ref@example.com")
        mock_update_ogs.assert_called_once_with(triggering_user_email="ref@example.com")


class MissingOgsIdFilterTests(TestCase):
    def test_filter_players_by_ogs_id_status(self):
        p_missing = PlayerFactory(ogs_username="xingyuze", ogs_id=None)
        p_has_id = PlayerFactory(ogs_username="Valerii K", ogs_id=12345)
        p_no_ogs = PlayerFactory(ogs_username="", ogs_id=None)

        model_admin = PlayerModelAdmin(Player, AdminSite())
        rf = RequestFactory()

        for value, expected in [
            ("missing_id", {p_missing.id}),
            ("has_id", {p_has_id.id}),
            ("no_ogs", {p_no_ogs.id}),
        ]:
            request = rf.get("/", {"ogs_id_status": value})
            f = MissingOgsIdFilter(request, dict(request.GET.lists()), Player, model_admin)
            qs = f.queryset(request, Player.objects.all())
            self.assertEqual(set(qs.values_list("id", flat=True)), expected)
