import os
from flask import session, request, jsonify, Blueprint
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func, and_
from app.utils.auth_utils import login_required, ROLE_ACCESS_MAP, user_access_required
from app.models import db,Users, Orders, Test_mode
from datetime import datetime,timedelta
auth_router = Blueprint("auth", __name__)

@auth_router.route("/dashboard", methods=['GET'])
@login_required
def dashboard_api():
    if request.is_json:
        todaySummary={}
        today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
        today_end = datetime.now().replace(hour=19,minute=0,second=0,microsecond=0)
        
        yesterday_start = datetime.now().replace(hour=9, minute=0, second=0, microsecond=0) - timedelta(days=1)
        yesterday_end = yesterday_start.replace(hour=19,minute=0,second=0,microsecond=0)
        
        today_total_orders = db.session.query(Orders).filter(Orders.created_date_time >= today_start, Orders.created_date_time <= today_end).count()
        today_total_products = db.session.query(func.sum(Orders.total_product_count)).filter(
                and_(
                    Orders.created_date_time >= today_start,
                    Orders.created_date_time <= today_end
                ),
                and_(Orders.status == 'S')
            ).scalar() or 0
        today_automated_products = db.session.query(func.sum(Orders.success_product_count)).filter(
                and_(
                    Orders.created_date_time >= today_start,
                    Orders.created_date_time <= today_end
                ),
                and_(Orders.status == 'S')
            ).scalar() or 0
        today_failed_products = db.session.query(func.sum(Orders.failed_product_count)).filter(
                and_(
                    Orders.created_date_time >= today_start,
                    Orders.created_date_time <= today_end
                ),
                and_(Orders.status == 'F')
            ).scalar() or 0
        
        now = datetime.now()
        today_7pm = now.replace(hour=19, minute=0, second=0, microsecond=0)
        tomorrow_9am = (now + timedelta(days=1)).replace(hour=9, minute=0, second=0, microsecond=0)
        if now >= today_7pm or now < tomorrow_9am:
            today_manually_processed_products = (
                db.session.query(Test_mode.manually_processed_product_count)
                .filter_by(id=1)
                .scalar()
                or 0
            )
        else:
            today_manually_processed_products = 0
        
        yesterday_total_orders = db.session.query(Orders).filter(Orders.created_date_time >= yesterday_start, Orders.created_date_time <= yesterday_end).count()
        yesterday_total_products = db.session.query(func.sum(Orders.total_product_count)).filter(
                and_(
                    Orders.created_date_time >= yesterday_start,
                    Orders.created_date_time <= yesterday_end
                ),
                and_(Orders.status == 'S')
            ).scalar() or 0
        yesterday_automated_products = db.session.query(func.sum(Orders.success_product_count)).filter(
                and_(
                    Orders.created_date_time >= yesterday_start,
                    Orders.created_date_time <= yesterday_end
                ),
                and_(Orders.status == 'S')
            ).scalar() or 0
        yesterday_failed_products = db.session.query(func.sum(Orders.failed_product_count)).filter(
                and_(
                    Orders.created_date_time >= yesterday_start,
                    Orders.created_date_time <= yesterday_end
                ),
                and_(Orders.status == 'F')
            ).scalar() or 0
        
        if datetime.now().hour >=9 and (datetime.now().replace(hour=9, minute=0, second=0, microsecond=0).hour)<=19:
            yesterday_manually_processed_products = db.session.query(Test_mode.manually_processed_product_count).filter_by(id=1).scalar() or 0
        else:
            yesterday_manually_processed_products = 0

        orderSummary = {'total_orders': today_total_orders, 'total_products': today_total_products, 'yesterday_total_orders': yesterday_total_orders, 'yesterday_total_products': yesterday_total_products, 'today_automated_products': today_automated_products, 'yesterday_automated_products': yesterday_automated_products, 'yesterday_manually_processed_products': yesterday_manually_processed_products, 'today_failed_products': today_failed_products, 'yesterday_failed_products': yesterday_failed_products,'today_manually_processed_products': today_manually_processed_products,'yesterday_manually_processed_products': yesterday_manually_processed_products}
        
        return jsonify({'orderSummary': orderSummary})
    return redirect("/")

@auth_router.route("/")
def home():
    if session.get('id'):
        return jsonify({'message': 'Authenticated', 'user': {'id': session['id'], 'name': session['name'], 'email': session['email'], 'role': session['role']}})
    return jsonify({'message': 'Not authenticated'}), 401
    
# @auth_router.route('/register', methods=['get'])
# def register():
#     data = {'name':'ranjith','email':'ranjith@indsysholdings.com','password':'12345','role':'admin'}
    
#     try:
#         user = Users(name=data['name'], email=data['email'], role=data['role'])
#         user.set_password(data['password'])  # hashes the password
#         db.session.add(user)
#         db.session.commit()
#         return redirect("/login")
#     except IntegrityError:
#         db.session.rollback()
#         flash("Email already exists!")
#         return render_template("login.html")

@auth_router.route('/register', methods=['GET'])
def register():
    sample_users = [
        {"name": "Admin User", "email": "ranjith@indsysholdings.com", "password": "12345", "role": "admin"},
        {"name": "Artwork Team", "email": "dineshkumar.r@indsysholdings.com", "password": "12345", "role": "artwork team"},
        {"name": "Backend User", "email": "backend@demo.com", "password": "12345", "role": "backend"},
        {"name": "Order Processor", "email": "processor@demo.com", "password": "12345", "role": "order processor"},
    ]

    created = []
    skipped = []

    for data in sample_users:
        try:
            existing_user = Users.query.filter_by(email=data["email"]).first()
            if existing_user:
                skipped.append(data["email"])
                continue

            user = Users(
                name=data["name"],
                email=data["email"],
                role=data["role"]
            )
            user.set_password(data["password"])
            user.set_access(ROLE_ACCESS_MAP[data["role"]])
            db.session.add(user)
            created.append(data["email"])

        except IntegrityError:
            db.session.rollback()
            skipped.append(data["email"])

    db.session.commit()

    return jsonify({
        'message': 'User registration completed',
        'created': created,
        'skipped': skipped
    })


@auth_router.route('/update_user', methods=['get'])
@login_required
@user_access_required("update user")
def update_user(current_user):
    data = {'email':'krish@indsysholdings.com','password':'12345'}
    user = Users.query.filter_by(email=data['email']).first()
    user.set_password(data['password'])  # hashes the password
    db.session.commit()
    # ✅ Set session
    session['user_email'] = user.email
    session['user_id'] = user.id
    session['user_role'] = user.role
    return jsonify({'message': 'User registered!'}), 201

@auth_router.route("/login", methods=['POST', 'GET'])
def login():
    if request.method == 'GET':
        return jsonify({'message': 'Use POST method to login'}), 405
   
    if request.method == 'POST':
        data = request.get_json() if request.is_json else request.form
        email = data.get('email')
        password = data.get('password')
        user = Users.query.filter_by(email=email).first()
        if user and user.check_password(password):
            session['id'] = user.id
            session['name'] = user.name
            session['email'] = user.email
            session['role'] = user.role
            if request.is_json:
                return jsonify({'success': True, 'user': {'id': user.id, 'name': user.name, 'email': user.email, 'role': user.role}})
            return redirect("/")
        else:
            if request.is_json:
                return jsonify({'success': False, 'message': 'Invalid email or password'}), 401
            flash("Invalid email or password")
            return redirect("/login")
        

@auth_router.route('/logout', methods=['GET'])
@login_required
def logout():
    session.clear()
    return jsonify({'message': 'Logged out successfully'})
