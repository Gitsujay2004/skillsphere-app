#!/usr/bin/env python3
"""Seed script: creates 10 test users in MongoDB.

Run from the backend/ directory:
    python scripts/seed_users.py

Safe to re-run — skips users that already exist (matched by email).
"""

import asyncio
import sys
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.database import init_db
from app.core.security import hash_password
from app.models.user import User, TeachingSkill, EducationEntry, AvailabilitySlot

PASSWORD = "Test@1234"
PASSWORD_HASH = hash_password(PASSWORD)
DEMO_VIDEO = "https://example.com/demo-placeholder.mp4"

USERS = [
    # ── Python (2) ──────────────────────────────────────────────
    {
        "first_name": "Alice",
        "last_name": "Johnson",
        "email": "pythonteacher1@skillsphere.test",
        "phone_number": "+1-555-0101",
        "bio": "Full-stack developer with 6 years of Python experience. I love teaching clean code practices and data structures.",
        "location": "San Francisco, CA",
        "experience_level": "Intermediate",
        "education": [
            EducationEntry(degree="B.Sc Computer Science", institution="UC Berkeley", field_of_study="Computer Science", year_of_completion=2019),
        ],
        "timezone": "UTC-08:00",
        "availability": [
            AvailabilitySlot(day="Monday", start_time="18:00", end_time="20:00"),
            AvailabilitySlot(day="Wednesday", start_time="18:00", end_time="20:00"),
            AvailabilitySlot(day="Saturday", start_time="10:00", end_time="12:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Python", demo_video_url=DEMO_VIDEO, rating_avg=4.5, sessions_taught=12),
        ],
        "skills_learning": ["Rust"],
    },
    {
        "first_name": "Bob",
        "last_name": "Williams",
        "email": "pythonteacher2@skillsphere.test",
        "phone_number": "+1-555-0102",
        "bio": "Senior backend engineer and open-source contributor. Specializing in Python web frameworks and async programming.",
        "location": "Austin, TX",
        "experience_level": "Expert",
        "education": [
            EducationEntry(degree="M.Sc Software Engineering", institution="Georgia Tech", field_of_study="Software Engineering", year_of_completion=2017),
        ],
        "timezone": "UTC-06:00",
        "availability": [
            AvailabilitySlot(day="Tuesday", start_time="19:00", end_time="21:00"),
            AvailabilitySlot(day="Thursday", start_time="19:00", end_time="21:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Python", demo_video_url=DEMO_VIDEO, rating_avg=4.8, sessions_taught=25),
        ],
        "skills_learning": ["Go"],
    },
    # ── Java (2) ────────────────────────────────────────────────
    {
        "first_name": "Carol",
        "last_name": "Davis",
        "email": "javateacher1@skillsphere.test",
        "phone_number": "+1-555-0103",
        "bio": "Java enthusiast currently working on microservices. New to teaching but passionate about helping beginners get started.",
        "location": "Chicago, IL",
        "experience_level": "Beginner",
        "education": [
            EducationEntry(degree="B.Sc Information Technology", institution="University of Illinois", field_of_study="Information Technology", year_of_completion=2023),
        ],
        "timezone": "UTC-06:00",
        "availability": [
            AvailabilitySlot(day="Monday", start_time="17:00", end_time="19:00"),
            AvailabilitySlot(day="Friday", start_time="17:00", end_time="19:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Java", demo_video_url=DEMO_VIDEO, rating_avg=3.8, sessions_taught=3),
        ],
        "skills_learning": ["Python", "Kubernetes"],
    },
    {
        "first_name": "David",
        "last_name": "Martinez",
        "email": "javateacher2@skillsphere.test",
        "phone_number": "+1-555-0104",
        "bio": "Enterprise Java developer with Spring Boot expertise. 8 years building scalable backend systems.",
        "location": "New York, NY",
        "experience_level": "Intermediate",
        "education": [
            EducationEntry(degree="B.Sc Computer Science", institution="Columbia University", field_of_study="Computer Science", year_of_completion=2016),
        ],
        "timezone": "UTC-05:00",
        "availability": [
            AvailabilitySlot(day="Tuesday", start_time="20:00", end_time="22:00"),
            AvailabilitySlot(day="Saturday", start_time="14:00", end_time="16:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Java", demo_video_url=DEMO_VIDEO, rating_avg=4.2, sessions_taught=8),
        ],
        "skills_learning": ["Gen AI"],
    },
    # ── Cloud (4) ───────────────────────────────────────────────
    {
        "first_name": "Emily",
        "last_name": "Brown",
        "email": "cloudteacher1@skillsphere.test",
        "phone_number": "+1-555-0105",
        "bio": "AWS Solutions Architect and cloud infrastructure specialist. I break down complex cloud concepts into simple, practical lessons.",
        "location": "Seattle, WA",
        "experience_level": "Expert",
        "education": [
            EducationEntry(degree="M.Sc Cloud Computing", institution="University of Washington", field_of_study="Cloud Computing", year_of_completion=2018),
        ],
        "timezone": "UTC-08:00",
        "availability": [
            AvailabilitySlot(day="Monday", start_time="09:00", end_time="11:00"),
            AvailabilitySlot(day="Wednesday", start_time="09:00", end_time="11:00"),
            AvailabilitySlot(day="Friday", start_time="09:00", end_time="11:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Cloud", demo_video_url=DEMO_VIDEO, rating_avg=4.9, sessions_taught=30),
        ],
        "skills_learning": ["Gen AI", "Terraform"],
    },
    {
        "first_name": "Frank",
        "last_name": "Wilson",
        "email": "cloudteacher2@skillsphere.test",
        "phone_number": "+1-555-0106",
        "bio": "DevOps engineer focused on Azure and CI/CD pipelines. Love helping teams adopt cloud-native practices.",
        "location": "Denver, CO",
        "experience_level": "Intermediate",
        "education": [
            EducationEntry(degree="B.Sc Computer Engineering", institution="Colorado State", field_of_study="Computer Engineering", year_of_completion=2020),
        ],
        "timezone": "UTC-07:00",
        "availability": [
            AvailabilitySlot(day="Tuesday", start_time="18:00", end_time="20:00"),
            AvailabilitySlot(day="Thursday", start_time="18:00", end_time="20:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Cloud", demo_video_url=DEMO_VIDEO, rating_avg=4.3, sessions_taught=15),
        ],
        "skills_learning": ["Python"],
    },
    {
        "first_name": "Grace",
        "last_name": "Lee",
        "email": "cloudteacher3@skillsphere.test",
        "phone_number": "+1-555-0107",
        "bio": "Junior cloud engineer just starting my teaching journey. Excited to share what I've learned about GCP.",
        "location": "Portland, OR",
        "experience_level": "Beginner",
        "education": [
            EducationEntry(degree="B.Sc Information Systems", institution="Portland State", field_of_study="Information Systems", year_of_completion=2024),
        ],
        "timezone": "UTC-08:00",
        "availability": [
            AvailabilitySlot(day="Saturday", start_time="10:00", end_time="14:00"),
            AvailabilitySlot(day="Sunday", start_time="10:00", end_time="14:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Cloud", demo_video_url=DEMO_VIDEO, rating_avg=3.6, sessions_taught=2),
        ],
        "skills_learning": ["Java"],
    },
    {
        "first_name": "Henry",
        "last_name": "Taylor",
        "email": "cloudteacher4@skillsphere.test",
        "phone_number": "+1-555-0108",
        "bio": "Multi-cloud consultant with certifications in AWS, Azure, and GCP. I teach practical cloud architecture patterns.",
        "location": "Atlanta, GA",
        "experience_level": "Expert",
        "education": [
            EducationEntry(degree="M.Sc Computer Science", institution="Georgia Tech", field_of_study="Computer Science", year_of_completion=2015),
        ],
        "timezone": "UTC-05:00",
        "availability": [
            AvailabilitySlot(day="Monday", start_time="20:00", end_time="22:00"),
            AvailabilitySlot(day="Wednesday", start_time="20:00", end_time="22:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Cloud", demo_video_url=DEMO_VIDEO, rating_avg=4.7, sessions_taught=20),
        ],
        "skills_learning": ["Gen AI"],
    },
    # ── Gen AI (2) ──────────────────────────────────────────────
    {
        "first_name": "Irene",
        "last_name": "Thomas",
        "email": "genaiteacher1@skillsphere.test",
        "phone_number": "+1-555-0109",
        "bio": "ML researcher and practitioner. I teach practical Gen AI concepts from prompt engineering to fine-tuning LLMs.",
        "location": "Boston, MA",
        "experience_level": "Intermediate",
        "education": [
            EducationEntry(degree="M.Sc Artificial Intelligence", institution="MIT", field_of_study="Artificial Intelligence", year_of_completion=2022),
        ],
        "timezone": "UTC-05:00",
        "availability": [
            AvailabilitySlot(day="Tuesday", start_time="17:00", end_time="19:00"),
            AvailabilitySlot(day="Thursday", start_time="17:00", end_time="19:00"),
            AvailabilitySlot(day="Saturday", start_time="11:00", end_time="13:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Gen AI", demo_video_url=DEMO_VIDEO, rating_avg=4.4, sessions_taught=10),
        ],
        "skills_learning": ["Cloud"],
    },
    {
        "first_name": "Jack",
        "last_name": "Anderson",
        "email": "genaiteacher2@skillsphere.test",
        "phone_number": "+1-555-0110",
        "bio": "AI engineer building production LLM applications. Teaching advanced topics in retrieval-augmented generation and agent frameworks.",
        "location": "San Jose, CA",
        "experience_level": "Expert",
        "education": [
            EducationEntry(degree="Ph.D Computer Science", institution="Stanford University", field_of_study="Natural Language Processing", year_of_completion=2021),
        ],
        "timezone": "UTC-08:00",
        "availability": [
            AvailabilitySlot(day="Monday", start_time="19:00", end_time="21:00"),
            AvailabilitySlot(day="Wednesday", start_time="19:00", end_time="21:00"),
            AvailabilitySlot(day="Friday", start_time="19:00", end_time="21:00"),
        ],
        "skills_teaching": [
            TeachingSkill(skill_name="Gen AI", demo_video_url=DEMO_VIDEO, rating_avg=4.6, sessions_taught=18),
        ],
        "skills_learning": ["Python", "Cloud"],
    },
]


