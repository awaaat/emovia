"""
seed.py — Emovia platform comprehensive test data seeder.
"""

import uuid
import random
import datetime
from decimal import Decimal

from django.utils import timezone
from django.contrib.auth import get_user_model

User = get_user_model()

# =============================================================================
# HELPERS
# =============================================================================

def now():
    return timezone.now()

def days_ago(n):
    return now() - datetime.timedelta(days=n)

def hours_ago(n):
    return now() - datetime.timedelta(hours=n)

def hours_from_now(n):
    return now() + datetime.timedelta(hours=n)

def days_from_now(n):
    return now() + datetime.timedelta(days=n)

def rand_confidence():
    return round(random.uniform(0.55, 0.99), 2)

def rand_bool():
    return random.choice([True, False])

TOPICS = ["anxiety", "depression", "grief", "relationships", "stress",
          "loneliness", "trauma", "self_care", "anger", "burnout"]

# Real-looking people data
PEOPLE = [
    ("Sarah", "Mitchell", "sarah.mitchell"),
    ("James", "Okonkwo", "james.okonkwo"),
    ("Amara", "Ndiaye", "amara.ndiaye"),
    ("Daniel", "Torres", "daniel.torres"),
    ("Priya", "Sharma", "priya.sharma"),
    ("Liam", "O'Brien", "liam.obrien"),
    ("Fatima", "Al-Hassan", "fatima.alhassan"),
    ("Marcus", "Johnson", "marcus.johnson"),
    ("Chloe", "Dubois", "chloe.dubois"),
    ("Ethan", "Kamau", "ethan.kamau"),
    ("Zoe", "Andersen", "zoe.andersen"),
    ("Rafael", "Mendes", "rafael.mendes"),
    ("Aisha", "Patel", "aisha.patel"),
    ("Noah", "Williams", "noah.williams"),
    ("Ingrid", "Bergström", "ingrid.bergstrom"),
    ("Kofi", "Asante", "kofi.asante"),
    ("Maya", "Rosenberg", "maya.rosenberg"),
    ("Lucas", "Ferreira", "lucas.ferreira"),
    ("Hana", "Nakamura", "hana.nakamura"),
    ("Omar", "Farouk", "omar.farouk"),
]

PEER_PEOPLE = [
    ("Grace", "Wanjiku", "grace.wanjiku"),
    ("David", "Osei", "david.osei"),
    ("Nina", "Castillo", "nina.castillo"),
    ("Aaron", "Levy", "aaron.levy"),
    ("Sana", "Mirza", "sana.mirza"),
    ("Tobias", "Müller", "tobias.muller"),
]

DOMAINS = ["gmail.com", "yahoo.com", "outlook.com", "icloud.com", "protonmail.com"]

BIOS = [
    "I've lived through anxiety and depression and found my way back. Here to walk alongside others on their journey.",
    "Grief taught me more about life than anything else. I'm a patient, non-judgmental listener.",
    "Recovered from burnout after 10 years in finance. I understand the weight of pressure and silence.",
    "As someone who's navigated trauma and PTSD, I believe in the power of being truly heard.",
    "I went through a painful divorce and rebuilt myself. I'm here for anyone going through life transitions.",
    "Mental health advocate who has personally battled depression. Real talk, no judgment.",
]

print("=" * 60)
print("🌱  Emovia DB Seeder")
print("=" * 60)


# =============================================================================
# 1. USERS
# =============================================================================
print("\n[1/15] Users …")

from users.models.base import UserRole
from users.models.client import ClientProfile, AnonymityLevel
from users.models.peer import PeerProfile, PeerStatus

# Admin
admin, _ = User.objects.get_or_create(
    email="admin@emovia.dev",
    defaults=dict(role=UserRole.ADMIN, is_staff=True, is_superuser=True,
                  first_name="Alex", last_name="Morgan", is_verified=True),
)
admin.set_password("admin1234")
admin.save()

