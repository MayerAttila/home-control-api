from django.db import models
from django.contrib.auth.models import User


class Membership(models.Model):
    user = models.OneToOneField(User, on_delete=models.CASCADE)
    profile = models.CharField(max_length=32, unique=True, null=True)
    rights = models.JSONField(default=dict)
    failures = models.PositiveIntegerField(default=0)
    locked = models.PositiveBigIntegerField(default=0)
