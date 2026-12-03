import re
import random
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.shortcuts import render, redirect
from django.contrib.auth import authenticate, login, update_session_auth_hash
from django.contrib.auth.models import User
from django.contrib import messages
from django.core.mail import send_mail
from django.conf import settings
from django.db import transaction
from django.urls import reverse
from accounts.models import Hackathon, UserProfile, Team, HackathonRegistration, Notification, TeamChatMessage
from django.db.models import Q
from django.http import JsonResponse
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from accounts.recommendation_engine import get_recommended_hackathons, is_eligible as is_student_eligible


def _is_registered_for_hackathon(user, hackathon):
    return HackathonRegistration.objects.filter(user=user).filter(
        Q(hackathon_event=hackathon)
        | Q(hackathon_event__isnull=True, hackathon=hackathon.title),
    ).exists()


def _is_registered_for_team_hackathon(user, team):
    if team.hackathon_event_id:
        return _is_registered_for_hackathon(user, team.hackathon_event)
    return HackathonRegistration.objects.filter(
        user=user,
        hackathon=team.hackathon,
    ).exists()


def _student_already_on_hackathon_team(user, hackathon, exclude_team_id=None):
    teams = Team.objects.filter(members=user)
    if exclude_team_id:
        teams = teams.exclude(pk=exclude_team_id)
    if isinstance(hackathon, Hackathon):
        return teams.filter(
            Q(hackathon_event=hackathon)
            | Q(hackathon_event__isnull=True, hackathon=hackathon.title),
        ).exists()
    return teams.filter(hackathon=hackathon).exists()


def _normalize_member_detail(value):
    return ' '.join(str(value or '').split()).casefold()


def _phone_digits(value):
    return ''.join(character for character in value if character.isdigit())


def _valid_team_phone(value):
    return (
        len(value) <= 32
        and re.fullmatch(r'[0-9+().\-\s]+', value) is not None
        and 7 <= len(_phone_digits(value)) <= 15
    )


def login_view(request):
    if request.method == 'POST':
        email = request.POST.get('username')
        password = request.POST.get('password')

        user = authenticate(request, username=email, password=password)

        if user is not None:
            profile, created = UserProfile.objects.get_or_create(
                user=user
            )

            login(request, user)
            role = profile.role

            if role == 'Student':
                return redirect('studenthome')
            elif role == 'Organizer':
                return redirect('orihome')
            elif role == 'Judge':
                return redirect('judgehome')
            elif role == 'Admin':
                return redirect('admin_view')

        else:
            return render(request, 'login.html', {
                'error': 'Invalid email or password.'
            })

    return render(request, 'login.html')


def signup_view(request):
    if request.method == 'POST':
        fullname = request.POST.get('fullname')
        email = request.POST.get('email')
        password = request.POST.get('password')
        
        # Check if user already exists
        if User.objects.filter(username=email).exists():
            return render(request, 'signup.html', {'error': 'An account with this email already exists.'})
            
        try:
            # Generate random 6-digit OTP
            otp = f"{random.randint(100000, 999999)}"
            
            # Store in session
            request.session['pending_signup'] = {
                'fullname': fullname,
                'email': email,
                'password': password,
                'otp': otp
            }
            
            # Send verification mail
            subject = "Your HackNest Account Verification OTP"
            message = f"Welcome to HackNest! Your 6-digit verification code is: {otp}\n\nEnter this code on the verification screen to complete your registration."
            send_mail(subject, message, settings.DEFAULT_FROM_EMAIL, [email])
            
            return redirect('otp_verify')
        except Exception as e:
            return render(request, 'signup.html', {'error': f'Registration failed: {str(e)}'})
            
    return render(request, 'signup.html')

def otp_verify_view(request):
    pending = request.session.get('pending_signup')
    if not pending:
        return redirect('signup')
        
    if request.method == 'POST':
        entered_otp = request.POST.get('otp')
        
        if entered_otp == pending['otp']:
            # Create user
            email = pending['email']
            password = pending['password']
            fullname = pending['fullname']
            
            # Check if user already exists (double safety check)
            if not User.objects.filter(username=email).exists():
                user = User.objects.create_user(username=email, email=email, password=password)
                if fullname:
                    parts = fullname.split(' ', 1)
                    user.first_name = parts[0]
                    if len(parts) > 1:
                        user.last_name = parts[1]
                    user.save()
                # Create profile
                UserProfile.objects.create(user=user)
            
            # Clear pending session data
            del request.session['pending_signup']
            return redirect('login')
        else:
            return render(request, 'otp_verify.html', {'error': 'Invalid verification code. Please try again.'})
            
    return render(request, 'otp_verify.html')


def orilogin_view(request):
    if request.method == 'POST':
        username = request.POST.get('username')
        password = request.POST.get('password')

        user = authenticate(request, username=username, password=password)

        if user is not None:
            profile, created = UserProfile.objects.get_or_create(
                user=user
            )

            login(request, user)
            role = profile.role

            if role == 'Student':
                return redirect('studenthome')
            elif role == 'Organizer':
                return redirect('orihome')
            elif role == 'Judge':
                return redirect('judgehome')
            elif role == 'Admin':
                return redirect('admin_view')

        else:
            return render(request, 'orilogin.html', {
                'error': 'Invalid User ID or password.'
            })

    return render(request, 'orilogin.html')




from django.contrib.auth.decorators import login_required
from django.views.decorators.http import require_GET
from django.shortcuts import redirect, render


