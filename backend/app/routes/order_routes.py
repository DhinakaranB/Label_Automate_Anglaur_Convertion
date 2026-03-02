import os
from flask import session, render_template, request, redirect, url_for, flash, Blueprint, jsonify, send_from_directory, send_file, abort
from math import ceil   
from db import model_to_dict
from app.models import db, Orders, Failed_orders, Users, VariantValueMaster, VariantValueTranslations, OrderItems, OrderItemsDetails, OrderItemVariants, Country
from sqlalchemy import or_ , and_, func, cast, String, desc, case, Integer
from openpyxl import Workbook
from openpyxl.styles import Font
from sqlalchemy import and_, cast, Integer
from sqlalchemy.sql import func
from file_helpers import is_zip_file
import zipfile 
import re
import datetime
import xml.etree.ElementTree as ET
from app.utils.auth_utils import login_required, user_access_required
from socket_manager import notify_new_order,notify_order_progress 
from automation import OrderXMLFileManager
from automation.order_helper import extract_order_details,create_order_in_database
from app.routes.order_api import create_order_zip
import json
import pandas as pd
from collections import defaultdict
from io import BytesIO, StringIO
import csv
import tempfile


# NEW_ORDERS = os.path.join(os.path.dirname(__file__), 'new_orders')
BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SVG_FOLDER = os.path.join(BASE_DIR, 'static', 'svg')
NEW_ORDERS = os.path.join(BASE_DIR, "new_orders")


order_router = Blueprint("order", __name__)

