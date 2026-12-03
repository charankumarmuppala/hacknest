from django.test import Client, TestCase
from django.contrib.auth.models import User
from accounts.models import UserProfile
from django.urls import reverse
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from datetime import timedelta
from accounts.models import Hackathon, HackathonRegistration, Notification, Team, TeamChatMessage
from accounts.recommendation_engine import get_recommended_hackathons, calculate_skill_match

class ProfileViewTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='password123', email='test@example.com')
        self.profile = UserProfile.objects.create(user=self.user)
        # Create a mock file
        self.profile.profile_photo = SimpleUploadedFile(
            name='test_avatar.jpg',
            content=b'dummy_image_data',
            content_type='image/jpeg'
        )
        self.profile.save()

    def test_remove_photo(self):
        # Log in the user
        self.client.login(username='testuser', password='password123')
        
        # Verify photo exists initially
        self.assertTrue(bool(self.profile.profile_photo))
        
        # Submit the form with both update_profile and remove_photo (reproducing the UI form behavior)
        response = self.client.post(reverse('profile'), {
            'update_profile': '1',
            'remove_photo': '1',
            'first_name': 'Test',
            'last_name': 'User'
        })
        
        # Reload profile from db
        self.profile.refresh_from_db()
        
        # Check that the photo is removed
        self.assertFalse(bool(self.profile.profile_photo))
        
        # Verify success message is in the context
        self.assertIn("Profile photo removed successfully!", response.context['success'])


class RecommendationEngineTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            username='student@example.com',
            password='password123',
            email='student@example.com',
        )
        self.profile = UserProfile.objects.create(
            user=self.user,
            role='Student',
            skills='Python, Machine Learning',
            department='Computer Science',
            year_of_study='3',
            about_me='Interested in artificial intelligence',
        )
        now = timezone.now()
        self.ai = Hackathon.objects.create(
            title='AI Match',
            category='AI & Machine Learning',
            required_skills='Python, Machine Learning',
            difficulty_level='Intermediate',
            eligibility_criteria='Open to all students',
            registration_deadline=now + timedelta(days=20),
            start_date=now + timedelta(days=30),
            end_date=now + timedelta(days=32),
            status='Published',
        )
        self.web = Hackathon.objects.create(
            title='Web Match',
            category='Web Development',
            required_skills='JavaScript, React',
            difficulty_level='Beginner',
            eligibility_criteria='Open to all students',
            registration_deadline=now + timedelta(days=20),
            start_date=now + timedelta(days=30),
            end_date=now + timedelta(days=32),
            status='Published',
        )

    def test_matching_skills_rank_higher(self):
        recommendations, message = get_recommended_hackathons(self.profile)
        self.assertIsNone(message)
        titles = [item['hackathon'].title for item in recommendations]
        self.assertEqual(titles[0], 'AI Match')

    def test_registered_hackathon_is_excluded(self):
        HackathonRegistration.objects.create(
            user=self.user,
            hackathon=self.ai.title,
            hackathon_event=self.ai,
        )
        recommendations, _ = get_recommended_hackathons(self.profile)
        titles = [item['hackathon'].title for item in recommendations]
        self.assertNotIn('AI Match', titles)

    def test_expired_and_unpublished_hackathons_are_excluded(self):
        now = timezone.now()
        Hackathon.objects.create(
            title='Expired',
            category='AI',
            required_skills='Python',
            registration_deadline=now - timedelta(days=1),
            start_date=now + timedelta(days=5),
            end_date=now + timedelta(days=7),
            status='Published',
        )
        Hackathon.objects.create(
            title='Draft',
            category='AI',
            required_skills='Python',
            registration_deadline=now + timedelta(days=5),
            start_date=now + timedelta(days=10),
            end_date=now + timedelta(days=12),
            status='Draft',
        )
        recommendations, _ = get_recommended_hackathons(self.profile)
        titles = [item['hackathon'].title for item in recommendations]
        self.assertNotIn('Expired', titles)
        self.assertNotIn('Draft', titles)

    def test_incomplete_profile_has_profile_message(self):
        self.profile.skills = ''
        self.profile.department = ''
        self.profile.about_me = ''
        self.profile.save()
        recommendations, message = get_recommended_hackathons(self.profile)
        self.assertEqual(recommendations, [])
        self.assertIn('Complete your', message)

    def test_skill_match_reports_overlap(self):
        percentage, matched = calculate_skill_match(self.profile, self.ai)
        self.assertEqual(percentage, 100.0)
        self.assertEqual(set(matched), {'python', 'machine learning'})

    def test_explicit_department_eligibility_is_filtered(self):
        self.ai.eligibility_criteria = 'Department: Mechanical Engineering'
        self.ai.save(update_fields=['eligibility_criteria'])
        recommendations, _ = get_recommended_hackathons(self.profile)
        titles = [item['hackathon'].title for item in recommendations]
        self.assertNotIn('AI Match', titles)

    def test_published_hackathon_is_available_to_student_dashboard(self):
        self.client.login(username='student@example.com', password='password123')
        response = self.client.get(reverse('studenthome'))
        available_titles = [item.title for item in response.context['available_hackathons']]
        self.assertIn('AI Match', available_titles)
        self.assertContains(response, 'AI Match')

    def test_dashboard_lists_all_published_hackathons_and_excludes_other_states(self):
        now = timezone.now()
        published_titles = []
        for index in range(20):
            title = f'Published listing {index}'
            published_titles.append(title)
            Hackathon.objects.create(
                title=title,
                eligibility_criteria='Open to all students',
                registration_deadline=now - timedelta(days=1) if index == 0 else now + timedelta(days=10),
                start_date=now + timedelta(days=20),
                end_date=now + timedelta(days=22),
                status='Published',
            )
        for status in ('Draft', 'Cancelled', 'Completed'):
            Hackathon.objects.create(
                title=f'{status} listing',
                eligibility_criteria='Open to all students',
                registration_deadline=now + timedelta(days=10),
                start_date=now + timedelta(days=20),
                end_date=now + timedelta(days=22),
                status=status,
            )
        Hackathon.objects.create(
            title='Published restricted listing',
            eligibility_criteria='Department: Mechanical Engineering',
            registration_deadline=now + timedelta(days=10),
            start_date=now + timedelta(days=20),
            end_date=now + timedelta(days=22),
            status='Published',
        )
        deleted = Hackathon.objects.get(title=published_titles.pop())
        deleted.delete()
        self.assertFalse(Hackathon.objects.filter(pk=deleted.pk).exists())

        self.client.login(username='student@example.com', password='password123')
        response = self.client.get(reverse('studenthome'))
        available_titles = [item.title for item in response.context['available_hackathons']]

        self.assertTrue(set(published_titles).issubset(available_titles))
        self.assertIn('Published restricted listing', available_titles)
        self.assertNotIn(deleted.title, available_titles)
        self.assertNotIn('Draft listing', available_titles)
        self.assertNotIn('Cancelled listing', available_titles)
        self.assertNotIn('Completed listing', available_titles)
        self.assertNotContains(response, deleted.title)

    def test_team_creation_requires_registration_and_links_hackathon(self):
        self.client.login(username='student@example.com', password='password123')
        response = self.client.post(reverse('studenthome'), {
            'action': 'create_team',
            'team_name': 'Registered Crew',
            'hackathon': self.ai.title,
        })
        self.assertIn("You must register", response.context['error'])

        HackathonRegistration.objects.create(
            user=self.user,
            hackathon=self.ai.title,
            hackathon_event=self.ai,
        )
        response = self.client.post(reverse('studenthome'), {
            'action': 'create_team',
            'team_name': 'Registered Crew',
            'hackathon': self.ai.title,
        })
        team = Team.objects.get(name='Registered Crew')
        self.assertEqual(team.hackathon, self.ai.title)
        self.assertEqual(team.hackathon_event, self.ai)

    def test_structured_registration_prevents_expired_hackathon(self):
        self.ai.registration_deadline = timezone.now() - timedelta(days=1)
        self.ai.save(update_fields=['registration_deadline'])
        self.client.login(username='student@example.com', password='password123')
        response = self.client.post(reverse('studenthome'), {
            'action': 'register_hackathon_event',
            'hackathon_id': self.ai.pk,
        })
        self.assertIn('deadline has passed', response.context['error'])
        self.assertFalse(HackathonRegistration.objects.filter(
            user=self.user,
            hackathon_event=self.ai,
        ).exists())


