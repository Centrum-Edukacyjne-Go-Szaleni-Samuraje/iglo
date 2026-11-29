import logging
import re

from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.db.models import BLANK_CHOICE_DASH
from django.utils.translation import gettext_lazy as _

from league import texts
from league.models import Game, Member, PairingType, Player, WinType
from league.utils.ogs import OGSException, OGSPlayerNotFoundError, get_player_data

logger = logging.getLogger("league")


class PrepareSeasonForm(forms.Form):
    start_date = forms.DateField(label=texts.START_DATE_LABEL)
    players_per_group = forms.IntegerField(label=texts.PLAYERS_PER_GROUP_LABEL)
    promotion_count = forms.IntegerField(label=texts.PROMOTION_COUNT_LABEL)
    use_igor = forms.BooleanField(label=texts.USE_IGOR_LABEL)
    pairing_type = forms.ChoiceField(
        label=texts.PAIRING_TYPE_LABEL,
        choices=PairingType.choices,
        initial=PairingType.DEFAULT,
        widget=forms.RadioSelect,
        help_text=texts.PAIRING_TYPE_HELP_TEXT
    )
    band_size = forms.IntegerField(
        label="Band Size",
        initial=2,
        help_text="Number of players above and below to play with (so half the number of games, only applicable when banded pairing is selected)",
        required=True,
    )
    point_difference = forms.FloatField(
        label="Point Difference",
        initial=1.0,
        help_text="Points difference between consecutive players in banded groups (e.g., 1.0 means each player starts with 1 point less than the player above)",
        required=True,
        min_value=0.0,
        max_value=10.0,
    )


def ogs_game_link_validator(value: str) -> None:
    if not re.match(settings.OGS_GAME_LINK_REGEX, value):
        raise forms.ValidationError(texts.OGS_GAME_LINK_ERROR)


class GameResultUpdateForm(forms.ModelForm):
    class Meta:
        model = Game
        fields = [
            "date",
            "winner",
            "win_type",
            "points_difference",
            "link",
            "sgf",
        ]
        labels = {
            "date": texts.DATE_LABEL,
            "winner": texts.WINNER_LABEL,
            "win_type": texts.WIN_TYPE_LABEL,
            "points_difference": texts.POINTS_DIFFERENCE_LABEL,
            "sgf": texts.SGF_LABEL,
            "link": texts.LINK_LABEL,
        }
        help_texts = {
            "sgf": texts.SGF_HELP_TEXT,
        }
        widgets = {
            "points_difference": forms.NumberInput(attrs={"step": 1, "min": 0.5}),
        }

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.fields["winner"].queryset = Member.objects.filter(
            id__in=[self.instance.black.id, self.instance.white.id]
        )
        win_type_choices = [wt for wt in WinType.choices if wt[0] != WinType.BYE.value]
        self.fields["win_type"].choices = BLANK_CHOICE_DASH + win_type_choices
        self.fields["link"].validators = [ogs_game_link_validator]
        self.fields["date"].required = True

    def clean(self):
        cleaned_data = super().clean()
        win_type = cleaned_data["win_type"]
        winner = cleaned_data["winner"]
        points_difference = cleaned_data["points_difference"]
        if win_type and win_type != WinType.NOT_PLAYED and not winner:
            self.add_error(field="winner", error=texts.WINNER_REQUIRED_ERROR)
        if winner and not win_type:
            self.add_error(field="win_type", error=texts.WIN_TYPE_REQUIRED_ERROR)
        if win_type == WinType.POINTS and not points_difference:
            self.add_error(
                field="points_difference", error=texts.POINTS_DIFFERENCE_REQUIRED_ERROR
            )
        if (
            win_type
            and win_type != WinType.NOT_PLAYED
            and not (cleaned_data.get("sgf") or cleaned_data.get("link"))
        ):
            self.add_error(field=None, error=texts.SGF_OR_LINK_REQUIRED_ERROR)
        return cleaned_data

    def clean_date(self):
        value = self.cleaned_data["date"]
        season = self.instance.group.season
        if not (season.start_date <= value.date() <= season.end_date):
            raise ValidationError(_("Gra musi zostać rozegrana w trakcie trwania sezonu."))
        return value


class GameResultUpdateRefereeForm(GameResultUpdateForm):
    class Meta(GameResultUpdateForm.Meta):
        model = Game
        fields = GameResultUpdateForm.Meta.fields + [
            "review_video_link",
            "ai_analyse_link",
            "kifubara_link",
        ]
        labels = GameResultUpdateForm.Meta.labels | {
            "review_video_link": "Komentarz na YouTube",
            "ai_analyse_link": "Analiza AI Sensei",
            "kifubara_link": "Analiza Kifubara",
        }
        help_texts = GameResultUpdateForm.Meta.help_texts | {
            "ai_analyse_link": texts.AI_ANALYSE_LINK_HELP_TEXT,
            "kifubara_link": "Link do recenzji partii w Kifubara",
        }