@order_router.route("/saveOrder", methods=['POST'])
@login_required
@user_access_required("order uploader")
def saveOrder(current_user):
    if not session.get('id'):
        return redirect("/login")
    
    if request.method == 'POST':              
        # Handle multiple files
        orderFiles = request.files.getlist('orderFile')

        
        orderFile_errors = []
        ext_erros = []
        size_errors = []
        zip_errors = []
        file_errors = []
        process_errors = []
        
        MAX_FILE_SIZE = 10 * 1024 * 1024  # 10MB limit
        
        if orderFiles and all(f.filename.endswith('.zip') for f in orderFiles if f.filename):
            for orderFile in orderFiles:
                orderDetails = {}
                if not orderFile or not orderFile.filename:
                    continue  # Skip if no file or filename is provided
                
                # Secure filename and check extension
                filename = orderFile.filename
                # Validate filename: first letter A-Z, followed by any numbers, then .zip
                print(filename, "File name")
                pattern = r'^[A-Z]+[0-9]+\.zip$'

                if not re.match(pattern, filename):
                    orderFile_errors.append(filename)
                    continue  # Skip this file
                file_ext = os.path.splitext(filename)[1].lower()
                
                if is_zip_file(orderFile)==False:
                    ext_erros.append(file_ext)
                    continue # Skip this file
                
                # Check file size
                orderFile.seek(0, os.SEEK_END)
                file_size = orderFile.tell()
                orderFile.seek(0)  # Reset file pointer to the beginning

                if file_size > MAX_FILE_SIZE:
                    size_errors.append(filename)
                    continue  # Skip saving this file
                try:
                    # Check if the uploaded zip file contains only .xml files
                    with zipfile.ZipFile(orderFile, 'r') as zip_ref:
                        files = [f for f in zip_ref.infolist() if not f.is_dir()]
                       
                        
                        # Read and parse the first XML file's content
                        xml_files = [f for f in files if f.filename.lower().endswith(".xml")]
                        json_files = [f for f in files if f.filename.lower().endswith(".json")]

                        # XML order (old flow)
                        if xml_files:
                            first_xml = xml_files[0]
                            xml_content = zip_ref.read(first_xml.filename)

                            order_manager = OrderXMLFileManager(xml_content)

                            orderDetails["orderId"] = order_manager.getOrderId()
                            orderDetails["customerName"] = order_manager.getCustomerName()
                            orderDetails["customerId"] = order_manager.getCustomerID()
                            orderDetails["customerEmailId"] = order_manager.getCustomerEmail()

                        # JSON order (new flow)
                        elif json_files:
                            json_file = json_files[0]
                            json_data = json.loads(zip_ref.read(json_file.filename).decode("utf-8"))

                            if "order_id" not in json_data:
                                zip_errors.append(orderFile.filename)
                                file_errors.append("JSON must contain order_id")
                                continue

                            orderDetails["orderId"] = json_data["order_id"]
                            orderDetails["customerName"] = ""
                            orderDetails["customerId"] = ""
                            orderDetails["customerEmailId"] = ""

                        else:
                            zip_errors.append(orderFile.filename)
                            file_errors.append("ZIP must contain XML or JSON")
                            continue
                            
                        allowed_ext = ('.xml', '.json')

                        invalid_files = [
                            f for f in zip_ref.namelist()
                            if not f.lower().endswith(allowed_ext) or zip_ref.getinfo(f).is_dir()
                        ]
                        if invalid_files:
                            zip_errors.append(orderFile.filename)
                            file_errors.append(', '.join(invalid_files))
                            continue  # Skip saving this file
                        
                        product_count = sum(1 for f in zip_ref.infolist() if not f.is_dir()) - len(invalid_files)
                        orderDetails["totalProductCount"] = product_count
                        
                except Exception as e:
                    process_errors.append(orderFile.filename)
                    flash(f"Error processing zip file {orderFile.filename}: {str(e)}")
                    print(f"Error processing zip file {orderFile.filename}: {str(e)}")
                    continue  # Skip saving this file
                
                # Reset file pointer to the beginning before saving
                orderFile.seek(0)
                
                orderFileName = orderFile.filename
                orderFilePath = os.path.join(NEW_ORDERS, orderFileName)
                orderFile.save(orderFilePath)
                order_details = extract_order_details(orderFilePath)
                create_order_in_database(order_details)
                notify_new_order({
                    'order_id': orderDetails['orderId'],
                    'customer_name': orderDetails['customerName'],
                    'status': 'new'
                })
                    
                # with open(orderFilePath, 'wb') as f:
                #     f.write(orderFile.read())
                
            errors = False
            print(orderFile_errors, "Orders Error")
            if orderFile_errors:
                errors = True
                flash(f"Invalid file names: {', '.join(orderFile_errors)}. File names should start with a letter A-Z followed by numbers and end with .zip.",'File name error')
            if ext_erros:
                errors = True
                flash(f"Invalid file type: {','.join(ext_erros)}. Only .zip files are allowed.",'Extension error')
            if size_errors:
                errors = True
                flash(f"Files exceeding 5MB size limit: {', '.join(size_errors)}.",'Size error')
            if zip_errors:
                errors = True
                flash(f"Zip file {','.join(zip_errors)} contains non-XML files: {', '.join(file_errors)}.",'Non-XML error')
            if process_errors:
                errors = True
                flash("Errors processing files: " + ', '.join(process_errors),'Processing error')
            
            if errors:
                return redirect(url_for('order.OrderUpload'))
            
            return redirect(url_for('order.LiveOrderStatus'))
            # flash("Order file uploaded successfully!")
            # return redirect(url_for('order.LiveOrderStatus'))
        else:
            flash("Only .zip files are allowed.")
            return redirect("/OrderUpload")    
        
@order_router.route("/OrderUpload")
@login_required
@user_access_required("order uploader")
def OrderUpload(current_user):
    return render_template("order-uploader.html", user=current_user, active_page='order_uploader', title="Order Uploader")