class OrganizerHackathonLimitAndDeletionTests(TestCase):
    def setUp(self):
        self.organizer = User.objects.create_user(
            username='organizer@example.com',
            password='password123',
        )
        UserProfile.objects.create(user=self.organizer, role='Organizer')
        self.client.login(username='organizer@example.com', password='password123')
        self.today = timezone.localdate()

    def create_hackathon(self, title):
        return self.client.post(reverse('orihome'), {
            'action': 'create_hackathon',
            'title': title,
            'category': 'AI & Machine Learning',
            'registration_deadline': (self.today + timedelta(days=10)).isoformat(),
            'start_date': (self.today + timedelta(days=20)).isoformat(),
            'end_date': (self.today + timedelta(days=22)).isoformat(),
        })

    def test_limit_delete_refresh_and_replacement(self):
        for index in range(15):
            response = self.create_hackathon(f'Organizer Hackathon {index}')
            self.assertRedirects(response, reverse('orihome'))

        self.assertEqual(
            Hackathon.objects.filter(organizer=self.organizer, status='Published').count(),
            15,
        )
        response = self.create_hackathon('Organizer Hackathon 16')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'You already have 15 active hackathons')
        self.assertFalse(Hackathon.objects.filter(title='Organizer Hackathon 16').exists())

        deleted = Hackathon.objects.filter(organizer=self.organizer).first()
        response = self.client.post(reverse('orihome'), {
            'action': 'delete_hackathon',
            'hackathon_id': deleted.pk,
        })
        self.assertRedirects(response, reverse('orihome'))
        self.assertFalse(Hackathon.objects.filter(pk=deleted.pk).exists())
        dashboard = self.client.get(reverse('orihome'))
        self.assertNotContains(dashboard, deleted.title)
        self.assertRedirects(self.create_hackathon('Replacement Hackathon'), reverse('orihome'))
        self.assertEqual(
            Hackathon.objects.filter(organizer=self.organizer, status='Published').count(),
            15,
        )

    def test_hackathon_limit_is_independent_per_organizer(self):
        now = timezone.now()
        for index in range(15):
            Hackathon.objects.create(
                title=f'First organizer {index}',
                organizer=self.organizer,
                registration_deadline=now + timedelta(days=10),
                start_date=now + timedelta(days=20),
                end_date=now + timedelta(days=22),
                status='Published',
            )

        other_organizer = User.objects.create_user(
            username='other-organizer@example.com',
            password='password123',
        )
        UserProfile.objects.create(user=other_organizer, role='Organizer')
        self.client.force_login(other_organizer)
        response = self.create_hackathon('Other organizer hackathon')

        self.assertRedirects(response, reverse('orihome'))
        self.assertEqual(
            Hackathon.objects.filter(organizer=other_organizer, status='Published').count(),
            1,
        )

    def test_delete_requires_csrf_and_deletes_only_organizers_hackathon(self):
        now = timezone.now()
        owned = Hackathon.objects.create(
            title='Owned hackathon',
            organizer=self.organizer,
            registration_deadline=now + timedelta(days=10),
            start_date=now + timedelta(days=20),
            end_date=now + timedelta(days=22),
            status='Published',
        )
        other_organizer = User.objects.create_user(
            username='other-owner@example.com',
            password='password123',
        )
        UserProfile.objects.create(user=other_organizer, role='Organizer')
        not_owned = Hackathon.objects.create(
            title='Not owned hackathon',
            organizer=other_organizer,
            registration_deadline=now + timedelta(days=10),
            start_date=now + timedelta(days=20),
            end_date=now + timedelta(days=22),
            status='Published',
        )

        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.organizer)
        csrf_client.get(reverse('orihome'))
        delete_url = reverse('orihome')
        payload = {'action': 'delete_hackathon', 'hackathon_id': owned.pk}
        self.assertEqual(csrf_client.post(delete_url, payload).status_code, 403)
        response = csrf_client.post(
            delete_url,
            payload,
            HTTP_X_CSRFTOKEN=csrf_client.cookies['csrftoken'].value,
        )

        self.assertRedirects(response, reverse('orihome'))
        self.assertFalse(Hackathon.objects.filter(pk=owned.pk).exists())
        self.assertTrue(Hackathon.objects.filter(pk=not_owned.pk).exists())
        response = csrf_client.post(
            delete_url,
            {'action': 'delete_hackathon', 'hackathon_id': not_owned.pk},
            HTTP_X_CSRFTOKEN=csrf_client.cookies['csrftoken'].value,
        )
        self.assertRedirects(response, reverse('orihome'))
        self.assertTrue(Hackathon.objects.filter(pk=not_owned.pk).exists())


