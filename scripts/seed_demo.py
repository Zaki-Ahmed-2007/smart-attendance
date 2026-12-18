"""Create the documented demo accounts. Run once after `flask db upgrade`."""
import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import app, db, User
from werkzeug.security import generate_password_hash

accounts = [
    ('Demo Teacher', 'teacher', 'teacher@demo.local', 'T001', 'teacher123', 'teacher'),
    ('Aarav Sharma', 'student1', 'student1@demo.local', 'STU001', 'student123', 'student'),
    ('Sara Khan', 'student2', 'student2@demo.local', 'STU002', 'student123', 'student'),
    ('Rahul Patel', 'student3', 'student3@demo.local', 'STU003', 'student123', 'student'),
    ('Priya Verma', 'student4', 'student4@demo.local', 'STU004', 'student123', 'student'),
    ('Arjun Mehta', 'student5', 'student5@demo.local', 'STU005', 'student123', 'student'),
]
with app.app_context():
    for name, username, email, person_id, password, role in accounts:
        if not User.query.filter_by(username=username).first():
            db.session.add(User(name=name, username=username, email=email,
                student_or_faculty_id=person_id, password_hash=generate_password_hash(password), role=role))
    db.session.commit()
    print('Demo accounts created (existing accounts were preserved).')
    print('Teacher: teacher / teacher123')
    for i in range(1, 6): print(f'Student: student{i} / student123')
    print('Change these demo passwords before any real deployment.')