@login_required(login_url='orilogin')
@transaction.atomic
def orihome_view(request):
    max_active_hackathons = 15

    if not hasattr(request.user, 'profile'):
        return redirect('orilogin')

    if request.user.profile.role != 'Organizer':
        return redirect('studenthome')

    if request.method == 'POST':
        action = request.POST.get('action')
        if action == 'create_hackathon':
            User.objects.select_for_update().get(pk=request.user.pk)
            active_hackathon_count = Hackathon.objects.filter(
                organizer=request.user,
                status='Published',
            ).count()
            if active_hackathon_count >= max_active_hackathons:
                return render(request, 'orihome.html', {
                    'organized_hackathons': Hackathon.objects.filter(
                        organizer=request.user,
                    ).order_by('-created_at'),
                    'active_hackathon_count': active_hackathon_count,
                    'error': (
                        f'You already have {max_active_hackathons} active hackathons. '
                        'Delete one before creating another.'
                    ),
                })

            title = request.POST.get('title', '').strip()
            category = request.POST.get('category', '').strip()
            def parse_date_input(raw_value):
                raw_value = raw_value.strip()
                parsed = parse_datetime(raw_value if 'T' in raw_value else raw_value + 'T00:00:00')
                if parsed and timezone.is_naive(parsed):
                    parsed = timezone.make_aware(parsed, timezone.get_current_timezone())
                return parsed

            registration_deadline = parse_date_input(request.POST.get('registration_deadline', ''))
            start_date = parse_date_input(request.POST.get('start_date', ''))
            end_date = parse_date_input(request.POST.get('end_date', ''))
            if not all((title, registration_deadline, start_date, end_date)):
                return render(request, 'orihome.html', {
                    'organized_hackathons': Hackathon.objects.filter(organizer=request.user),
                    'error': 'Title and valid dates are required.',
                })
            if end_date < start_date:
                return render(request, 'orihome.html', {
                    'organized_hackathons': Hackathon.objects.filter(organizer=request.user),
                    'error': 'End date must not be earlier than start date.',
                })
            Hackathon.objects.create(
                title=title,
                description=request.POST.get('description', '').strip(),
                category=category,
                required_skills=request.POST.get('required_skills', '').strip(),
                difficulty_level=request.POST.get('difficulty_level', '').strip(),
                eligibility_criteria=request.POST.get('eligibility_criteria', '').strip(),
                registration_deadline=registration_deadline,
                start_date=start_date,
                end_date=end_date,
                mode=request.POST.get('mode', 'Online'),
                location=request.POST.get('location', '').strip(),
                organizer=request.user,
                status='Published',
            )
            return redirect('orihome')
        if action == 'delete_hackathon':
            hackathon_id = request.POST.get('hackathon_id')
            Hackathon.objects.filter(pk=hackathon_id, organizer=request.user).delete()
            return redirect('orihome')

    organized_hackathons = Hackathon.objects.filter(organizer=request.user).order_by('-created_at')
    return render(request, 'orihome.html', {'organized_hackathons': organized_hackathons})


