import django.contrib.postgres.fields
from django.db import migrations, models
import django.db.models.deletion


class Migration(migrations.Migration):

    dependencies = [
        ("league", "0044_alter_player_country"),
    ]

    operations = [
        migrations.CreateModel(
            name="GameDateProposal",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "proposed_dates",
                    django.contrib.postgres.fields.ArrayField(base_field=models.DateTimeField(), default=list, size=None),
                ),
                ("note", models.CharField(blank=True, max_length=255)),
                ("response_note", models.CharField(blank=True, max_length=255)),
                (
                    "status",
                    models.CharField(
                        choices=[
                            ("pending", "Oczekuje na odpowiedź"),
                            ("accepted", "Zaakceptowana"),
                            ("countered", "Odrzucona (kontroferta)"),
                            ("kept_default", "Utrzymano obecny termin"),
                            ("cancelled", "Anulowana"),
                        ],
                        default="pending",
                        max_length=16,
                    ),
                ),
                ("accepted_date", models.DateTimeField(blank=True, null=True)),
                ("target_game_date", models.DateTimeField(blank=True, null=True)),
                ("created_at", models.DateTimeField(auto_now_add=True)),
                ("updated_at", models.DateTimeField(auto_now=True)),
                ("responded_at", models.DateTimeField(blank=True, null=True)),
                (
                    "game",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="date_proposals",
                        to="league.game",
                    ),
                ),
                (
                    "proposed_by",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.CASCADE,
                        related_name="sent_date_proposals",
                        to="league.member",
                    ),
                ),
            ],
            options={
                "ordering": ["-created_at"],
            },
        ),
    ]
