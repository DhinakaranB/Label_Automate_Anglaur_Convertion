import os
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from math import ceil   
from app.models import db ,Labels, Label_Variants
from sqlalchemy import or_ ,and_, func, case, desc
from helpers import delete_file
from file_helpers import is_svg_upload, is_zip
from pathlib import Path
from datetime import datetime
import base64
import shutil
import csv
from app.utils.auth_utils import login_required, user_access_required
import xml.etree.ElementTree as ET
from zipfile import ZipFile
import send_for_customer_approval
from db import model_to_dict

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..",".."))
SVG_FOLDER = os.path.join(BASE_DIR, 'static', 'svg')
NEW_ORDERS = os.path.join(BASE_DIR, "new_orders")
SAMPLE_ORDERS = os.path.join(BASE_DIR, "sample_order")

tag_router = Blueprint("tag", __name__)

@tag_router.route("/TagUpload",methods=['GET'])
@login_required
@user_access_required("tag uploader")
def TagUpload(current_user):
    tag_id = request.args.get('tag_id')
    tag = {}
    # Fetch all variants including deactivated status
    variant_types = Label_Variants.query.order_by(Label_Variants.variants).all()
    
    if tag_id:
        action = request.args.get('action')
        tag_obj = Labels.query.filter_by(id=tag_id).first()
        tag = tag_obj.to_dict() if tag_obj else {}
        if tag:
            frontLabel = tag['label_name'].replace('.svg', '_FRONT.svg')
            frontLabelPath = os.path.join(SVG_FOLDER, frontLabel)
            
            if not os.path.exists(frontLabelPath):
                frontLabel = ''

            backLabel = tag['label_name'].replace('.svg', '_BACK.svg')
            backLabelPath = os.path.join(SVG_FOLDER, backLabel)
            if not os.path.exists(backLabelPath):
                backLabel = ''

            tag['frontLabel'] = frontLabel
            tag['backLabel'] = backLabel
            tag['action'] = action
            if tag['enlarge_preview_size'] is None or tag['enlarge_preview_size'] == '' or tag['enlarge_preview_size'] == 0:
                tag['enlarge_preview_size'] = 0
            
            tag['front_side_svg'] = url_for('static', filename='svg/' + os.path.basename(frontLabelPath))
            tag['back_side_svg'] = url_for('static', filename='svg/' + os.path.basename(backLabelPath))
            tag['sample_order_file'] = os.path.join(SAMPLE_ORDERS, tag_obj.sample_order_file) if tag_obj.sample_order_file else ''

            # Handle variants data for pre-selecting checkboxes in the form
            if tag_obj.variants_id and 'variants' in tag_obj.variants_id:
                tag['selected_variants'] = tag_obj.variants_id['variants']
            else:
                tag['selected_variants'] = []
            
            # Get the product type from the database object
            tag['product_type'] = tag_obj.product_type
        
        if action == 'delete':
            delete_file(os.path.join(SVG_FOLDER, frontLabel))
            delete_file(os.path.join(SVG_FOLDER, backLabel))
            label = Labels.query.filter_by(id=tag_id).first()
            if label:
                db.session.delete(label)
                db.session.commit()
            flash("The label has been deleted successfully!")
            return redirect("/Taglist")
        if action == 'variants':           
             return redirect(url_for('tag.Tagvariants', tag_id=tag_id))
   
    return render_template("tag-uploader.html", tag=tag, variant_types=variant_types, user=current_user, active_page='tag_uploader', title="Tag Uploader")