async def seed():
    await init_db()

    created = 0
    skipped = 0

    for data in USERS:
        existing = await User.find_one(User.email == data["email"])
        if existing:
            skipped += 1
            continue

        user = User(
            first_name=data["first_name"],
            last_name=data["last_name"],
            email=data["email"],
            phone_number=data["phone_number"],
            password_hash=PASSWORD_HASH,
            email_verified=True,
            profile_complete=True,
            profile_photo=None,
            bio=data["bio"],
            location=data["location"],
            experience_level=data["experience_level"],
            education_details=data["education"],
            interests=[],
            timezone=data["timezone"],
            availability=data["availability"],
            skills_teaching=data["skills_teaching"],
            skills_learning=data.get("skills_learning", []),
        )
        await user.insert()
        created += 1

    # ── Summary table ───────────────────────────────────────────
    print()
    print("=" * 92)
    print(f"  {'Name':<22} {'Email':<35} {'Password':<12} {'Skill Taught'}")
    print("=" * 92)
    for data in USERS:
        name = f"{data['first_name']} {data['last_name']}"
        skill = data["skills_teaching"][0].skill_name
        print(f"  {name:<22} {data['email']:<35} {PASSWORD:<12} {skill}")
    print("=" * 92)
    print(f"\n  Created: {created}   |   Skipped (already exist): {skipped}   |   Total in DB: {created + skipped}")
    print()


if __name__ == "__main__":
    asyncio.run(seed())
