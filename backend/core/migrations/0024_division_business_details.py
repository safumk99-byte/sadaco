from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("core", "0023_quotation_manage_permission")]

    operations = [
        migrations.AddField(model_name="division", name="legal_name", field=models.CharField(blank=True, max_length=180)),
        migrations.AddField(model_name="division", name="address", field=models.TextField(blank=True)),
        migrations.AddField(model_name="division", name="phone", field=models.CharField(blank=True, max_length=40)),
        migrations.AddField(model_name="division", name="email", field=models.EmailField(blank=True, max_length=254)),
        migrations.AddField(model_name="division", name="website", field=models.URLField(blank=True)),
        migrations.AddField(model_name="division", name="gst_number", field=models.CharField(blank=True, max_length=30)),
        migrations.AddField(model_name="division", name="logo_url", field=models.URLField(blank=True)),
    ]