@order_router.route("/Orderlist")
@login_required
@user_access_required("order list")
def Orderlist(current_user):

    # ---------------- PARAMETERS ----------------
    page = request.args.get('page', 1, type=int)
    per_page = 10
    offset = (page - 1) * per_page
    search = request.args.get('search')
    active_tab = request.args.get('tab', 'pending')

    # ---------------- BASE QUERY ----------------
    base_query = db.session.query(Orders).outerjoin(
        Failed_orders, Orders.order_id == Failed_orders.order_id
    )

    # ---------------- APPLY SEARCH FILTER (COMMON) ----------------
    if search:
        like_pattern = f"%{search}%"
        base_query = base_query.filter(or_(
            Orders.order_id.ilike(like_pattern),
            Orders.customer_name.ilike(like_pattern),
            Failed_orders.error.ilike(like_pattern),
            cast(Orders.created_date_time, String).ilike(like_pattern)
        ))

    # ---------------- COUNTS (SEARCH AWARE) ----------------
    counts = base_query.with_entities(

            func.count().label('total_records'),

            func.sum(case((
                and_(
                    Orders.customer_approval_status == 'pending',
                    Orders.translation_order_status == 'added',
                    Orders.status == 'S'
                ), 1), else_=0)).label('pending_total'),

            func.sum(case((
                and_(
                    Orders.customer_approval_status == 'approved',
                    Orders.translation_order_status == 'added'
                ), 1), else_=0)).label('approved_total'),

            func.sum(case((
                Orders.status == 'F'
            , 1), else_=0)).label('failed_total'),

            func.sum(case((
                and_(
                    Orders.customer_approval_status == "rejected",
                    Orders.translation_order_status == 'added'
                ), 1), else_=0)).label('rejected_total'),

            func.sum(case((
                and_(
                    Orders.translation_order_status == 'pending'
                ), 1), else_=0)).label('translation_pending_total'),

            func.sum(case((
                and_(
                    Orders.customer_approval_status == "pending",
                    Orders.status == "D",
                    Orders.translation_order_status == 'added'
                ), 1), else_=0)).label('draft_total')

        ).first()

    total_records = counts.total_records or 0
    pending_total = counts.pending_total or 0
    approved_total = counts.approved_total or 0
    failed_total = counts.failed_total or 0
    rejected_total = counts.rejected_total or 0
    translation_pending_total = counts.translation_pending_total or 0
    draft_total = counts.draft_total or 0

    # ---------------- TAB FILTERS ----------------
    tab_filters = {
        'pending': and_(
            Orders.customer_approval_status == 'pending',
            Orders.status == 'S',
            Orders.translation_order_status == 'added'
        ),
        'approved': and_(
            Orders.customer_approval_status == 'approved',
            Orders.translation_order_status == 'added'
        ),
        'failed': Orders.status == 'F',
        'rejected': and_(
            Orders.customer_approval_status == 'rejected',
            Orders.translation_order_status == 'added'
        ),
        'translation_pending': and_(
            Orders.translation_order_status == 'pending'
        ),
        'draft': and_(
            Orders.status == 'D',
            Orders.customer_approval_status == 'pending'
        )
    }

    # ---------------- TAB QUERY ----------------
    tab_query = base_query.filter(tab_filters.get(active_tab))

    tab_total_records = tab_query.with_entities(func.count()).scalar() or 0

    # ---------------- AUTO REDIRECT IF NOT IN TAB ----------------
    if search and tab_total_records == 0:
        for tab_name, condition in tab_filters.items():
            if tab_name == active_tab:
                continue

            exists = base_query.filter(condition)\
                .with_entities(Orders.order_id).first()

            if exists:
                return redirect(url_for(
                    'order.Orderlist',
                    tab=tab_name,
                    search=search
                ))

    # ---------------- ORDERING ----------------
    order_fields = {
        'pending': desc(Orders.created_date_time),
        'approved': desc(Orders.modified_date_time),
        'failed': desc(Orders.created_date_time),
        'rejected': desc(Orders.modified_date_time),
        'translation_pending': desc(Orders.created_date_time),
        'draft': desc(Orders.created_date_time),
    }

    order_field = order_fields.get(active_tab, desc(Orders.created_date_time))

    # ---------------- FETCH DATA ----------------
    orders = (
        tab_query
        .with_entities(
            Orders,
            Failed_orders.status.label('failed_status'),
            Failed_orders.error,
            Failed_orders.created_date_time.label('failed_datetime')
        )
        .order_by(order_field)
        .limit(per_page)
        .offset(offset)
        .all()
    )

    # convert result rows
    orders = [row._asdict() for row in orders]
    orders = [
        {'Orders': model_to_dict(item['Orders']),
         **{k: v for k, v in item.items() if k != 'Orders'}}
        for item in orders
    ]

    # ---------------- FORMAT RESPONSE ----------------
    serial_start = offset + 1

    def transform(index_order):
        index, order = index_order
        o = order['Orders']

        return {
            'sno': index,
            'order_id': o['order_id'],
            'pdf_files': o.get('pdf_files', []),
            'customer_name': o['customer_name'],
            'customer_id': o['customer_id'],
            'tag_lists': '|'.join(str(tag) for tag in (o.get('tag_lists') or []) if tag),
            'error': order['error'],
            'reject_reason': o['reject_reason'],
            'failed_status': order['failed_status'],
            'customer_approval_status': o['customer_approval_status'].title(),
            'translation_order_status': o['translation_order_status'].title(),
            'status': o['status'],
            'created_date_time': o['created_date_time'].strftime("%d-%m-%Y %H:%M:%S") if o.get('created_date_time') else None,
            'failed_datetime': order['failed_datetime'].strftime("%d-%m-%Y %H:%M:%S") if order.get('failed_datetime') else None,
            'updated_at': o['updated_at'].strftime("%d-%m-%Y %H:%M:%S") if o.get('updated_at') else None,
            'source_path': o['source_path']
        }

    orderDetails = list(map(transform, enumerate(orders, start=serial_start)))

    # ---------------- RENDER ----------------
    return render_template(
        "order-list.html",
        active_page='order_list',
        orders=orderDetails,
        total_pages=ceil(tab_total_records / per_page) if tab_total_records else 1,
        page=page,
        active_tab=active_tab,
        user=current_user,
        total_records=total_records,
        pending_total=pending_total,
        approved_total=approved_total,
        failed_total=failed_total,
        rejected_total=rejected_total,
        translation_pending_total=translation_pending_total,
        draft_total=draft_total
    )
    