# Peers
peer_users = []
statuses = list(PeerStatus.values)
for i, status in enumerate(statuses):
    first, last, username = PEER_PEOPLE[i % len(PEER_PEOPLE)]
    domain = random.choice(DOMAINS)
    email = f"{username}@{domain}"
    u, _ = User.objects.get_or_create(
        email=email,
        defaults=dict(
            role=UserRole.PEER,
            first_name=first,
            last_name=last,
            is_verified=(status == PeerStatus.ACTIVE),
        ),
    )
    u.set_password("peer1234")
    u.save()
    pp, _ = PeerProfile.objects.get_or_create(user=u)
    pp.status = status
    pp.display_name = f"{first} {last[0]}."
    pp.bio = random.choice(BIOS)
    pp.experience_tags = "|".join(random.sample(TOPICS, 3))
    pp.timezone = random.choice(["America/New_York", "Europe/London", "Africa/Nairobi", "Asia/Tokyo"])
    pp.language = "en"
    pp.is_available_now = (status == PeerStatus.ACTIVE and rand_bool())
    pp.accepts_vent_sessions = (i % 2 == 0)
    pp.total_sessions = random.randint(0, 150)
    pp.average_rating = Decimal(str(round(random.uniform(3.5, 5.0), 2)))
    pp.total_ratings = random.randint(0, pp.total_sessions)
    pp.terms_version = "2024-01"
    pp.privacy_version = "2024-01"
    pp.code_of_conduct_version = "2024-01"
    pp.onboarding_complete = (status != PeerStatus.APPLIED)
    pp.save()
    peer_users.append(u)

active_peer = next((u for u in peer_users if u.peer_profile.status == PeerStatus.ACTIVE), peer_users[0]).peer_profile
inactive_peer = next((u for u in peer_users if u.peer_profile.status == PeerStatus.SUSPENDED), peer_users[1]).peer_profile

# Clients
client_users = []
for i in range(10):
    first, last, username = PEOPLE[i]
    domain = random.choice(DOMAINS)
    email = f"{username}@{domain}"
    u, _ = User.objects.get_or_create(
        email=email,
        defaults=dict(
            role=UserRole.CLIENT,
            first_name=first,
            last_name=last,
            is_verified=(i < 8),
        ),
    )
    u.set_password("client1234")
    u.save()
    cp, _ = ClientProfile.objects.get_or_create(user=u)
    cp.display_name = f"{first} {last[0]}." if i > 2 else ""
    cp.anonymity = list(AnonymityLevel.values)[i % 3]
    cp.topic_tags = "|".join(random.sample(TOPICS, random.randint(1, 4)))
    cp.timezone = random.choice(["America/New_York", "Europe/London", "Africa/Nairobi", "Asia/Tokyo"])
    cp.total_sessions = random.randint(0, 30)
    cp.onboarding_complete = (i < 8)
    cp.terms_version = "2024-01" if i < 9 else ""
    cp.privacy_version = "2024-01" if i < 9 else ""
    cp.terms_accepted_at = days_ago(random.randint(10, 200)) if i < 9 else None
    cp.privacy_accepted_at = cp.terms_accepted_at
    cp.save()
    client_users.append(u)

# Soft-deleted client
first, last, username = PEOPLE[10]
deleted_client, _ = User.objects.get_or_create(
    email=f"{username}@{random.choice(DOMAINS)}",
    defaults=dict(role=UserRole.CLIENT, first_name=first, last_name=last),
)
if not deleted_client.is_deleted:
    deleted_client.soft_delete()

print(f"   ✓ {User.objects.count()} users")
print("   Peer login:   " + peer_users[0].email + " / peer1234")
print("   Client login: " + client_users[0].email + " / client1234")


# =============================================================================
# 2. MATCHING
# =============================================================================
print("\n[2/15] Matching …")

from matching.models.models import MatchSession, MatchQueue, MatchAttempt, MatchStatus, MatchType

sessions = []
for i in range(15):
    client = random.choice(client_users[:8]).client_profile
    peer = active_peer if random.choice([True, False]) else random.choice(peer_users[:3]).peer_profile
    session = MatchSession.objects.create(
        client=client,
        peer=peer,
        match_type=random.choice([MatchType.STANDARD, MatchType.VENT]),
        topic=random.choice(TOPICS),
        status=MatchStatus.COMPLETED,
        match_confidence=rand_confidence(),
        expires_at=hours_ago(random.randint(1, 48)),
        accepted_at=hours_ago(random.randint(2, 50)),
        started_at=hours_ago(random.randint(1, 49)),
        ended_at=hours_ago(random.randint(0, 48)),
        session_duration_seconds=random.randint(300, 3600),
        message_count=random.randint(10, 200),
        client_rating=Decimal(str(round(random.uniform(3, 5), 1))),
        peer_rating=Decimal(str(round(random.uniform(3, 5), 1))),
    )
    sessions.append(session)

