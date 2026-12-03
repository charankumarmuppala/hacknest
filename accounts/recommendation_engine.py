import re
from django.utils import timezone


SKILL_MATCH_WEIGHT = 0.60
CATEGORY_MATCH_WEIGHT = 0.20
ACADEMIC_MATCH_WEIGHT = 0.10
DIFFICULTY_MATCH_WEIGHT = 0.10


def normalize_skills(value):
    if not value:
        return set()
    tokens = re.split(r'[,;/|\n]+', str(value).lower())
    skills = set()
    for token in tokens:
        normalized = re.sub(r'\s+', ' ', token.strip())
        if normalized:
            skills.add(normalized)
    return skills


def calculate_skill_match(profile, hackathon):
    student_skills = normalize_skills(profile.skills)
    required_skills = normalize_skills(hackathon.required_skills)
    if not student_skills or not required_skills:
        return 0.0, []

    matched = set()
    for required in required_skills:
        if required in student_skills:
            matched.add(required)
            continue
        for student in student_skills:
            if len(required) >= 4 and (required in student or student in required):
                matched.add(required)
                break

    percentage = (len(matched) / len(required_skills)) * 100
    return round(percentage, 1), sorted(matched)


def calculate_category_match(profile, hackathon):
    interests = ' '.join(filter(None, (
        profile.department or '',
        profile.about_me or '',
    ))).lower()
    category = (hackathon.category or '').lower()
    if not interests or not category:
        return 0.0

    category_terms = set(re.findall(r'[a-z0-9+#]+', category))
    interest_terms = set(re.findall(r'[a-z0-9+#]+', interests))
    overlap = category_terms & interest_terms
    if not overlap:
        aliases = (
            ('ai', ('artificial intelligence', 'machine learning', 'python', 'data science')),
            ('web', ('web', 'frontend', 'backend', 'javascript', 'react')),
            ('blockchain', ('blockchain', 'solidity', 'web3', 'dapp')),
            ('education', ('education', 'learning', 'teaching')),
            ('iot', ('iot', 'hardware', 'embedded')),
        )
        for category_key, category_aliases in aliases:
            if category_key in category and any(alias in interests for alias in category_aliases):
                return 100.0
    if overlap:
        return min(100.0, (len(overlap) / max(len(category_terms), 1)) * 100)
    return 0.0


def calculate_academic_relevance(profile, hackathon):
    text = ' '.join(filter(None, (
        profile.department or '',
        profile.college or '',
        profile.year_of_study or '',
    ))).lower()
    category = (hackathon.category or '').lower()
    if not text or not category:
        return 0.0

    matches = (
        ('computer', 'ai', 'machine learning', 'web', 'software', 'data', 'blockchain'),
        ('engineering', 'iot', 'hardware', 'web', 'software', 'ai'),
        ('education', 'education', 'learning'),
    )
    score = 0.0
    for department_group, *domain_terms in matches:
        if department_group in text:
            if any(term in category for term in domain_terms):
                score = 100.0
                break
    return score


def calculate_difficulty_match(profile, hackathon):
    difficulty = (hackathon.difficulty_level or '').lower()
    year = (profile.year_of_study or '').lower()
    skills = normalize_skills(profile.skills)
    if not difficulty:
        return 50.0

    if 'beginner' in difficulty:
        return 100.0
    if 'advanced' in difficulty:
        if re.search(r'\b(3|4|final|graduate|mtech|btech)\b', year) or len(skills) >= 4:
            return 100.0
        if re.search(r'\b(1|2|first|second)\b', year):
            return 30.0
        return 50.0
    if re.search(r'\b(2|3|4|second|third|final)\b', year) or len(skills) >= 3:
        return 100.0
    return 70.0


def is_eligible(profile, hackathon):
    criteria = (hackathon.eligibility_criteria or '').lower()
    if not criteria or 'open to all' in criteria or 'all students' in criteria:
        return True

    department = (profile.department or '').lower()
    year = (profile.year_of_study or '').lower()

    department_match = re.search(r'(department|college|stream|branch)\s*[:=]\s*([a-z0-9 &+-]+)', criteria)
    if department_match:
        allowed = department_match.group(2).strip()
        if department and allowed not in department:
            return False

    year_match = re.search(r'(year|semester)\s*[:=]?\s*(\d(?:[,-&\s]+and\s+)?\d|\d)', criteria)
    if year_match and year:
        allowed_years = re.findall(r'\d', year_match.group(2))
        student_year = re.findall(r'\d', year)
        if allowed_years and student_year and not set(student_year) & set(allowed_years):
            return False
    return True


def generate_recommendation_reasons(profile, hackathon, skill_percentage, category_percentage,
                                    academic_percentage, difficulty_percentage):
    reasons = []
    matched = []
    required = normalize_skills(hackathon.required_skills)
    student = normalize_skills(profile.skills)
    for skill in required:
        if skill in student or any(
            len(skill) >= 4 and (skill in candidate or candidate in skill)
            for candidate in student
        ):
            matched.append(skill)
    if matched:
        matched_labels = [skill.title() for skill in sorted(matched[:3])]
        reasons.append('Matches your ' + ' and '.join(matched_labels) + ' skills.')
    if category_percentage >= 50:
        reasons.append('Relevant to your interests and academic background.')
    elif profile.department and academic_percentage >= 50:
        reasons.append('Relevant to your ' + profile.department + ' background.')
    if difficulty_percentage >= 70:
        reasons.append('Difficulty is suitable for your profile.')
    if not reasons:
        reasons.append('A published hackathon currently matching your available profile information.')
    return reasons


def get_recommended_hackathons(profile, limit=12):
    from accounts.models import Hackathon

    now = timezone.now()
    profile_complete = bool(
        (profile.skills and profile.skills.strip())
        or (profile.department and profile.department.strip())
        or (profile.about_me and profile.about_me.strip())
    )
    if not profile_complete:
        return [], 'Complete your skills, department, or interests to receive personalized recommendations.'

    registered_names = set(
        profile.user.registrations.values_list('hackathon', flat=True)
    )
    registered_events = set(
        profile.user.registrations.exclude(hackathon_event=None).values_list('hackathon_event_id', flat=True)
    )

    recommendations = []
    hackathons = Hackathon.objects.filter(status='Published', registration_deadline__gte=now).exclude(
        title__in=registered_names
    )
    for hackathon in hackathons:
        if hackathon.pk in registered_events:
            continue
        if not is_eligible(profile, hackathon):
            continue

        skill_percentage, matched_skills = calculate_skill_match(profile, hackathon)
        category_percentage = calculate_category_match(profile, hackathon)
        academic_percentage = calculate_academic_relevance(profile, hackathon)
        difficulty_percentage = calculate_difficulty_match(profile, hackathon)

        match_percentage = round(
            skill_percentage * SKILL_MATCH_WEIGHT
            + category_percentage * CATEGORY_MATCH_WEIGHT
            + academic_percentage * ACADEMIC_MATCH_WEIGHT
            + difficulty_percentage * DIFFICULTY_MATCH_WEIGHT,
            1,
        )
        reasons = generate_recommendation_reasons(
            profile,
            hackathon,
            skill_percentage,
            category_percentage,
            academic_percentage,
            difficulty_percentage,
        )
        recommendations.append({
            'hackathon': hackathon,
            'match_percentage': match_percentage,
            'reasons': reasons,
            'matched_skills': matched_skills,
        })

    recommendations.sort(key=lambda item: (-item['match_percentage'], item['hackathon'].registration_deadline))
    return recommendations[:limit], None