@order_router.route('/serve-pdf/<filename>', methods=['GET'])
@login_required
@user_access_required("order list")
def serve_pdf(filename,current_user):
    """Serve PDF file from cust_approval_pdf_files directory"""
    cust_approval_dir = os.path.join(os.path.dirname(__file__),'../','../', 'cust_approval_pdf_files')
    
    try:
        return send_from_directory(cust_approval_dir, filename, mimetype='application/pdf')
    except FileNotFoundError:
        flash('PDF file not found', 'danger')
        return redirect(url_for('preview_pdf'))
    
@order_router.route('/preview-pdf/<order_id>', methods=['GET'])
@login_required
@user_access_required("order list")
def preview_pdf(order_id,current_user):
    """List and preview PDFs from Orders table for a specific order"""
    cust_approval_dir = os.path.join(os.path.dirname(__file__),'../','../', 'cust_approval_pdf_files')
    
    # Get order from database
    order = Orders.query.filter_by(order_id=order_id).first()
   
    pdf_files = []
    if order and order.pdf_files:
        # Get PDF files from the orders table
        for filename in order.pdf_files:
            file_path = os.path.join(cust_approval_dir, filename)
            print(file_path,'file_path')
            if os.path.exists(file_path):
                file_stat = os.stat(file_path)
                pdf_files.append({
                    'name': filename,
                    'size': round(file_stat.st_size / 1024, 2),  # Size in KB
                    'modified': datetime.datetime.fromtimestamp(file_stat.st_mtime).strftime('%Y-%m-%d %H:%M:%S')
                })
    return render_template('preview-pdf.html',active_page='order_list', pdf_files=pdf_files, order_id=order_id, order=order)