for i in range(5):
    client = random.choice(client_users[:5]).client_profile
    session = MatchSession.objects.create(
        client=client,
        peer=active_peer,
        match_type=MatchType.STANDARD,
        topic=random.choice(TOPICS),
        status=MatchStatus.ACTIVE,
        match_confidence=rand_confidence(),
        expires_at=days_from_now(1),
        accepted_at=hours_ago(random.randint(1, 5)),
        started_at=hours_ago(random.randint(1, 3)),
    )
    sessions.append(session)

for i in range(8):
    client = random.choice(client_users[5:8]).client_profile
    session = MatchSession.objects.create(
        client=client,
        match_type=MatchType.STANDARD if i % 3 else MatchType.VENT,
        topic=random.choice(TOPICS),
        status=MatchStatus.MATCHED,
        match_confidence=rand_confidence(),
        expires_at=hours_from_now(2),
    )
    sessions.append(session)

for session in sessions[:10]:
    for j in range(random.randint(1, 3)):
        MatchAttempt.objects.create(
            session=session,
            peer=active_peer if j == 0 else None,
            status=random.choice(['matched', 'declined', 'expired']),
            confidence_score=rand_confidence(),
            response_time_ms=random.randint(500, 5000),
            created_at=session.created_at - datetime.timedelta(minutes=random.randint(1, 10)),
            resolved_at=session.created_at,
        )

for i in range(3):
    MatchQueue.objects.get_or_create(
        client=client_users[i].client_profile,
        defaults=dict(
            topic=random.choice(TOPICS),
            priority=random.choice([1, 2, 3]),
            expires_at=hours_from_now(5),
            is_active=True,
        )
    )

print(f"   ✓ {MatchSession.objects.count()} sessions, {MatchAttempt.objects.count()} attempts")


# =============================================================================
# 3. ROOMS
# =============================================================================
print("\n[3/15] Rooms …")

from rooms.models.models import Room, Message, MessageReceipt, ReceiptStatus, MessageType
from rooms.models.models import CallSession, CallStatus, CallType, CallSignal, SignalType

rooms = []
for session in sessions[:12]:
    room, _ = Room.objects.get_or_create(
        room_id=session.room_id,
        defaults={
            'client': session.client.user,
            'peer': session.peer.user if session.peer else client_users[0],
            'status': 'closed' if session.status == 'completed' else 'active',
            'opened_at': session.started_at,
            'closed_at': session.ended_at,
            'message_count': session.message_count,
            'session_duration_seconds': session.session_duration_seconds,
        }
    )
    rooms.append(room)

SAMPLE_MESSAGES = [
    "Hey, I just wanted to say I've been really struggling lately.",
    "That makes total sense. Can you tell me a bit more about what's been going on?",
    "It's mostly work stress but it's spilling into everything else.",
    "I hear you. That sounds exhausting. How long has this been building up?",
    "A few months honestly. I thought I could push through it.",
    "It takes courage to reach out. You don't have to push through alone.",
    "I just feel like no one really gets it, you know?",
    "I get it more than you might think. What does a typical day look like for you right now?",
    "Wake up dreading the day, get through meetings, come home drained.",
    "That cycle is really draining. Have you been able to do anything for yourself lately?",
    "Not really. I used to run but I haven't in weeks.",
    "Movement can really help. Even a short walk. No pressure though.",
    "Yeah maybe. I just feel stuck.",
    "Feeling stuck is a sign something needs to change, not that you're broken.",
    "That actually helps to hear.",
    "I'm glad. What feels like the heaviest part right now?",
]

for room in rooms[:10]:
    for i in range(random.randint(5, 50)):
        sender = room.client if rand_bool() else room.peer
        msg = Message.objects.create(
            room=room,
            sender=sender,
            message_type=MessageType.TEXT,
            content=SAMPLE_MESSAGES[i % len(SAMPLE_MESSAGES)],
            created_at=hours_ago(random.randint(1, 24)),
        )
        for user in [room.client, room.peer]:
            MessageReceipt.objects.create(
                message=msg,
                user=user,
                status=ReceiptStatus.READ if rand_bool() else ReceiptStatus.DELIVERED,
            )

