from django.db import migrations
import django_countries.fields


class Migration(migrations.Migration):

    dependencies = [
        ("league", "0043_game_kifubara_integration"),
    ]

    operations = [
        migrations.AlterField(
            model_name="player",
            name="country",
            field=django_countries.fields.CountryField(blank=True, max_length=2),
        ),
    ]