@order_router.route('/download-all-pdfs/<order_id>')
@login_required
@user_access_required("order list")
def download_all_pdfs(order_id, current_user):

    cust_approval_dir = os.path.join(
        os.path.dirname(__file__),
        '../../cust_approval_pdf_files'
    )

    # Fetch order
    order = Orders.query.filter_by(order_id=order_id).first()

    if not order or not order.pdf_files:
        abort(
            400, description="Order not found or no PDF files available for this order."
        )

    pdf_files = order.pdf_files

    # ⭐ Create temporary ZIP
    temp_zip = tempfile.NamedTemporaryFile(delete=False, suffix=".zip")

    with zipfile.ZipFile(temp_zip.name, 'w') as zipf:

        for filename in pdf_files:

            file_path = os.path.join(cust_approval_dir, filename)

            if os.path.exists(file_path):
                zipf.write(file_path, filename)

    return send_file(
        temp_zip.name,
        mimetype='application/zip',
        as_attachment=True,
        download_name=f"{order_id}_pdfs.zip"
    )


@order_router.route("/Orderlist_test")
@login_required
@user_access_required("order list")
def Orderlist_test(current_user):
    # Get the page number from the URL (default to 1)
    page = request.args.get('page', 1, type=int)
    per_page = 10  # Number of records per page
    offset = (page - 1) * per_page
    
    # Create a cursor and execute a query to fetch total count of labels
    search = request.args.get('search')
    
    query = db.session.query(func.count(Orders.id).label('total')).outerjoin(Failed_orders,Orders.order_id==Failed_orders.order_id)

    if search:
        like_pattern = f"%{search}%"
        query = query.filter(or_(
            Orders.order_id.ilike(like_pattern),
            Orders.tag_lists.ilike(like_pattern),
            Orders.customer_id.ilike(like_pattern),
            Orders.customer_name.ilike(like_pattern),
            Failed_orders.error.ilike(like_pattern),
            cast(Orders.created_date_time, String).ilike(like_pattern)
        ))  # Print the full query with parameters
    
    total_orders = query.scalar()
    
    # Calculate total pages
    total_pages = ceil(total_orders / per_page)    
   
   
    orders_query = db.session.query(
        Orders,
        Failed_orders.status.label('failed_status'),
        Failed_orders.error,
        Failed_orders.created_date_time.label('failed_datetime')
    ).outerjoin(Failed_orders, Failed_orders.order_id == Orders.order_id)

    # Order, paginate, and fetch results
    orders_query = orders_query.order_by(desc(Orders.created_date_time)).limit(per_page).offset(offset)
    orders = orders_query.all()
    orders = [order._asdict() for order in orders]
   
    orders = [{
            'Orders': model_to_dict(item['Orders']),
            **{k: v for k, v in item.items() if k != 'Orders'}
        } for item in orders]
   
    serial_start = (page - 1) * per_page + 1
    orderDetails = []
    for index,order in enumerate(orders, start=serial_start): # Add serial number to each orders:
        order_det = order['Orders']
        orderDet = {}
        orderDet['order_id'] = order_det['order_id']
        tag_list = order_det.get('tag_lists')

        if isinstance(tag_list, list):
            # Filter out None and ensure all items are strings
            cleaned_tags = [str(tag) for tag in tag_list if tag]
            orderDet['tag_lists'] = '|'.join(cleaned_tags)
        else:
            orderDet['tag_lists'] = ''
            orderDet['buyer'] = order_det['buyer']
            orderDet['customer_id'] = order_det['customer_id']
            orderDet['customer_name'] = order_det['customer_name']
            orderDet['customer_email_id'] = order_det['customer_email_id']
            orderDet['approval_mail_status'] = order_det['approval_mail_status']
            orderDet['submitted_date'] = order_det['submitted_date']
            orderDet['status'] = order_det['status']
            orderDet['error'] = order['error']
            orderDet['failed_status'] = order['failed_status']
            orderDet['sno'] = index
        
        if order_det['status']=='F':
            orderDet['status'] = "Failed"
        elif order_det['approval_mail_status']=='F':
            if order_det['status']=='CAP':
               orderDet['status'] = "Failed"
        elif order_det['approval_mail_status']=='S':
            if order_det['status']=='CAP':
                orderDet['status'] = "Approval Pending"
            elif order_det['status']=='CAA':
                orderDet['status'] = "Approved"
                
        if order_det['created_date_time']:
            orderDet['created_date_time'] = order_det['created_date_time'].strftime("%d-%m-%Y %H:%M:%S")
            
        if order['failed_datetime']:
            orderDet['failed_datetime'] = order['failed_datetime'].strftime("%d-%m-%Y %H:%M:%S")
        
        orderDetails.append(orderDet)
   
    return render_template("order-test_list.html", orders=orderDetails,total_pages=total_pages, page=page, user=current_user)