@transaction.atomic
def studenthome_view(request):
    
    if not request.user.is_authenticated:
        return redirect('login')

    if not hasattr(request.user, 'profile'):
        return redirect('login')

    if request.user.profile.role != 'Student':
        return redirect('home')
    
    
    profile = None
    teams = []
    registered_hackathons = []
    notifications = []
    error = None
    success = None
    team_workflow_open = ''
    team_creation_step = 1
    team_form_values = {}
    team_code_input = ''

    if request.user.is_authenticated:
        student_id = f"HN-2026-{1000 + request.user.pk}"
        profile, created = UserProfile.objects.get_or_create(user=request.user)
        
        # Handle POST requests
        if request.method == 'POST':
            action = request.POST.get('action')
            
            if action == 'register_hackathon_event':
                hackathon_id = request.POST.get('hackathon_id')
                try:
                    hackathon = Hackathon.objects.get(pk=hackathon_id)
                    if hackathon.status != 'Published':
                        error = 'This hackathon is not published.'
                    elif hackathon.registration_deadline < timezone.now():
                        error = 'The registration deadline has passed.'
                    elif not is_student_eligible(profile, hackathon):
                        error = 'You do not meet this hackathon eligibility criteria.'
                    else:
                        reg, created_reg = HackathonRegistration.objects.get_or_create(
                            user=request.user,
                            hackathon=hackathon.title,
                            defaults={'hackathon_event': hackathon},
                        )
                        if not reg.hackathon_event:
                            reg.hackathon_event = hackathon
                            reg.save(update_fields=['hackathon_event'])
                        if created_reg:
                            Notification.objects.create(
                                user=request.user,
                                message=f"Successfully registered for the '{hackathon.title}' hackathon!",
                                notification_type='INFO',
                            )
                            success = f"Successfully registered for '{hackathon.title}'!"
                        else:
                            error = f"You are already registered for '{hackathon.title}'."
                except Hackathon.DoesNotExist:
                    error = 'Hackathon not found.'

            elif action == 'register_hackathon':
                hackathon = request.POST.get('hackathon', '').strip()
                if not hackathon:
                    error = "Hackathon name is required."
                else:
                    structured_hackathon = Hackathon.objects.filter(title=hackathon).first()
                    if structured_hackathon:
                        if structured_hackathon.status != 'Published':
                            error = 'This hackathon is not published.'
                        elif structured_hackathon.registration_deadline < timezone.now():
                            error = 'The registration deadline has passed.'
                        elif not is_student_eligible(profile, structured_hackathon):
                            error = 'You do not meet this hackathon eligibility criteria.'
                        else:
                            reg, created_reg = HackathonRegistration.objects.get_or_create(
                                user=request.user,
                                hackathon=structured_hackathon.title,
                                defaults={'hackathon_event': structured_hackathon},
                            )
                            if not reg.hackathon_event:
                                reg.hackathon_event = structured_hackathon
                                reg.save(update_fields=['hackathon_event'])
                    else:
                        reg, created_reg = HackathonRegistration.objects.get_or_create(
                            user=request.user,
                            hackathon=hackathon
                        )
                    if not error:
                        if created_reg:
                            success = f"Successfully registered for '{hackathon}'!"
                            Notification.objects.create(
                                user=request.user,
                                message=f"Successfully registered for the '{hackathon}' hackathon!",
                                notification_type='INFO'
                            )
                            try:
                                send_mail(
                                    subject="HackNest - Hackathon Registration Successful",
                                    message=f"Hi {request.user.first_name or request.user.username},\n\nYou have successfully registered for the '{hackathon}' hackathon on HackNest.\n\nBest of luck,\nThe HackNest Team",
                                    from_email=settings.DEFAULT_FROM_EMAIL,
                                    recipient_list=[request.user.email],
                                    fail_silently=True
                                )
                            except Exception as e:
                                print("Email error:", e)
                        else:
                            error = f"You are already registered for '{hackathon}'."

            elif action == 'create_team':
                team_workflow_open = 'create'
                team_creation_step = 2 if 'team_size' in request.POST else 1
                team_form_values = {
                    key: value
                    for key, value in request.POST.items()
                    if key == 'team_name'
                    or key == 'hackathon'
                    or key == 'team_size'
                    or key.startswith('member_')
                }
                team_name = request.POST.get('team_name', '').strip()
                selected_hackathon = request.POST.get('hackathon', '').strip()
                team_size_submitted = 'team_size' in request.POST
                team_size_input = request.POST.get('team_size', '')
                try:
                    team_size = int(team_size_input) if team_size_submitted else 4
                    if team_size not in (1, 2, 3, 4):
                        raise ValueError
                except ValueError:
                    team_size = None
                    error = "Choose a team size between 1 and 4."

                if not team_name or not selected_hackathon:
                    error = "Team name and Hackathon selection are required."
                elif len(team_name) > 100:
                    error = "Team name cannot be longer than 100 characters."
                elif not error:
                    structured_hackathon = None
                    if selected_hackathon.isdigit():
                        structured_hackathon = Hackathon.objects.filter(
                            pk=selected_hackathon,
                        ).first()
                    if not structured_hackathon:
                        # Accept title-based submissions from existing clients.
                        structured_hackathon = Hackathon.objects.filter(
                            title=selected_hackathon,
                        ).first()

                    if not structured_hackathon:
                        error = "The selected hackathon is not available for team creation."
                    elif structured_hackathon.status != 'Published':
                        error = 'This hackathon is not published.'
                    elif structured_hackathon.registration_deadline < timezone.now():
                        error = 'The registration deadline has passed.'
                    elif not is_student_eligible(profile, structured_hackathon):
                        error = 'You do not meet this hackathon eligibility criteria.'

                if not error and not _is_registered_for_hackathon(
                    request.user,
                    structured_hackathon,
                ):
                    error = (
                        f"You must register for the '{structured_hackathon.title}' "
                        "hackathon first before creating a team."
                    )
                elif not error and Team.objects.filter(name=team_name).exists():
                    error = f"Team name '{team_name}' is already taken."

                leader_details = {}
                if not error and team_size_submitted:
                    leader_details = {
                        field: request.POST.get(f'member_1_{field}', '').strip()
                        for field in (
                            'full_name',
                            'age',
                            'college',
                            'phone_number',
                            'email',
                            'department',
                            'year_of_study',
                            'skills',
                        )
                    }
                    for field, label in (
                        ('full_name', 'Full name'),
                        ('age', 'Age'),
                        ('college', 'University / College'),
                        ('phone_number', 'Phone number'),
                        ('email', 'Email'),
                        ('department', 'Department'),
                        ('year_of_study', 'Year of study'),
                        ('skills', 'Skills'),
                    ):
                        if not leader_details[field]:
                            error = f"Enter the team leader's {label.lower()}."
                            break
                    if not error:
                        try:
                            validate_email(leader_details['email'])
                        except ValidationError:
                            error = "Enter a valid team leader email address."
                    if not error and leader_details['email'].casefold() != request.user.email.casefold():
                        error = "The team leader email must match your HackNest account."
                    if not error and not _valid_team_phone(leader_details['phone_number']):
                        error = "Enter a valid team leader phone number."
                    if not error and any((
                        len(leader_details['full_name']) > 300,
                        len(leader_details['college']) > 255,
                        len(leader_details['department']) > 255,
                        len(leader_details['year_of_study']) > 50,
                        len(leader_details['skills']) > 2000,
                    )):
                        error = "One or more team leader details exceed the allowed length."
                    if not error:
                        try:
                            leader_age = int(leader_details['age'])
                            if not 1 <= leader_age <= 120:
                                raise ValueError
                        except ValueError:
                            error = "Enter a team leader age between 1 and 120."

                if not error and team_size is not None:
                    detail_fields = (
                        'full_name',
                        'age',
                        'college',
                        'phone_number',
                        'email',
                        'department',
                        'year_of_study',
                        'skills',
                    )
                    for member_number in range(team_size + 1, 5):
                        if any(
                            request.POST.get(
                                f'member_{member_number}_{field}',
                                '',
                            ).strip()
                            for field in detail_fields
                        ):
                            error = (
                                f"Member {member_number} is outside the selected "
                                f"team size of {team_size}."
                            )
                            break

                additional_members = []
                submitted_emails = {request.user.email.casefold()}
                for member_number in range(2, (team_size or 1) + 1):
                    if error:
                        break
                    details = {
                        field: request.POST.get(
                            f'member_{member_number}_{field}',
                            '',
                        ).strip()
                        for field in (
                            'full_name',
                            'age',
                            'college',
                            'phone_number',
                            'email',
                            'department',
                            'year_of_study',
                            'skills',
                        )
                    }
                    if not any(details.values()):
                        continue

                    for field, label in (
                        ('full_name', 'Full name'),
                        ('age', 'Age'),
                        ('college', 'University / College'),
                        ('phone_number', 'Phone number'),
                        ('email', 'Email'),
                        ('department', 'Department'),
                        ('year_of_study', 'Year of study'),
                        ('skills', 'Skills'),
                    ):
                        if not details[field]:
                            error = (
                                f"Complete all details for Member {member_number}; "
                                f"{label} is required."
                            )
                            break
                    if error:
                        break

                    email_key = details['email'].casefold()
                    if email_key in submitted_emails:
                        error = f"{details['email']} is entered more than once."
                        break
                    submitted_emails.add(email_key)

                    try:
                        validate_email(details['email'])
                    except ValidationError:
                        error = f"Enter a valid email address for Member {member_number}."
                        break
                    if not _valid_team_phone(details['phone_number']):
                        error = f"Enter a valid phone number for Member {member_number}."
                        break
                    try:
                        member_age = int(details['age'])
                        if not 1 <= member_age <= 120:
                            raise ValueError
                    except ValueError:
                        error = f"Enter an age between 1 and 120 for Member {member_number}."
                        break
                    if any((
                        len(details['full_name']) > 300,
                        len(details['college']) > 255,
                        len(details['department']) > 255,
                        len(details['year_of_study']) > 50,
                        len(details['skills']) > 2000,
                    )):
                        error = f"One or more Member {member_number} details exceed the allowed length."
                        break

                    member_user = User.objects.filter(
                        email__iexact=details['email'],
                        is_active=True,
                    ).first()
                    if not member_user:
                        error = (
                            f"No active HackNest account uses {details['email']}. "
                            "Ask them to register before adding them to the team."
                        )
                        break
                    if member_user.pk == request.user.pk:
                        error = "You are already listed as the team leader."
                        break

                    member_profile = UserProfile.objects.filter(
                        user=member_user,
                        role='Student',
                    ).first()
                    if not member_profile:
                        error = f"{details['email']} does not have a student profile."
                        break
                    if not _is_registered_for_hackathon(member_user, structured_hackathon):
                        error = (
                            f"{details['email']} must register for "
                            f"'{structured_hackathon.title}' before being added."
                        )
                        break

                    saved_details = {
                        'full_name': member_user.get_full_name(),
                        'age': member_profile.age,
                        'college': member_profile.college,
                        'phone_number': member_profile.phone_number,
                        'email': member_user.email,
                        'department': member_profile.department,
                        'year_of_study': member_profile.year_of_study,
                        'skills': member_profile.skills,
                    }
                    details_match = all(
                        (
                            int(details[field]) == saved_details[field]
                            if field == 'age'
                            else (
                                _phone_digits(details[field]) == _phone_digits(saved_details[field])
                                if field == 'phone_number'
                                else _normalize_member_detail(details[field])
                                == _normalize_member_detail(saved_details[field])
                            )
                        )
                        for field in details
                    )
                    if not details_match:
                        error = (
                            f"Member {member_number} details must match the saved profile "
                            "for that HackNest account. Ask the student to update their "
                            "own profile if needed."
                        )
                        break
                    additional_members.append(member_user)

                if not error:
                    participants = [request.user, *additional_members]
                    for participant in participants:
                        if _student_already_on_hackathon_team(
                            participant,
                            structured_hackathon,
                        ):
                            error = (
                                f"{participant.get_full_name() or participant.email} "
                                f"already belongs to a team for '{structured_hackathon.title}'."
                            )
                            break

                if not error:
                    if team_size_submitted:
                        first_name, _, last_name = leader_details['full_name'].partition(' ')
                        request.user.first_name = first_name[:150]
                        request.user.last_name = last_name[:150]
                        request.user.save(update_fields=['first_name', 'last_name'])
                        profile.college = leader_details['college']
                        profile.department = leader_details['department']
                        profile.year_of_study = leader_details['year_of_study']
                        profile.phone_number = leader_details['phone_number']
                        profile.skills = leader_details['skills']
                        profile.age = leader_age
                        profile.save()

                    team = Team.objects.create(
                        name=team_name,
                        hackathon=structured_hackathon.title,
                        hackathon_event=structured_hackathon,
                        creator=request.user,
                        max_members=team_size or 4,
                    )
                    team.members.add(request.user, *additional_members)
                    
                    # Create notification
                    Notification.objects.create(
                        user=request.user,
                        message=(
                            f"Successfully created team '{team_name}' for "
                            f"'{structured_hackathon.title}'! Invite Code: {team.code}"
                        ),
                        notification_type='INFO',
                        team=team,
                    )
                    messages.success(
                        request,
                        f"Team '{team_name}' created. Share invite code {team.code} with your teammates.",
                    )
                    return redirect(f"{reverse('studenthome')}#teams")

            
            elif action == 'join_team':
                team_workflow_open = 'join'
                team_code = request.POST.get('team_code', '').strip().upper()
                team_code_input = team_code
                if not team_code:
                    error = "Invite code is required."
                else:
                    try:
                        team = Team.objects.select_for_update().select_related(
                            'hackathon_event',
                            'creator',
                        ).get(code=team_code)
                        if team.hackathon_event:
                            if team.hackathon_event.status != 'Published':
                                error = 'This team belongs to a hackathon that is not published.'
                            elif team.hackathon_event.registration_deadline < timezone.now():
                                error = 'The team hackathon registration deadline has passed.'
                            elif not is_student_eligible(profile, team.hackathon_event):
                                error = 'You do not meet this team hackathon eligibility criteria.'
                        if not error:
                            if not _is_registered_for_team_hackathon(request.user, team):
                                error = (
                                    f"You must register for the '{team.hackathon}' "
                                    "hackathon first before joining this team."
                                )
                            elif request.user in team.members.all():
                                error = "You are already a member of this team."
                            elif _student_already_on_hackathon_team(
                                request.user,
                                team.hackathon_event or team.hackathon,
                                exclude_team_id=team.pk,
                            ):
                                error = (
                                    "You already belong to another team for this hackathon."
                                )
                            elif team.members.count() >= team.max_members:
                                error = (
                                    "This team is already full "
                                    f"(maximum {team.max_members} members)."
                                )
                            elif Notification.objects.filter(
                                user=team.creator,
                                notification_type='REQUEST',
                                request_user=request.user,
                                team=team,
                                status='PENDING'
                            ).exists():
                                error = (
                                    f"You have already requested to join team "
                                    f"'{team.name}'. Please wait for the host to approve."
                                )

                        if not error:
                            # Create Join Request notification for the host
                            Notification.objects.create(
                                user=team.creator,
                                message=f"{request.user.email} has requested to join your team '{team.name}' for '{team.hackathon}'.",
                                notification_type='REQUEST',
                                request_user=request.user,
                                team=team,
                                status='PENDING'
                            )
                            # Create Info notification for the requester
                            Notification.objects.create(
                                user=request.user,
                                message=f"Request to join team '{team.name}' sent to the host.",
                                notification_type='INFO',
                                team=team,
                            )
                            success = f"Your request to join team '{team.name}' has been successfully sent to the host!"
                    except Team.DoesNotExist:
                        error = "Invalid invite code. Please check and try again."
            
            elif action == 'respond_request':
                notification_id = request.POST.get('notification_id')
                response_type = request.POST.get('response')
                
                try:
                    notification = Notification.objects.select_for_update().select_related(
                        'team',
                        'request_user',
                    ).get(id=notification_id, user=request.user)
                    if notification.notification_type != 'REQUEST' or notification.status != 'PENDING':
                        error = "This join request has already been handled."
                    elif not notification.team or notification.team.creator != request.user:
                        error = "This team request is no longer available."
                    elif not notification.request_user:
                        error = "The student who requested to join is no longer available."
                    elif response_type not in ('accept', 'reject'):
                        error = "Choose whether to accept or reject this request."
                    else:
                        team = notification.team
                        request_user = notification.request_user
                        
                        if response_type == 'accept':
                            team = Team.objects.select_for_update().get(pk=team.pk)
                            if request_user in team.members.all():
                                error = "This student is already a member of the team."
                            elif _student_already_on_hackathon_team(
                                request_user,
                                team.hackathon_event or team.hackathon,
                                exclude_team_id=team.pk,
                            ):
                                error = (
                                    "This student already belongs to another team "
                                    "for this hackathon."
                                )
                            elif not _is_registered_for_team_hackathon(request_user, team):
                                error = f"The student must register for '{team.hackathon}' before joining."
                            elif team.members.count() >= team.max_members:
                                error = (
                                    "Cannot accept member. Team is already full "
                                    f"(maximum {team.max_members} members)."
                                )
                            else:
                                team.members.add(request_user)
                                notification.status = 'ACCEPTED'
                                notification.message = f"You accepted {request_user.get_full_name() or request_user.username} into your team '{team.name}'."
                                notification.is_read = True
                                notification.save()
                                
                                Notification.objects.create(
                                    user=request_user,
                                    message=f"Your request to join team '{team.name}' has been ACCEPTED by the host!",
                                    notification_type='INFO',
                                    team=team,
                                )
                                success = f"Successfully accepted {request_user.get_full_name() or request_user.username} into your team!"
                                

                                    
                        elif response_type == 'reject':
                            notification.status = 'REJECTED'
                            notification.message = f"You rejected {request_user.email}'s request to join '{team.name}'."
                            notification.is_read = True
                            notification.save()
                            
                            Notification.objects.create(
                                user=request_user,
                                message=f"Your request to join team '{team.name}' has been REJECTED by the host.",
                                notification_type='INFO',
                                team=team,
                            )
                            success = f"You have rejected {request_user.email}'s join request."
                            

                except Notification.DoesNotExist:
                    error = "Notification not found."

            elif action == 'clear_notifications':
                Notification.objects.filter(user=request.user).update(is_read=True)
                success = "Notifications cleared."

            elif action == 'mark_read':
                notification_id = request.POST.get('notification_id')
                try:
                    notification = Notification.objects.get(id=notification_id, user=request.user)
                    notification.is_read = True
                    notification.save()
                    success = "Notification marked as read."
                except Notification.DoesNotExist:
                    error = "Notification not found."

            elif action == 'delete_team':
                team_id = request.POST.get('team_id')
                try:
                    team = Team.objects.select_for_update().get(id=team_id)
                    if team.creator == request.user:
                        team_name = team.name
                        for member in team.members.all():
                            if member != request.user:
                                Notification.objects.create(
                                    user=member,
                                    message=f"The team '{team_name}' has been permanently disbanded by the host.",
                                    notification_type='INFO'
                                )

                        Notification.objects.filter(team=team).delete()
                        team.delete()
                        success = f"Team '{team_name}' has been permanently deleted, and the name is now freed up!"
                    else:
                        error = "Only the team creator can delete the team."
                except Team.DoesNotExist:
                    error = "Team not found."

            elif action == 'remove_member':
                team_id = request.POST.get('team_id')
                member_id = request.POST.get('member_id')
                try:
                    team = Team.objects.select_for_update().get(id=team_id)
                    if team.creator == request.user:
                        try:
                            member_to_remove = User.objects.get(id=member_id)
                            if member_to_remove == team.creator:
                                error = "You cannot remove yourself (the creator) from the team."
                            elif member_to_remove in team.members.all():
                                team.members.remove(member_to_remove)
                                Notification.objects.create(
                                    user=member_to_remove,
                                    message=f"You have been removed from the team '{team.name}' by the host.",
                                    notification_type='INFO'
                                )

                                success = f"Successfully removed {member_to_remove.email} from the team."
                            else:
                                error = "This user is not a member of your team."
                        except User.DoesNotExist:
                            error = "User not found."
                    else:
                        error = "Only the team creator can remove members."
                except Team.DoesNotExist:
                    error = "Team not found."

            elif action == 'leave_team':
                team_id = request.POST.get('team_id')
                try:
                    team = Team.objects.select_for_update().get(id=team_id)
                    if request.user in team.members.all():
                        if request.user == team.creator:
                            error = "As the creator, you must delete the team to leave it."
                        else:
                            team.members.remove(request.user)
                            # Notify the creator that a member left
                            Notification.objects.create(
                                user=team.creator,
                                message=f"{request.user.email} has left your team '{team.name}'.",
                                notification_type='INFO'
                            )
                            success = "You have successfully left the team."
                    else:
                        error = "You are not a member of this team."
                except Team.DoesNotExist:
                    error = "Team not found."
        
        
        # Fetch current user's teams, registered hackathons, and notifications
        teams = list(Team.objects.filter(
            Q(members=request.user) | Q(creator=request.user),
        ).distinct().order_by('-created_at').prefetch_related('members__profile'))
        pending_requests_by_team = {team.pk: [] for team in teams}
        if pending_requests_by_team:
            pending_team_requests = Notification.objects.filter(
                user=request.user,
                notification_type='REQUEST',
                status='PENDING',
                team_id__in=pending_requests_by_team,
                request_user__isnull=False,
            ).select_related('request_user', 'team').order_by('created_at')
            for pending_request in pending_team_requests:
                pending_requests_by_team[pending_request.team_id].append(
                    pending_request,
                )
        for team in teams:
            team.pending_join_requests = pending_requests_by_team[team.pk]
            team.member_count = team.members.count()
            team.is_full = team.member_count >= team.max_members
            team.open_slots = range(max(0, team.max_members - team.member_count))
        registered_hackathons = list(request.user.registrations.values_list('hackathon', flat=True))
        notifications = request.user.notifications.all().order_by('-created_at')
        unread_count = notifications.filter(is_read=False).count()
        recommendations, recommendation_message = get_recommended_hackathons(profile)
        available_hackathons = Hackathon.objects.filter(
            status='Published',
        ).order_by('start_date', 'title')
        registered_event_ids = request.user.registrations.filter(
            hackathon_event__isnull=False,
        ).values_list('hackathon_event_id', flat=True)
        registered_legacy_titles = request.user.registrations.filter(
            hackathon_event__isnull=True,
        ).values_list('hackathon', flat=True)
        team_hackathons = Hackathon.objects.filter(
            Q(pk__in=registered_event_ids)
            | Q(title__in=registered_legacy_titles),
            status='Published',
            registration_deadline__gte=timezone.now(),
        ).order_by('start_date', 'title')
        team_hackathons = [
            hackathon
            for hackathon in team_hackathons
            if is_student_eligible(profile, hackathon)
        ]
    else:
        student_id = "HN-2026-9999"
        unread_count = 0
        recommendations = []
        recommendation_message = None
        available_hackathons = []
        team_hackathons = []
        
    return render(request, 'studenthome.html', {
        'student_id': student_id,
        'profile': profile,
        'teams': teams,
        'registered_hackathons': registered_hackathons,
        'recommendations': recommendations,
        'recommendation_message': recommendation_message,
        'available_hackathons': available_hackathons,
        'team_hackathons': team_hackathons,
        'notifications': notifications,
        'unread_count': unread_count,
        'error': error,
        'success': success,
        'team_workflow_open': team_workflow_open,
        'team_creation_step': team_creation_step,
        'team_form_values': team_form_values,
        'team_code_input': team_code_input,
    })


