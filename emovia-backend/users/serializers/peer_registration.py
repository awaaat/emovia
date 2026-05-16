"""
users/serializers/registration_peer.py

Peer application serializer.

Design principle: this is a JOB APPLICATION, not a sign-up form.
Peers are recruited via the careers section. They must:
  1. Provide full identity (first name, last name are required).
  2. Describe their lived-experience background.
  3. State which topics they have experience with.
  4. Declare their availability.
  5. Accept Terms, Privacy Policy AND the Peer Code of Conduct.
  6. Acknowledge that their application will be reviewed (no instant access).

After submission:
  - Account is created with status = APPLIED.
  - A verification email is sent (REQUIRED before any further progress).
  - A staff notification is triggered so vetting can begin.
  - The peer cannot accept sessions until:
      a) email is verified
      b) vetting is passed
      c) training is completed
      d) status is set to ACTIVE by staff

We ask these details UP FRONT (not during onboarding) because:
  - We need to vet them before they touch the platform.
  - Incomplete applications waste staff time.
  - It signals commitment — casual sign-ups drop off here.
"""
from __future__ import annotations

from django.contrib.auth.password_validation import validate_password
from django.utils import timezone
from rest_framework import serializers

from users.models import User, UserRole, AvailabilitySlot, PeerProfile


# ---------------------------------------------------------------------------
# Allowed topic tags for experience declaration
# ---------------------------------------------------------------------------
EXPERIENCE_TOPIC_CHOICES = [
    "anxiety",
    "depression",
    "grief_and_loss",
    "trauma",
    "burnout",
    "relationship_issues",
    "loneliness",
    "addiction_recovery",
    "chronic_illness",
    "caregiver_fatigue",
    "workplace_stress",
    "identity_and_self",
    "parenting",
    "financial_stress",
    "cultural_displacement",
]