for room in rooms:
    Message.objects.create(
        room=room,
        sender=None,
        message_type=MessageType.SYSTEM,
        content=f"Session started at {room.opened_at.strftime('%H:%M')}",
        created_at=room.opened_at or now(),
    )

for room in rooms[:5]:
    call = CallSession.objects.create(
        room=room,
        initiator=room.client,
        call_type=random.choice([CallType.AUDIO, CallType.VIDEO]),
        status=CallStatus.ENDED,
        started_at=hours_ago(1),
        ended_at=hours_ago(0.5),
    )
    CallSignal.objects.create(call=call, sender=room.client, signal_type=SignalType.OFFER, payload={'sdp': 'mock_sdp_offer'})
    CallSignal.objects.create(call=call, sender=room.peer, signal_type=SignalType.ANSWER, payload={'sdp': 'mock_sdp_answer'})

print(f"   ✓ {Room.objects.count()} rooms, {Message.objects.count()} messages")


# =============================================================================
# 4. JOURNAL
# =============================================================================
print("\n[4/15] Journal …")

from journal.models.models import (
    JournalEntry, JournalTag, MoodLog, JournalSettings,
    JournalPrompt, PromptCategory, JournalStreak
)

for client in client_users[:8]:
    JournalSettings.objects.update_or_create(
        client=client,
        defaults={
            'ai_reflection_enabled': rand_bool(),
            'streak_goal': random.choice([7, 14, 30]),
            'reminder_time': datetime.time(random.randint(18, 21), 0) if rand_bool() else None,
        }
    )

prompts = []
prompt_texts = [
    "What's been on your mind today?",
    "Describe a moment you felt at peace recently.",
    "What are three things you're grateful for?",
    "What's one small win you had this week?",
    "How are you really feeling right now?",
    "What would you say to a friend who was struggling like you?",
]
for i, text in enumerate(prompt_texts):
    p, _ = JournalPrompt.objects.get_or_create(
        text=text,
        defaults={
            'category': random.choice([c[0] for c in PromptCategory.choices]),
            'is_active': True,
            'is_featured': i < 2,
            'sort_order': i,
        }
    )
    prompts.append(p)

for client in client_users[:6]:
    JournalStreak.objects.get_or_create(
        client=client,
        defaults={
            'current_streak': random.randint(0, 30),
            'longest_streak': random.randint(5, 45),
            'last_entry_date': days_ago(random.randint(0, 3)),
            'total_entries': random.randint(5, 50),
            'total_words': random.randint(500, 5000),
        }
    )

JOURNAL_BODIES = [
    "Today was harder than I expected. I woke up with that familiar weight in my chest and couldn't shake it through most of the morning. I tried the breathing exercise and it helped a little. I'm proud I got out of bed.",
    "Had a really good call with my sister today. It reminded me that I'm not as alone as I sometimes feel. The anxiety was lower than usual. I even made dinner from scratch which felt like a win.",
    "Work was overwhelming again. Three deadlines colliding and my manager keeps adding things. I notice I go quiet when I'm stressed instead of asking for help. I want to work on that.",
    "Couldn't sleep last night. My mind kept replaying that argument from last week. I know I need to let it go but it's easier said than done. Writing this helps though.",
    "Went for a walk this morning. First time in two weeks. The air was cold and it woke me up in the best way. Small things matter more than I give them credit for.",
    "Feeling grateful today. My friend checked in on me out of nowhere and it meant everything. Sometimes people show up right when you need them.",
    "Therapy session was tough today. We talked about my childhood and I cried more than I expected. But I feel lighter now, like something got unstuck.",
    "I've been numbing myself with screens again. I know it's avoidance. Tomorrow I want to sit with the discomfort instead of running from it.",
]