@tag_router.route("/Taglist")
@login_required
@user_access_required("tag list")
def Taglist(current_user):
    # --- Parameters ---
    page = request.args.get('page', 1, type=int)
    per_page = 10
    offset = (page - 1) * per_page
    search = request.args.get('search', '')
    dynamic_label = request.args.get('dynamic_label', '')
    active_tab = request.args.get('tab', 'active')  # default tab

    # --- Base filters ---
    filters = []
    if search:
        filters.append(or_(
            Labels.design_code.ilike(f'%{search}%'),
            Labels.product_code.ilike(f'%{search}%')
        ))

    if dynamic_label:
        filters.append(Labels.dynamic == int(dynamic_label))

    # --- Tab-specific filters ---
    tab_filters = list(filters)
    if active_tab == 'active':
        tab_filters += [Labels.tag_status == "Active", Labels.is_artwork_approval == True]
    elif active_tab == 'deactive':
        tab_filters += [Labels.tag_status == "Deactivated"]
    elif active_tab == 'artwork_pending':
        tab_filters += [Labels.is_artwork_approval == False, Labels.tag_status == 'Pending']

    # --- Query & Count for this tab ---
    tab_query = Labels.query.filter(and_(*tab_filters)).order_by(Labels.created_date_time.desc())
    tab_total_records = tab_query.count()

    # --- Pagination ---
    labels_data = tab_query.offset(offset).limit(per_page).all()

    # --- Prepare labels ---
    def prepare_labels(data, serial_start):
        labels = []
        for index, label in enumerate(data, start=serial_start):
            label_dict = {
                'sno': index,
                'id': label.id,
                'design_code': label.design_code,
                'product_code': label.product_code,
                'label_name': label.label_name,
                'dynamic': label.dynamic,
                'ean13_barcode_width': float(label.ean13_barcode_width),
                'code128_barcode_width': float(label.code128_barcode_width),
                'enlarge_preview_size': float(label.enlarge_preview_size) if label.enlarge_preview_size else None,
                'tag_types': label.tag_types,
                'print_types': label.print_types,
                'created_date_time': label.created_date_time.strftime("%d-%m-%Y %H:%M:%S") if label.created_date_time else None,
                'modified_date_time': label.modified_date_time.strftime("%d-%m-%Y %H:%M:%S") if label.modified_date_time else None,
                'product_type': label.product_type,
                'artwork_approval_status': label.artwork_approval_status,
                'tag_status': label.tag_status,
                'tag_version': label.tag_version,
                'variants_id': label.variants_id,
                'is_artwork_approval': label.is_artwork_approval,
                'sample_order_file': label.sample_order_file,
            }

            # --- SVG front/back logic ---
            if label_dict.get('label_name'):
                frontLabel = label_dict['label_name'].replace('.svg', '_FRONT.svg')
                label_dict['frontLabel'] = frontLabel if os.path.exists(os.path.join(SVG_FOLDER, frontLabel)) else ''
                
                backLabel = label_dict['label_name'].replace('.svg', '_BACK.svg')
                label_dict['backLabel'] = backLabel if os.path.exists(os.path.join(SVG_FOLDER, backLabel)) else ''

                sampleFile = label_dict.get('sample_order_file')
                label_dict['sampleFile'] = None if sampleFile is None else (sampleFile if os.path.exists(os.path.join(SAMPLE_ORDERS, sampleFile)) else '')
            else:
                label_dict['frontLabel'] = ''
                label_dict['backLabel'] = ''
                label_dict['sampleFile'] = ''

            labels.append(label_dict)
        return labels

    serial_start = offset + 1
    labelDetails = prepare_labels(labels_data, serial_start)

    # --- Counts for all tabs ---
    counts_query = Labels.query.filter(and_(*filters))
    counts = counts_query.with_entities(
        func.count().label('total_records'),
        func.sum(case((and_(Labels.tag_status == 'Active', Labels.is_artwork_approval == True), 1), else_=0)).label('active_total'),
        func.sum(case((Labels.tag_status == 'Deactivated', 1), else_=0)).label('deactive_total'),
        func.sum(case((and_(Labels.is_artwork_approval == False, Labels.tag_status == 'Pending'), 1), else_=0)).label('artwork_approval_total')
    ).first()

    total_records = counts.total_records or 0
    active_total = counts.active_total or 0
    deactive_total = counts.deactive_total or 0
    artwork_approval_total = counts.artwork_approval_total or 0

    return render_template(
        "tags-list.html",
        labels=labelDetails,
        total_pages=ceil(tab_total_records / per_page),
        page=page,
        active_tab=active_tab,
        user=current_user,
        total_records=total_records,
        active_total=active_total,
        artwork_approval_total=artwork_approval_total,
        deactive_total=deactive_total,
        title="Tag list",
        active_page='tag_list'
    )