class PeerApplicationSerializer(serializers.Serializer):
    """
    Full peer application form.
    All fields required unless explicitly marked optional.
    """

    # ------------------------------------------------------------------
    # Identity — required, no blanks
    # ------------------------------------------------------------------
    first_name = serializers.CharField(
        max_length=80,
        help_text="Legal first name as it will appear in the vetting process.",
    )
    last_name = serializers.CharField(
        max_length=80,
        help_text="Legal last name as it will appear in the vetting process.",
    )
    email = serializers.EmailField(
        help_text="Work or personal email. Must be verified before the application proceeds.",
    )

    # ------------------------------------------------------------------
    # Credentials
    # ------------------------------------------------------------------
    password = serializers.CharField(
        write_only=True,
        min_length=8,
        style={"input_type": "password"},
    )
    confirm_password = serializers.CharField(
        write_only=True,
        style={"input_type": "password"},
    )

    # ------------------------------------------------------------------
    # Lived-experience background
    # ------------------------------------------------------------------
    bio = serializers.CharField(
        min_length=120,
        max_length=800,
        help_text=(
            "Tell us about yourself and your lived-experience background. "
            "Minimum 120 characters. This will be reviewed by our vetting team "
            "and, once approved, shown to clients."
        ),
    )
    experience_tags = serializers.MultipleChoiceField(
        choices=EXPERIENCE_TOPIC_CHOICES,
        help_text="Select all topics you have meaningful lived experience with. At least one required.",
    )

    # ------------------------------------------------------------------
    # Availability
    # ------------------------------------------------------------------
    availability_slots = serializers.MultipleChoiceField(
        choices=AvailabilitySlot.values,
        help_text="Select all time slots you can reliably commit to. At least one required.",
    )
    max_sessions_per_week = serializers.IntegerField(
        min_value=1,
        max_value=20,
        default=5,
        help_text="Maximum number of peer support sessions you can handle per week.",
    )
    timezone = serializers.CharField(
        max_length=64,
        help_text="Your local timezone, e.g. 'Africa/Nairobi'.",
    )
    language = serializers.CharField(
        max_length=10,
        default="en",
        help_text="Primary language you will support clients in (ISO 639-1 code).",
    )

    # ------------------------------------------------------------------
    # Motivation (helps vetting team, not shown to clients)
    # ------------------------------------------------------------------
    motivation = serializers.CharField(
        min_length=80,
        max_length=1000,
        write_only=True,
        help_text=(
            "Why do you want to become a peer supporter on Emovia? "
            "Minimum 80 characters. This is only seen by the vetting team."
        ),
    )

    # ------------------------------------------------------------------
    # Referral / source
    # ------------------------------------------------------------------
    referral_source = serializers.ChoiceField(
        choices=[
            ("careers_page",       "Emovia careers page"),
            ("job_board",          "Job board (LinkedIn, Indeed, etc.)"),
            ("referred_by_peer",   "Referred by an existing peer"),
            ("social_media",       "Social media"),
            ("other",              "Other"),
        ],
        help_text="How did you hear about the peer supporter role?",
    )
    referral_detail = serializers.CharField(
        max_length=200,
        required=False,
        allow_blank=True,
        help_text="Optional: add any detail about how you found us.",
    )

    # ------------------------------------------------------------------
    # Consent — all three required
    # ------------------------------------------------------------------
    terms_accepted = serializers.BooleanField()
    privacy_accepted = serializers.BooleanField()
    code_of_conduct_accepted = serializers.BooleanField(
        help_text="Peer supporters must read and accept the Peer Code of Conduct.",
    )
    background_check_consent = serializers.BooleanField(
        help_text=(
            "I consent to Emovia conducting a background check as part of the "
            "peer vetting process."
        ),
    )

    # ------------------------------------------------------------------
    # Field-level validation
    # ------------------------------------------------------------------

    def validate_email(self, value: str) -> str:
        value = value.lower().strip()
        if User.objects.filter(email=value).exists():
            raise serializers.ValidationError(
                "An account with this email address already exists."
            )
        return value

    def validate_first_name(self, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError(
                "First name must be at least 2 characters."
            )
        return value

    def validate_last_name(self, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise serializers.ValidationError(
                "Last name must be at least 2 characters."
            )
        return value

    def validate_password(self, value: str) -> str:
        validate_password(value)
        return value

    def validate_experience_tags(self, value) -> list[str]:
        tags = list(value)
        if not tags:
            raise serializers.ValidationError(
                "Please select at least one area of lived experience."
            )
        return tags

    def validate_availability_slots(self, value) -> list[str]:
        slots = list(value)
        if not slots:
            raise serializers.ValidationError(
                "Please select at least one availability slot."
            )
        return slots

    def validate_terms_accepted(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError(
                "You must accept the Terms of Service."
            )
        return value

    def validate_privacy_accepted(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError(
                "You must accept the Privacy Policy."
            )
        return value

    def validate_code_of_conduct_accepted(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError(
                "You must accept the Peer Code of Conduct to apply."
            )
        return value

    def validate_background_check_consent(self, value: bool) -> bool:
        if not value:
            raise serializers.ValidationError(
                "Background check consent is required to proceed with your application."
            )
        return value

    # ------------------------------------------------------------------
    # Cross-field validation
    # ------------------------------------------------------------------

    def validate(self, attrs: dict) -> dict:
        if attrs["password"] != attrs["confirm_password"]:
            raise serializers.ValidationError(
                {"confirm_password": "Passwords do not match."}
            )
        return attrs

    # ------------------------------------------------------------------
    # Creation
    # ------------------------------------------------------------------

    def create(self, validated_data: dict) -> User:
        now = timezone.now()

        # Extract non-User fields before creating the user
        bio                      = validated_data["bio"]
        experience_tags          = validated_data["experience_tags"]
        availability_slots       = validated_data["availability_slots"]
        max_sessions_per_week    = validated_data["max_sessions_per_week"]
        timezone_val             = validated_data["timezone"]
        language                 = validated_data["language"]
        motivation               = validated_data["motivation"]
        referral_source          = validated_data["referral_source"]
        referral_detail          = validated_data.get("referral_detail", "")
        terms_accepted           = validated_data["terms_accepted"]
        privacy_accepted         = validated_data["privacy_accepted"]
        code_of_conduct_accepted = validated_data["code_of_conduct_accepted"]
        # background_check_consent is stored as a vetting note

        user = User.objects.create_user(
            email      = validated_data["email"],
            password   = validated_data["password"],
            role       = UserRole.PEER,
            first_name = validated_data["first_name"],
            last_name  = validated_data["last_name"],
            # is_verified = False by default; enforced before going active
        )

        # PeerProfile is created by post_save signal on User.
        profile: PeerProfile = user.peer_profile
        profile.bio                   = bio
        profile.experience_tags       = "|".join(sorted(experience_tags))
        profile.availability_slots    = "|".join(sorted(availability_slots))
        profile.max_sessions_per_week = max_sessions_per_week
        profile.timezone              = timezone_val
        profile.language              = language

        # Consent timestamps
        if terms_accepted:
            profile.terms_accepted_at = now
        if privacy_accepted:
            profile.privacy_accepted_at = now
        if code_of_conduct_accepted:
            profile.code_of_conduct_accepted_at = now

        # Store motivation + referral in vetting_notes for staff review
        profile.vetting_notes = (
            f"--- APPLICATION NOTES ---\n"
            f"Motivation:\n{motivation}\n\n"
            f"Referral source: {referral_source}"
            + (f" ({referral_detail})" if referral_detail else "")
            + "\n\nBackground check consent: YES"
        )

        # status defaults to APPLIED (set in PeerProfile model default)
        profile.save()

        return user