entries = []
for client in client_users[:10]:
    for i in range(random.randint(1, 10)):
        entry = JournalEntry.objects.create(
            client=client,
            title=f"{random.choice(['Reflection', 'Today', 'Thoughts', 'Check-in', 'Processing'])} — {days_ago(i).strftime('%b %d')}",
            body=random.choice(JOURNAL_BODIES),
            word_count=random.randint(80, 300),
            written_at=days_ago(random.randint(1, 60)),
            used_prompt=random.choice(prompts) if rand_bool() else None,
            ai_reflection=random.choice([
                "It sounds like you're being really kind to yourself today. That matters.",
                "Noticing your patterns is the first step to changing them. Well done for writing this.",
                "You're carrying a lot. It's okay to put some of it down.",
                "",
            ]),
        )
        entries.append(entry)
        MoodLog.objects.create(
            client=client,
            entry=entry if rand_bool() else None,
            mood_score=random.randint(1, 10),
            energy_level=random.randint(1, 10),
            context=random.choice(['morning', 'evening', 'after_session']),
            logged_at=entry.written_at,
        )

for client in client_users[:6]:
    for tag_name in ['reflection', 'gratitude', 'anxiety', 'progress']:
        JournalTag.objects.get_or_create(client=client, name=tag_name, defaults={'color_hex': '#6C63FF'})

print(f"   ✓ {JournalEntry.objects.count()} entries, {MoodLog.objects.count()} moods")


# =============================================================================
# 5. GAMIFICATION
# =============================================================================
print("\n[5/15] Gamification …")

from gamification.models.models import (
    BadgeDefinition, UserBadge, MilestoneDefinition, UserMilestone,
    UserStreak, StreakType, XPEvent, UserLevel, BadgeCategory, BadgeRarity, BadgeRole
)

badges = []
badge_data = [
    ('first_session', 'First Session', 'Completed your first support session', BadgeCategory.PEER_SESSIONS, BadgeRarity.COMMON, BadgeRole.ANY, 50, 1),
    ('ten_sessions', 'Ten Sessions', 'Completed 10 support sessions', BadgeCategory.PEER_SESSIONS, BadgeRarity.UNCOMMON, BadgeRole.ANY, 100, 10),
    ('helper_heart', 'Helper Heart', 'Helped 5 different clients', BadgeCategory.PEER_SESSIONS, BadgeRarity.RARE, BadgeRole.PEER, 150, 5),
    ('vent_master', 'Vent Master', 'Handled 10 vent sessions', BadgeCategory.PEER_SPECIALISATION, BadgeRarity.RARE, BadgeRole.PEER, 200, 10),
    ('consistency', 'Consistency King', '7 day availability streak', BadgeCategory.PEER_AVAILABILITY, BadgeRarity.UNCOMMON, BadgeRole.PEER, 75, 7),
    ('wellness_warrior', 'Wellness Warrior', '5 journal entries in a week', BadgeCategory.CLIENT_CONSISTENCY, BadgeRarity.UNCOMMON, BadgeRole.CLIENT, 60, 5),
]

for key, name, desc, cat, rarity, role, xp, threshold in badge_data:
    b, _ = BadgeDefinition.objects.get_or_create(
        badge_key=key,
        defaults={'name': name, 'description': desc, 'category': cat, 'rarity': rarity,
                  'role': role, 'xp_reward': xp, 'threshold_value': threshold, 'is_active': True}
    )
    badges.append(b)

for user in client_users[:5] + peer_users[:3]:
    for badge in random.sample(badges, min(3, len(badges))):
        UserBadge.objects.get_or_create(user=user, badge=badge, defaults={'awarded_at': days_ago(random.randint(1, 90))})

MilestoneDefinition.objects.get_or_create(
    milestone_key='first_session_milestone',
    defaults={'name': 'First Session', 'description': 'Reached your first support session',
              'milestone_type': 'peer_session_count', 'role': BadgeRole.ANY,
              'threshold_value': 1, 'xp_reward': 50, 'is_active': True}
)

for user in client_users + peer_users:
    for i in range(random.randint(1, 15)):
        XPEvent.objects.create(
            user=user,
            event_type=random.choice(['session_completed', 'session_highly_rated', 'feedback_given']),
            xp_delta=random.randint(25, 200),
            occurred_at=days_ago(random.randint(1, 60)),
        )

for user in client_users + peer_users:
    total_xp = sum(e.xp_delta for e in XPEvent.objects.filter(user=user))
    from gamification.models.models import level_for_xp, LEVEL_NAMES
    level = level_for_xp(total_xp)
    UserLevel.objects.update_or_create(
        user=user,
        defaults={'total_xp': total_xp, 'current_level': level,
                  'level_name': LEVEL_NAMES[level] if level < len(LEVEL_NAMES) else LEVEL_NAMES[-1]}
    )

