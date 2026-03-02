
from flask import Blueprint, render_template, request, redirect
from app.models import db, Test_mode
from app.utils.auth_utils import login_required, user_access_required

test_router = Blueprint("test", __name__)

@test_router.route('/Test', methods=['GET'])
@login_required
@user_access_required("test mode")
def Test(current_user):
    test_mode_data = Test_mode.query.first()
    test_mode_data = test_mode_data.to_dict() if test_mode_data else {}
    return render_template("test-mode.html", test_mode_data=test_mode_data, user=current_user, active_page='test_mode', title="Test Mode")

@test_router.route('/saveTest', methods=['POST'])
@login_required
@user_access_required("test mode")
def saveTest(current_user):
    test_mode = request.form.get('test_mode', 0)
    to_emailids = request.form.get('to_emailids', "")
    cc_emailids = request.form.get('cc_emailids', "")
    print(test_mode, to_emailids, cc_emailids, "Form Data Received")
    # Truncate the test_mode table
    db.session.query(Test_mode).filter_by(id=1).update({
        'test_mode': test_mode,
        'to_emailids': to_emailids,
        'cc_emailids': cc_emailids
    })
    
    db.session.commit()
    
    
    return redirect("/Test")
