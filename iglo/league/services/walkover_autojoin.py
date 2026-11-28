from collections import defaultdict
import logging

from django.conf import settings
from django.urls import reverse

from utils.emails import send_email

logger = logging.getLogger("league")

WALKOVER_LIMIT = 2
EMAIL_TEMPLATE_PATH = "league/emails/walkover_autojoin_disabled"


def disable_autojoin_for_walkovers(season, walkover_limit: int = WALKOVER_LIMIT) -> list:
    """
    Disable `auto_join` and send a notification email to every player in `season`
    who has at least `walkover_limit` unplayed games (lost walkovers + mutual no-shows,
    matching `Member.total_walkovers`) and currently has `auto_join=True`.
    """
    from league.models import Game, Member, Player, WinType

    walkover_counts: dict[int, int] = defaultdict(int)
    unplayed_games = Game.objects.filter(
        group__season=season,
        win_type=WinType.NOT_PLAYED,
    ).values_list("black_id", "white_id", "winner_id")

    for black_id, white_id, winner_id in unplayed_games:
        if winner_id is None:
            if black_id is not None:
                walkover_counts[black_id] += 1
            if white_id is not None:
                walkover_counts[white_id] += 1
        else:
            if black_id is not None and winner_id != black_id:
                walkover_counts[black_id] += 1
            if white_id is not None and winner_id != white_id:
                walkover_counts[white_id] += 1

    member_ids_over_limit = [
        member_id
        for member_id, count in walkover_counts.items()
        if count >= walkover_limit
    ]
    if not member_ids_over_limit:
        return []

    members = list(
        Member.objects.filter(
            id__in=member_ids_over_limit,
            player__auto_join=True,
        ).select_related("player", "player__user")
    )
    if not members:
        return []

    affected_players = []
    seen_player_ids = set()
    member_by_player_id = {}
    for member in members:
        if member.player_id not in seen_player_ids:
            seen_player_ids.add(member.player_id)
            affected_players.append(member.player)
            member_by_player_id[member.player_id] = member

    Player.objects.filter(id__in=seen_player_ids).update(auto_join=False)
    for player in affected_players:
        player.auto_join = False

    logger.info(
        "Disabled auto_join for %d player(s) in season #%s due to >= %d unplayed games",
        len(affected_players),
        season.number,
        walkover_limit,
    )

    for player in affected_players:
        if not player.user or not player.user.email:
            continue
        member = member_by_player_id[player.id]
        walkovers_count = walkover_counts[member.id]
        if settings.DEBUG:
            logger.info(
                "DEBUG mode: Skipping auto_join disabled email to %s (player %s, season #%s, walkovers=%d)",
                player.user.email,
                player.nick,
                season.number,
                walkovers_count,
            )
            continue
        try:
            settings_url = reverse("player-settings", kwargs={"slug": player.nick})
            send_email(
                subject_template=f"{EMAIL_TEMPLATE_PATH}/subject.txt",
                body_template=f"{EMAIL_TEMPLATE_PATH}/body.html",
                to=[player.user.email],
                context={
                    "player": player,
                    "season": season,
                    "walkovers_count": walkovers_count,
                    "settings_url": settings_url,
                },
                reply_to=[settings.REPLY_TO_EMAIL],
            )
        except Exception:
            logger.exception(
                "Failed to send auto_join disabled email to %s (player %s)",
                player.user.email,
                player.nick,
            )

    return affected_players