@login_required(login_url='login')
@require_GET
def team_preview_view(request):
    if not hasattr(request.user, 'profile') or request.user.profile.role != 'Student':
        return JsonResponse({'error': 'Student access required.'}, status=403)

    code = request.GET.get('code', '').strip().upper()
    if len(code) != 6:
        return JsonResponse({'error': 'Enter a valid six-character invite code.'}, status=400)

    try:
        team = Team.objects.get(code=code)
    except Team.DoesNotExist:
        return JsonResponse({'error': 'No team matches that invite code.'}, status=404)

    member_count = team.members.count()
    return JsonResponse({
        'name': team.name,
        'hackathon': team.hackathon,
        'member_count': member_count,
        'max_members': team.max_members,
        'available_slots': max(0, team.max_members - member_count),
        'is_full': member_count >= team.max_members,
    })


def hackathon_detail_view(request, hackathon_id):
    if not request.user.is_authenticated:
        return redirect('login')
    if not hasattr(request.user, 'profile') or request.user.profile.role != 'Student':
        return redirect('home')

    try:
        hackathon = Hackathon.objects.get(pk=hackathon_id)
    except Hackathon.DoesNotExist:
        return redirect('studenthome')

    recommendations, _ = get_recommended_hackathons(request.user.profile)
    recommendation = next(
        (item for item in recommendations if item['hackathon'].pk == hackathon.pk),
        None,
    )
    registered = HackathonRegistration.objects.filter(
        Q(hackathon_event=hackathon) | Q(hackathon=hackathon.title),
        user=request.user,
    ).exists()

    if request.method == 'POST' and request.POST.get('action') == 'register_hackathon_event':
        if hackathon.status != 'Published':
            detail_error = 'This hackathon is not published.'
        elif hackathon.registration_deadline < timezone.now():
            detail_error = 'The registration deadline has passed.'
        elif not is_student_eligible(request.user.profile, hackathon):
            detail_error = 'You do not meet this hackathon eligibility criteria.'
        elif registered:
            detail_error = 'You are already registered for this hackathon.'
        else:
            registration, _ = HackathonRegistration.objects.get_or_create(
                user=request.user,
                hackathon=hackathon.title,
                defaults={'hackathon_event': hackathon},
            )
            if not registration.hackathon_event:
                registration.hackathon_event = hackathon
                registration.save(update_fields=['hackathon_event'])
            Notification.objects.create(
                user=request.user,
                message=f"Successfully registered for the '{hackathon.title}' hackathon!",
                notification_type='INFO',
            )
            return redirect('hackathon_detail', hackathon_id=hackathon.pk)
    else:
        detail_error = None

    return render(request, 'hackathon_detail.html', {
        'hackathon': hackathon,
        'recommendation': recommendation,
        'registered': registered,
        'detail_error': detail_error,
    })