@tag_router.route("/Taglist_test")
@login_required
@user_access_required("tag list")
def Taglist_test(current_user):
    page = request.args.get('page', 1, type=int)
    per_page = 10  # Changed from 5 to 10
    offset = (page - 1) * per_page

    filters = []
    search = request.args.get('search', '')
    dynamic_label = request.args.get('dynamic_label', '')
    tab = request.args.get('tab', 'active')  # Get active tab

    if search:
        filters.append(or_(
            Labels.design_code.ilike(f'%{search}%'),
            Labels.product_code.ilike(f'%{search}%')
        ))

    if dynamic_label:
        filters.append(Labels.dynamic == int(dynamic_label))
        
    # Get SVG folder path
    # SVG_FOLDER = os.path.join(app.static_folder, 'svg')

    # Active labels with filters
    active_filters = filters + [Labels.tag_status == "Active", Labels.is_artwork_approval == True]
    active_query = Labels.query.filter(and_(*active_filters)).order_by(Labels.id.asc())
    total_active = active_query.count()
    
    # Calculate pagination for active labels
    active_pages = (total_active + per_page - 1) // per_page
    active_labels_data = active_query.offset(offset).limit(per_page).all()

    # Deactivated labels with filters
    deactive_filters = filters + [Labels.tag_status == "Deactivated"]
    deactive_query = Labels.query.filter(and_(*deactive_filters)).order_by(Labels.id.asc())
    total_deactive = deactive_query.count()
    
    # Calculate pagination for deactivated labels
    deactive_pages = (total_deactive + per_page - 1) // per_page
    deactive_labels_data = deactive_query.offset(offset).limit(per_page).all()

    # Pending labels with filters
    pending_filters = filters + [Labels.is_artwork_approval == False]
    pending_query = Labels.query.filter(and_(*pending_filters)).order_by(Labels.id.asc())
    total_pending = pending_query.count()
    
    # Calculate pagination for pending labels
    pending_pages = (total_pending + per_page - 1) // per_page
    pending_labels_data = pending_query.offset(offset).limit(per_page).all()

    # Prepare active labels
    def prepare_labels(data, serial_start):
        labels = []
        for index, label in enumerate(data, start=serial_start):
            label_dict = label.to_dict()
            label_dict['sno'] = index            
            
            if label_dict.get('label_name'):
                frontLabel = label_dict['label_name'].replace('.svg', '_FRONT.svg')
                label_dict['frontLabel'] = frontLabel if os.path.exists(os.path.join(SVG_FOLDER, frontLabel)) else ''
                
                backLabel = label_dict['label_name'].replace('.svg', '_BACK.svg')
                label_dict['backLabel'] = backLabel if os.path.exists(os.path.join(SVG_FOLDER, backLabel)) else ''

                sampleFile = label_dict['sample_order_file']
                label_dict['sampleFile'] = None if sampleFile is None else (sampleFile if os.path.exists(os.path.join(SAMPLE_ORDERS, sampleFile)) else '')

            else:
                label_dict['frontLabel'] = ''
                label_dict['backLabel'] = ''
                label_dict['sampleFile'] = ''
                
            labels.append(label_dict)
        return labels

    active_labels = prepare_labels(active_labels_data, offset + 1)
    deactive_labels = prepare_labels(deactive_labels_data, offset + 1)
    pending_labels = prepare_labels(pending_labels_data, offset + 1)
    return render_template(
        "tag-test_list.html",
        active_labels=active_labels,
        deactive_labels=deactive_labels,
        pending_labels=pending_labels,
        total_active=total_active,
        total_deactive=total_deactive,
        total_pending=total_pending,
        page=page,
        search=search,
        dynamic_label=dynamic_label,
        active_pages=active_pages,
        deactive_pages=deactive_pages,
        pending_pages=pending_pages,
        tab=tab,
        user=current_user,
        active_page='tag_list'
    )

        
