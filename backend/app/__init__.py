from flask import Flask
from flask_cors import CORS
import os

def create_app():
    app = Flask(__name__)
    app.secret_key = os.environ.get('SECRET_KEY', 'dev-secret-key-change-in-production')
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///label_automation.db'
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    
    CORS(app, supports_credentials=True)
    
    from app.models import db
    db.init_app(app)
    
    from app.routes.auth_routes import auth_router
    app.register_blueprint(auth_router)
    
    with app.app_context():
        db.create_all()
    
    return app
