from functools import wraps
from flask import session, redirect, jsonify

ROLE_ACCESS_MAP = {
    "admin": {"view_dashboard": True, "manage_users": True, "update_user": True},
    "artwork team": {"view_dashboard": True, "manage_orders": True},
    "backend": {"view_dashboard": True, "process_orders": True},
    "order processor": {"view_dashboard": True, "process_orders": True}
}

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'id' not in session:
            return redirect('/login')
        return f(*args, **kwargs)
    return decorated_function

def user_access_required(permission):
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'id' not in session:
                return jsonify({'error': 'Unauthorized'}), 401
            return f(*args, **kwargs)
        return decorated_function
    return decorator
