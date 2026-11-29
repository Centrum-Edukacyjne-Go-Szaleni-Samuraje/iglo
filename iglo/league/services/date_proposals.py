import datetime
import logging
from typing import Optional

from django.conf import settings
from django.db import transaction

from league.models import (
    Game,
    GameDateProposal,
    GameDateProposalStatus,
    Member,
)
from utils.emails import send_email

logger = logging.getLogger("league")

EMAIL_TEMPLATE_BASE = "league/emails/date_proposal"


class DateProposalError(Exception):
    pass


def _member_email(member: Optional[Member]) -> Optional[str]:
    if member and member.player and member.player.user and member.player.user.email:
        return member.player.user.email
    return None


def _send_proposal_email(template_prefix: str, to: list[str], context: dict) -> None:
    recipients = [addr for addr in to if addr]
    if not recipients:
        return
    if settings.DEBUG:
        logger.info("DEBUG mode: Skipping date proposal email (%s) to %s", template_prefix, recipients)
        return
    try:
        send_email(
            subject_template=f"{EMAIL_TEMPLATE_BASE}/{template_prefix}_subject.txt",
            body_template=f"{EMAIL_TEMPLATE_BASE}/{template_prefix}_body.html",
            to=recipients,
            context=context,
            reply_to=[settings.REPLY_TO_EMAIL],
        )
    except Exception:
        logger.exception("Failed to send date proposal email (%s) to %s", template_prefix, recipients)


def _validate_game_allows_proposals(game: Game) -> None:
    if game.is_bye:
        raise DateProposalError("Nie można umawiać terminu dla gry BYE.")
    if game.is_played:
        raise DateProposalError("Gra ma już zapisany wynik.")
    if not game.is_editable_by_player:
        raise DateProposalError("Nie można już zmieniać terminu tej gry.")


def _validate_participant(game: Game, member: Member) -> None:
    if member.id not in (game.black_id, game.white_id):
        raise DateProposalError("Tylko uczestnicy gry mogą proponować termin.")


@transaction.atomic
def propose_or_update_dates(
    game: Game,
    proposer: Member,
    proposed_dates: list[datetime.datetime],
    note: str = "",
) -> tuple[GameDateProposal, str]:
    """
    Create a new date proposal, update proposer's existing PENDING proposal,
    or counter the opponent's PENDING proposal.

    Returns (proposal, action_kind) where action_kind is one of:
    'created', 'updated', 'countered'.
    """
    _validate_game_allows_proposals(game)
    _validate_participant(game, proposer)

    if not proposed_dates:
        raise DateProposalError("Podaj co najmniej jeden proponowany termin.")

    now = datetime.datetime.now()
    note = (note or "").strip()
    active = game.active_date_proposal

    if active and active.proposed_by_id == proposer.id:
        active.proposed_dates = proposed_dates
        active.note = note
        active.target_game_date = game.date
        active.save()
        proposal = active
        action_kind = "updated"
    else:
        action_kind = "created"
        if active and active.proposed_by_id != proposer.id:
            active.status = GameDateProposalStatus.COUNTERED
            active.responded_at = now
            active.save(update_fields=["status", "responded_at"])
            action_kind = "countered"

        proposal = GameDateProposal.objects.create(
            game=game,
            proposed_by=proposer,
            proposed_dates=proposed_dates,
            note=note,
            status=GameDateProposalStatus.PENDING,
            target_game_date=game.date,
        )

    recipient = proposal.recipient
    recipient_email = _member_email(recipient)
    if recipient_email:
        _send_proposal_email(
            "proposed",
            to=[recipient_email],
            context={
                "game": game,
                "proposal": proposal,
                "proposer": proposer,
                "recipient": recipient,
                "action_kind": action_kind,
            },
        )

    return proposal, action_kind


@transaction.atomic
def accept_proposal(
    proposal: GameDateProposal,
    responder: Member,
    chosen_date: datetime.datetime,
) -> GameDateProposal:
    game = proposal.game
    _validate_game_allows_proposals(game)
    _validate_participant(game, responder)

    if proposal.status != GameDateProposalStatus.PENDING:
        raise DateProposalError("Ta propozycja nie oczekuje już na odpowiedź.")
    if proposal.proposed_by_id == responder.id:
        raise DateProposalError("Nie możesz zaakceptować własnej propozycji.")
    if chosen_date not in proposal.proposed_dates:
        raise DateProposalError("Wybrany termin nie znajduje się w tej propozycji.")

    now = datetime.datetime.now()
    proposal.status = GameDateProposalStatus.ACCEPTED
    proposal.accepted_date = chosen_date
    proposal.responded_at = now
    proposal.save(update_fields=["status", "accepted_date", "responded_at"])

    game.date = chosen_date
    game.save(update_fields=["date"])

    recipients = [_member_email(game.black), _member_email(game.white)]
    _send_proposal_email(
        "accepted",
        to=recipients,
        context={
            "game": game,
            "proposal": proposal,
            "responder": responder,
            "chosen_date": chosen_date,
        },
    )
    return proposal


@transaction.atomic
def keep_default_date(
    proposal: GameDateProposal,
    responder: Member,
    response_note: str = "",
) -> GameDateProposal:
    """
    Opponent responds that only the currently scheduled game.date works.
    Marks the proposal as KEPT_DEFAULT so the responder is not treated as non-responsive.
    """
    game = proposal.game
    _validate_game_allows_proposals(game)
    _validate_participant(game, responder)

    if proposal.status != GameDateProposalStatus.PENDING:
        raise DateProposalError("Ta propozycja nie oczekuje już na odpowiedź.")
    if proposal.proposed_by_id == responder.id:
        raise DateProposalError("Nie możesz odpowiedzieć na własną propozycję.")

    proposal.status = GameDateProposalStatus.KEPT_DEFAULT
    proposal.response_note = (response_note or "").strip()
    proposal.responded_at = datetime.datetime.now()
    proposal.save(update_fields=["status", "response_note", "responded_at"])

    proposer_email = _member_email(proposal.proposed_by)
    if proposer_email:
        _send_proposal_email(
            "kept_default",
            to=[proposer_email],
            context={
                "game": game,
                "proposal": proposal,
                "responder": responder,
            },
        )
    return proposal


@transaction.atomic
def cancel_proposal(proposal: GameDateProposal, actor: Member) -> GameDateProposal:
    if proposal.status != GameDateProposalStatus.PENDING:
        raise DateProposalError("Można anulować tylko oczekującą propozycję.")
    if proposal.proposed_by_id != actor.id:
        raise DateProposalError("Możesz anulować tylko własną propozycję.")

    proposal.status = GameDateProposalStatus.CANCELLED
    proposal.responded_at = datetime.datetime.now()
    proposal.save(update_fields=["status", "responded_at"])
    return proposal
