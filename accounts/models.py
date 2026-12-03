from django.db import models
from django.contrib.auth.models import User

class UserProfile(models.Model):

    ROLE_CHOICES = (
        ('Student', 'Student'),
        ('Organizer', 'Organizer'),
        ('Judge', 'Judge'),
        ('Admin', 'Admin'),
    )

    user = models.OneToOneField(
        User,
        on_delete=models.CASCADE,
        related_name='profile'
    )

    role = models.CharField(
        max_length=20,
        choices=ROLE_CHOICES,
        default='Student'
    )

    profile_photo = models.FileField(upload_to='profiles/', null=True, blank=True)
    college = models.CharField(max_length=255, null=True, blank=True)
    department = models.CharField(max_length=255, null=True, blank=True)
    year_of_study = models.CharField(max_length=50, null=True, blank=True)
    age = models.PositiveSmallIntegerField(null=True, blank=True)
    phone_number = models.CharField(max_length=32, blank=True)
    about_me = models.TextField(null=True, blank=True)
    skills = models.TextField(null=True, blank=True)

    def __str__(self):
        return f"{self.user.username}'s profile"


import random
import string


class Hackathon(models.Model):
    STATUS_CHOICES = (
        ('Draft', 'Draft'),
        ('Published', 'Published'),
        ('Completed', 'Completed'),
        ('Cancelled', 'Cancelled'),
    )
    MODE_CHOICES = (
        ('Online', 'Online'),
        ('Offline', 'Offline'),
        ('Hybrid', 'Hybrid'),
    )

    title = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    category = models.CharField(max_length=100, blank=True)
    required_skills = models.TextField(blank=True)
    difficulty_level = models.CharField(max_length=30, blank=True)
    eligibility_criteria = models.TextField(blank=True)
    registration_deadline = models.DateTimeField()
    start_date = models.DateTimeField()
    end_date = models.DateTimeField()
    mode = models.CharField(max_length=20, choices=MODE_CHOICES, default='Online')
    location = models.CharField(max_length=255, blank=True)
    organizer = models.ForeignKey(
        User,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='organized_hackathons',
    )
    banner_image = models.ImageField(upload_to='hackathons/', null=True, blank=True)
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='Draft')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ('registration_deadline', 'title')

    def __str__(self):
        return self.title


class Team(models.Model):
    TEAM_SIZE_CHOICES = (
        (1, 'Single Member'),
        (2, '2 Members'),
        (3, '3 Members'),
        (4, '4 Members'),
    )

    name = models.CharField(max_length=100, unique=True)
    code = models.CharField(max_length=6, unique=True, blank=True)
    hackathon = models.CharField(max_length=150)
    max_members = models.PositiveSmallIntegerField(
        choices=TEAM_SIZE_CHOICES,
        default=4,
    )
    hackathon_event = models.ForeignKey(
        'Hackathon',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='teams',
    )
    creator = models.ForeignKey(User, on_delete=models.CASCADE, related_name='created_teams')
    members = models.ManyToManyField(User, related_name='joined_teams')
    created_at = models.DateTimeField(auto_now_add=True)

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = self.generate_unique_code()
        super().save(*args, **kwargs)

    def generate_unique_code(self):
        while True:
            code = ''.join(random.choices(string.ascii_uppercase + string.digits, k=6))
            if not Team.objects.filter(code=code).exists():
                return code

    def __str__(self):
        return self.name


class HackathonRegistration(models.Model):
    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='registrations')
    hackathon = models.CharField(max_length=150)
    hackathon_event = models.ForeignKey(
        'Hackathon',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='registrations',
    )
    registered_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        unique_together = ('user', 'hackathon')

    def __str__(self):
        return f"{self.user.username} registered for {self.hackathon}"


class Notification(models.Model):
    NOTIFICATION_TYPES = (
        ('INFO', 'Information'),
        ('REQUEST', 'Join Request'),
    )
    STATUS_CHOICES = (
        ('PENDING', 'Pending'),
        ('ACCEPTED', 'Accepted'),
        ('REJECTED', 'Rejected'),
    )

    user = models.ForeignKey(User, on_delete=models.CASCADE, related_name='notifications')
    message = models.TextField()
    notification_type = models.CharField(max_length=20, choices=NOTIFICATION_TYPES, default='INFO')
    is_read = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    request_user = models.ForeignKey(User, on_delete=models.SET_NULL, null=True, blank=True, related_name='sent_requests')
    team = models.ForeignKey(Team, on_delete=models.SET_NULL, null=True, blank=True, related_name='join_requests')
    status = models.CharField(max_length=20, choices=STATUS_CHOICES, default='PENDING')

    def __str__(self):
        return f"Notification for {self.user.username}: {self.message[:30]}"


class TeamChatMessage(models.Model):
    team = models.ForeignKey(Team, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(User, on_delete=models.CASCADE, related_name='chat_messages')
    message = models.TextField()
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f"{self.sender.username} in {self.team.name}: {self.message[:30]}"