@tag_router.route("/saveTag", methods=['POST'])
@login_required
@user_access_required("tag uploader")
def saveTag(current_user):
    if request.method == 'POST':
        for key in request.form.keys():
            print(f"{key}: {request.form.get(key)}")
   
        design_code = request.form.get('design_code', None).replace("  ", " ").replace("/","_")
        product_code = request.form.get('product_code', None).replace("  ", " ").replace("/","_")
        tag_action = request.form.get('action', 'create')
        tag_id= request.form.get('tag_id', None)
        tag_types = {}
        print_types = {}
        
        if request.form.getlist('dynamic_side_front') not in (None, ['']):
            tag_types[1] = 'static' if request.form.getlist('dynamic_side_front') == ['0'] else 'dynamic'

        if request.form.getlist('dynamic_side_back') not in (None, ['']):
            tag_types[2] = 'static' if request.form.getlist('dynamic_side_back') == ['0'] else 'dynamic'
        
        if request.form.getlist('front_print_type') not in (None, ['']):
            print_types[1] = request.form.getlist('front_print_type')[0]

        if request.form.getlist('back_side_print_type') not in (None, ['']):
            print_types[2] = request.form.getlist('back_side_print_type')[0]
                
        if not design_code or not product_code:
            flash("Design code and Product code are required.")
            return redirect("/TagUpload")

        variants_id = None
        product_type = request.form.get('product_type')
      
        selected_variants = request.form.getlist('selected_variants')
        if selected_variants:
            variants_id = {"variants": selected_variants}
        
        svgFile_frontside = ""
        svgFile_backside = ""
        dynamic = request.form.get('dynamic_label', 0)
        label_name = (design_code+"_"+product_code)
        enlarge_preview_size = request.form.get('enlarge_preview_size', 0)       
        ean13_barcode_width = float(request.form.get('ean13_barcode_width', 0))
        code128_barcode_width = float(request.form.get('code128_barcode_width', 0))
        tag_status = request.form.get('tag_status', 'Active')

        # Find existing labels
        active_label = Labels.query.filter_by(
            design_code=design_code, 
            product_code=product_code, 
            tag_status='Active'
        ).first()       
        pending_label = Labels.query.filter_by(
            design_code=design_code, 
            product_code=product_code, 
            tag_status='Pending'
        ).first() 
        latest_label = Labels.query.filter_by(
            design_code=design_code, 
            product_code=product_code
        ).order_by(Labels.id.desc()).first()

        # if active_label is not None or pending_label is not None:
        #     flash("Design and Product Codes are already exists.")
        #     return redirect("/TagUpload")
        # Determine version number
        tag_version = "1"
        if latest_label:
            try:
                version_str = str(latest_label.tag_version)                
                version_num = int(''.join(filter(str.isdigit, version_str)) or 0)
                tag_version = str(version_num + 1)
            except (ValueError, AttributeError):
                tag_version = "1"
        
        # Handle versioning action - deactivate current and create new
        if tag_action == 'versioning' and active_label:
            active_label.tag_status = 'Deactivated'
            active_label.modified_date_time = datetime.now()
            db.session.flush()  
            
            # Reset to find the latest version again after deactivation
            latest_label = Labels.query.filter_by(
                design_code=design_code, 
                product_code=product_code
            ).order_by(Labels.id.desc()).first()
            
            if latest_label:
                try:
                    version_str = str(latest_label.tag_version)
                    version_num = int(''.join(filter(str.isdigit, version_str)) or 0)
                    tag_version = str(version_num + 1)
                except (ValueError, AttributeError):
                    tag_version = "1"
        
        # Prepare base name
        encoded_labelName = f"{label_name}_{tag_version}"
        encoded_labelName=base64.urlsafe_b64encode(encoded_labelName.encode()).rstrip(b'=').decode()

        # Flags for new uploads
        new_front = request.files.get('svgFile_frontside') and is_svg_upload(request.files['svgFile_frontside'])
        new_back = request.files.get('svgFile_backside') and is_svg_upload(request.files['svgFile_backside'])

        order_file = request.files.get("orderFile")
        new_sample_file = order_file and order_file.filename.lower().endswith(".zip")

        # Save new uploads
        if new_front:
            svgFile_frontside = request.files['svgFile_frontside']            
            saveLabelName = encoded_labelName + "_FRONT.svg"
            svgFile_frontside.save(os.path.join(SVG_FOLDER, saveLabelName))
        
        if new_back:
            svgFile_backside = request.files['svgFile_backside']            
            saveLabelName = encoded_labelName + "_BACK.svg"
            svgFile_backside.save(os.path.join(SVG_FOLDER, saveLabelName))
        
        if new_sample_file:
            os.makedirs(SAMPLE_ORDERS, exist_ok=True)  # Ensure folder exists
            sampleFileName = order_file.filename
            sampleFilePath = os.path.join(SAMPLE_ORDERS, sampleFileName)
            order_file.save(sampleFilePath)

        # If missing uploads, copy from previous version
        if active_label and active_label.label_name:
            old_base = active_label.label_name.replace(".svg", "")
            new_base = encoded_labelName

            # FRONT
            if not new_front:
                old_front = os.path.join(SVG_FOLDER, old_base + "_FRONT.svg")
                new_front_file = os.path.join(SVG_FOLDER, new_base + "_FRONT.svg")
                if os.path.exists(old_front) and Path(old_front).resolve() != Path(new_front_file).resolve():
                    try:
                        shutil.copyfile(old_front, new_front_file)
                    except Exception as e:
                        print(f"Warning: Could not copy front file: {e}")

            # BACK
            if not new_back:
                old_back = os.path.join(SVG_FOLDER, old_base + "_BACK.svg")
                new_back_file = os.path.join(SVG_FOLDER, new_base + "_BACK.svg")
                if os.path.exists(old_back) and Path(old_back).resolve() != Path(new_back_file).resolve():
                    try:
                        shutil.copyfile(old_back, new_back_file)
                    except Exception as e:
                        print(f"Warning: Could not copy back file: {e}")

        # Finalize label name
        if (new_front or new_back) or (active_label and active_label.label_name):
            encoded_labelName = encoded_labelName + ".svg"
        else:
            encoded_labelName = ""   # no files at all

        # --- Save logic ---
        if tag_action == 'versioning':
            label = Labels(
                design_code=design_code,
                product_code=product_code,
                label_name=encoded_labelName,
                ean13_barcode_width=ean13_barcode_width,
                code128_barcode_width=code128_barcode_width,
                dynamic=dynamic,
                tag_types=tag_types,
                print_types=print_types,
                enlarge_preview_size=enlarge_preview_size,
                product_type=product_type,
                variants_id=variants_id,
                tag_status='Active',  
                tag_version=tag_version,
                sample_order_file=order_file.filename if order_file and order_file.filename else active_label.sample_order_file,
                created_date_time=datetime.now()
            )
            db.session.add(label)
            
        elif active_label and tag_status == "Active":
            # Update existing active record
            active_label.design_code = design_code
            active_label.product_code = product_code
            if encoded_labelName != "":
                active_label.label_name = encoded_labelName
            active_label.ean13_barcode_width = ean13_barcode_width
            active_label.code128_barcode_width = code128_barcode_width
            active_label.dynamic = dynamic
            active_label.tag_types = tag_types
            active_label.print_types = print_types
            active_label.enlarge_preview_size = enlarge_preview_size
            active_label.product_type = product_type
            active_label.variants_id = variants_id
            active_label.modified_date_time = datetime.now()
            active_label.tag_status = tag_status
            active_label.sample_order_file = order_file.filename if order_file and order_file.filename else active_label.sample_order_file

        elif pending_label and pending_label.is_artwork_approval is False:
            # Update existing pending record
            pending_label.design_code = design_code
            pending_label.product_code = product_code
            if encoded_labelName != "":
                pending_label.label_name = encoded_labelName
            pending_label.ean13_barcode_width = ean13_barcode_width
            pending_label.code128_barcode_width = code128_barcode_width
            pending_label.dynamic = dynamic
            pending_label.tag_types = tag_types
            pending_label.print_types = print_types
            pending_label.enlarge_preview_size = enlarge_preview_size
            pending_label.product_type = product_type
            pending_label.variants_id = variants_id
            pending_label.modified_date_time = datetime.now()
            pending_label.tag_status = 'Pending'
            pending_label.sample_order_file = order_file.filename if order_file and order_file.filename else pending_label.sample_order_file
           
        else:
            label = Labels(
                design_code=design_code,
                product_code=product_code,
                label_name=encoded_labelName,
                ean13_barcode_width=ean13_barcode_width,
                code128_barcode_width=code128_barcode_width,
                dynamic=dynamic,
                tag_types=tag_types,
                print_types=print_types,
                enlarge_preview_size=enlarge_preview_size,
                product_type=product_type,
                variants_id=variants_id,
                tag_status='Pending',
                tag_version=tag_version,
                sample_order_file=order_file.filename,
                created_date_time=datetime.now()
            )
            db.session.add(label)
        if tag_action == "activate":
            current_id = None
            if 'label' in locals():   
                current_id = label.id
            elif active_label:        # existing one
                current_id = active_label.id

            if current_id:
                # First deactivate all other tags
                Labels.query.filter(
                    Labels.design_code == design_code,
                    Labels.product_code == product_code,
                                   ).update({
                    "tag_status": "Deactivated",
                    "modified_date_time": datetime.now()
                })

                # Explicitly set the chosen one to Active
                Labels.query.filter_by(id=tag_id).update({
                    "tag_status": "Active",
                    "modified_date_time": datetime.now()
                })

        elif tag_action == "deactive":
            Labels.query.filter_by(id=tag_id).update({
                    "tag_status": "Deactivated",
                    "modified_date_time": datetime.now()
                })
           
        try:
            db.session.commit()
            if tag_action == 'versioning':
                flash("New version has been created successfully! The previous version has been deactivated.")
            else:
                flash("The label has been saved successfully!")
        except Exception as e:
            db.session.rollback()
            flash("Error saving to database: " + str(e))
            return redirect("/TagUpload")
        
        return redirect("/Taglist")