class TeamManagementSystemTests(TestCase):
    def setUp(self):
        now = timezone.now()
        self.hackathon = Hackathon.objects.create(
            title='Team Test Hackathon',
            eligibility_criteria='Open to all students',
            registration_deadline=now + timedelta(days=10),
            start_date=now + timedelta(days=20),
            end_date=now + timedelta(days=22),
            status='Published',
        )
        self.leader = self.create_student(
            'leader@example.com',
            'Alex',
            'Leader',
            age=24,
            phone_number='+15550000001',
            college='North University',
            department='Computer Science',
            year_of_study='4th year',
            skills='TeamLeaderSkill',
        )
        self.client.force_login(self.leader)

    def create_student(self, username, first_name, last_name, **profile_fields):
        user = User.objects.create_user(
            username=username,
            email=username,
            password='password123',
            first_name=first_name,
            last_name=last_name,
        )
        UserProfile.objects.create(user=user, role='Student', **profile_fields)
        HackathonRegistration.objects.create(
            user=user,
            hackathon=self.hackathon.title,
            hackathon_event=self.hackathon,
        )
        return user

    def create_team(self, name='Team System Crew'):
        response = self.client.post(reverse('studenthome'), {
            'action': 'create_team',
            'team_name': name,
            'hackathon': self.hackathon.title,
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        return Team.objects.get(name=name)

    def team_creation_payload(
        self,
        name,
        team_size,
        additional_members=(),
        leader=None,
    ):
        leader = leader or self.leader
        members = [leader, *additional_members]
        payload = {
            'action': 'create_team',
            'team_name': name,
            'hackathon': str(self.hackathon.pk),
            'team_size': str(team_size),
        }
        for member_number, user in enumerate(members, start=1):
            profile = user.profile
            prefix = f'member_{member_number}_'
            payload.update({
                f'{prefix}full_name': user.get_full_name(),
                f'{prefix}age': str(profile.age or ''),
                f'{prefix}college': profile.college or '',
                f'{prefix}phone_number': profile.phone_number,
                f'{prefix}email': user.email,
                f'{prefix}department': profile.department or '',
                f'{prefix}year_of_study': profile.year_of_study or '',
                f'{prefix}skills': profile.skills or '',
            })
        return payload

    def create_sized_team(self, name, team_size, additional_members=()):
        self.client.force_login(self.leader)
        response = self.client.post(
            reverse('studenthome'),
            self.team_creation_payload(name, team_size, additional_members),
        )
        self.assertEqual(response.status_code, 302, getattr(response, 'context', None))
        return Team.objects.get(name=name)

    def create_complete_student(self, email, first_name, last_name):
        return self.create_student(
            email,
            first_name,
            last_name,
            age=22,
            phone_number='+15551234567',
            college='Complete University',
            department='Computer Science',
            year_of_study='3rd year',
            skills='Python, Django',
        )

    def test_team_corner_starts_with_hidden_workflows_and_registered_hackathons_only(self):
        unregistered_hackathon = Hackathon.objects.create(
            title='Not Registered Hackathon',
            eligibility_criteria='Open to all students',
            registration_deadline=timezone.now() + timedelta(days=10),
            start_date=timezone.now() + timedelta(days=20),
            end_date=timezone.now() + timedelta(days=22),
            status='Published',
        )

        response = self.client.get(reverse('studenthome'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Create Team')
        self.assertContains(response, 'Join Team')
        self.assertContains(response, 'id="create-team-panel" style="display: none;')
        self.assertContains(response, 'id="join-team-panel" style="display: none;')
        self.assertContains(response, 'id="team-create-step-2" style="display: none;')
        self.assertContains(response, 'id="continue-team-creation"')
        self.assertContains(response, 'id="back-team-creation"')
        self.assertIn(self.hackathon, response.context['team_hackathons'])
        self.assertNotIn(unregistered_hackathon, response.context['team_hackathons'])
        self.assertContains(
            response,
            f'<option value="{self.hackathon.pk}">{self.hackathon.title}</option>',
        )
        self.assertNotContains(
            response,
            f'<option value="{unregistered_hackathon.pk}">{unregistered_hackathon.title}</option>',
        )

    def test_create_single_member_team_uses_leader_as_member_one(self):
        team = self.create_sized_team('Single Team', 1)

        self.assertEqual(team.max_members, 1)
        self.assertEqual(list(team.members.all()), [self.leader])
        self.assertContains(self.client.get(reverse('studenthome')), 'Team Full')

    def test_create_two_member_team_adds_registered_account(self):
        member = self.create_complete_student(
            'two-member@example.com',
            'Taylor',
            'Two',
        )
        team = self.create_sized_team('Two Person Team', 2, [member])

        self.assertEqual(team.max_members, 2)
        self.assertEqual(set(team.members.all()), {self.leader, member})

    def test_create_three_member_team_adds_registered_accounts(self):
        members = [
            self.create_complete_student(
                f'three-member-{index}@example.com',
                f'Three{index}',
                'Member',
            )
            for index in range(1, 3)
        ]
        team = self.create_sized_team('Three Person Team', 3, members)

        self.assertEqual(team.max_members, 3)
        self.assertEqual(set(team.members.all()), {self.leader, *members})

    def test_create_four_member_team_adds_registered_accounts(self):
        members = [
            self.create_complete_student(
                f'four-member-{index}@example.com',
                f'Four{index}',
                'Member',
            )
            for index in range(1, 4)
        ]
        team = self.create_sized_team('Four Person Team', 4, members)

        self.assertEqual(team.max_members, 4)
        self.assertEqual(set(team.members.all()), {self.leader, *members})

    def test_create_team_leaves_unfilled_selected_slots_open(self):
        team = self.create_sized_team('Open Slots Team', 3)

        response = self.client.get(reverse('studenthome'))
        self.assertEqual(team.max_members, 3)
        self.assertContains(response, 'Members (1/3)')
        self.assertContains(response, '2 Open Slots')
        self.assertContains(response, 'Open Slot')

    def test_creation_rejects_direct_members_beyond_selected_capacity(self):
        members = [
            self.create_complete_student(
                f'over-capacity-{index}@example.com',
                f'Over{index}',
                'Capacity',
            )
            for index in range(1, 3)
        ]
        payload = self.team_creation_payload(
            'Over Capacity Direct Team',
            2,
            members,
        )

        response = self.client.post(reverse('studenthome'), payload)

        self.assertIn('outside the selected team size of 2', response.context['error'])
        self.assertFalse(Team.objects.filter(name='Over Capacity Direct Team').exists())

    def test_direct_members_and_invite_approval_share_selected_capacity(self):
        direct_member = self.create_complete_student(
            'direct-member@example.com',
            'Direct',
            'Member',
        )
        team = self.create_sized_team(
            'Direct Plus Invite Team',
            3,
            [direct_member],
        )
        invite_member = self.create_student(
            'invite-member@example.com',
            'Invite',
            'Member',
        )
        self.client.force_login(invite_member)
        self.client.post(reverse('studenthome'), {
            'action': 'join_team',
            'team_code': team.code,
        })
        join_request = Notification.objects.get(
            user=self.leader,
            team=team,
            request_user=invite_member,
            status='PENDING',
        )

        self.client.force_login(self.leader)
        self.client.post(reverse('studenthome'), {
            'action': 'respond_request',
            'notification_id': join_request.pk,
            'response': 'accept',
        })
        team.refresh_from_db()
        self.assertEqual(team.members.count(), 3)
        self.assertIn(direct_member, team.members.all())
        self.assertIn(invite_member, team.members.all())

        fourth_member = self.create_student(
            'fourth-member@example.com',
            'Fourth',
            'Member',
        )
        self.client.force_login(fourth_member)
        response = self.client.post(reverse('studenthome'), {
            'action': 'join_team',
            'team_code': team.code,
        })

        self.assertContains(response, 'maximum 3 members')
        self.assertEqual(team.members.count(), 3)
        self.assertFalse(Notification.objects.filter(
            user=self.leader,
            request_user=fourth_member,
            team=team,
        ).exists())

    def test_creation_rejects_nonexistent_and_unregistered_members(self):
        no_account_payload = self.team_creation_payload(
            'No Account Team',
            2,
        )
        no_account_payload.update({
            'member_2_full_name': 'External Person',
            'member_2_age': '22',
            'member_2_college': 'External University',
            'member_2_phone_number': '+15551234568',
            'member_2_email': 'external@example.com',
            'member_2_department': 'Engineering',
            'member_2_year_of_study': '3rd year',
            'member_2_skills': 'Python',
        })
        response = self.client.post(reverse('studenthome'), no_account_payload)
        self.assertIn(
            'Ask them to register before adding them',
            response.context['error'],
        )
        self.assertFalse(Team.objects.filter(name='No Account Team').exists())

        unregistered_member = User.objects.create_user(
            username='unregistered@example.com',
            email='unregistered@example.com',
            password='password123',
            first_name='Unregistered',
            last_name='Student',
        )
        UserProfile.objects.create(
            user=unregistered_member,
            role='Student',
            age=22,
            phone_number='+15551234569',
            college='Complete University',
            department='Computer Science',
            year_of_study='3rd year',
            skills='Python, Django',
        )
        unregistered_payload = self.team_creation_payload(
            'Unregistered Member Team',
            2,
            [unregistered_member],
        )
        response = self.client.post(reverse('studenthome'), unregistered_payload)
        self.assertIn('must register for', response.context['error'])
        self.assertFalse(
            Team.objects.filter(name='Unregistered Member Team').exists(),
        )

    def test_creation_rejects_duplicate_members_and_existing_team_membership(self):
        member = self.create_complete_student(
            'duplicate@example.com',
            'Dup',
            'Member',
        )
        duplicate_payload = self.team_creation_payload(
            'Duplicate Member Team',
            3,
            [member, member],
        )
        response = self.client.post(reverse('studenthome'), duplicate_payload)
        self.assertIn('entered more than once', response.context['error'])
        self.assertFalse(Team.objects.filter(name='Duplicate Member Team').exists())

        existing_team = self.create_sized_team('Existing Team', 2, [member])
        second_leader = self.create_complete_student(
            'second-leader@example.com',
            'Second',
            'Leader',
        )
        self.client.force_login(second_leader)
        second_payload = self.team_creation_payload(
            'Second Existing Member Team',
            2,
            [member],
            leader=second_leader,
        )
        response = self.client.post(reverse('studenthome'), second_payload)
        self.assertIn('already belongs to a team', response.context['error'])
        self.assertTrue(Team.objects.filter(pk=existing_team.pk).exists())
        self.assertFalse(
            Team.objects.filter(name='Second Existing Member Team').exists(),
        )

    def test_create_team_redirects_adds_leader_and_persists_unique_code(self):
        team = self.create_team()

        self.assertRegex(team.code, r'^[A-Z0-9]{6}$')
        self.assertIn(self.leader, team.members.all())
        response = self.client.get(reverse('studenthome'))
        self.assertContains(response, team.name)
        self.assertContains(response, team.code)
        self.assertContains(response, 'Invite Members')
        self.assertContains(response, 'Copy')
        self.assertContains(response, 'Members (1/4)')
        self.assertContains(response, 'View Team Members')
        self.assertContains(response, 'Leader')
        self.assertContains(response, 'North University')
        self.assertContains(response, '+15550000001')
        self.assertContains(response, 'Alex Leader')
        self.assertContains(response, 'Create Team')
        self.assertContains(response, 'Send Join Request')

        second_team = Team.objects.create(
            name='Second Team',
            hackathon=self.hackathon.title,
            hackathon_event=self.hackathon,
            creator=self.leader,
        )
        self.assertNotEqual(team.code, second_team.code)
        team.refresh_from_db()
        self.assertRegex(team.code, r'^[A-Z0-9]{6}$')

    def test_create_team_form_redirects_to_fresh_team_card(self):
        response = self.client.post(reverse('studenthome'), {
            'action': 'create_team',
            'team_name': 'Fresh Dashboard Crew',
            'hackathon': str(self.hackathon.pk),
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], f"{reverse('studenthome')}#teams")
        team = Team.objects.get(name='Fresh Dashboard Crew')
        self.assertEqual(team.creator, self.leader)
        self.assertEqual(list(team.members.all()), [self.leader])
        self.assertRegex(team.code, r'^[A-Z0-9]{6}$')
        self.assertEqual(team.hackathon_event, self.hackathon)

        dashboard = self.client.get(reverse('studenthome'))
        self.assertContains(dashboard, team.name)
        self.assertContains(dashboard, team.code)

    def test_invalid_team_creation_inputs_render_dashboard_errors(self):
        invalid_submissions = (
            ('Too Long Team Name' * 8, str(self.hackathon.pk), '100 characters'),
            ('Unknown Hackathon Crew', '999999', 'not available'),
        )

        for team_name, hackathon, expected_error in invalid_submissions:
            with self.subTest(team_name=team_name, hackathon=hackathon):
                response = self.client.post(reverse('studenthome'), {
                    'action': 'create_team',
                    'team_name': team_name,
                    'hackathon': hackathon,
                })
                self.assertEqual(response.status_code, 200)
                self.assertIn(expected_error, response.context['error'])

        self.assertFalse(Team.objects.filter(
            name__startswith='Too Long Team Name',
        ).exists())
        self.assertFalse(Team.objects.filter(
            name='Unknown Hackathon Crew',
        ).exists())

    def test_invite_preview_returns_team_and_hackathon_without_private_details(self):
        team = self.create_team()
        nonmember = self.create_student('preview@example.com', 'Pat', 'Preview')
        self.client.force_login(nonmember)

        response = self.client.get(reverse('team_preview'), {'code': team.code})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            'name': team.name,
            'hackathon': self.hackathon.title,
            'member_count': 1,
            'max_members': 4,
            'available_slots': 3,
            'is_full': False,
        })
        self.assertNotIn('phone_number', response.json())
        self.assertNotIn('email', response.json())
        self.assertEqual(
            self.client.get(reverse('team_preview'), {'code': 'bad'}).status_code,
            400,
        )

    def test_joining_requires_registration_for_the_team_hackathon(self):
        team = self.create_team()
        other_hackathon = Hackathon.objects.create(
            title='Different Hackathon',
            eligibility_criteria='Open to all students',
            registration_deadline=timezone.now() + timedelta(days=10),
            start_date=timezone.now() + timedelta(days=20),
            end_date=timezone.now() + timedelta(days=22),
            status='Published',
        )
        student = User.objects.create_user(
            username='different-event@example.com',
            email='different-event@example.com',
            password='password123',
        )
        UserProfile.objects.create(user=student, role='Student')
        HackathonRegistration.objects.create(
            user=student,
            hackathon=other_hackathon.title,
            hackathon_event=other_hackathon,
        )
        self.client.force_login(student)

        response = self.client.post(reverse('studenthome'), {
            'action': 'join_team',
            'team_code': team.code,
        })

        self.assertIn(
            f"You must register for the '{self.hackathon.title}'",
            response.context['error'],
        )
        self.assertFalse(Notification.objects.filter(
            user=self.leader,
            request_user=student,
            team=team,
        ).exists())

    def test_join_request_acceptance_updates_members_and_displays_details(self):
        team = self.create_team()
        member = self.create_student(
            'member@example.com',
            'Morgan',
            'Member',
            age=21,
            phone_number='+15550000002',
            college='South University',
            department='Design',
            year_of_study='2nd year',
            skills='React, UX',
        )
        self.client.force_login(member)
        join_response = self.client.post(reverse('studenthome'), {
            'action': 'join_team',
            'team_code': team.code,
        })
        request = Notification.objects.get(
            user=self.leader,
            team=team,
            request_user=member,
            status='PENDING',
        )
        self.assertContains(join_response, team.name)
        self.assertEqual(team.members.count(), 1)
        self.assertNotIn(member, team.members.all())

        self.client.force_login(member)
        unauthorized_response = self.client.post(reverse('studenthome'), {
            'action': 'respond_request',
            'notification_id': request.pk,
            'response': 'accept',
        })
        self.assertContains(unauthorized_response, 'Notification not found')
        request.refresh_from_db()
        self.assertEqual(request.status, 'PENDING')
        self.assertNotIn(member, team.members.all())

        self.client.force_login(self.leader)
        pending_response = self.client.get(reverse('studenthome'))
        self.assertContains(pending_response, 'Pending Join Requests')
        self.assertContains(pending_response, 'Morgan Member')
        self.assertContains(pending_response, '+15550000002')
        self.assertContains(pending_response, 'React, UX')
        self.assertContains(pending_response, 'Accept')
        self.assertContains(pending_response, 'Reject')

        response = self.client.post(reverse('studenthome'), {
            'action': 'respond_request',
            'notification_id': request.pk,
            'response': 'accept',
        })
        self.assertEqual(response.status_code, 200)
        team.refresh_from_db()
        request.refresh_from_db()
        self.assertEqual(request.status, 'ACCEPTED')
        self.assertEqual(team.members.count(), 2)
        self.assertContains(response, 'Members (2/4)')
        self.assertContains(response, 'Morgan Member')
        self.assertContains(response, 'South University')

        self.client.force_login(member)
        response = self.client.get(reverse('studenthome'))
        self.assertContains(response, 'Members (2/4)')
        self.assertContains(response, 'Morgan Member')
        self.assertContains(response, 'South University')
        self.assertContains(response, '+15550000002')
        self.assertContains(response, 'Member')

    def test_duplicate_requests_are_blocked_and_rejection_does_not_add_member(self):
        team = self.create_team()
        member = self.create_student('reject@example.com', 'Riley', 'Reject')
        self.client.force_login(member)
        payload = {'action': 'join_team', 'team_code': team.code}
        self.client.post(reverse('studenthome'), payload)
        duplicate_response = self.client.post(reverse('studenthome'), payload)
        self.assertContains(duplicate_response, 'already requested')
        self.assertEqual(Notification.objects.filter(
            user=self.leader,
            request_user=member,
            team=team,
            status='PENDING',
        ).count(), 1)

        request = Notification.objects.get(
            user=self.leader,
            request_user=member,
            team=team,
            status='PENDING',
        )
        self.client.force_login(self.leader)
        response = self.client.post(reverse('studenthome'), {
            'action': 'respond_request',
            'notification_id': request.pk,
            'response': 'reject',
        })
        self.assertEqual(response.status_code, 200)
        request.refresh_from_db()
        self.assertEqual(request.status, 'REJECTED')
        self.assertNotIn(member, team.members.all())

    def test_team_size_limit_is_enforced_for_requests_and_acceptance(self):
        team = self.create_team()
        pending_member = self.create_student('pending@example.com', 'Parker', 'Pending')
        self.client.force_login(pending_member)
        self.client.post(reverse('studenthome'), {
            'action': 'join_team',
            'team_code': team.code,
        })
        request = Notification.objects.get(
            user=self.leader,
            request_user=pending_member,
            team=team,
            status='PENDING',
        )
        other_members = [
            self.create_student(f'full{index}@example.com', f'Full{index}', 'Member')
            for index in range(1, 4)
        ]
        team.members.add(*other_members)

        self.client.force_login(self.leader)
        response = self.client.post(reverse('studenthome'), {
            'action': 'respond_request',
            'notification_id': request.pk,
            'response': 'accept',
        })
        self.assertContains(response, 'already full')
        self.assertNotIn(pending_member, team.members.all())
        self.assertEqual(team.members.count(), 4)

        fifth_member = self.create_student('fifth@example.com', 'Finley', 'Fifth')
        self.client.force_login(fifth_member)
        response = self.client.post(reverse('studenthome'), {
            'action': 'join_team',
            'team_code': team.code,
        })
        self.assertContains(response, 'already full')
        self.assertFalse(Notification.objects.filter(
            user=self.leader,
            request_user=fifth_member,
            team=team,
        ).exists())

    def test_selected_team_size_limits_join_requests_and_acceptance(self):
        team = self.create_sized_team('Two Slot Team', 2)
        first_member = self.create_student(
            'first-slot@example.com',
            'First',
            'Slot',
        )
        second_member = self.create_student(
            'second-slot@example.com',
            'Second',
            'Slot',
        )

        self.client.force_login(first_member)
        self.client.post(reverse('studenthome'), {
            'action': 'join_team',
            'team_code': team.code,
        })
        first_request = Notification.objects.get(
            user=self.leader,
            team=team,
            request_user=first_member,
            status='PENDING',
        )
        self.client.force_login(second_member)
        self.client.post(reverse('studenthome'), {
            'action': 'join_team',
            'team_code': team.code,
        })
        second_request = Notification.objects.get(
            user=self.leader,
            team=team,
            request_user=second_member,
            status='PENDING',
        )

        self.client.force_login(self.leader)
        self.client.post(reverse('studenthome'), {
            'action': 'respond_request',
            'notification_id': first_request.pk,
            'response': 'accept',
        })
        response = self.client.post(reverse('studenthome'), {
            'action': 'respond_request',
            'notification_id': second_request.pk,
            'response': 'accept',
        })
        self.assertContains(response, 'maximum 2 members')
        team.refresh_from_db()
        second_request.refresh_from_db()
        self.assertEqual(team.members.count(), 2)
        self.assertEqual(second_request.status, 'PENDING')

        full_team_student = self.create_student(
            'full-two-slot@example.com',
            'Full',
            'Team',
        )
        self.client.force_login(full_team_student)
        response = self.client.post(reverse('studenthome'), {
            'action': 'join_team',
            'team_code': team.code,
        })
        self.assertContains(response, 'maximum 2 members')
        self.assertFalse(Notification.objects.filter(
            user=self.leader,
            request_user=full_team_student,
            team=team,
        ).exists())

    def test_member_removal_leader_leave_guard_and_member_leave(self):
        team = self.create_team()
        member = self.create_student('leave@example.com', 'Lee', 'Member')
        another_member = self.create_student(
            'remove-target@example.com',
            'Target',
            'Member',
        )
        team.members.add(member, another_member)

        self.client.force_login(member)
        response = self.client.post(reverse('studenthome'), {
            'action': 'remove_member',
            'team_id': team.pk,
            'member_id': another_member.pk,
        })
        self.assertContains(response, 'Only the team creator can remove members')
        self.assertIn(another_member, team.members.all())

        self.client.force_login(self.leader)
        response = self.client.post(reverse('studenthome'), {
            'action': 'remove_member',
            'team_id': team.pk,
            'member_id': member.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertNotIn(member, team.members.all())

        team.members.add(member)
        self.client.force_login(member)
        self.client.post(reverse('studenthome'), {
            'action': 'leave_team',
            'team_id': team.pk,
        })
        self.assertNotIn(member, team.members.all())

        self.client.force_login(self.leader)
        response = self.client.post(reverse('studenthome'), {
            'action': 'leave_team',
            'team_id': team.pk,
        })
        self.assertContains(response, 'must delete the team')
        self.assertTrue(Team.objects.filter(pk=team.pk).exists())
        self.assertIn(self.leader, team.members.all())

    def test_private_member_details_and_chat_are_limited_to_team_members(self):
        team = self.create_team()
        member = self.create_student(
            'private@example.com',
            'Private',
            'Person',
            age=20,
            phone_number='+15559999999',
            college='Private College',
            skills='MemberPrivateSkill',
        )
        outsider = self.create_student('outsider@example.com', 'Out', 'Sider')

        self.client.force_login(outsider)
        response = self.client.get(reverse('studenthome'))
        self.assertNotContains(response, '+15550000001')
        self.assertNotContains(response, 'North University')
        self.assertNotContains(response, '+15559999999')
        self.assertNotContains(response, 'TeamLeaderSkill')
        self.assertNotContains(response, 'MemberPrivateSkill')
        self.assertEqual(
            self.client.get(reverse('get_chat_messages', args=[team.pk])).status_code,
            403,
        )

        team.members.add(member)
        self.client.force_login(member)
        response = self.client.get(reverse('studenthome'))
        self.assertContains(response, '+15550000001')
        self.assertContains(response, '+15559999999')
        self.assertContains(response, 'Private College')
        self.assertContains(response, 'TeamLeaderSkill')
        self.assertContains(response, 'MemberPrivateSkill')
        self.assertContains(response, 'Team Leader')
        self.assertEqual(
            self.client.get(reverse('get_chat_messages', args=[team.pk])).status_code,
            200,
        )
        chat_response = self.client.post(reverse('send_chat_message'), {
            'team_id': team.pk,
            'message': 'Hello team',
        })
        self.assertEqual(chat_response.status_code, 200)
        self.assertTrue(TeamChatMessage.objects.filter(team=team, sender=member).exists())

    def test_team_delete_cleans_related_requests_membership_and_chat(self):
        team = self.create_team()
        member = self.create_student('delete-member@example.com', 'Dee', 'Member')
        team.members.add(member)
        request = Notification.objects.create(
            user=self.leader,
            request_user=member,
            team=team,
            notification_type='REQUEST',
            message='Pending team request',
        )
        TeamChatMessage.objects.create(team=team, sender=self.leader, message='History')

        response = self.client.post(reverse('studenthome'), {
            'action': 'delete_team',
            'team_id': team.pk,
        })

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Team.objects.filter(pk=team.pk).exists())
        self.assertFalse(Notification.objects.filter(pk=request.pk).exists())
        self.assertFalse(TeamChatMessage.objects.filter(team_id=team.pk).exists())
        self.assertTrue(Notification.objects.filter(
            user=member,
            message__contains='permanently disbanded',
        ).exists())

    def test_profile_edit_saves_age_and_phone_number(self):
        response = self.client.post(reverse('profile'), {
            'update_profile': '1',
            'first_name': 'Alex',
            'last_name': 'Leader',
            'age': '25',
            'phone_number': '+15551234567',
            'college': 'Updated University',
            'department': 'Data Science',
            'year_of_study': 'Graduate',
            'skills': 'Python, Research',
        })

        self.assertEqual(response.status_code, 200)
        self.leader.profile.refresh_from_db()
        self.leader.refresh_from_db()
        self.assertEqual(self.leader.get_full_name(), 'Alex Leader')
        self.assertEqual(self.leader.profile.age, 25)
        self.assertEqual(self.leader.profile.phone_number, '+15551234567')
        self.assertEqual(self.leader.profile.college, 'Updated University')
        self.assertEqual(self.leader.profile.department, 'Data Science')
        self.assertEqual(self.leader.profile.year_of_study, 'Graduate')
        self.assertEqual(self.leader.profile.skills, 'Python, Research')

    def test_blank_profile_fields_do_not_clear_saved_information(self):
        response = self.client.post(reverse('profile'), {
            'update_profile': '1',
            'first_name': '',
            'last_name': '',
            'age': '',
            'phone_number': '',
            'college': '',
            'department': '',
            'year_of_study': '',
            'skills': '',
        })

        self.assertEqual(response.status_code, 200)
        self.leader.refresh_from_db()
        self.leader.profile.refresh_from_db()
        self.assertEqual(self.leader.get_full_name(), 'Alex Leader')
        self.assertEqual(self.leader.profile.age, 24)
        self.assertEqual(self.leader.profile.phone_number, '+15550000001')
        self.assertEqual(self.leader.profile.college, 'North University')
        self.assertEqual(self.leader.profile.department, 'Computer Science')
        self.assertEqual(self.leader.profile.year_of_study, '4th year')
        self.assertEqual(self.leader.profile.skills, 'TeamLeaderSkill')

    def test_email_change_updates_only_the_authenticated_user(self):
        other_user = self.create_student('email-target@example.com', 'Target', 'Student')
        response = self.client.post(reverse('profile'), {
            'change_email': '1',
            'new_email': 'updated-leader@example.com',
            'email_password': 'password123',
            'user_id': other_user.pk,
        })

        self.assertEqual(response.status_code, 200)
        self.leader.refresh_from_db()
        other_user.refresh_from_db()
        self.assertEqual(self.leader.email, 'updated-leader@example.com')
        self.assertEqual(self.leader.username, 'updated-leader@example.com')
        self.assertEqual(other_user.email, 'email-target@example.com')
