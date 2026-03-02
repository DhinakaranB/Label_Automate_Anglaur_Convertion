from flask import Blueprint, request, jsonify
from datetime import datetime
from app.models import db, Orders
from sqlalchemy.orm import sessionmaker, scoped_session
from sqlalchemy import create_engine

approval_router = Blueprint('approval', __name__, url_prefix='/order')

# Database setup
engine = create_engine('sqlite:///label_automation.db')
SessionFactory = scoped_session(sessionmaker(bind=engine))

@approval_router.route('/approve/<token>', methods=['GET', 'POST'])
def approve_design(token):
    try:
        session = SessionFactory()
        order = session.query(Orders).filter_by(approval_token=token).first()

        if not order:
            session.close()
            return jsonify({'error': 'Invalid approval link. Order not found.'}), 404

        order_id = order.order_id

        if order.customer_approval_status in ('approved', 'rejected'):
            session.close()
            return jsonify({'warning': f'This design was already {order.customer_approval_status}.', 'order_id': order_id}), 400

        if request.method == 'POST':
            order.customer_approval_status = 'approved'
            order.approval_response_date = datetime.now()
            order.status = 'A'
            session.commit()
            session.close()
            return jsonify({'success': f'Design {order_id} has been approved.', 'order_id': order_id})

        session.close()
        return jsonify({'order_id': order_id, 'action': 'approve'})

    except Exception as e:
        return jsonify({'error': f'Error processing approval: {str(e)}'}), 500



@approval_router.route('/reject/<token>', methods=['GET', 'POST'])
def reject_design(token):
    try:
        session = SessionFactory()
        order = session.query(Orders).filter_by(approval_token=token).first()

        if not order:
            session.close()
            return jsonify({'error': 'Invalid rejection link. Order not found.'}), 404

        order_id = order.order_id

        if order.customer_approval_status in ('approved', 'rejected'):
            session.close()
            return jsonify({'warning': f'This design was already {order.customer_approval_status}.', 'order_id': order_id}), 400

        if request.method == 'POST':
            rejection_reason = request.get_json().get('feedback', '').strip() if request.is_json else request.form.get('feedback', '').strip()

            if not rejection_reason:
                session.close()
                return jsonify({'error': 'Please provide a reason for rejection.', 'order_id': order_id}), 400

            order.customer_approval_status = 'rejected'
            order.approval_response_date = datetime.now()
            order.status = 'R'
            order.reject_reason = rejection_reason
            session.commit()
            session.close()
            return jsonify({'success': 'Thank you for your feedback. We will review the design.', 'order_id': order_id})

        session.close()
        return jsonify({'order_id': order_id, 'action': 'reject'})

    except Exception as e:
        return jsonify({'error': f'Error processing rejection: {str(e)}'}), 500



@approval_router.route('/approval-status/<approval_token>', methods=['GET'])
def get_approval_status(approval_token):
    """Get the approval status of an order"""
    try:
        session = SessionFactory()
        order = session.query(Orders).filter_by(approval_token=approval_token).first()
        
        if not order:
            session.close()
            return jsonify({'status': 'error', 'message': 'Order not found'}), 404
        
        response_data = {
            'order_id': order.order_id,
            'customer_approval_status': order.customer_approval_status,
            'approval_response_date': str(order.approval_response_date) if order.approval_response_date else None,
            'reject_reason': order.reject_reason
        }
        
        session.close()
        return jsonify(response_data), 200
        
    except Exception as e:
        return jsonify({'status': 'error', 'message': str(e)}), 500