def profile_view(request):
    if not request.user.is_authenticated:
        return redirect('login')
        
    profile, created = UserProfile.objects.get_or_create(user=request.user)
    student_id = f"HN-2026-{1000 + request.user.pk}"
    
    success_msg = None
    error_msg = None
    
    if request.method == 'POST':
        if 'update_profile' in request.POST:
            age_input = request.POST.get('age', '').strip()
            try:
                age = int(age_input) if age_input else None
                if age is not None and not 1 <= age <= 120:
                    raise ValueError
            except ValueError:
                error_msg = "Enter an age between 1 and 120, or leave it blank."
            else:
                first_name = request.POST.get('first_name', '').strip()
                last_name = request.POST.get('last_name', '').strip()
                if first_name:
                    request.user.first_name = first_name
                if last_name:
                    request.user.last_name = last_name
                request.user.save()

                for field in (
                    'college',
                    'department',
                    'year_of_study',
                    'phone_number',
                    'about_me',
                    'skills',
                ):
                    value = request.POST.get(field, '').strip()
                    if value:
                        setattr(profile, field, value)
                if age is not None:
                    profile.age = age

                if 'remove_photo' in request.POST:
                    if profile.profile_photo:
                        profile.profile_photo.delete()
                        profile.profile_photo = None
                    success_msg = "Profile photo removed successfully!"
                else:
                    if 'profile_photo' in request.FILES:
                        profile.profile_photo = request.FILES['profile_photo']
                    success_msg = "Profile updated successfully!"

                profile.save()
            
        elif 'change_email' in request.POST:
            new_email = request.POST.get('new_email', '').strip()
            email_password = request.POST.get('email_password', '')
            
            if not new_email:
                error_msg = "Enter an email address."
            elif not request.user.check_password(email_password):
                error_msg = "Incorrect password. Email update failed."
            elif User.objects.filter(
                Q(username=new_email) | Q(email=new_email),
            ).exclude(pk=request.user.pk).exists():
                error_msg = "An account with this email already exists."
            else:
                request.user.email = new_email
                request.user.username = new_email
                request.user.save()
                success_msg = "Email address updated successfully!"
                
        elif 'change_password' in request.POST:
            current_pwd = request.POST.get('current_password')
            new_pwd = request.POST.get('new_password')
            confirm_pwd = request.POST.get('confirm_password')
            
            if not request.user.check_password(current_pwd):
                error_msg = "Current password is incorrect."
            elif new_pwd != confirm_pwd:
                error_msg = "New passwords do not match."
            else:
                request.user.set_password(new_pwd)
                request.user.save()
                update_session_auth_hash(request, request.user)
                success_msg = "Password changed successfully!"
                
    skills_list = [s.strip() for s in profile.skills.split(',')] if profile.skills else []
    
    return render(request, 'profile.html', {
        'profile': profile,
        'student_id': student_id,
        'skills_list': skills_list,
        'success': success_msg,
        'error': error_msg
    })