@order_router.route('/approve_order', methods=['POST'])
@login_required
@user_access_required("order approve")
def approve_order(current_user):
    data = request.get_json()
    order_id = data.get('order_id')
    order = Orders.query.filter_by(order_id=order_id).first()
    if order:
        order.customer_approval_status = 'approved'
        order.updated_by = session.get('id')
        order.updated_at = datetime.datetime.now()
        db.session.commit()
        return jsonify({'success': True, 'message': 'Customer successfully approved.'})
    else:
        return jsonify({'success': False, 'message': 'Order not found'}), 404
    
@order_router.route('/reject_order', methods=['POST'])
@login_required
@user_access_required("order reject")
def reject_order(current_user):
    data = request.get_json()
    order_id = data.get('order_id')
    reason = data.get('reason')
    order = Orders.query.filter_by(order_id=order_id).first()
    if order:
        order.customer_approval_status = 'rejected'
        order.reject_reason = reason if reason is not None else None
        order.updated_by = session.get('id')
        order.updated_at = datetime.datetime.now()
        db.session.commit()
        return jsonify({'success': True, 'message': 'Customer approval has been rejected.'})
    else:
        return jsonify({'success': False, 'message': 'Order not found'}), 404
    
@order_router.route("/LiveOrderStatus")
@login_required
@user_access_required("live_order_status")
def LiveOrderStatus(current_user):
    return render_template("live-order-status.html",active_page='live_order_status')

@order_router.route('/send_order_to_live_view', methods=['GET'])
@login_required
@user_access_required("live_order_status")
def send_order_to_live_view(current_user):
    """Test endpoint for comprehensive progress updates"""
    order_id = request.args.get('order_id', 'B0526099')
    step = request.args.get('step', 'artwork_processing')
    status = request.args.get('status', 'in_queue')
    
    # Import notify_order_progress for testing
    success = notify_order_progress(order_id, step, status)
    print('🔔 Testing progress update...')
    if success:
        return jsonify({
            'success': True, 
            'message': f'Progress update emitted for {order_id}',
            'data': {
                'order_id': order_id,
                'step': step,
                'status': status,
            }
        })
    else:
        return jsonify({'success': False, 'message': 'Socket.IO not initialized'}), 500
    
@order_router.route('/notify_new_order_test',methods=['GET'])
def notify_new_order_test():
    """Test endpoint for notifying new order uploaded"""
    order_id = request.args.get('order_id', '123456')
    customer_name = request.args.get('customer_name', 'Test Customer')
    
    orderData = {
        'order_id': order_id,
        'customer_name': customer_name,
        'status': 'new'
    }
    
    success = notify_new_order(orderData)
    print('🔔 New order notification...')
    if success:
        return jsonify({
            'success': True, 
            'message': f'New order notification emitted for {order_id}',
            'data': orderData
        })
    else:
        return jsonify({'success': False, 'message': 'Socket.IO not initialized'}), 500
    
@order_router.route('/order_status_progress_update', methods=['GET'])
def order_status_progress_update():
    """Test endpoint for comprehensive progress updates"""
    order_id = request.args.get('order_id', '123456')
    status = request.args.get('status', 'in_queue')
    print(order_id,status,'order_status_progress_update')
    # Import notify_order_progress for testing
    success = notify_order_progress(order_id, status)

    print('🔔 Order progress update...', success)
    if success:
        return jsonify({
            'success': success, 
            'data': {
                'order_id': order_id,
                'status': status,
            }
        })
    else:
        return jsonify({'success': False, 'message': 'Socket.IO not initialized'}), 500


