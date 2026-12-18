import hashlib
import os
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from functools import wraps

from dotenv import load_dotenv
from flask import Flask, abort, flash, jsonify, redirect, render_template, request, session, url_for
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_wtf.csrf import CSRFProtect, generate_csrf
from sqlalchemy import CheckConstraint, Index, UniqueConstraint, func, or_, select, text, update
from sqlalchemy.exc import IntegrityError
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.middleware.proxy_fix import ProxyFix

BASE_DIR = os.path.abspath(os.path.dirname(__file__))
load_dotenv(os.path.join(BASE_DIR, '.env'))

db = SQLAlchemy()
migrate = Migrate()
csrf = CSRFProtect()


def utcnow():
    return datetime.now(timezone.utc)


def as_utc(value):
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class User(db.Model):
    __tablename__ = 'users'
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(160), nullable=False)
    username = db.Column(db.String(80), unique=True, nullable=False, index=True)
    email = db.Column(db.String(254), unique=True, nullable=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(16), nullable=False, index=True)
    student_or_faculty_id = db.Column(db.String(40), unique=True)
    account_status = db.Column(db.String(20), nullable=False, default='active')
    course = db.Column(db.String(120))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    __table_args__ = (CheckConstraint("role IN ('teacher','student')", name='ck_users_role'),)


class RegisteredDevice(db.Model):
    __tablename__ = 'registered_devices'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    device_identifier = db.Column(db.String(128), nullable=False)
    device_name = db.Column(db.String(160))
    registration_status = db.Column(db.String(20), nullable=False, default='active')
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint('user_id', 'device_identifier', name='uq_user_device'),)


class WebAuthnCredential(db.Model):
    __tablename__ = 'webauthn_credentials'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    credential_id = db.Column(db.LargeBinary, unique=True, nullable=False)
    public_key = db.Column(db.LargeBinary, nullable=False)
    sign_count = db.Column(db.BigInteger, nullable=False, default=0)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


class AttendanceSession(db.Model):
    __tablename__ = 'attendance_sessions'
    id = db.Column(db.Integer, primary_key=True)
    teacher_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    class_id = db.Column(db.String(80), nullable=False, default='GENERAL')
    session_status = db.Column(db.String(16), nullable=False, default='active', index=True)
    started_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    ended_at = db.Column(db.DateTime(timezone=True))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)


Index('uq_one_active_session_per_teacher', AttendanceSession.teacher_id, unique=True,
      postgresql_where=text("session_status = 'active'"),
      sqlite_where=text("session_status = 'active'"))


class QRToken(db.Model):
    __tablename__ = 'qr_tokens'
    id = db.Column(db.Integer, primary_key=True)
    session_id = db.Column(db.Integer, db.ForeignKey('attendance_sessions.id', ondelete='CASCADE'), nullable=False, index=True)
    token_hash = db.Column(db.String(64), unique=True, nullable=False, index=True)
    issued_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    token_status = db.Column(db.String(16), nullable=False, default='active')


class AttendanceRecord(db.Model):
    __tablename__ = 'attendance_records'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)
    session_id = db.Column(db.Integer, db.ForeignKey('attendance_sessions.id'), nullable=False)
    attendance_status = db.Column(db.String(16), nullable=False, default='present')
    marked_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    verification_method = db.Column(db.String(32), nullable=False, default='rotating_qr')
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    __table_args__ = (UniqueConstraint('student_id', 'session_id', name='uq_student_attendance_session'),)


class StudentSessionLock(db.Model):
    __tablename__ = 'student_session_locks'
    id = db.Column(db.Integer, primary_key=True)
    student_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False, index=True)
    session_id = db.Column(db.Integer, db.ForeignKey('attendance_sessions.id'), nullable=False, index=True)
    is_locked = db.Column(db.Boolean, nullable=False, default=True)
    locked_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    unlocked_at = db.Column(db.DateTime(timezone=True))
    lock_release_reason = db.Column(db.String(80))
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow)
    __table_args__ = (UniqueConstraint('student_id', 'session_id', name='uq_student_session_lock'),)


