from flask import Flask, render_template, redirect, url_for, flash, request
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
from werkzeug.utils import secure_filename
import os
import uuid

app = Flask(__name__)
app.config['SECRET_KEY'] = 'uet_taxila_secret'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///uet_rental.db'
# Upload configuration
app.config['UPLOAD_FOLDER'] = os.path.join('static', 'uploads')
app.config['ALLOWED_EXTENSIONS'] = {'png', 'jpg', 'jpeg', 'gif'}

# Ensure upload folder exists
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)
db = SQLAlchemy(app)

login_manager = LoginManager()
login_manager.init_app(app)
login_manager.login_view = 'login'

# --- Models ---
class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    reg_number = db.Column(db.String(20), unique=True, nullable=False)
    department = db.Column(db.String(50))
    password = db.Column(db.String(200), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    bookings = db.relationship('Booking', backref='student', lazy=True)

class Car(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    model = db.Column(db.String(50))
    rate = db.Column(db.Integer, nullable=False)
    plate = db.Column(db.String(20), unique=True)
    image_url = db.Column(db.String(500))
    owner_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=True)
    owner_phone = db.Column(db.String(30))
    owner_reg = db.Column(db.String(50))

class Booking(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    car_id = db.Column(db.Integer, db.ForeignKey('car.id'), nullable=False)
    hours = db.Column(db.Integer, nullable=False)
    total_price = db.Column(db.Integer, nullable=False)
    status = db.Column(db.String(20), default='Pending')
    payment_method = db.Column(db.String(50))
    transaction_id = db.Column(db.String(200))
    contact_phone = db.Column(db.String(50))
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)
    car = db.relationship('Car', lazy='joined')


class Notification(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    booking_id = db.Column(db.Integer, db.ForeignKey('booking.id'), nullable=True)
    message = db.Column(db.String(500))
    is_read = db.Column(db.Boolean, default=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    user = db.relationship('User', lazy='joined')
    booking = db.relationship('Booking', lazy='joined')


class Message(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    sender_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    receiver_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    booking_id = db.Column(db.Integer, db.ForeignKey('booking.id'), nullable=True)
    content = db.Column(db.String(1000))
    is_read = db.Column(db.Boolean, default=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

    sender = db.relationship('User', foreign_keys=[sender_id], lazy='joined')
    receiver = db.relationship('User', foreign_keys=[receiver_id], lazy='joined')
    booking = db.relationship('Booking', lazy='joined')


@app.context_processor
def inject_unread_notifications():
    try:
        if current_user.is_authenticated:
            count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
        else:
            count = 0
    except Exception:
        count = 0
    # unread messages count
    try:
        if current_user.is_authenticated:
            unread_msgs = Message.query.filter_by(receiver_id=current_user.id, is_read=False).count()
        else:
            unread_msgs = 0
    except Exception:
        unread_msgs = 0
    return dict(unread_count=count, unread_messages=unread_msgs)


@app.route('/notifications')
@login_required
def notifications():
    notes = Notification.query.filter_by(user_id=current_user.id).order_by(Notification.timestamp.desc()).all()
    return render_template('notifications.html', notifications=notes)


@app.route('/messages')
@login_required
def messages():
    # aggregation of conversation partners
    msgs = Message.query.filter((Message.sender_id == current_user.id) | (Message.receiver_id == current_user.id)).order_by(Message.timestamp.desc()).all()
    partners = {}
    for m in msgs:
        other_id = m.receiver_id if m.sender_id == current_user.id else m.sender_id
        if other_id not in partners:
            partners[other_id] = {'user': m.sender if m.sender_id != current_user.id else m.receiver, 'last': m, 'unread': 0}
    # compute unread counts per partner
    for other_id in list(partners.keys()):
        unread = Message.query.filter_by(sender_id=other_id, receiver_id=current_user.id, is_read=False).count()
        partners[other_id]['unread'] = unread
    convos = [partners[k] for k in partners]
    return render_template('messages.html', convos=convos)


@app.route('/chat/<int:other_id>', methods=['GET', 'POST'])
@login_required
def chat(other_id):
    if other_id == current_user.id:
        flash('Cannot chat with yourself.')
        return redirect(url_for('messages'))
    other = User.query.get_or_404(other_id)
    if request.method == 'POST':
        content = request.form.get('content','').strip()
        if not content:
            flash('Cannot send empty message.')
            return redirect(url_for('chat', other_id=other_id))
        m = Message(sender_id=current_user.id, receiver_id=other_id, content=content)
        db.session.add(m)
        # notify the receiver
        note_text = f"New message from {current_user.username}."
        n = Notification(user_id=other_id, message=note_text)
        db.session.add(n)
        db.session.commit()
        return redirect(url_for('chat', other_id=other_id))

    # GET -> load conversation
    messages_q = Message.query.filter(
        ((Message.sender_id == current_user.id) & (Message.receiver_id == other_id)) |
        ((Message.sender_id == other_id) & (Message.receiver_id == current_user.id))
    ).order_by(Message.timestamp.asc()).all()
    # mark incoming messages as read
    unread = Message.query.filter_by(sender_id=other_id, receiver_id=current_user.id, is_read=False).all()
    for um in unread:
        um.is_read = True
    if unread:
        db.session.commit()
    return render_template('chat.html', other=other, messages=messages_q)


@app.route('/notifications/mark_read/<int:note_id>', methods=['POST'])
@login_required
def mark_notification_read(note_id):
    n = Notification.query.get_or_404(note_id)
    if n.user_id != current_user.id:
        flash('Not authorized')
        return redirect(url_for('notifications'))
    n.is_read = True
    db.session.commit()
    return redirect(url_for('notifications'))


@app.route('/notifications/approve/<int:note_id>', methods=['POST'])
@login_required
def approve_notification(note_id):
    n = Notification.query.get_or_404(note_id)
    if n.user_id != current_user.id and not current_user.is_admin:
        flash('Not authorized')
        return redirect(url_for('notifications'))
    if not n.booking_id:
        flash('This notification is not associated with a booking.')
        return redirect(url_for('notifications'))
    b = Booking.query.get_or_404(n.booking_id)
    car = Car.query.get(b.car_id)
    # only owner or admin may approve
    if not (current_user.is_admin or (car.owner_id and current_user.id == car.owner_id)):
        flash('You are not authorized to approve this booking.')
        return redirect(url_for('notifications'))
    if b.status in ('Cancelled','Rejected','Confirmed'):
        flash('This booking cannot be approved.')
        return redirect(url_for('notifications'))
    b.status = 'Confirmed'
    n.is_read = True
    # notify the requester
    note_text = f"Your booking #{b.id} for {car.name} has been approved."
    nn = Notification(user_id=b.user_id, message=note_text)
    db.session.add(nn)
    db.session.commit()
    flash('Booking approved.')
    return redirect(url_for('notifications'))


@app.route('/notifications/reject/<int:note_id>', methods=['POST'])
@login_required
def reject_notification(note_id):
    n = Notification.query.get_or_404(note_id)
    if n.user_id != current_user.id and not current_user.is_admin:
        flash('Not authorized')
        return redirect(url_for('notifications'))
    if not n.booking_id:
        flash('This notification is not associated with a booking.')
        return redirect(url_for('notifications'))
    b = Booking.query.get_or_404(n.booking_id)
    car = Car.query.get(b.car_id)
    if not (current_user.is_admin or (car.owner_id and current_user.id == car.owner_id)):
        flash('You are not authorized to reject this booking.')
        return redirect(url_for('notifications'))
    if b.status in ('Cancelled','Confirmed','Rejected'):
        flash('This booking cannot be rejected.')
        return redirect(url_for('notifications'))
    b.status = 'Rejected'
    n.is_read = True
    # notify the requester
    note_text = f"Your booking #{b.id} for {car.name} has been rejected."
    nn = Notification(user_id=b.user_id, message=note_text)
    db.session.add(nn)
    db.session.commit()
    flash('Booking rejected.')
    return redirect(url_for('notifications'))

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- Routes ---

@app.route('/')
def index():
    cars = Car.query.all()
    # The home page acts as the dashboard for logged-in users
    return render_template('index.html', cars=cars)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        user = User.query.filter_by(username=request.form['username']).first()
        if user and check_password_hash(user.password, request.form['password']):
            login_user(user)
            # After successful login open the admin dashboard for easier access
            return redirect(url_for('admin'))
        flash('Invalid credentials.')
    return render_template('login.html')

@app.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form['username'].strip()
        reg_number = request.form['reg_number'].strip()
        # Check uniqueness first to avoid IntegrityError
        if User.query.filter_by(username=username).first():
            flash('Username already taken — please choose another.')
            return redirect(url_for('signup'))
        if User.query.filter_by(reg_number=reg_number).first():
            flash('Registration number already in use. If this is your account, please login.')
            return redirect(url_for('signup'))

        hashed_pw = generate_password_hash(request.form['password'], method='pbkdf2:sha256')
        new_user = User(
            username=username,
            reg_number=reg_number,
            department=request.form.get('department','').strip(),
            password=hashed_pw
        )
        db.session.add(new_user)
        try:
            db.session.commit()
        except Exception:
            db.session.rollback()
            flash('Could not create account due to server error. Try again or contact support.')
            return redirect(url_for('signup'))

        login_user(new_user) # Auto-login after signup
        # After signup, open the admin dashboard (non-admin users see a limited view)
        return redirect(url_for('admin'))
    return render_template('signup.html')



@app.route('/admin')
@login_required
def admin():
    # Any logged-in user can view this page; vehicle additions are handled on /admin/add
    cars = Car.query.all()
    return render_template('admin.html', cars=cars)



def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in app.config['ALLOWED_EXTENSIONS']


@app.route('/admin/add', methods=['GET', 'POST'])
@login_required
def admin_add():
    # Any authenticated user may add a vehicle
    if request.method == 'POST':
        # Validate fields
        name = request.form.get('name', '').strip()
        model = request.form.get('model', '').strip()
        plate = request.form.get('plate', '').strip()
        phone = request.form.get('phone', '').strip()
        reg_number = request.form.get('reg_number', '').strip()
        try:
            rate = int(request.form.get('rate', 0))
            if rate < 0:
                raise ValueError()
        except (ValueError, TypeError):
            flash('Please enter a valid hourly rate (a positive number).')
            return redirect(url_for('admin_add'))

        # Handle image upload
        image_file = request.files.get('image')
        image_path = ''
        if image_file and image_file.filename:
            if not allowed_file(image_file.filename):
                flash('Unsupported image type. Use png/jpg/jpeg/gif.')
                return redirect(url_for('admin_add'))
            filename = secure_filename(image_file.filename)
            unique = f"{uuid.uuid4().hex}_{filename}"
            save_path = os.path.join(app.config['UPLOAD_FOLDER'], unique)
            image_file.save(save_path)
            # store path relative to /static
            image_path = os.path.join('uploads', unique).replace('\\', '/')

        new_car = Car(name=name, model=model, rate=rate, plate=plate, image_url=image_path,
                      owner_id=current_user.id, owner_phone=phone, owner_reg=reg_number)
        db.session.add(new_car)
        try:
            db.session.commit()
        except Exception as e:
            db.session.rollback()
            flash('Could not add vehicle. Maybe the plate number is already used.')
            return redirect(url_for('admin_add'))
        flash('Vehicle added successfully.')
        return redirect(url_for('admin'))

    return render_template('add_vehicle.html')


@app.route('/admin/delete/<int:car_id>', methods=['POST'])
@login_required
def admin_delete(car_id):
    car = Car.query.get_or_404(car_id)
    # only owner or admin may delete
    if not (current_user.is_admin or current_user.id == car.owner_id):
        flash('You are not authorized to remove this vehicle.')
        return redirect(url_for('admin'))
    db.session.delete(car)
    db.session.commit()
    flash('Vehicle removed.')
    return redirect(url_for('admin'))


@app.route('/admin/edit/<int:car_id>', methods=['GET', 'POST'])
@login_required
def admin_edit(car_id):
    car = Car.query.get_or_404(car_id)
    if not (current_user.is_admin or current_user.id == car.owner_id):
        flash('You are not authorized to edit this vehicle.')
        return redirect(url_for('admin'))
    if request.method == 'POST':
        car.name = request.form.get('name', car.name)
        car.model = request.form.get('model', car.model)
        try:
            r = int(request.form.get('rate', car.rate))
            if r < 0:
                raise ValueError()
            car.rate = r
        except (ValueError, TypeError):
            flash('Please enter a valid hourly rate.')
            return redirect(url_for('admin_edit', car_id=car_id))
        car.plate = request.form.get('plate', car.plate)
        car.owner_phone = request.form.get('phone', car.owner_phone)
        car.owner_reg = request.form.get('reg_number', car.owner_reg)

        image_file = request.files.get('image')
        if image_file and image_file.filename:
            if not allowed_file(image_file.filename):
                flash('Unsupported image type.')
                return redirect(url_for('admin_edit', car_id=car_id))
            filename = secure_filename(image_file.filename)
            unique = f"{uuid.uuid4().hex}_{filename}"
            save_path = os.path.join(app.config['UPLOAD_FOLDER'], unique)
            image_file.save(save_path)
            car.image_url = os.path.join('uploads', unique).replace('\\', '/')

        db.session.commit()
        flash('Vehicle updated.')
        return redirect(url_for('admin'))

    return render_template('edit_vehicle.html', car=car)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))


@app.route('/dashboard', methods=['GET'])
@login_required
def dashboard():
    q = request.args.get('q', '').strip()
    if q:
        vehicles = Car.query.filter(
            (Car.name.ilike(f"%{q}%")) | (Car.model.ilike(f"%{q}%")) | (Car.plate.ilike(f"%{q}%"))
        ).all()
    else:
        vehicles = Car.query.order_by(Car.id.desc()).limit(20).all()

    # show bookings for user
    if current_user.is_admin:
        bookings = Booking.query.order_by(Booking.timestamp.desc()).limit(50).all()
    else:
        bookings = Booking.query.filter_by(user_id=current_user.id).order_by(Booking.timestamp.desc()).all()

    # Bookings for vehicles owned by current user
    if current_user.is_admin:
        bookings_for_owned = Booking.query.order_by(Booking.timestamp.desc()).limit(50).all()
    else:
        bookings_for_owned = Booking.query.join(Car).filter(Car.owner_id == current_user.id).order_by(Booking.timestamp.desc()).all()

    # unread notification count
    unread_count = Notification.query.filter_by(user_id=current_user.id, is_read=False).count()
    return render_template('dashboard.html', vehicles=vehicles, bookings=bookings, bookings_for_owned=bookings_for_owned, unread_count=unread_count)


@app.route('/booking/cancel/<int:booking_id>', methods=['POST'])
@login_required
def cancel_booking(booking_id):
    b = Booking.query.get_or_404(booking_id)
    if b.user_id != current_user.id and not current_user.is_admin:
        flash('You cannot cancel this booking.')
        return redirect(url_for('dashboard'))
    if b.status in ('Confirmed','Payment Submitted'):
        flash('Cannot cancel a confirmed booking.')
        return redirect(url_for('dashboard'))
    b.status = 'Cancelled'
    db.session.commit()
    flash('Booking cancelled.')
    return redirect(url_for('dashboard'))


@app.route('/booking/confirm/<int:booking_id>', methods=['POST'])
@login_required
def confirm_booking(booking_id):
    b = Booking.query.get_or_404(booking_id)
    car = Car.query.get(b.car_id)
    # only car owner or admin can confirm
    if not (current_user.is_admin or (car.owner_id and current_user.id == car.owner_id)):
        flash('You are not authorized to confirm this booking.')
        return redirect(url_for('dashboard'))
    if b.status in ('Cancelled','Rejected'):
        flash('Cannot confirm this booking.')
        return redirect(url_for('dashboard'))
    b.status = 'Confirmed'
    db.session.commit()
    flash('Booking confirmed.')
    return redirect(url_for('dashboard'))


@app.route('/booking/reject/<int:booking_id>', methods=['POST'])
@login_required
def reject_booking(booking_id):
    b = Booking.query.get_or_404(booking_id)
    car = Car.query.get(b.car_id)
    if not (current_user.is_admin or (car.owner_id and current_user.id == car.owner_id)):
        flash('You are not authorized to reject this booking.')
        return redirect(url_for('dashboard'))
    if b.status in ('Cancelled','Confirmed'):
        flash('Cannot reject this booking.')
        return redirect(url_for('dashboard'))
    b.status = 'Rejected'
    db.session.commit()
    flash('Booking rejected.')
    return redirect(url_for('dashboard'))

@app.route('/checkout/<int:car_id>', methods=['GET', 'POST'])
@login_required
def checkout(car_id):
    car = Car.query.get_or_404(car_id)
    if request.method == 'POST':
        try:
            hours = int(request.form.get('hours', 1))
            if hours < 1:
                raise ValueError('Hours must be >= 1')
        except (ValueError, TypeError):
            flash('Please enter a valid number of hours (minimum 1).')
            return redirect(url_for('checkout', car_id=car_id))

        # payment and contact info
        payment_method = request.form.get('payment_method', 'COD')
        transaction_id = request.form.get('transaction_id', '').strip()
        contact_phone = request.form.get('contact_phone', '').strip()

        total = car.rate * hours
        # decide status
        if payment_method in ('EasyPaisa', 'JazzCash') and transaction_id:
            status = 'Payment Submitted'
        elif payment_method == 'COD':
            status = 'COD Requested'
        else:
            status = 'Pending Payment'

        new_booking = Booking(user_id=current_user.id, car_id=car.id, hours=hours, total_price=total,
                              payment_method=payment_method, transaction_id=transaction_id, contact_phone=contact_phone,
                              status=status)
        db.session.add(new_booking)
        db.session.commit()
        # Notify the car owner (if different from current user)
        if car.owner_id and car.owner_id != current_user.id:
            note_text = f"New booking request #{new_booking.id} for {car.name} by {current_user.username}."
            n = Notification(user_id=car.owner_id, message=note_text, booking_id=new_booking.id)
            db.session.add(n)
            db.session.commit()
        flash('Booking request submitted.')
        return render_template('checkout.html', car=car, hours=hours, total=total, payment_method=payment_method, status=status)

    # GET -> show booking form
    return render_template('checkout.html', car=car)

if __name__ == '__main__':
    # Development convenience: reset the database schema (removes any dummy/demo data)
    # WARNING: this drops all tables and recreates them. Only used here per request to remove dummy data.
    with app.app_context():
        db.drop_all()
        db.create_all()
    app.run(debug=True)
    