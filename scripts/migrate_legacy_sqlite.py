"""Import the original SQLite demo database into the configured PostgreSQL database.
Run after `flask db upgrade`. Existing target users/records are not duplicated.
"""
import os, sqlite3, sys
from datetime import datetime, timezone, timedelta
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from app import app, db, User, AttendanceSession, AttendanceRecord

source = os.environ.get('LEGACY_SQLITE_PATH', os.path.join(os.path.dirname(os.path.dirname(__file__)), 'database.db'))
if not os.path.exists(source):
    raise SystemExit(f'Legacy SQLite database not found: {source}. Nothing was imported.')


def parse_legacy_time(value, fallback=None):
    if not value:
        return fallback or datetime.now(timezone.utc)
    try:
        parsed = datetime.fromisoformat(value)
        return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)
    except (TypeError, ValueError):
        return fallback or datetime.now(timezone.utc)


old = sqlite3.connect(source)
old.row_factory = sqlite3.Row
with app.app_context():
    user_map = {}
    legacy_users = old.execute('SELECT * FROM users').fetchall()
    for row in legacy_users:
        user = User.query.filter_by(username=row['username']).first()
        if not user:
            user = User(name=row['name'], username=row['username'], password_hash=row['password_hash'],
                        role=row['role'], student_or_faculty_id=row['student_id'], account_status='active')
            db.session.add(user)
            db.session.flush()
        user_map[row['id']] = user
    db.session.flush()

    session_map = {}
    for row in old.execute('SELECT * FROM attendance_sessions').fetchall():
        teacher = user_map.get(row['teacher_id'])
        if not teacher:
            continue
        started = parse_legacy_time(row['created_at'])
        item = AttendanceSession.query.filter_by(teacher_id=teacher.id, class_id='LEGACY_IMPORT', started_at=started).first()
        if not item:
            item = AttendanceSession(teacher_id=teacher.id, class_id='LEGACY_IMPORT', session_status='ended',
                                     started_at=started, ended_at=started, created_at=started)
            db.session.add(item)
            db.session.flush()
        session_map[row['id']] = item

    student_by_legacy_id = {row['student_id']: user_map[row['id']] for row in legacy_users if row['student_id']}
    for row in old.execute('SELECT * FROM attendance').fetchall():
        student = student_by_legacy_id.get(row['student_id'])
        target_session = session_map.get(row['session_id'])
        if student and target_session and not AttendanceRecord.query.filter_by(student_id=student.id, session_id=target_session.id).first():
            marked = parse_legacy_time(row['marked_at'])
            db.session.add(AttendanceRecord(student_id=student.id, session_id=target_session.id,
                marked_at=marked, created_at=marked, verification_method='legacy_sqlite_import'))
    db.session.commit()
    print(f'Imported legacy accounts and attendance from {source}. Imported sessions are closed; legacy QR tokens were intentionally discarded.')
old.close()