class AuthSession(db.Model):
    __tablename__ = 'auth_sessions'
    id = db.Column(db.String(36), primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)
    revoked_at = db.Column(db.DateTime(timezone=True))


class AuditLog(db.Model):
    __tablename__ = 'audit_logs'
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=True, index=True)
    action = db.Column(db.String(100), nullable=False)
    related_session_id = db.Column(db.Integer, db.ForeignKey('attendance_sessions.id'), nullable=True)
    details = db.Column(db.JSON, nullable=False, default=dict)
    created_at = db.Column(db.DateTime(timezone=True), nullable=False, default=utcnow, index=True)


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.getenv('SECRET_KEY', 'unsafe-development-key-change-me'),
        SQLALCHEMY_DATABASE_URI=os.getenv('DATABASE_URL', 'postgresql+psycopg://attendance_app:password@127.0.0.1:5432/smart_attendance'),
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        SESSION_COOKIE_SECURE=os.getenv('SESSION_COOKIE_SECURE', 'false').lower() == 'true',
        PERMANENT_SESSION_LIFETIME=timedelta(hours=10),
        WTF_CSRF_TIME_LIMIT=36000,
        QR_TTL_SECONDS=8,
        RATELIMIT_STORAGE_URI='memory://',
        PUBLIC_APP_URL=os.getenv('PUBLIC_APP_URL', '').rstrip('/'),
    )
    if test_config:
        app.config.update(test_config)
    proxy_count = max(0, int(os.getenv('TRUST_PROXY_COUNT', '0')))
    if proxy_count:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxy_count, x_proto=proxy_count, x_host=proxy_count, x_port=proxy_count)
    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)
    limiter = Limiter(get_remote_address, app=app, default_limits=['300 per hour'])

    @app.context_processor
    def inject_csrf():
        return {'csrf_token': generate_csrf}

    def audit(action, user_id=None, session_id=None, details=None):
        db.session.add(AuditLog(user_id=user_id, action=action, related_session_id=session_id, details=details or {}))

    def active_lock(user_id):
        return db.session.execute(select(StudentSessionLock).join(
            AttendanceSession, AttendanceSession.id == StudentSessionLock.session_id
        ).where(StudentSessionLock.student_id == user_id,
                StudentSessionLock.is_locked.is_(True),
                AttendanceSession.session_status == 'active')).scalars().first()

    @app.before_request
    def validate_auth_session():
        auth_id = session.get('auth_session_id')
        if not auth_id:
            return
        auth = db.session.get(AuthSession, auth_id)
        if not auth or auth.revoked_at or as_utc(auth.expires_at) <= utcnow():
            session.clear()
            return
        if auth.user_id != session.get('user_id'):
            session.clear()
            return
        user = db.session.get(User, auth.user_id)
        if not user or user.account_status != 'active':
            session.clear()
            return
        g_lock = active_lock(user.id) if user.role == 'student' else None
        # A lock is authoritative in PostgreSQL and survives refresh/browser restarts.
        request.student_attendance_locked = bool(g_lock)

    def login_required(role=None):
        def decorator(fn):
            @wraps(fn)
            def wrapped(*args, **kwargs):
                if not session.get('auth_session_id'):
                    return redirect(url_for('login', role=role or 'student'))
                user = db.session.get(User, session.get('user_id'))
                if not user or (role and user.role != role):
                    abort(403)
                request.current_user = user
                return fn(*args, **kwargs)
            return wrapped
        return decorator

    def locked_json():
        lock = active_lock(session['user_id'])
        if lock:
            return jsonify(ok=False, locked=True, message='Your account is locked for this attendance session. It will unlock when the teacher ends attendance.'), 423
        return None

    @app.route('/')
    def home():
        if session.get('role') == 'student':
            return redirect(url_for('student_dashboard'))
        if session.get('role') == 'teacher':
            return redirect(url_for('teacher_dashboard'))
        return render_template('home.html')

    @app.route('/login', methods=['GET', 'POST'])
    @limiter.limit('10 per minute', methods=['POST'])
    def login():
        existing_user_id = session.get('user_id')
        if existing_user_id and session.get('role') == 'student' and active_lock(existing_user_id):
            if request.method == 'POST':
                flash('Account switching is disabled until the teacher ends attendance.', 'error')
            return render_template('login.html', selected_role='student'), 423
        selected_role = request.values.get('role', 'student').lower()
        if selected_role not in ('student', 'teacher'):
            selected_role = 'student'
        if request.method == 'POST':
            username = request.form.get('username', '').strip()
            password = request.form.get('password', '')
            user = db.session.execute(select(User).where(or_(User.username == username, User.email == username))).scalar_one_or_none()
            if user and user.role == selected_role and user.account_status == 'active' and check_password_hash(user.password_hash, password):
                previous_auth = db.session.get(AuthSession, session.get('auth_session_id')) if session.get('auth_session_id') else None
                if previous_auth:
                    previous_auth.revoked_at = utcnow()
                if user.role == 'student' and active_lock(user.id):
                    flash('Your account is currently locked by an active attendance session. Contact the teacher.', 'error')
                    return render_template('login.html', selected_role=selected_role), 423
                session.clear()
                auth = AuthSession(id=str(uuid.uuid4()), user_id=user.id, expires_at=utcnow() + app.permanent_session_lifetime)
                db.session.add(auth)
                audit('login_success', user.id, details={'role': user.role})
                db.session.commit()
                session.permanent = True
                session.update(user_id=user.id, name=user.name, role=user.role,
                               student_id=user.student_or_faculty_id, auth_session_id=auth.id)
                return redirect(url_for('student_dashboard' if user.role == 'student' else 'teacher_dashboard'))
            audit('login_failed', user.id if user else None, details={'username': username[:80], 'selected_role': selected_role})
            db.session.commit()
            flash('Invalid username, password or account type.', 'error')
        return render_template('login.html', selected_role=selected_role)

    @app.route('/teacher/login')
    def teacher_login_alias():
        return redirect(url_for('login', role='teacher'))

    @app.route('/student/login')
    def student_login_alias():
        return redirect(url_for('login', role='student'))

    @app.route('/teacher/dashboard')
    @login_required('teacher')
    def teacher_dashboard():
        active = db.session.execute(select(AttendanceSession).where(
            AttendanceSession.teacher_id == request.current_user.id,
            AttendanceSession.session_status == 'active').order_by(AttendanceSession.id.desc())).scalars().first()
        records = []
        if active:
            records = db.session.execute(select(AttendanceRecord, User).join(User, User.id == AttendanceRecord.student_id).where(
                AttendanceRecord.session_id == active.id).order_by(AttendanceRecord.marked_at.desc())).all()
        students = db.session.execute(select(User).where(User.role == 'student', User.account_status == 'active').order_by(User.name)).scalars().all()
        present_ids = {record.student_id for record, _user in records}
        absent_students = [student for student in students if student.id not in present_ids]
        past_sessions = db.session.execute(select(AttendanceSession).where(
            AttendanceSession.teacher_id == request.current_user.id,
            AttendanceSession.session_status == 'ended').order_by(AttendanceSession.started_at.desc()).limit(10)).scalars().all()
        history_counts = {}
        for old_session in past_sessions:
            history_counts[old_session.id] = db.session.execute(select(func.count(AttendanceRecord.id)).where(
                AttendanceRecord.session_id == old_session.id)).scalar_one()
        return render_template('teacher_dashboard.html', active=active, records=records, total_students=len(students),
                               absent_students=absent_students, past_sessions=past_sessions, history_counts=history_counts)

    @app.post('/teacher/start')
    @login_required('teacher')
    def start_session():
        active = db.session.execute(select(AttendanceSession).where(
            AttendanceSession.teacher_id == request.current_user.id,
            AttendanceSession.session_status == 'active').with_for_update()).scalar_one_or_none()
        if active:
            flash('You already have an active attendance session.', 'error')
            return redirect(url_for('teacher_dashboard'))
        item = AttendanceSession(teacher_id=request.current_user.id, class_id=request.form.get('class_id', 'GENERAL')[:80])
        db.session.add(item)
        db.session.flush()
        issue_token(item.id)
        audit('attendance_session_started', request.current_user.id, item.id)
        db.session.commit()
        flash('Attendance session started. The rotating QR is ready.', 'success')
        return redirect(url_for('teacher_dashboard'))

    def issue_token(session_id):
        now = utcnow()
        db.session.execute(update(QRToken).where(QRToken.session_id == session_id, QRToken.token_status == 'active').values(token_status='revoked'))
        raw = secrets.token_urlsafe(32)
        item = QRToken(session_id=session_id, token_hash=hashlib.sha256(raw.encode()).hexdigest(),
                       issued_at=now, expires_at=now + timedelta(seconds=app.config['QR_TTL_SECONDS']), token_status='active')
        db.session.add(item)
        return raw

    @app.post('/api/teacher/qr-token')
    @login_required('teacher')
    def refresh_qr_token():
        active = db.session.execute(select(AttendanceSession).where(
            AttendanceSession.teacher_id == request.current_user.id,
            AttendanceSession.session_status == 'active').with_for_update()).scalar_one_or_none()
        if not active:
            return jsonify(ok=False, message='There is no active attendance session.'), 404
        raw = issue_token(active.id)
        db.session.commit()
        response = jsonify(ok=True, token=raw, expires_in=app.config['QR_TTL_SECONDS'])
        response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, private'
        return response

    @app.post('/teacher/end')
    @login_required('teacher')
    def end_session():
        active = db.session.execute(select(AttendanceSession).where(
            AttendanceSession.teacher_id == request.current_user.id,
            AttendanceSession.session_status == 'active').with_for_update()).scalar_one_or_none()
        if active:
            now = utcnow()
            active.session_status = 'ended'
            active.ended_at = now
            db.session.execute(update(QRToken).where(QRToken.session_id == active.id).values(token_status='revoked'))
            db.session.execute(update(StudentSessionLock).where(
                StudentSessionLock.session_id == active.id, StudentSessionLock.is_locked.is_(True)
            ).values(is_locked=False, unlocked_at=now, lock_release_reason='teacher_ended_attendance', updated_at=now))
            audit('attendance_session_ended_and_locks_released', request.current_user.id, active.id)
            db.session.commit()
            flash('Attendance ended. All student account locks for this session have been released.', 'success')
        return redirect(url_for('teacher_dashboard'))

    @app.post('/api/mark-attendance')
    @login_required('student')
    @limiter.limit('30 per minute')
    def mark_attendance():
        locked = locked_json()
        if locked:
            return locked
        data = request.get_json(silent=True) or {}
        token = (data.get('token') or '').strip()
        if not token or len(token) > 256:
            return jsonify(ok=False, message='QR code is empty or invalid.'), 400
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        now = utcnow()
        try:
            qr = db.session.execute(select(QRToken).where(
                QRToken.token_hash == token_hash, QRToken.token_status == 'active', QRToken.expires_at > now
            ).with_for_update()).scalar_one_or_none()
            if not qr:
                return jsonify(ok=False, message='This QR code has expired or is invalid. Scan the latest code.'), 400
            attendance_session = db.session.execute(select(AttendanceSession).where(
                AttendanceSession.id == qr.session_id, AttendanceSession.session_status == 'active'
            ).with_for_update()).scalar_one_or_none()
            if not attendance_session:
                return jsonify(ok=False, message='This attendance session has ended.'), 400
            existing = db.session.execute(select(AttendanceRecord).where(
                AttendanceRecord.student_id == request.current_user.id,
                AttendanceRecord.session_id == attendance_session.id
            )).scalar_one_or_none()
            if existing:
                return jsonify(ok=False, message='Your attendance has already been marked for this session.'), 409
            record = AttendanceRecord(student_id=request.current_user.id, session_id=attendance_session.id)
            lock = StudentSessionLock(student_id=request.current_user.id, session_id=attendance_session.id, is_locked=True)
            db.session.add_all([record, lock])
            audit('attendance_marked_and_student_locked', request.current_user.id, attendance_session.id)
            db.session.commit()
            return jsonify(ok=True, locked=True, message='Attendance marked successfully. Your account is now locked until the teacher ends attendance.')
        except IntegrityError:
            db.session.rollback()
            return jsonify(ok=False, message='Attendance has already been recorded for this session.'), 409

    @app.get('/api/student/lock-status')
    @login_required('student')
    def lock_status():
        lock = active_lock(request.current_user.id)
        return jsonify(locked=bool(lock), session_id=lock.session_id if lock else None)

    @app.get('/student/dashboard')
    @login_required('student')
    def student_dashboard():
        history = db.session.execute(select(AttendanceRecord, AttendanceSession).join(
            AttendanceSession, AttendanceSession.id == AttendanceRecord.session_id
        ).where(AttendanceRecord.student_id == request.current_user.id).order_by(AttendanceRecord.marked_at.desc())).all()
        count = len(history)
        total_sessions = db.session.execute(select(func.count(AttendanceSession.id)).where(AttendanceSession.session_status == 'ended')).scalar_one()
        percentage = round((count / total_sessions) * 100, 1) if total_sessions else 0
        lock = active_lock(request.current_user.id)
        return render_template('student_dashboard.html', history=history, attendance_percentage=percentage, attendance_count=count, attendance_locked=bool(lock))

    @app.get('/api/teacher/attendance')
    @login_required('teacher')
    def teacher_attendance_api():
        active = db.session.execute(select(AttendanceSession).where(
            AttendanceSession.teacher_id == request.current_user.id, AttendanceSession.session_status == 'active')).scalars().first()
        if not active:
            return jsonify(active=False, present=[], present_count=0)
        rows = db.session.execute(select(AttendanceRecord, User).join(User, User.id == AttendanceRecord.student_id).where(AttendanceRecord.session_id == active.id)).all()
        present = [{'student_id': u.student_or_faculty_id, 'name': u.name, 'marked_at': r.marked_at.isoformat()} for r, u in rows]
        present_ids = {r.student_id for r, _u in rows}
        students = db.session.execute(select(User).where(User.role == 'student', User.account_status == 'active').order_by(User.name)).scalars().all()
        absent = [{'student_id': u.student_or_faculty_id, 'name': u.name} for u in students if u.id not in present_ids]
        return jsonify(active=True, present=present, absent=absent, present_count=len(present))

    @app.post('/logout')
    def logout():
        if not session.get('auth_session_id'):
            session.clear()
            return redirect(url_for('home'))
        user_id = session.get('user_id')
        auth = db.session.get(AuthSession, session.get('auth_session_id'))
        if session.get('role') == 'student' and active_lock(user_id):
            if request.is_json:
                return jsonify(ok=False, locked=True, message='Logout is disabled until the teacher ends attendance.'), 423
            flash('Logout is disabled until the teacher ends attendance.', 'error')
            return redirect(url_for('student_dashboard'))
        if auth:
            auth.revoked_at = utcnow()
        audit('logout', user_id)
        db.session.commit()
        session.clear()
        return jsonify(ok=True) if request.is_json else redirect(url_for('home'))

    @app.errorhandler(429)
    def rate_limited(_error):
        return jsonify(ok=False, message='Too many requests. Please wait and try again.'), 429

    @app.get('/health')
    def health():
        try:
            db.session.execute(select(1))
            return jsonify(status='ok', database='connected')
        except Exception:
            db.session.rollback()
            return jsonify(status='error', database='unavailable'), 503

    return app


app = create_app()

if __name__ == '__main__':
    app.run(host='127.0.0.1', port=int(os.getenv('PORT', '5000')),
            debug=os.getenv('FLASK_DEBUG', 'false').lower() == 'true')