for peer in peer_users[:4]:
    UserStreak.objects.get_or_create(
        user=peer, streak_type=StreakType.PEER_DAILY_AVAILABILITY,
        defaults={'current_streak': random.randint(1, 14), 'is_active': True}
    )

print(f"   ✓ {UserBadge.objects.count()} badges awarded")


# =============================================================================
# 6. NOTIFICATIONS
# =============================================================================
print("\n[6/15] Notifications …")

from notifications.models.models import (
    Notification, NotificationPreference, NotificationType,
    NotificationPriority, PushToken, PushPlatform
)

for user in client_users[:5] + peer_users[:3]:
    for notif_type in [NotificationType.MATCH_FOUND, NotificationType.NEW_MESSAGE]:
        NotificationPreference.objects.get_or_create(
            user=user, notification_type=notif_type, channel='in_app',
            defaults={'enabled': rand_bool()}
        )

NOTIF_TITLES = [
    "Someone is ready to connect with you",
    "You have a new message",
    "Your session starts in 15 minutes",
    "Great job keeping your streak!",
    "A peer has accepted your request",
    "Your journal reflection is ready",
]

for user in client_users + peer_users:
    for i in range(random.randint(0, 8)):
        Notification.objects.create(
            recipient=user,
            notification_type=random.choice([t[0] for t in NotificationType.choices]),
            priority=random.choice([p[0] for p in NotificationPriority.choices]),
            title=random.choice(NOTIF_TITLES),
            body="Head to your dashboard to see what's new.",
            is_read=rand_bool(),
            created_at=hours_ago(random.randint(1, 168)),
        )

for user in client_users[:3]:
    PushToken.objects.get_or_create(
        user=user,
        token=f"fcm_{user.id}_{uuid.uuid4().hex[:16]}",
        defaults={'platform': random.choice([p[0] for p in PushPlatform.choices]), 'is_active': True}
    )

print(f"   ✓ {Notification.objects.count()} notifications")


# =============================================================================
# 7. RESOURCES
# =============================================================================
print("\n[7/15] Resources …")

from resources.models.models import (
    Resource, ResourceCategory, ResourceType, ResourceTopic,
    UserResourceProgress, ResourceFeedback, CrisisHotline
)

cat, _ = ResourceCategory.objects.get_or_create(
    name="Anxiety Management", slug="anxiety-management",
    defaults={'description': 'Resources for managing anxiety', 'is_active': True}
)

resources = []
resource_titles = [
    ("5-4-3-2-1 Grounding Technique", ResourceType.ARTICLE, "A simple grounding exercise for anxiety"),
    ("Box Breathing", ResourceType.VIDEO, "Learn the 4x4 breathing technique"),
    ("Crisis Helpline", ResourceType.EXTERNAL_LINK, "24/7 support when you need it most"),
    ("Journaling for Mental Health", ResourceType.EXERCISE, "Guided journaling prompts"),
]
for title, rtype, summary in resource_titles:
    r, _ = Resource.objects.get_or_create(
        title=title, slug=title.lower().replace(' ', '-'),
        defaults={'summary': summary, 'content': f"{title} — {summary}",
                  'resource_type': rtype, 'topics': [ResourceTopic.ANXIETY, ResourceTopic.SELF_CARE],
                  'is_published': True, 'published_at': days_ago(random.randint(1, 180)),
                  'estimated_minutes': random.randint(5, 20), 'is_crisis_resource': 'crisis' in title.lower()}
    )
    resources.append(r)

for client in client_users[:6]:
    for resource in resources[:3]:
        UserResourceProgress.objects.get_or_create(
            user=client, resource=resource,
            defaults={'status': random.choice(['not_started', 'in_progress', 'completed'])}
        )

CrisisHotline.objects.get_or_create(country_code="US", defaults={'name': "988 Suicide & Crisis Lifeline", 'phone_number': "988", 'is_24h': True, 'is_active': True})
CrisisHotline.objects.get_or_create(country_code="KE", defaults={'name': "Kenya Red Cross", 'phone_number': "1199", 'is_24h': True, 'is_active': True})

print(f"   ✓ {Resource.objects.count()} resources")