def get_chat_messages(request, team_id):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Unauthorized'}, status=401)
    
    try:
        team = Team.objects.get(id=team_id)
    except Team.DoesNotExist:
        return JsonResponse({'error': 'Team not found'}, status=404)
        
    if request.user not in team.members.all() and team.creator != request.user:
        return JsonResponse({'error': 'Forbidden'}, status=403)
        
    messages = team.messages.all().order_by('created_at')
    data = []
    for msg in messages:
        sender_name = msg.sender.first_name or msg.sender.username
        data.append({
            'id': msg.id,
            'sender': sender_name,
            'is_self': msg.sender == request.user,
            'message': msg.message,
            'created_at': msg.created_at.strftime('%H:%M'),
        })
    return JsonResponse({'messages': data})


def send_chat_message(request):
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Unauthorized'}, status=401)
        
    if request.method == 'POST':
        team_id = request.POST.get('team_id')
        message_text = request.POST.get('message', '').strip()
        
        if not message_text or not team_id:
            return JsonResponse({'error': 'Missing parameters'}, status=400)
            
        try:
            team = Team.objects.get(id=team_id)
        except Team.DoesNotExist:
            return JsonResponse({'error': 'Team not found'}, status=404)
            
        if request.user not in team.members.all() and team.creator != request.user:
            return JsonResponse({'error': 'Forbidden'}, status=403)
            
        msg = TeamChatMessage.objects.create(
            team=team,
            sender=request.user,
            message=message_text
        )
        return JsonResponse({
            'success': True,
            'message': {
                'id': msg.id,
                'sender': msg.sender.first_name or msg.sender.username,
                'is_self': True,
                'message': msg.message,
                'created_at': msg.created_at.strftime('%H:%M')
            }
        })
    return JsonResponse({'error': 'Invalid request method'}, status=405)