@order_router.route("/download-care-info/<order_id>", methods=["GET"])
def download_care_info_csv(order_id: str):
    print(f"\n🚀 Generating Care Information CSV for Order ID: {order_id}")

    # -------------------------------------------------
    # 1️⃣ LOAD ACTIVE COUNTRIES
    # -------------------------------------------------
    active_countries = (
        db.session.query(Country.country_code)
        .filter(
            Country.is_active.is_(True),
            Country.is_delete.is_(False)
        )
        .order_by(Country.order_index)
        .all()
    )

    country_codes = [c.country_code for c in active_countries]

    # -------------------------------------------------
    # 2️⃣ JSON ARRAY EXPANSION
    # -------------------------------------------------
    variant_value_item = func.jsonb_array_elements(
        OrderItemVariants.variant_value
    ).table_valued("value").alias("vv")

    results = (
        db.session.query(
            VariantValueMaster.value.label("care_info")
        )
        .select_from(Orders)
        .join(OrderItems, OrderItems.order_id == Orders.id)
        .join(OrderItemsDetails, OrderItemsDetails.order_item_id == OrderItems.id)
        .join(OrderItemVariants, OrderItemVariants.order_item_detail_id == OrderItemsDetails.id)
        .join(
            variant_value_item,
            func.jsonb_typeof(OrderItemVariants.variant_value) == "array"
        )
        .join(
            VariantValueMaster,
            VariantValueMaster.id == cast(
                func.jsonb_extract_path_text(
                    variant_value_item.c.value, "value_id"
                ), Integer)
        )
        .outerjoin(
            VariantValueTranslations,
            and_(
                VariantValueTranslations.variant_value_id == VariantValueMaster.id,
                VariantValueTranslations.is_active.is_(True),
                VariantValueTranslations.is_delete.is_(False)
            )
        )
        .filter(
            Orders.order_id == order_id,
            VariantValueTranslations.id.is_(None),
            VariantValueMaster.is_active.is_(True),
            VariantValueMaster.is_delete.is_(False),
            OrderItemVariants.variant_name == "Additional Care Information",
        )
        .distinct()
        .all()
    )

    # -------------------------------------------------
    # 3️⃣ CREATE CSV (TEXT)
    # -------------------------------------------------
    text_buffer = StringIO()
    writer = csv.writer(text_buffer)

    writer.writerow(["Care Information"] + country_codes)

    for row in results:
        writer.writerow([row.care_info] + [""] * len(country_codes))

    # -------------------------------------------------
    # 4️⃣ CONVERT TO BYTES
    # -------------------------------------------------
    byte_buffer = BytesIO()
    byte_buffer.write(text_buffer.getvalue().encode("utf-8"))
    byte_buffer.seek(0)

    # -------------------------------------------------
    # 5️⃣ SEND FILE
    # -------------------------------------------------
    response = send_file(
        byte_buffer,
        mimetype="text/csv",
        as_attachment=True,
        download_name=f"care_information_{order_id}.csv"
    )

    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"

    return response


