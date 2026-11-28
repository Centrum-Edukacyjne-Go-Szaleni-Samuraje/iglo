from rest_framework import serializers
from rest_framework.mixins import RetrieveModelMixin, ListModelMixin
from rest_framework.serializers import ModelSerializer
from rest_framework.viewsets import GenericViewSet
from rest_framework_extensions.mixins import NestedViewSetMixin
from rest_framework.renderers import JSONRenderer
from rest_framework_extensions.routers import ExtendedDefaultRouter

from typing import Optional

from django.conf import settings
from django.db.models import Avg, F
from django.db.models.functions import Abs
from league.models import Game, WinType, Player

import accurating
import json


class IgorMatchSerializer(ModelSerializer):
    p1 = serializers.CharField(source="black.player.nick")
    p2 = serializers.CharField(source="white.player.nick")
    season = serializers.IntegerField(source="group.season.number")
    winner = serializers.CharField(source="winner.player.nick")

    class Meta:
        model = Game
        fields = [
            "p1",
            "p2",
            "winner",
            "season",
        ]


def igor_matches():
    return (
        Game.objects.all()
        .filter(win_type__in=[WinType.POINTS, WinType.RESIGN, WinType.TIME])
        .exclude(winner=None)
        .select_related("black__player", "white__player", "group__season", "winner__player")
    )


class IgorViewSet(ListModelMixin, RetrieveModelMixin, NestedViewSetMixin, GenericViewSet):
    queryset = igor_matches()
    serializer_class = IgorMatchSerializer
    pagination_class = None


def register(router: ExtendedDefaultRouter):
    router.register("igor-matches", IgorViewSet, basename="api-igor-matches")


def recalculate_igor():

    igor_config = settings.IGOR_CONFIG
    # igor_config['max_steps'] = 20
    ar_config = accurating.Config(**igor_config)

    matches = [
        dict(
            p1=game.black.player.nick,
            p2=game.white.player.nick,
            season=game.group.season.number - 1,  # For internal datastructure we index seasons from 0
            winner=game.winner.player.nick,
        ) for game in igor_matches()
    ]
    # The above code is equivalent to:
    # matches_json = JSONRenderer().render(IgorMatchSerializer(igor_matches(), many=True).data)
    # matches = json.loads(matches_json)
    ar_data = accurating.data_from_dicts(matches)
    model = accurating.fit(ar_data, ar_config)

    to_update = Player.objects.filter(nick__in=model.rating.keys()).prefetch_related("memberships__group__season")
    for player in to_update:
        if player.nick in model.rating:
            memberships = player.memberships.all()
            participated_seasons = {m.group.season.number - 1 for m in memberships} # index seasons from 0

            def get_rating(kv):
                season, rating = kv
                return rating if season in participated_seasons else None

            pratings = model.rating[player.nick]
            pratings = sorted(pratings.items())
            pratings = list(map(get_rating, pratings))
            player.igor_history = pratings
            non_none_pratings = [r for r in pratings if r is not None]
            if len(non_none_pratings) > 0:
                player.igor = non_none_pratings[-1]

            # Useful when testing from `manage.py shell` (PTAL README.md):
            # print("player.nick = ", player.nick)
            # print("participated_seasons = ", participated_seasons)
            # print("player.igor_history = ", player.igor_history)
            # print()

    Player.objects.bulk_update(to_update, fields=['igor', 'igor_history'])


def estimate_igor_from_gor(
    gor: Optional[int],
    window: int = 100,
    penalty: int = 100,
    nearest_fallback_count: int = 5,
) -> Optional[int]:
    """
    Estimate an initial IGoR for a newly registered player based on other players
    in a similar GoR (`rank`) range, minus `penalty` (default 100).

    Prefers players with a real calculated IGoR (non-empty `igor_history`) so
    repeated registrations don't compound the `-penalty` offset; falls back to any
    players with both `rank` and `igor` if none have `igor_history`.
    If no players fall within `[gor - window, gor + window]`, uses the average of
    the `nearest_fallback_count` closest players by GoR.
    """
    if gor is None:
        return None

    base_qs = Player.objects.filter(rank__isnull=False, igor__isnull=False)
    established_qs = base_qs.exclude(igor_history__isnull=True).exclude(igor_history=[])
    reference_qs = established_qs if established_qs.exists() else base_qs

    in_range_avg = reference_qs.filter(
        rank__gte=gor - window,
        rank__lte=gor + window,
    ).aggregate(avg_igor=Avg("igor"))["avg_igor"]

    if in_range_avg is not None:
        return round(in_range_avg) - penalty

    nearest_igors = list(
        reference_qs.annotate(rank_diff=Abs(F("rank") - gor))
        .order_by("rank_diff", "id")
        .values_list("igor", flat=True)[:nearest_fallback_count]
    )
    if not nearest_igors:
        return None

    return round(sum(nearest_igors) / len(nearest_igors)) - penalty