class GameResultUpdateTeacherForm(GameResultUpdateRefereeForm):
    enabled_fields = [
        "review_video_link",
        "ai_analyse_link",
        "kifubara_link",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for field_name, field in self.fields.items():
            if field_name not in self.enabled_fields:
                field.disabled = True


class PlayerUpdateForm(forms.ModelForm):
    ogs_username = forms.CharField(
        max_length=128,
        required=False,
        label=texts.OGS_USERNAME_LABEL,
        help_text=texts.OGS_USERNAME_HELP_TEXT,
    )

    class Meta:
        model = Player
        fields = [
            "nick",
            "first_name",
            "last_name",
            "rank",
            "ogs_username",
            "kgs_username",
            "auto_join",
            "egd_pin",
            "egd_approval",
            "country",
            "club",
            "availability",
        ]
        labels = {
            "first_name": texts.FIRST_NAME_LABEL,
            "last_name": texts.LAST_NAME_LABEL,
            "ogs_username": texts.OGS_USERNAME_LABEL,
            "kgs_username": texts.KGS_USERNAME_LABEL,
            "auto_join": texts.AUTO_JOIN_LABEL,
            "rank": texts.RANK_LABEL,
            "egd_pin": texts.EGD_PIN_LABEL,
            "egd_approval": texts.EGD_APPROVAL_LABEL,
            "availability": texts.AVAILABILITY_LABEL,
            "country": texts.COUNTRY_LABEL,
            "club": texts.CLUB_LABEL,
        }
        help_texts = {
            "rank": texts.RANK_HELP_TEXT,
            "auto_join": texts.AUTO_JOIN_HELP_TEXT,
            "egd_pin": texts.EGD_HELP_TEXT,
            "egd_approval": texts.EGD_APPROVAL_HELP_TEXT,
            "availability": texts.AVAILABILITY_HELP_TEXT,
            "club": texts.CLUB_HELP_TEXT,
        }
        widgets = {
            "availability": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._resolved_ogs_data = None
        self._clear_ogs_data = False

    def clean_nick(self):
        nick = self.cleaned_data["nick"]
        if (
            Player.objects.exclude(id=self.instance.id)
            .filter(nick__iexact=nick)
            .exists()
        ):
            raise forms.ValidationError(texts.NICK_ERROR)
        return nick

    def clean_ogs_username(self):
        ogs_username = (self.cleaned_data.get("ogs_username") or "").strip()
        if not ogs_username:
            self._clear_ogs_data = True
            return ""

        previous_username = (self.instance.ogs_username or "").strip()
        username_changed = ogs_username != previous_username

        if not username_changed and self.instance.ogs_id:
            return ogs_username

        try:
            player_data = get_player_data(ogs_username)
            self._resolved_ogs_data = player_data
            resolved_username = player_data.get("username") or ogs_username
            if len(resolved_username) > Player._meta.get_field("ogs_username").max_length:
                raise forms.ValidationError(texts.OGS_PLAYER_NOT_FOUND_ERROR)
            return resolved_username
        except OGSPlayerNotFoundError:
            raise forms.ValidationError(texts.OGS_PLAYER_NOT_FOUND_ERROR)
        except OGSException as err:
            logger.warning("Could not resolve OGS username '%s' during profile update: %s", ogs_username, err)
            if len(ogs_username) > Player._meta.get_field("ogs_username").max_length:
                raise forms.ValidationError(texts.OGS_PLAYER_NOT_FOUND_ERROR)
            if username_changed:
                self._clear_ogs_data = True
            return ogs_username

    def save(self, commit=True):
        player = super().save(commit=False)
        if self._resolved_ogs_data is not None:
            player.ogs_id = self._resolved_ogs_data["id"]
            player.ogs_rating = self._resolved_ogs_data["rating"]
            player.ogs_deviation = self._resolved_ogs_data["deviation"]
        elif self._clear_ogs_data:
            player.ogs_id = None
            player.ogs_rating = None
            player.ogs_deviation = None
        if commit:
            player.save()
        return player


class GameDateProposalForm(forms.Form):
    date_1 = forms.DateTimeField(
        required=True,
        label=_("Proponowany termin #1"),
        input_formats=["%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d/%m/%Y %H:%M"],
        widget=forms.TextInput(attrs={"class": "form-control js-proposal-datetime", "autocomplete": "off"}),
    )
    date_2 = forms.DateTimeField(
        required=False,
        label=_("Proponowany termin #2 (opcjonalnie)"),
        input_formats=["%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d/%m/%Y %H:%M"],
        widget=forms.TextInput(attrs={"class": "form-control js-proposal-datetime", "autocomplete": "off"}),
    )
    date_3 = forms.DateTimeField(
        required=False,
        label=_("Proponowany termin #3 (opcjonalnie)"),
        input_formats=["%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M", "%d/%m/%Y %H:%M"],
        widget=forms.TextInput(attrs={"class": "form-control js-proposal-datetime", "autocomplete": "off"}),
    )
    note = forms.CharField(
        required=False,
        max_length=255,
        label=_("Krótka notatka (opcjonalnie)"),
        widget=forms.TextInput(
            attrs={
                "class": "form-control",
                "placeholder": _("np. mogę też +/- 30 min"),
            }
        ),
    )

    def __init__(self, *args, game: Game, **kwargs):
        self.game = game
        super().__init__(*args, **kwargs)

    def clean(self):
        cleaned_data = super().clean()
        season = self.game.group.season
        dates = []
        for field_name in ("date_1", "date_2", "date_3"):
            dt = cleaned_data.get(field_name)
            if dt is None:
                continue
            if not (season.start_date <= dt.date() <= season.end_date):
                self.add_error(field_name, _("Gra musi zostać rozegrana w trakcie trwania sezonu."))
                continue
            if dt not in dates:
                dates.append(dt)
        cleaned_data["proposed_dates"] = dates
        return cleaned_data

    def get_proposed_dates(self):
        return self.cleaned_data.get("proposed_dates", [])
