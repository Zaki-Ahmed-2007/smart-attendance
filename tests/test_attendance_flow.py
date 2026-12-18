import hashlib
from datetime import timedelta
import pytest
from app import create_app, db, User, AttendanceSession, QRToken, AttendanceRecord, StudentSessionLock, utcnow
from werkzeug.security import generate_password_hash

@pytest.fixture()
def app():
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret',
        'SQLALCHEMY_DATABASE_URI': 'sqlite:///:memory:', 'WTF_CSRF_ENABLED': False,
        'SESSION_COOKIE_SECURE': False, 'RATELIMIT_ENABLED': False})
    with app.app_context():
        db.create_all()
        teacher = User(name='Teacher', username='teacher', password_hash=generate_password_hash('pass'), role='teacher', student_or_faculty_id='T001')
        student = User(name='Student', username='student1', password_hash=generate_password_hash('pass'), role='student', student_or_faculty_id='S001')
        db.session.add_all([teacher, student]); db.session.commit()
        yield app
        db.session.remove(); db.drop_all()


def login(client, role, username):
    return client.post('/login', data={'role': role, 'username': username, 'password': 'pass'}, follow_redirects=True)


def test_attendance_lock_and_teacher_release(app):
    teacher_client = app.test_client(); student_client = app.test_client()
    login(teacher_client, 'teacher', 'teacher')
    login(student_client, 'student', 'student1')
    with app.app_context():
        teacher = User.query.filter_by(username='teacher').one()
        student = User.query.filter_by(username='student1').one()
        attendance_session = AttendanceSession(teacher_id=teacher.id, class_id='TEST')
        db.session.add(attendance_session); db.session.flush()
        raw = 'test-rotating-qr-token'
        db.session.add(QRToken(session_id=attendance_session.id,
            token_hash=hashlib.sha256(raw.encode()).hexdigest(), issued_at=utcnow(),
            expires_at=utcnow()+timedelta(seconds=8), token_status='active'))
        db.session.commit(); session_id = attendance_session.id
    marked = student_client.post('/api/mark-attendance', json={'token': raw})
    assert marked.status_code == 200 and marked.json['locked'] is True
    assert student_client.post('/logout').status_code == 423
    with app.app_context():
        assert AttendanceRecord.query.filter_by(session_id=session_id).count() == 1
        assert StudentSessionLock.query.filter_by(session_id=session_id, is_locked=True).count() == 1
    ended = teacher_client.post('/teacher/end', follow_redirects=True)
    assert ended.status_code == 200
    assert student_client.post('/logout', follow_redirects=True).status_code == 200
    with app.app_context():
        assert StudentSessionLock.query.filter_by(session_id=session_id, is_locked=True).count() == 0
