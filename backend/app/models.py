from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import json

db = SQLAlchemy()

class Users(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(200), nullable=False)
    role = db.Column(db.String(50), nullable=False)
    access = db.Column(db.Text)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

    def set_password(self, password):
        self.password_hash = generate_password_hash(password)

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def set_access(self, access_dict):
        self.access = json.dumps(access_dict)

    def get_access(self):
        return json.loads(self.access) if self.access else {}

class Orders(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    total_product_count = db.Column(db.Integer, default=0)
    success_product_count = db.Column(db.Integer, default=0)
    failed_product_count = db.Column(db.Integer, default=0)
    status = db.Column(db.String(10))
    created_date_time = db.Column(db.DateTime, default=datetime.utcnow)

class Test_mode(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    manually_processed_product_count = db.Column(db.Integer, default=0)