def admin_view(request):
    
    if not request.user.is_authenticated:
        return redirect('login')

    if not hasattr(request.user, 'profile'):
        return redirect('login')

    if request.user.profile.role != 'Admin':
        return redirect('home')
    if request.method == 'POST':
        action = request.POST.get('action')
        user_id_to_delete = request.POST.get('delete_user_id')
        
        if action == 'delete_user' or user_id_to_delete:
            target_id = user_id_to_delete or request.POST.get('delete_user_id')
            if target_id:
                try:
                    user_to_delete = User.objects.get(pk=target_id)
                    if user_to_delete != request.user:
                        user_to_delete.delete()
                except User.DoesNotExist:
                    pass
                    
        elif action == 'toggle_block':
            user_id = request.POST.get('user_id')
            if user_id:
                try:
                    user_to_toggle = User.objects.get(pk=user_id)
                    if user_to_toggle != request.user:
                        user_to_toggle.is_active = not user_to_toggle.is_active
                        user_to_toggle.save()
                except User.DoesNotExist:
                    pass
                    
        elif action == 'change_role':
            user_id = request.POST.get('user_id')
            role = request.POST.get('role')

            valid_roles = dict(UserProfile.ROLE_CHOICES)

            if user_id and role in valid_roles:
                try:
                    user_to_change = User.objects.get(pk=user_id)

                    if user_to_change != request.user:
                        profile, created = UserProfile.objects.get_or_create(
                            user=user_to_change
                        )

                        profile.role = role
                        profile.save(update_fields=['role'])

                except User.DoesNotExist:
                    pass
                    
        return redirect('admin_view')

    users = User.objects.all()
    
    # Parse search queries
    search_query = request.GET.get('search', '')
    if search_query:
        users = users.filter(
            Q(first_name__icontains=search_query) |
            Q(last_name__icontains=search_query) |
            Q(email__icontains=search_query) |
            Q(profile__college__icontains=search_query) |
            Q(profile__department__icontains=search_query) |
            Q(profile__skills__icontains=search_query)
        )
        
    # Build list containing the details of each profile (ensuring UserProfile exists)
    students_list = []
    colleges = set()
    for u in users:
        p, created = UserProfile.objects.get_or_create(user=u)
        student_id = f"HN-2026-{1000 + u.pk}"
        skills_tags = [s.strip() for s in p.skills.split(',')] if p.skills else []
        if p.college:
            colleges.add(p.college)
            
        students_list.append({
            'profile': p,
            'student_id': student_id,
            'skills_tags': skills_tags,
        })
        
    total_students = len(students_list)
    total_colleges = len(colleges)
        
    return render(request, 'admin.html', {
        'students': students_list,
        'total_students': total_students,
        'total_colleges': total_colleges,
        'search_query': search_query
    })
    
    
def judgehome_view(request):

    if not request.user.is_authenticated:
        return redirect('login')

    if not hasattr(request.user, 'profile'):
        return redirect('login')

    if request.user.profile.role != 'Judge':
        return redirect('home')

    return render(request, 'judgehome.html')
