import django.db.models.deletion
from django.conf import settings
from django.db import migrations, models
from django.utils import timezone
from datetime import timedelta


def seed_legacy_hackathons(apps, schema_editor):
    Hackathon = apps.get_model('accounts', 'Hackathon')
    HackathonRegistration = apps.get_model('accounts', 'HackathonRegistration')
    Team = apps.get_model('accounts', 'Team')

    now = timezone.now()
    samples = (
        ('AI Innovation Challenge', 'AI & Machine Learning', 'Python, Machine Learning, Data Science', 'Intermediate', 'Open to all students'),
        ('Code Sprint 3.0', 'Web & App Development', 'JavaScript, HTML, CSS, React', 'Beginner', 'Open to all students'),
        ('BlockHack Summit', 'Blockchain & DApps', 'Blockchain, Solidity, Web3', 'Advanced', 'Open to all students'),
    )
    for index, (title, category, skills, difficulty, eligibility) in enumerate(samples):
        hackathon, _ = Hackathon.objects.get_or_create(
            title=title,
            defaults={
                'description': f'{title} is a HackNest hackathon for students to build and showcase projects.',
                'category': category,
                'required_skills': skills,
                'difficulty_level': difficulty,
                'eligibility_criteria': eligibility,
                'registration_deadline': now + timedelta(days=30 + index),
                'start_date': now + timedelta(days=45 + index),
                'end_date': now + timedelta(days=47 + index),
                'mode': 'Online' if index == 0 else 'Offline',
                'location': 'Virtual' if index == 0 else 'HackNest Campus',
                'status': 'Published',
            },
        )
        HackathonRegistration.objects.filter(hackathon=title, hackathon_event__isnull=True).update(hackathon_event=hackathon)
        Team.objects.filter(hackathon=title, hackathon_event__isnull=True).update(hackathon_event=hackathon)


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0006_userprofile_role'),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name='Hackathon',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('title', models.CharField(max_length=150)),
                ('description', models.TextField(blank=True)),
                ('category', models.CharField(blank=True, max_length=100)),
                ('required_skills', models.TextField(blank=True)),
                ('difficulty_level', models.CharField(blank=True, max_length=30)),
                ('eligibility_criteria', models.TextField(blank=True)),
                ('registration_deadline', models.DateTimeField()),
                ('start_date', models.DateTimeField()),
                ('end_date', models.DateTimeField()),
                ('mode', models.CharField(choices=[('Online', 'Online'), ('Offline', 'Offline'), ('Hybrid', 'Hybrid')], default='Online', max_length=20)),
                ('location', models.CharField(blank=True, max_length=255)),
                ('banner_image', models.ImageField(blank=True, null=True, upload_to='hackathons/')),
                ('status', models.CharField(choices=[('Draft', 'Draft'), ('Published', 'Published'), ('Completed', 'Completed'), ('Cancelled', 'Cancelled')], default='Draft', max_length=20)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('organizer', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='organized_hackathons', to=settings.AUTH_USER_MODEL)),
            ],
            options={'ordering': ('registration_deadline', 'title')},
        ),
        migrations.AddField(
            model_name='team',
            name='hackathon_event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='teams', to='accounts.hackathon'),
        ),
        migrations.AddField(
            model_name='hackathonregistration',
            name='hackathon_event',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.CASCADE, related_name='registrations', to='accounts.hackathon'),
        ),
        migrations.RunPython(seed_legacy_hackathons, migrations.RunPython.noop),
    ]