# =============================================================================
# 8. ORGANIZATIONS
# =============================================================================
print("\n[8/15] Organizations …")

from organizations.models import Organization, OrganizationMembership, OrganizationRole

org, _ = Organization.objects.get_or_create(
    slug="acme-university",
    defaults={'name': "Acme University", 'tier': 'professional', 'is_active': True,
              'max_users': 500, 'max_peers': 50, 'max_clients': 400}
)

for i, user in enumerate(client_users[:3] + peer_users[:2]):
    role = OrganizationRole.PEER if user.role == UserRole.PEER else OrganizationRole.CLIENT
    OrganizationMembership.objects.get_or_create(
        organization=org, user=user,
        defaults={'role': role, 'is_active': True, 'joined_at': days_ago(random.randint(1, 60))}
    )

print(f"   ✓ {Organization.objects.count()} orgs, {OrganizationMembership.objects.count()} members")


# =============================================================================
# 9. ANALYTICS
# =============================================================================
print("\n[9/15] Analytics …")

from analytics.models.models import (
    PlatformEvent, EventType, SessionAnalytics,
    PeerAnalytics, ClientAnalytics, DailyMetrics
)

for user in client_users + peer_users:
    for i in range(random.randint(1, 5)):
        PlatformEvent.objects.create(
            event_type=random.choice([e[0] for e in EventType.choices if e[0] != 'notification_sent']),
            actor=user, actor_role=user.role,
            occurred_at=days_ago(random.randint(1, 30)),
        )

for session in sessions[:10]:
    SessionAnalytics.objects.create(
        session_id=session.id,
        client=session.client.user,
        peer=session.peer.user if session.peer else None,
        topic=session.topic,
        duration_seconds=session.session_duration_seconds,
        message_count=session.message_count,
        client_rating=session.client_rating,
        peer_rating=session.peer_rating,
        created_at=session.created_at,
    )

for peer in peer_users[:5]:
    PeerAnalytics.objects.update_or_create(
        peer=peer,
        defaults={'total_sessions': random.randint(10, 100), 'total_duration_hours': random.randint(10, 200),
                  'average_rating': round(random.uniform(4.0, 4.9), 2), 'total_ratings': random.randint(5, 50)}
    )

for client in client_users[:8]:
    ClientAnalytics.objects.update_or_create(
        client=client,
        defaults={'total_sessions': random.randint(1, 30), 'total_duration_hours': random.randint(1, 60),
                  'average_rating_given': round(random.uniform(4.0, 5.0), 2)}
    )

print(f"   ✓ {PlatformEvent.objects.count()} events")


# =============================================================================
# 10. MODERATION
# =============================================================================
print("\n[10/15] Moderation …")

from moderation.models import ContentReport, ReportCategory, ModerationFlag, FlagSeverity

for i in range(5):
    ContentReport.objects.create(
        reporter=random.choice(client_users[:3]),
        reported_user=random.choice(peer_users[:2]),
        category=random.choice([c[0] for c in ReportCategory.choices]),
        description=random.choice([
            "The peer made an inappropriate comment about my situation.",
            "I felt pressured during the session.",
            "Some messages felt unprofessional.",
        ]),
        status=random.choice(['pending', 'in_review', 'resolved']),
        created_at=days_ago(random.randint(1, 14)),
    )

for i in range(8):
    ModerationFlag.objects.create(
        source=random.choice(['ai_model', 'keyword', 'heuristic']),
        severity=random.choice([s[0] for s in FlagSeverity.choices]),
        user=random.choice(peer_users[:3]),
        rule_name="harassment_keywords",
        confidence=rand_confidence(),
        auto_hidden=rand_bool(),
        created_at=hours_ago(random.randint(1, 72)),
    )

print(f"   ✓ {ContentReport.objects.count()} reports, {ModerationFlag.objects.count()} flags")


# =============================================================================
# 11. TRIAGE
# =============================================================================
print("\n[11/15] Triage …")

from triage.models.assessment import TriageAssessment, RiskLevel, TriggerSource

for user in client_users[:6]:
    for i in range(random.randint(1, 3)):
        TriageAssessment.objects.create(
            user=user,
            trigger_source=random.choice([s[0] for s in TriggerSource.choices]),
            algorithmic_risk=random.choice([r[0] for r in RiskLevel.choices]),
            confidence_score=rand_confidence(),
            risk_factors=random.sample(['anxiety', 'depression', 'loneliness'], random.randint(1, 2)),
            resolution_status=random.choice(['open', 'resolved']),
            created_at=days_ago(random.randint(1, 20)),
        )

