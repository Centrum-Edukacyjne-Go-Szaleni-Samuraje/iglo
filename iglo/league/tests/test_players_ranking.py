from django.test import TestCase
from django.urls import reverse

from league.models import SeasonState
from league.tests.factories import GroupFactory, MemberFactory, PlayerFactory, SeasonFactory


class PlayersListRankingTests(TestCase):
    def setUp(self):
        self.old_season = SeasonFactory(number=1, state=SeasonState.FINISHED)
        self.current_season = SeasonFactory(number=2, state=SeasonState.IN_PROGRESS)
        self.old_group = GroupFactory(season=self.old_season, name="A")
        self.current_group = GroupFactory(season=self.current_season, name="A")

        self.p1 = PlayerFactory(nick="alpha", igor=2400, rank=2100, ogs_username="alpha_ogs", ogs_rating=2200.0, country="PL", club="Wars")
        self.p2 = PlayerFactory(nick="beta", igor=2600, rank=2300, ogs_username="beta_ogs", ogs_rating=2500.0, country="DE", club="Berl")
        self.p3 = PlayerFactory(nick="gamma", igor=None, rank=1800, ogs_username="gamma_ogs", ogs_rating=1700.0, country="PL", club="Krak")

        # p1 played in both seasons, p2 only in current, p3 only in old
        MemberFactory(group=self.old_group, player=self.p1)
        MemberFactory(group=self.current_group, player=self.p1)
        MemberFactory(group=self.current_group, player=self.p2)
        MemberFactory(group=self.old_group, player=self.p3)

    def test_default_sort_is_igor_desc_with_nulls_last(self):
        response = self.client.get(reverse("players-list"))
        self.assertEqual(response.status_code, 200)
        nicks = [p.nick for p in response.context["page_obj"]]
        self.assertEqual(nicks, ["beta", "alpha", "gamma"])

    def test_sort_by_seasons_desc(self):
        response = self.client.get(reverse("players-list"), {"sort": "-seasons"})
        nicks = [p.nick for p in response.context["page_obj"]]
        self.assertEqual(nicks[0], "alpha")

    def test_filter_active_only(self):
        response = self.client.get(reverse("players-list"), {"active": "1"})
        nicks = [p.nick for p in response.context["page_obj"]]
        self.assertEqual(nicks, ["beta", "alpha"])

    def test_filter_keyword_matches_ogs_username(self):
        response = self.client.get(reverse("players-list"), {"keyword": "gamma_ogs"})
        nicks = [p.nick for p in response.context["page_obj"]]
        self.assertEqual(nicks, ["gamma"])

    def test_filter_country_and_club(self):
        response = self.client.get(reverse("players-list"), {"country": "PL", "club": "wars"})
        nicks = [p.nick for p in response.context["page_obj"]]
        self.assertEqual(nicks, ["alpha"])
