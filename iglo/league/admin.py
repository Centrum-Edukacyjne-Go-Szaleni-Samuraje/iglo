from django.contrib import admin

from league.models import (
    Game,
    GameAIAnalyseUpload,
    GameDateProposal,
    GameKifubaraUpload,
    Group,
    Member,
    Player,
    Round,
    Season,
)


class SeasonModelAdmin(admin.ModelAdmin):
    list_display = ["number", "start_date", "end_date"]

    def has_delete_permission(self, request, obj=None):
        return False


class MissingOgsIdFilter(admin.SimpleListFilter):
    title = "OGS ID"
    parameter_name = "ogs_id_status"

    def lookups(self, request, model_admin):
        return (
            ("missing_id", "Ma nick OGS, brak OGS ID"),
            ("has_id", "Ma OGS ID"),
            ("no_ogs", "Brak konta OGS"),
        )

    def queryset(self, request, queryset):
        if self.value() == "missing_id":
            return queryset.filter(ogs_id__isnull=True).exclude(ogs_username__isnull=True).exclude(ogs_username="")
        if self.value() == "has_id":
            return queryset.filter(ogs_id__isnull=False)
        if self.value() == "no_ogs":
            return queryset.filter(ogs_username__isnull=True) | queryset.filter(ogs_username="")
        return queryset


class PlayerModelAdmin(admin.ModelAdmin):
    list_display = ["nick", "first_name", "last_name", "rank", "ogs_username", "ogs_id", "auto_join", "user"]
    list_filter = [MissingOgsIdFilter, "auto_join"]
    search_fields = ["nick", "first_name", "last_name", "ogs_username", "user__email"]
    list_select_related = ["user"]
    readonly_fields = ["igor", "igor_history"]

    def has_delete_permission(self, request, obj=None):
        return False


class GameModelAdmin(admin.ModelAdmin):
    list_display = ["black", "white", "season_number", "group_name", "round_number"]
    raw_id_fields = ["black", "white", "winner", "round", "group"]
    list_select_related = ["black__player", "white__player", "group__season", "round"]

    def season_number(self, obj):
        return obj.group.season.number

    def group_name(self, obj):
        return obj.group.name

    def round_number(self, obj):
        return obj.round.number

    def has_delete_permission(self, request, obj=None):
        return False


class RoundModelAdmin(admin.ModelAdmin):
    list_display = ["number", "season_number", "group_name"]
    raw_id_fields = ["group"]
    list_select_related = ["group__season"]

    def season_number(self, obj):
        return obj.group.season.number

    def group_name(self, obj):
        return obj.group.name

    def has_delete_permission(self, request, obj=None):
        return False


class MemberModelAdmin(admin.ModelAdmin):
    list_display = ["player", "season_number", "group_name"]
    ordering = ["-group__season__number", "-group__name"]

    def season_number(self, obj):
        return obj.group.season.number

    def group_name(self, obj):
        return obj.group.name

    def has_delete_permission(self, request, obj=None):
        return False


class GroupModelAdmin(admin.ModelAdmin):
    list_display = ["name", "season_number", "type"]
    list_select_related = ["season"]

    def season_number(self, obj):
        return obj.season.number

    def has_delete_permission(self, request, obj=None):
        return False


class GameAIAnalyseUploadAdmin(admin.ModelAdmin):
    list_display = ["created", "game", "status", "error"]
    raw_id_fields = ["game"]

    def has_delete_permission(self, request, obj=None):
        return False


class GameKifubaraUploadAdmin(admin.ModelAdmin):
    list_display = ["created", "game", "status", "error"]
    raw_id_fields = ["game"]

    def has_delete_permission(self, request, obj=None):
        return False


class GameDateProposalAdmin(admin.ModelAdmin):
    list_display = ["id", "game", "proposed_by", "status", "target_game_date", "created_at", "responded_at"]
    list_filter = ["status"]
    raw_id_fields = ["game", "proposed_by"]
    list_select_related = ["game__black__player", "game__white__player", "proposed_by__player"]


admin.site.register(Season, SeasonModelAdmin)
admin.site.register(Group, GroupModelAdmin)
admin.site.register(Player, PlayerModelAdmin)
admin.site.register(Game, GameModelAdmin)
admin.site.register(Round, RoundModelAdmin)
admin.site.register(Member, MemberModelAdmin)
admin.site.register(GameAIAnalyseUpload, GameAIAnalyseUploadAdmin)
admin.site.register(GameKifubaraUpload, GameKifubaraUploadAdmin)
admin.site.register(GameDateProposal, GameDateProposalAdmin)