@order_router.route("/upload_care_info_translations/<order_id>", methods=["POST"])
def upload_care_info_translations(order_id):
    print(order_id, "Order ID for care info upload")
    try:
        file = request.files.get("file")
        user_id = request.user.id if hasattr(request, "user") else None

        if not file:
            return jsonify({"success": False, "message": "No file uploaded"}), 400

        filename = file.filename.lower()
        if not (filename.endswith(".xlsx") or filename.endswith(".csv")):
            return jsonify({
                "success": False,
                "message": "Only .xlsx or .csv files are allowed"
            }), 400

        # 📄 Read file
        if filename.endswith(".xlsx"):
            df = pd.read_excel(file)
        else:
            df = pd.read_csv(file)

        if "Care Information" not in df.columns:
            return jsonify({
                "success": False,
                "message": "File must contain 'Care Information' column"
            }), 400

        language_columns = [c for c in df.columns if c != "Care Information"]

        # -------------------------------------------------
        # 1️⃣ Extract variant_value_ids from order JSON
        # -------------------------------------------------
        order_items = (
            db.session.query(OrderItemVariants.variant_value)
            .join(OrderItemsDetails, OrderItemsDetails.id == OrderItemVariants.order_item_detail_id)
            .join(OrderItems, OrderItems.id == OrderItemsDetails.order_item_id)
            .join(Orders, Orders.id == OrderItems.order_id)
            .filter(
                Orders.order_id == order_id,
                OrderItemVariants.is_active == True,
                OrderItemVariants.is_delete == False,
                OrderItems.is_active == True,
                OrderItems.is_delete == False,
                OrderItemsDetails.is_active == True,
                OrderItemsDetails.is_delete == False,
                OrderItemVariants.variant_name == "Additional Care Information"
            )
            .all()
        )

        allowed_variant_value_ids = set()

        for item in order_items:
            if not item.variant_value:
                continue

            for val in item.variant_value:
                value_id = val.get("value_id")
                if value_id:
                    allowed_variant_value_ids.add(value_id)

        if not allowed_variant_value_ids:
            return jsonify({
                "success": False,
                "message": "No variant values found for this order"
            }), 400

        # -------------------------------------------------
        # 2️⃣ Build care_info → variant_value_id map
        # -------------------------------------------------
        variant_value_map = {
            vv.value.strip(): vv.id
            for vv in VariantValueMaster.query.filter(
                VariantValueMaster.id.in_(allowed_variant_value_ids),
                VariantValueMaster.is_active == True,
                VariantValueMaster.is_delete == False
            ).all()
        }

        inserted = 0
        skipped_extra = 0
        skipped_existing = 0

        # -------------------------------------------------
        # 3️⃣ Process Excel rows
        # -------------------------------------------------
        for _, row in df.iterrows():

            care_info = row.get("Care Information")
            if pd.isna(care_info):
                continue

            care_info = str(care_info).strip()

            # ❌ Not part of this order
            if care_info not in variant_value_map:
                skipped_extra += 1
                continue

            variant_value_id = variant_value_map[care_info]

            # ❌ Already translated
            exists = VariantValueTranslations.query.filter_by(
                variant_value_id=variant_value_id,
                is_delete=False
            ).first()

            if exists:
                skipped_existing += 1
                continue

            translations_json = {
                lang.upper(): str(row[lang]).strip()
                for lang in language_columns
                if not pd.isna(row.get(lang))
            }
            if not translations_json:
                continue

            db.session.add(
                VariantValueTranslations(
                    variant_value_id=variant_value_id,
                    translations=translations_json,
                    created_by=user_id
                )
            )

            # ✅ update master flag
            VariantValueMaster.query.filter_by(id=variant_value_id).update({
                "is_translations": True
            })
            inserted += 1

        # -------------------------------------------------
        # 4️⃣ Check if all variant values are translated
        # -------------------------------------------------
        translated_variant_value_ids = {
            row.variant_value_id
            for row in db.session.query(VariantValueTranslations.variant_value_id)
            .filter(
                VariantValueTranslations.variant_value_id.in_(allowed_variant_value_ids),
                VariantValueTranslations.is_delete == False
            )
            .all()
        }
        # ✅ If ALL variant values are translated → update order status
        if allowed_variant_value_ids.issubset(translated_variant_value_ids):
            order_obj = Orders.query.filter_by(order_id=order_id).first()

            if order_obj:
                order_obj.translation_order_status = "added"  # or your enum value
                order_obj.status = "S"  # or your enum value
                order_obj.updated_at = datetime.datetime.now()
                order_obj.updated_by = user_id

                products = db.session.query(
                    OrderItems.product_code,
                    OrderItems.design_code
                ).filter(
                    OrderItems.order_id == order_obj.id
                ).all()

                if products:
                    payload = {
                        "order_data": [
                            {
                                "product_code": p.product_code,
                                "design_code": p.design_code
                            }
                            for p in products
                        ]
                    }

                    create_order_zip(order_obj, payload)

        db.session.commit()

        return jsonify({
            "success": True,
            "inserted": inserted,
            "skipped_extra_excel_rows": skipped_extra,
            "skipped_existing_translations": skipped_existing
        })

    except Exception as e:
        db.session.rollback()
        return jsonify({
            "success": False,
            "message": str(e)
        }), 500