def extract_order_details(xml_path):
    """Extract design_code and product_code from one XML file"""
    tree = ET.parse(xml_path)
    root = tree.getroot()

    order_item = root.find(".//OrderItem")
    if order_item is not None:
        asset = order_item.find("Asset")
        if asset is not None:
            design_code = asset.findtext("Name")
            code_elem = asset.find(".//Code")
            product_code = code_elem.get("Value") if code_elem is not None else None
            return design_code, product_code
    return None, None


@tag_router.route("/process_sample_order", methods=["POST"])
@login_required
@user_access_required("sample order")
def process_sample_order(current_user):
    data = request.get_json() or {}
    file_name = data.get("file_name")
    tag_id = data.get("tag_id")

    if not file_name or not tag_id:
        return jsonify({"status": "error", "message": "Missing file_name or tag_id"})

    safe_file = os.path.basename(file_name)  # security check
    sample_file_path = os.path.join(SAMPLE_ORDERS, safe_file)

    if not os.path.exists(sample_file_path):
        return jsonify({"status": "error", "message": "File not found in SAMPLE_ORDERS"})

    # Fetch tag info
    tag = Labels.query.filter_by(id=tag_id).first()
    if not tag:
        return jsonify({"status": "error", "message": "Tag not found in database"})

    expected_design = tag.design_code
    expected_product = tag.product_code

    extract_dir = os.path.join(SAMPLE_ORDERS, os.path.splitext(safe_file)[0])
    os.makedirs(extract_dir, exist_ok=True)

    matched = False
    try:
        with ZipFile(sample_file_path, 'r') as zObject:
            zObject.extractall(extract_dir)

        for fname in os.listdir(extract_dir):
            if fname.endswith(".xml"):
                xml_path = os.path.join(extract_dir, fname)
                uploaded_design, uploaded_product = extract_order_details(xml_path)
                if uploaded_design == expected_design and uploaded_product == expected_product:
                    matched = True
                    break

        if not matched:
            shutil.rmtree(extract_dir, ignore_errors=True)
            return jsonify({"status": "error", "message": "Uploaded XML files do not match selected tag."})

        # Copy file to NEW_ORDERS
        os.makedirs(NEW_ORDERS, exist_ok=True)
        dest_path = os.path.join(NEW_ORDERS, safe_file)
        shutil.copy(sample_file_path, dest_path)

        # Clean up extracted data
        shutil.rmtree(extract_dir, ignore_errors=True)

        # Trigger automation
        send_for_customer_approval.SendForCustomerApproval(safe_file)

        return jsonify({
            "status": "success",
            "message": f"File '{safe_file}' processed successfully.",
            "redirect_url": url_for('tag.Taglist', tab='artwork_pending', page=1)
        })

    except Exception as e:
        print("Processing error:", e)
        shutil.rmtree(extract_dir, ignore_errors=True)
        return jsonify({"status": "error", "message": str(e)})

@tag_router.route("/update_approval_status", methods=["POST"])
@login_required
@user_access_required("artwork approval update")
def update_approval_status(current_user):
    try:
        data = request.get_json()
        label_id = data.get("id")

        label = Labels.query.filter_by(id=label_id).first()
        if not label:
            return jsonify({"status": "error", "message": "Label not found."})
        # label.is_approved = bool(is_approved)
        if label.is_artwork_approval is True:
            message = "Status unapproved successfully."
            label.is_artwork_approval = False
        elif label.is_artwork_approval is False:
            message = "Tag approved to move live."
            label.is_artwork_approval = True
            label.tag_status = 'Active'
        db.session.commit()
        return jsonify({"status": "success", "message": message})
    except Exception as e:
        db.session.rollback()
        return jsonify({"status": "error", "message": str(e)})