print(f"   ✓ {TriageAssessment.objects.count()} assessments")


# =============================================================================
# 12. AI
# =============================================================================
print("\n[12/15] AI Processing …")

from ai.models.models import (
    AIProcessingTask, ProcessingStatus, AIEmotionDetection,
    EmotionLabel, AIRiskFlag, RiskFlagType
)

for user in client_users[:5]:
    task, _ = AIProcessingTask.objects.get_or_create(
        source_type='journal_entry', source_id=uuid.uuid4(),
        defaults={'user': user, 'status': random.choice(['completed', 'completed', 'failed'])}
    )
    AIEmotionDetection.objects.create(
        task=task, user=user,
        emotions=[{'label': 'anxiety', 'confidence': 0.85}],
        primary_emotion=EmotionLabel.ANXIETY,
        overall_sentiment_score=round(random.uniform(-0.5, 0.5), 2),
        created_at=now(),
    )
    if rand_bool():
        AIRiskFlag.objects.create(
            task=task, user=user, flag_type=RiskFlagType.SELF_HARM,
            confidence=rand_confidence(), escalated_to_triage=rand_bool(), created_at=now(),
        )

print(f"   ✓ {AIProcessingTask.objects.count()} AI tasks")


# =============================================================================
# 13. LICENSING
# =============================================================================
print("\n[13/15] Licensing …")

from licensing.models.models import Product, License, LicenseType, LicenseStatus, LicenseActivation

product, _ = Product.objects.get_or_create(
    slug="emovia-enterprise",
    defaults={'name': "Emovia Enterprise", 'version': "2.0", 'default_max_users': 1000,
              'default_max_peers': 200, 'default_max_clients': 800, 'is_active': True}
)

license_obj, _ = License.objects.get_or_create(
    license_key="ENT-2024-001",
    defaults={'customer_name': "Acme University", 'customer_email': "admin@acme.edu",
              'product': product, 'license_type': LicenseType.SUBSCRIPTION,
              'valid_from': now(), 'valid_until': days_from_now(365),
              'status': LicenseStatus.ACTIVE, 'max_users': 500, 'max_peers': 50,
              'max_clients': 400, 'enabled_features': ['ai_analysis', 'journal', 'matching', 'analytics']}
)

LicenseActivation.objects.get_or_create(
    license=license_obj, instance_id="server-01",
    defaults={'activation_code': uuid.uuid4().hex[:16].upper(), 'hostname': "api.emovia.com",
              'status': 'active', 'activated_at': now()}
)

print(f"   ✓ {License.objects.count()} licenses, {LicenseActivation.objects.count()} activations")


# =============================================================================
# 14. PAYMENTS
# =============================================================================
print("\n[14/15] Payments …")
print("   ✓ (Payments app — no models defined)")


# =============================================================================
# 15. SUMMARY
# =============================================================================
print("\n" + "=" * 60)
print("✅  Seeding complete!")
print("=" * 60)
print(f"\n📊 Summary:")
print(f"   • Users: {User.objects.count()} (admins, peers, clients)")
print(f"   • Match sessions: {MatchSession.objects.count()}")
print(f"   • Rooms: {Room.objects.count()} | Messages: {Message.objects.count()}")
print(f"   • Journal entries: {JournalEntry.objects.count()}")
print(f"   • Notifications: {Notification.objects.count()}")
print(f"   • Resources: {Resource.objects.count()}")
print(f"   • Badges awarded: {UserBadge.objects.count()}")
print(f"   • XP Events: {XPEvent.objects.count()}")
print(f"   • Reports & Flags: {ContentReport.objects.count() + ModerationFlag.objects.count()}")
print(f"   • Triage assessments: {TriageAssessment.objects.count()}")
print(f"   • AI tasks: {AIProcessingTask.objects.count()}")
print("\n🔐 Test credentials:")
print("   Admin:   admin@emovia.dev / admin1234")
print(f"   Client:  {client_users[0].email} / client1234")
print(f"   Peer:    {peer_users[0].email} / peer1234")
print("\n✨ Ready for testing!")