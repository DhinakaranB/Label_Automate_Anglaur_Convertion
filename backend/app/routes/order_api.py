from flask import Blueprint, session, request, jsonify, send_from_directory, current_app, abort
# from app.schemas.order_models import OrderData
from app.models import db, VariantValueMaster, Orders, OrdersBuyer, OrderItems, Labels, OrderItemVariants, OrderItemVariantGroup, OrderItemsDetails, Failed_orders, ProductDimensionSubValues, ExtraCareInstruction, Test_mode
from sqlalchemy import or_, and_, func, cast, String, desc, case, create_engine
from sqlalchemy.orm import scoped_session, sessionmaker
from math import ceil
from app.utils.auth_utils import login_required, user_access_required
from app.routes.variants_api_routes import get_product_details_service
import datetime
import os
import zipfile
import json
import uuid
import configparser
from werkzeug.exceptions import HTTPException
from pathlib import Path
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.application import MIMEApplication


config = configparser.ConfigParser()
config.read('config.ini')


order_api = Blueprint('order_api', __name__)

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
SVG_FOLDER = os.path.join(BASE_DIR, 'static', 'svg')
NEW_ORDERS = os.path.join(BASE_DIR, "new_orders")
cust_approval_dir = os.path.join(BASE_DIR, "orders_low_quality_pdf")


@order_api.route("/buyers", methods=["GET"])
def buyers_list():
    buyers = db.session.query(OrdersBuyer.buyer_name, OrdersBuyer.id).filter_by(is_active=True).all()
    return jsonify({
        "success": True,
        "data": [dict(buyer._mapping) for buyer in buyers]
    })


@order_api.route("/orders", methods=["GET"])
def order_list_api():
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    offset = (page - 1) * per_page
    search = request.args.get('search')
    active_tab = request.args.get('tab', 'pending')

    query = (
        db.session.query(Orders, Failed_orders)
        .outerjoin(
            Failed_orders,
            Orders.order_id == Failed_orders.order_id
        ).filter(
            Orders.source_path == "db"
        )
    )

    # 🔍 SEARCH
    if search:
        like_pattern = f"%{search}%"
        query = query.filter(or_(
            Orders.order_id.ilike(like_pattern),
            Orders.customer_name.ilike(like_pattern),
            Failed_orders.error.ilike(like_pattern),
            cast(Orders.created_date_time, String).ilike(like_pattern)
        ))

    # 🧭 TABS FILTER
    if active_tab == 'pending':
        query = query.filter(Orders.customer_approval_status == "pending", Orders.status == "S", Orders.translation_order_status == 'added')
    elif active_tab == 'approved':
        query = query.filter(Orders.customer_approval_status == "approved", Orders.translation_order_status == 'added')
    elif active_tab == 'rejected':
        query = query.filter(Orders.customer_approval_status == "rejected", Orders.translation_order_status == 'added')
    elif active_tab == 'failed':
        query = query.filter(Orders.status == 'F')
    elif active_tab == 'draft':
        query = query.filter(Orders.customer_approval_status == "pending", Orders.status == "D", Orders.translation_order_status == 'added')
    elif active_tab == 'translation_pending':
        query = query.filter(Orders.translation_order_status == "pending")

    total = query.count()

    rows = (
        query
        .order_by(desc(Orders.created_date_time))
        .limit(per_page)
        .offset(offset)
        .all()
    )

    data = []
    for index, (order, failed) in enumerate(rows, start=offset + 1):

        data.append({
            "sno": index,
            "order_id": order.order_id,
            "customer_name": order.customer_name if order else None,
            "customer_id": order.customer_id if order else None,
            "buyer": order.buyer.buyer_name,
            "pdf_files": order.pdf_files,
            # "tag_lists": "|".join(order.tag_lists or []),
            "status": order.status,
            "customer_approval_status": order.customer_approval_status,
            "reject_reason": order.reject_reason,
            "created_at": order.created_date_time.strftime("%d-%m-%Y %H:%M:%S") if order.created_date_time else None,
            "updated_at": order.modified_date_time.strftime("%d-%m-%Y %H:%M:%S") if order.modified_date_time else None
        })

    return jsonify({
        "success": True,
        "page": page,
        "per_page": per_page,
        "total_records": total,
        "data": data
    })


@order_api.route("/orders/<order_id>/pdfs", methods=["GET"])
def order_pdf_list_api(order_id):
    cust_approval_dir = os.path.join(BASE_DIR, "orders_low_quality_pdf")
    
    order = Orders.query.filter_by(order_id=order_id).first()
    if not order:
        return jsonify({"success": False, "message": "Order not found"}), 404

    base_url = request.host_url.rstrip("/")  

    pdf_files = []
    for filename in order.low_quality_pdf_files or []:
        file_path = os.path.join(cust_approval_dir, filename)
        
        if os.path.exists(file_path):
            stat = os.stat(file_path)
            pdf_files.append({
                "name": filename,
                "modified": datetime.datetime.fromtimestamp(
                    stat.st_mtime
                ).strftime("%Y-%m-%d %H:%M:%S"),
                "download_url": f"{base_url}/orders/pdfs/{filename}"
            })

    return jsonify({
        "success": True,
        "order_id": order_id,
        "pdfs": pdf_files
    })


@order_api.route("/orders/pdfs/<filename>", methods=["GET"])
# @login_required
# @user_access_required("order list")
def serve_pdf_api(filename):
    
    return send_from_directory(
        cust_approval_dir,
        filename,
        mimetype="application/pdf"
    )

@order_api.route("/orders/<order_id>/update_status", methods=["POST"])
def order_approval_api(order_id):
    data = request.get_json() or {}
    action = data.get("status")  # approve / reject
    reason = data.get("reason")
    if action not in ["approve", "reject"]:
        return jsonify({
            "success": False,
            "message": "Invalid action. Allowed values: approve, reject"
        }), 400

    if action == "reject" and not reason:
        return jsonify({
            "success": False,
            "message": "Reason is required for rejection."
        }), 400

    order = Orders.query.filter_by(order_id=order_id).first()
    if not order:
        return jsonify({
            "success": False,
            "message": "Order not found"
        }), 404

    if order.status != 'S' and (order.pdf_files == "" or order.pdf_files == None):
        return jsonify({
            "success": False,
            "message": f"Your PDF files are not generated yet. Please wait for some time and try again."
        }), 400

    if order.customer_approval_status != "pending":
        return jsonify({
            "success": False,
            "message": f"Order cannot be {action}d. Current status: {order.customer_approval_status}"
        }), 400

    if action == "approve":
        order.customer_approval_status = "approved"
        order.approved_at = datetime.datetime.now()
        order.reject_reason = None

    elif action == "reject":
        order.customer_approval_status = "rejected"
        order.rejected_at = datetime.datetime.now()
        order.reject_reason = reason

    order.updated_by = session.get("id")
    order.modified_date_time = datetime.datetime.now()
    db.session.commit()

    return jsonify({
        "success": True,
        "order_id": order_id,
        "action": action,
        "message": f"Order {action}d successfully."
    })


def build_product_json(order, product):
    return {
        "order_id": order.order_id,
        "buyer_id": order.buyer_id,
        "buyer": order.buyer.buyer_name,
        "customer": {
            "customer_id": order.customer_id,
            "name": order.customer_name,
            "email": order.customer_email_id,
        },
        "product": {
            "product_code": product.get("product_code"),
            "design_code": product.get("design_code")
        }
    }

def create_order_zip(order, payload=None):
    """
    Creates:
    BASE_DIR/new_orders/<order_id>.zip
    """
    product_list = payload.get("order_data", [])
    if not product_list:
        return None

    zip_path = os.path.join(
        NEW_ORDERS,
        f"{order.order_id}.zip"
    )

    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zipf:
        for index, product in enumerate(product_list, start=1):
            product_json = build_product_json(order, product)

            json_filename = f"{order.order_id}_{product.get('product_code')}_{product.get('design_code')}.json"

            # 🔥 write JSON directly into ZIP (no file on disk)
            zipf.writestr(
                json_filename,
                json.dumps(
                    product_json,
                    indent=4,
                    ensure_ascii=False
                )
            )

    return zip_path

def notify_new_order(data):
    """Placeholder for order notification"""
    pass

def generate_order_id():
    """
    Format: HM(MM)(YY)(NNNN)
    Example: HM01250001
    Resets every month/year
    """

    now = datetime.datetime.now()

    month = f"{now.month:02d}"     # 01–12
    year = str(now.year)[-2:]      # last 2 digits
    prefix = f"HM{month}{year}"

    # Find last order for this month
    last_order = (
        db.session.query(Orders)
        .filter(Orders.order_id.like(f"{prefix}%"))
        .order_by(desc(Orders.order_id))
        .first()
    )

    if last_order:
        last_seq = int(last_order.order_id[-4:])
        next_seq = last_seq + 1
    else:
        next_seq = 1  # first order of the month

    return f"{prefix}{next_seq:04d}"


@order_api.route("/create_order", methods=["POST"])
def create_order_api():
    payload = request.get_json()

    if not payload:
        return jsonify({
            "success": False,
            "message": "Invalid request body."
        }), 400

    # -----------------------------
    # Pydantic validation
    # -----------------------------
    # try:
    #     OrderData.parse_obj(payload)
    # except Exception as e:
    #     errors = e.errors() if hasattr(e, "errors") else []

    #     message = errors[0]["msg"] if errors else "Payload validation failed"
    #     return jsonify({
    #         "success": False,
    #         "message": message
    #     }), 400

    try:
        order, translation_pending = create_order_details(payload, payload.get("user_id"))
        if translation_pending:
            redirect_source = "translation_pending"
            zip_path = None
            success_message = (
                "Your order has been saved successfully. "
                "Some care instructions are awaiting translation."
            )
        elif translation_pending is False and payload.get("is_draft") is True:
            redirect_source = "draft"
            zip_path = None
            success_message = (
                "Your order has been created successfully."
            )
        else:
            redirect_source = "approved"
            zip_path = create_order_zip(order, payload)
            # 3️⃣ 🔔 NOTIFY AFTER SUCCESS
            notify_new_order({
                "order_id": order.order_id,
                "customer_name": order.customer_name,
                "status": "new"
            })
            success_message = "Order created successfully. PDF will be ready in a few minutes."

        return jsonify({
            "success": True,
            "message": success_message,
            "order_id": order.order_id,
            "zip_path": zip_path,
            "redirect_source": redirect_source
        }), 201
    
    except HTTPException as e:
        # 👈 catches abort(400)
        return jsonify({
            "success": False,
            "message": "Something went wrong."
        }), e.code

    except Exception as e:
        current_app.logger.exception("Order creation failed")
        return jsonify({
            "success": False,
            "message": "Something went wrong."
        }), 500
    

def create_order_details(payload, user_id=None):
    translation_pending = False
    try:
        # =====================================================
        # 1️⃣ CREATE ORDER
        # =====================================================
        customer = payload.get("customer_data", {})
        order_data = payload.get("order_data", [])
        tag_list = list(
            filter(
                None,
                map(
                    lambda p: (
                        f"{p.get('product_code')}_{p.get('design_code')}"
                        if p.get("product_code") and p.get("design_code")
                        else p.get("product_code") or p.get("design_code")
                    ),
                    order_data
                )
            )
        )

        order = Orders(
            order_id=generate_order_id(),
            buyer_id=payload.get("buyer_id") if payload.get("buyer_id") is not None else 1,
            customer_id=customer.get("customer_id"),
            tag_lists=tag_list,
            customer_name=customer.get("customer_name"),
            customer_email_id=customer.get("customer_email"),
            customer_no=customer.get("customer_id"),
            total_product_count=len(payload.get("order_data", [])),
            status="D" if payload.get("is_draft") else "S",
            # status="P",
            translation_order_status="added",
            customer_approval_status="pending",
            queue_status="new",
            source_path="db",
            created_by=user_id,
            submitted_date=datetime.datetime.now().date(),
            created_date_time=datetime.datetime.now(),
            modified_date_time=datetime.datetime.now()
        )

        db.session.add(order)
        db.session.flush()

        # =====================================================
        # 2️⃣ ORDER ITEMS (PRODUCT LEVEL)
        # =====================================================
        for product in payload.get("order_data", []):
            check_product_exist = db.session.query(Labels).filter_by(
                product_code=product.get("product_code"),
                design_code=product.get("design_code"),
                tag_status="Active",
                is_artwork_approval=True
            ).first()

            if not check_product_exist:
                raise ValueError(
                    f"Product {product.get('product_code')} does not exist"
                )
            order_item = OrderItems(
                order_id=order.id,
                product_code=product.get("product_code"),
                design_code=product.get("design_code"),
                product_image=product.get("product_image"),
                product_type=product.get("product_type"),
                created_by=user_id
            )

            db.session.add(order_item)
            db.session.flush()

            # =====================================================
            # 3️⃣ ORDER ITEM DETAILS (SIZE / QUANTITY)
            # =====================================================
            for item in product.get("order_items", []):
                if item.get("quantity") is None:
                    abort(400, description="Quantity is required.")
                if item.get("quantity") <= 0:
                    abort(400, description="Quantity must be greater than 0.")
                check_product_exist = db.session.query(Labels).filter_by(
                    product_code=product.get("product_code"),
                    design_code=product.get("design_code")
                ).first()
                # if check_product_exist.is_dimension:
                #     if  (item.get("item_name") is None or item.get("item_name") == ""):
                #         abort(400, description="Department Size is required.")
                #     if (item.get("item_sub_value") is None or item.get("item_sub_value") == ""):
                #         abort(400, description="Size chart value is required.")

                get_val_translation = db.session.query(
                    ProductDimensionSubValues
                ).filter_by(
                    id=item.get("item_sub_value_id")
                ).first()

                order_item_detail = OrderItemsDetails(
                    order_item_id=order_item.id,
                    item_id=item.get("item_id"),
                    item_name=item.get("item_name"),
                    item_sub_value_id=item.get("item_sub_value_id"),
                    item_sub_value=item.get("item_sub_value"),
                    item_code=item.get("item_code"),
                    item_sub_value_translations=(
                        get_val_translation.sub_value_translations
                        if get_val_translation else None
                    ),
                    quantity=item.get("quantity"),
                    created_by=user_id
                )

                db.session.add(order_item_detail)
                db.session.flush()

                # =====================================================
                # 4️⃣ VARIANTS
                # =====================================================
                for variant in item.get("variants", []):
                    # =================================================
                    # 🔥 NUMBER VALIDATION
                    # =================================================
                    if variant.get("data_type") == "Number":
                        for val_item in variant.get("variant_value"):

                            # try:
                            number_value = int(val_item.get("value"))
                            # Reject negative or zero
                            if number_value < 0:
                                abort(
                                    400,
                                    description=f"Invalid number value for '{variant.get('variant_name')}'"
                                )

                            # except (TypeError, ValueError):
                            #     abort(
                            #         400,
                            #         description=f"Only integer values allowed for '{variant_name}'"
                            #     )

                    attr = variant.get("attribute_data") or {}

                    # =================================================
                    # 🧩 GROUP VARIANT (eg: Fibre Content)
                    # =================================================
                    if variant.get("is_group"):

                        # Parent group variant
                        parent_variant = OrderItemVariants(
                            order_item_detail_id=order_item_detail.id,
                            variant_name=variant.get("variant_name"),
                            variant_code=variant.get("variant_code"),
                            data_type=variant.get("data_type"),
                            lookup_data_type=variant.get("lookup_data_type"),
                            attributes=attr,
                            variant_value=None,
                            created_by=user_id
                        )
                        db.session.add(parent_variant)
                        db.session.flush()

                        parent_variant_id = parent_variant.id
                        sub_variants = variant.get("sub_variants", [])

                        # Flatten the 2D array and map by variant_code
                        variant_map = {
                            v["variant_code"]: v
                            for group in sub_variants
                            for v in group
                        }

                        # Extract Fibre Header
                        header_entry = variant_map.get("FIBRE_CONTENT_HEADER", {})
                        header_values = header_entry.get("values", [])

                        parent_variant_id = parent_variant.id
                        fibre_header_value_id = header_values[0].get("value_id") if header_values else None
                        header_seen = set()
                        # 🔑 EACH ROW = ONE HEADER BLOCK
                        for row in variant.get("sub_variants", []):

                            # Find header
                            header = next(
                                (x for x in row
                                 if x.get("variant_code") == "FIBRE_CONTENT_HEADER"),
                                None
                            )

                            if not header or not header.get("values"):
                                continue

                            header_value_obj = header["values"][0]
                            header_key = header_value_obj.get("value_id") or header_value_obj.get("value")
                            if not header_key:
                                header_value_obj["value"] = "No Header Required"
                                get_header_value = db.session.query(VariantValueMaster).filter_by(
                                    variant_id=header.get("variant_id"),
                                    value="No Header Required"
                                ).first()
                                
                                header_value_obj["value_id"] = get_header_value.id
                                fibre_header_value_id = get_header_value.id
                            # 🚨 DUPLICATE HEADER VALIDATION (ACROSS ROWS)
                            # if header_key in header_seen:
                            #     abort(
                            #         400,
                            #         description=f"Duplicate Fibre Header '{header_value_obj.get('value')}' is not allowed"
                            #     )

                            header_seen.add(header_key)

                            # 1️⃣ CREATE GROUP INSTANCE
                            group = OrderItemVariantGroup(
                                order_item_detail_id=order_item_detail.id,
                                parent_variant_id=parent_variant_id,
                                parent_variant_value_id=fibre_header_value_id,
                                header_variant_code=header.get("variant_code"),
                                header_value=header_value_obj.get("value"),
                                header_value_id=header_value_obj.get("value_id")
                            )
                            db.session.add(group)
                            db.session.flush()

                            # 2️⃣ SAVE CHILD VARIANTS LINKED TO GROUP
                            for sub in row:

                                if sub.get("variant_code") == "FIBRE_CONTENT_HEADER":
                                    continue
                                

                                child_variant = OrderItemVariants(
                                    order_item_detail_id=order_item_detail.id,
                                    parent_variant_id=parent_variant.id,
                                    variant_name=sub.get("variant_name"),
                                    variant_code=sub.get("variant_code"),
                                    data_type=sub.get("data_type"),
                                    lookup_data_type=sub.get("lookup_data_type_name"),
                                    attributes={
                                        "group_id": group.id,   # 🔥 KEY LINK
                                        "display_as": sub.get("display_as"),
                                        "is_required": sub.get("is_required"),
                                        "is_multi_select": sub.get("is_multi_select"),
                                        "is_multiple_select": sub.get("is_multiple_select"),
                                    },
                                    variant_value=sub.get("values", []),
                                    created_by=user_id
                                )
                                db.session.add(child_variant)

                    # =================================================
                    # 🔹 NORMAL VARIANT (UNCHANGED)
                    # =================================================
                    else:
                        variant_values = []
                        
                        has_new_variant_values = False
                        for val in variant.get("variant_value", []):

                            value_id = val.get("value_id")
                            value_text = val.get("value")
                            variant_name = variant.get("variant_name")
                            if not value_id and variant_name == "Additional Care Information":
                                v_value, was_created = get_or_create_variant_value_master(
                                    variant_id=val.get("variant_id"),
                                    value=value_text,
                                    created_by=user_id
                                )

                                if was_created:
                                    has_new_variant_values = True

                                variant_values.append({
                                    "code":v_value.code,
                                    "value": v_value.value,
                                    "value_id": v_value.id,
                                    "variant_id":v_value.variant_id

                                })
                            else:
                                variant_values.append(val)

                        order_variant = OrderItemVariants(
                            order_item_detail_id=order_item_detail.id,
                            variant_name=variant.get("variant_name"),
                            variant_code=variant.get("variant_code"),
                            data_type=variant.get("data_type"),
                            lookup_data_type=variant.get("lookup_data_type"),
                            attributes=attr,
                            variant_value=variant_values,
                            created_by=user_id
                        )
                        db.session.add(order_variant)
                        
                        if has_new_variant_values:
                            translation_pending = True
                            order.status = "D" if payload.get("is_draft") else "P"
                            order.translation_order_status = "pending"
        db.session.commit()
        return order, translation_pending

    except Exception as e:
        db.session.rollback()
        raise e
    
@order_api.route("/<string:order_id>/get_products", methods=["GET"])
def get_order_products_api(order_id):
    order = db.session.query(Orders).filter_by(order_id=order_id).first()
    if not order:
        return jsonify({
            "success": False,
            "message": "Order not found."
        }), 404

    order_items = db.session.query(OrderItems).filter_by(order_id=order.id).all()
    products = []

    for index, item in enumerate(order_items):
    #     # ✅ ONLY 0th POSITION → CALL EXISTING FUNCTION
    #     if index == 0:
    #         # 👇 your already implemented heavy function
    #         get_prod = db.session.query(OrderItems).filter_by(
    #             order_id=order.id,
    #             product_code=item.product_code,
    #             design_code=item.design_code
    #         ).first()
    #         product_obj = get_single_product_based_variants(get_prod)
    #     else:
        product_obj = {
            "product_code": item.product_code,
            "design_code": item.design_code
        }

        products.append(product_obj)

    return jsonify({
        "success": True,
        "order_id": order.order_id,
        "id": order.buyer_id,
        "customer": {
            "customer_id": order.customer_id,
            "customer_name": order.customer_name,
            "customer_email": order.customer_email_id
        },
        "order_items": products
    })

@order_api.route("/<string:order_id>/<string:product_code>/<string:design_code>/get_products_variants", methods=["GET"])
def get_product_variants_api(order_id, product_code, design_code):
    order = db.session.query(Orders).filter_by(order_id=order_id).first()
    if not order:
        return jsonify({
            "success": False,
            "message": "Order not found."
        }), 404
    
    item = db.session.query(OrderItems).filter_by(
        order_id=order.id,
        product_code=product_code,
        design_code=design_code
    ).first()
    if not item:
        get_prod_variants = get_product_details_service(product_code)
        return jsonify({
            "success": True,
            "data": get_prod_variants,
            "message": "Product not found in orders. Fetched from product service."
        }), 200
    else:
        data = get_single_product_based_variants(item)
        return jsonify({
            "success": True,
            "data": data
        }), 200

def get_single_product_based_variants(item):
    product_list = []
    item_details_list = []
    variant_list = []

    details = OrderItemsDetails.query.filter_by(
        order_item_id=item.id,
        is_delete=False
    ).all()

    fibre_parent = None
    grouped_children = {}
    variants_loaded = False

    for detail in details:

        # ✅ Build order item details (NO variants here)
        item_details_list.append({
            "item_id": detail.item_id,
            "item_name": detail.item_name,
            "item_code": detail.item_code,
            "item_sub_value_id": detail.item_sub_value_id,
            "item_sub_value": detail.item_sub_value,
            "quantity": detail.quantity
        })

        # ✅ Load variants ONLY once
        if not variants_loaded:
            variants = OrderItemVariants.query.filter_by(
                order_item_detail_id=detail.id,
                is_delete=False
            ).all()

            normal_variants = []

            for v in variants:

                # Detect Fibre parent
                if v.variant_code == "FIBRE_CONTENT":
                    fibre_parent = v
                    continue

                group_id = (v.attributes or {}).get("group_id")

                if group_id:
                    grouped_children.setdefault(group_id, []).append(v)

                elif not v.parent_variant_id:
                    normal_variants.append({
                        "variant_name": v.variant_name,
                        "variant_code": v.variant_code,
                        "data_type": v.data_type,
                        "lookup_data_type": v.lookup_data_type,
                        "values": [
                            {
                                "value_id": vv.get("value_id"),
                                "variant_id": vv.get("variant_id"),
                                "code": vv.get("code"),
                                "value": vv.get("value"),
                                "symbol": build_symbol_url(
                                    request,
                                    v.variant_code,
                                    vv.get("symbol")
                                )
                            }
                            for vv in (v.variant_value or [])
                        ]
                    })

            # ---------- Fibre Tree ----------
            if fibre_parent and grouped_children:

                groups = OrderItemVariantGroup.query.filter(
                    OrderItemVariantGroup.order_item_detail_id == detail.id
                ).all()

                fibre_headers = []

                for g in groups:
                    children = grouped_children.get(g.id, [])

                    fibre_headers.append({
                        "header_value": g.header_value,
                        "header_value_id": g.header_value_id,
                        "sub_variants": [
                            {
                                "variant_name": c.variant_name,
                                "variant_code": c.variant_code,
                                "data_type": c.data_type,
                                "lookup_data_type": c.lookup_data_type,
                                "values": [
                                    {
                                        "value_id": vv.get("value_id"),
                                        "variant_id": vv.get("variant_id"),
                                        "code": vv.get("code"),
                                        "value": vv.get("value"),
                                        "symbol": build_symbol_url(
                                            request,
                                            c.variant_code,
                                            vv.get("symbol")
                                        )
                                    }
                                    for vv in (c.variant_value or [])
                                ]
                            }
                            for c in children
                        ]
                    })

                normal_variants.append({
                    "variant_name": fibre_parent.variant_name,
                    "variant_code": fibre_parent.variant_code,
                    "is_group": True,
                    "sub_variants": fibre_headers
                })

            variant_list = normal_variants
            variants_loaded = True

    product_list.append({
        "product_id": item.id,
        "product_code": item.product_code,
        "design_code": item.design_code,
        "product_image": item.product_image,
        "product_type": item.product_type,
        "order_items": item_details_list,
        "variants": variant_list   # ✅ separate
    })

    return {"products": product_list}

# @order_api.route("/edit_order/<string:order_id>", methods=["PUT"])
# def edit_order_api(order_id):
#     payload = request.get_json()

#     if not payload:
#         return jsonify({
#             "success": False,
#             "message": "Invalid request body."
#         }), 400

#     # -----------------------------
#     # Pydantic Validation
#     # -----------------------------
#     try:
#         OrderData.parse_obj(payload)
#     except Exception as e:
#         errors = e.errors() if hasattr(e, "errors") else []

#         message = errors[0]["msg"] if errors else "Payload validation failed"
#         return jsonify({
#             "success": False,
#             "message": message
#         }), 400

#     try:
#         order, translation_pending = update_order_details(
#             order_id=order_id,
#             payload=payload,
#             user_id=session.get("id")
#         )

#         if translation_pending:
#             redirect_source = "translation_pending"
#             zip_path = None
#             success_message = (
#                 "Your order has been updated successfully. "
#                 "Some care instructions are awaiting translation."
#             )
#         elif translation_pending is False and payload.get("is_draft") is True:
#             redirect_source = "draft"
#             zip_path = None
#             success_message = (
#                 "Your order has been updated successfully."
#             )
#         else:
#             redirect_source = "approved"
#             zip_path = create_order_zip(order, payload)
#             # 3️⃣ 🔔 NOTIFY AFTER SUCCESS
#             notify_new_order({
#                 "order_id": order.order_id,
#                 "customer_name": order.customer_name,
#                 "status": "new"
#             })
#             success_message = "Your order has been updated successfully and is now being processed."

#         return jsonify({
#             "success": True,
#             "message": success_message,
#             "order_id": order.order_id,
#             "zip_path": zip_path,
#             "redirect_source": redirect_source
#         }), 200

#     except HTTPException as e:
#         return jsonify({
#             "success": False,
#             "message": "Something went wrong."
#         }), e.code

#     except Exception as e:
#         current_app.logger.exception("Order update failed")
#         return jsonify({
#             "success": False,
#             "message": "Something went wrong."
#         }), 500

    

# def update_order_details(order_id, payload, user_id=None):
#     try:
#         # =====================================================
#         # 1️⃣ FETCH ORDER
#         # =====================================================
#         order = db.session.query(Orders).filter_by(order_id=order_id).first()
#         if not order:
#             abort(404, description="Order not found")
#         # Prevent editing after processing
#         if order.status not in ["P", "D"]:
#             abort(400, description="Order cannot be edited.")

#         # =====================================================
#         # 2️⃣ UPDATE ORDER MASTER
#         # =====================================================
#         customer = payload.get("customer_data", {})
#         order_data = payload.get("order_data", [])

#         tag_list = list(
#             filter(
#                 None,
#                 map(
#                     lambda p: (
#                         f"{p.get('product_code')}_{p.get('design_code')}"
#                         if p.get("product_code") and p.get("design_code")
#                         else p.get("product_code") or p.get("design_code")
#                     ),
#                     order_data
#                 )
#             )
#         )

#         order.buyer_id = payload.get("buyer_id", order.buyer_id)
#         order.customer_id = customer.get("customer_id")
#         order.customer_name = customer.get("customer_name")
#         order.customer_email_id = customer.get("customer_email")
#         order.customer_no = customer.get("customer_no")
#         order.tag_lists = tag_list
#         order.total_product_count = len(order_data)
#         order.translation_order_status = "added"
#         order.updated_by = user_id
#         order.modified_date_time = datetime.datetime.now()

#         db.session.flush()

#         # =====================================================
#         # 3️⃣ DELETE OLD CHILD DATA
#         # =====================================================
#         order_item_ids = [
#             i.id for i in db.session.query(OrderItems.id)
#             .filter_by(order_id=order.id).all()
#         ]
#         if order_item_ids:
#             detail_ids = [
#                 d.id for d in db.session.query(OrderItemsDetails.id)
#                 .filter(OrderItemsDetails.order_item_id.in_(order_item_ids))
#                 .all()
#             ]

#             if detail_ids:
#                 db.session.query(OrderItemVariants)\
#                     .filter(OrderItemVariants.order_item_detail_id.in_(detail_ids))\
#                     .delete(synchronize_session=False)

#                 db.session.query(OrderItemVariantGroup)\
#                     .filter(OrderItemVariantGroup.order_item_detail_id.in_(detail_ids))\
#                     .delete(synchronize_session=False)

#             db.session.query(OrderItemsDetails)\
#                 .filter(OrderItemsDetails.order_item_id.in_(order_item_ids))\
#                 .delete(synchronize_session=False)

#             db.session.query(OrderItems)\
#                 .filter(OrderItems.id.in_(order_item_ids))\
#                 .delete(synchronize_session=False)

#         db.session.flush()

#         # =====================================================
#         # 4️⃣ RECREATE ORDER ITEMS (FULL COPY)
#         # =====================================================
#         translation_pending = recreate_order_items(order, payload, user_id)

#         db.session.commit()
#         return order, translation_pending

#     except Exception as e:
#         db.session.rollback()
#         raise e
    
# def recreate_order_items(order, payload, user_id):
#     translation_pending = False
#     for product in payload.get("order_data", []):

#         check_product_exist = db.session.query(Labels).filter_by(
#             product_code=product.get("product_code"),
#             design_code=product.get("design_code"),
#             tag_status="Active",
#             is_artwork_approval=True
#         ).first()

#         if not check_product_exist:
#             raise ValueError(
#                 f"Product {product.get('product_code')} does not exist"
#             )

#         order_item = OrderItems(
#             order_id=order.id,
#             product_code=product.get("product_code"),
#             design_code=product.get("design_code"),
#             product_image=product.get("product_image"),
#             product_type=product.get("product_type"),
#             created_by=user_id
#         )
#         db.session.add(order_item)
#         db.session.flush()

#         for item in product.get("order_items", []):

#             # ✅ VALIDATION 1: Quantity required and > 0
#             if item.get("quantity") is None:
#                 abort(400, description="Quantity is required.")
#             if item.get("quantity") <= 0:
#                 abort(400, description="Quantity must be greater than 0.")

#             # ✅ VALIDATION 2: Dimension product sub value check
#             label = db.session.query(Labels).filter_by(
#                 product_code=product.get("product_code"),
#                 design_code=product.get("design_code")
#             ).first()
#             # if label and label.is_dimension:
#             #     if  (item.get("item_name") is None or item.get("item_name") == ""):
#             #             abort(400, description="Department Size is required.")
#             #     if (item.get("item_sub_value") is None or item.get("item_sub_value") == ""):
#             #         abort(400, description="Size chart value is required.")

#             get_val_translation = db.session.query(
#                 ProductDimensionSubValues
#             ).filter_by(
#                 id=item.get("item_sub_value_id")
#             ).first()

#             order_item_detail = OrderItemsDetails(
#                 order_item_id=order_item.id,
#                 item_id=item.get("item_id"),
#                 item_name=item.get("item_name"),
#                 item_sub_value_id=item.get("item_sub_value_id"),
#                 item_sub_value=item.get("item_sub_value"),
#                 item_code=item.get("item_code"),
#                 item_sub_value_translations=(
#                     get_val_translation.sub_value_translations
#                     if get_val_translation else None
#                 ),
#                 quantity=item.get("quantity"),
#                 created_by=user_id
#             )
#             db.session.add(order_item_detail)
#             db.session.flush()

#             for variant in item.get("variants", []):

#                 # ✅ VALIDATION 3: Number type variant values must be >= 0
#                 if variant.get("data_type") == "Number":
#                     for val_item in variant.get("variant_value", []):
#                         number_value = int(val_item.get("value"))
#                         if number_value < 0:
#                             abort(
#                                 400,
#                                 description=f"Invalid number value for '{variant.get('variant_name')}'"
#                             )

#                 attr = variant.get("attribute_data") or {}

#                 # ================= GROUP VARIANT =================
#                 if variant.get("is_group"):

#                     parent_variant = OrderItemVariants(
#                         order_item_detail_id=order_item_detail.id,
#                         variant_name=variant.get("variant_name"),
#                         variant_code=variant.get("variant_code"),
#                         data_type=variant.get("data_type"),
#                         lookup_data_type=variant.get("lookup_data_type"),
#                         attributes=attr,
#                         variant_value=None,
#                         created_by=user_id
#                     )
#                     db.session.add(parent_variant)
#                     db.session.flush()

#                     header_seen = set()

#                     for row in variant.get("sub_variants", []):

#                         header = next(
#                             (x for x in row
#                              if x.get("variant_code") == "FIBRE_CONTENT_HEADER"),
#                             None
#                         )

#                         if not header or not header.get("values"):
#                             continue

#                         header_value_obj = header["values"][0]
#                         header_key = header_value_obj.get("value_id") or header_value_obj.get("value")

#                         # if header_key in header_seen:
#                         #     abort(
#                         #         400,
#                         #         description=f"Duplicate Fibre Header '{header_value_obj.get('value')}'"
#                         #     )

#                         header_seen.add(header_key)

#                         group = OrderItemVariantGroup(
#                             order_item_detail_id=order_item_detail.id,
#                             parent_variant_id=parent_variant.id,
#                             parent_variant_value_id=header_value_obj.get("value_id"),
#                             header_variant_code=header.get("variant_code"),
#                             header_value=header_value_obj.get("value"),
#                             header_value_id=header_value_obj.get("value_id")
#                         )
#                         db.session.add(group)
#                         db.session.flush()

#                         for sub in row:
#                             if sub.get("variant_code") == "FIBRE_CONTENT_HEADER":
#                                 continue

#                             child_variant = OrderItemVariants(
#                                 order_item_detail_id=order_item_detail.id,
#                                 parent_variant_id=parent_variant.id,
#                                 variant_name=sub.get("variant_name"),
#                                 variant_code=sub.get("variant_code"),
#                                 data_type=sub.get("data_type"),
#                                 lookup_data_type=sub.get("lookup_data_type_name"),
#                                 attributes={
#                                     "group_id": group.id,
#                                     "display_as": sub.get("display_as"),
#                                     "is_required": sub.get("is_required"),
#                                     "is_multi_select": sub.get("is_multi_select"),
#                                     "is_multiple_select": sub.get("is_multiple_select"),
#                                 },
#                                 variant_value=sub.get("values", []),
#                                 created_by=user_id
#                             )
#                             db.session.add(child_variant)

#                 # ================= NORMAL VARIANT =================
#                 else:
#                     variant_values = []
#                     has_new_variant = False

#                     for val in variant.get("variant_value", []):
#                         if not val.get("value_id") and variant.get("variant_name") == "Additional Care Information":
#                             v_value, was_created = get_or_create_variant_value_master(
#                                 variant_id=val.get("variant_id"),
#                                 value=val.get("value"),
#                                 created_by=user_id
#                             )
#                             if was_created:
#                                 has_new_variant = True

#                             variant_values.append({
#                                 "code": v_value.code,
#                                 "value": v_value.value,
#                                 "value_id": v_value.id,
#                                 "variant_id": v_value.variant_id
#                             })
#                         else:
#                             variant_values.append(val)

#                     order_variant = OrderItemVariants(
#                         order_item_detail_id=order_item_detail.id,
#                         variant_name=variant.get("variant_name"),
#                         variant_code=variant.get("variant_code"),
#                         data_type=variant.get("data_type"),
#                         lookup_data_type=variant.get("lookup_data_type"),
#                         attributes=attr,
#                         variant_value=variant_values,
#                         created_by=user_id
#                     )
#                     db.session.add(order_variant)

#                     if has_new_variant:
#                         order.translation_order_status = "pending"
#                         translation_pending = True

#     return translation_pending

@order_api.route("/edit_order/<string:order_id>", methods=["PUT"])
def edit_order_api(order_id):
    payload = request.get_json()

    if not payload:
        return jsonify({
            "success": False,
            "message": "Invalid request body."
        }), 400

    try:
        # OrderData.parse_obj(payload)
        pass
    except Exception as e:
        errors = e.errors() if hasattr(e, "errors") else []
        message = errors[0]["msg"] if errors else "Payload validation failed"
        return jsonify({"success": False, "message": message}), 400

    try:
        order, translation_pending = update_order_details(
            order_id=order_id,
            payload=payload,
            user_id=session.get("id")
        )

        if translation_pending:
            redirect_source = "translation_pending"
            zip_path = None
            message = (
                "Your order has been updated successfully. "
                "Some care instructions are awaiting translation."
            )

        elif payload.get("is_draft") is True:
            redirect_source = "draft"
            zip_path = None
            message = "Your order has been updated successfully."

        else:
            redirect_source = "approved"
            zip_path = create_order_zip(order, payload)

            notify_new_order({
                "order_id": order.order_id,
                "customer_name": order.customer_name,
                "status": "new"
            })

            message = "Your order has been updated successfully and is now being processed."

        return jsonify({
            "success": True,
            "message": message,
            "order_id": order.order_id,
            "zip_path": zip_path,
            "redirect_source": redirect_source
        }), 200

    except HTTPException as e:
        return jsonify({"success": False, "message": e.description}), e.code

    except Exception:
        current_app.logger.exception("Order update failed")
        return jsonify({"success": False, "message": "Something went wrong."}), 500
    
def update_order_details(order_id, payload, user_id=None):
    try:
        # 1️⃣ Fetch order
        order = db.session.query(Orders).filter_by(order_id=order_id).first()
        if not order:
            abort(404, description="Order not found")

        if order.status not in ["P", "D"]:
            abort(400, description="Order cannot be edited.")

        order_data = payload.get("order_data", [])

        # -------------------------------------------------
        # Fetch existing order items
        # -------------------------------------------------
        existing_items = db.session.query(OrderItems)\
            .filter_by(order_id=order.id).all()

        existing_map = {
            f"{i.product_code}_{i.design_code}": i
            for i in existing_items
        }

        translation_pending = False

        # -------------------------------------------------
        # Process ONLY products sent from frontend
        # -------------------------------------------------
        for product in order_data:

            key = f"{product.get('product_code')}_{product.get('design_code')}"
            existing_item = existing_map.get(key)

            if existing_item:
                # ✅ product exists → replace it
                delete_order_item_children(existing_item.id)

                tp = recreate_order_item_details(
                    existing_item,
                    product,
                    user_id
                )
            else:
                # ✅ new product → create
                new_item = OrderItems(
                    order_id=order.id,
                    product_code=product.get("product_code"),
                    design_code=product.get("design_code"),
                    product_image=product.get("product_image"),
                    product_type=product.get("product_type"),
                    created_by=user_id
                )
                db.session.add(new_item)
                db.session.flush()

                tp = recreate_order_item_details(
                    new_item,
                    product,
                    user_id
                )

            if tp:
                translation_pending = True

        if translation_pending:
            order.translation_order_status = "pending"

        # update product count safely
        order.total_product_count = db.session.query(OrderItems)\
            .filter_by(order_id=order.id).count()

        db.session.commit()
        return order, translation_pending

    except Exception as e:
        db.session.rollback()
        raise e
    
def update_existing_order_item(order_item, product, user_id):
    order_item.product_image = product.get("product_image")
    order_item.product_type = product.get("product_type")

    delete_order_item_children(order_item.id)

    return recreate_order_item_details(order_item, product, user_id)

def create_new_order_item(order, product, user_id):
    order_item = OrderItems(
        order_id=order.id,
        product_code=product.get("product_code"),
        design_code=product.get("design_code"),
        product_image=product.get("product_image"),
        product_type=product.get("product_type"),
        created_by=user_id
    )
    db.session.add(order_item)
    db.session.flush()

    return recreate_order_item_details(order_item, product, user_id)

def delete_order_item(order_item):
    delete_order_item_children(order_item.id)
    db.session.delete(order_item)

def delete_order_item_children(order_item_id):

    detail_ids = [
        d.id for d in db.session.query(OrderItemsDetails.id)
        .filter_by(order_item_id=order_item_id)
        .all()
    ]

    if detail_ids:
        db.session.query(OrderItemVariants)\
            .filter(OrderItemVariants.order_item_detail_id.in_(detail_ids))\
            .delete(synchronize_session=False)

        db.session.query(OrderItemVariantGroup)\
            .filter(OrderItemVariantGroup.order_item_detail_id.in_(detail_ids))\
            .delete(synchronize_session=False)

    db.session.query(OrderItemsDetails)\
        .filter_by(order_item_id=order_item_id)\
        .delete(synchronize_session=False)
    
def recreate_order_item_details(order_item, product, user_id):
    translation_pending = False

    for item in product.get("order_items", []):

        if item.get("quantity") is None:
            abort(400, description="Quantity is required.")
        if item.get("quantity") <= 0:
            abort(400, description="Quantity must be greater than 0.")

        detail = OrderItemsDetails(
            order_item_id=order_item.id,
            item_id=item.get("item_id"),
            item_name=item.get("item_name"),
            item_sub_value_id=item.get("item_sub_value_id"),
            item_sub_value=item.get("item_sub_value"),
            item_code=item.get("item_code"),
            quantity=item.get("quantity"),
            created_by=user_id
        )
        db.session.add(detail)
        db.session.flush()

        for variant in item.get("variants", []):

            variant_values = []
            has_new_variant = False

            for val in variant.get("variant_value", []):
                if not val.get("value_id") and variant.get("variant_name") == "Additional Care Information":
                    v_value, created = get_or_create_variant_value_master(
                        variant_id=val.get("variant_id"),
                        value=val.get("value"),
                        created_by=user_id
                    )
                    if created:
                        has_new_variant = True

                    variant_values.append({
                        "code": v_value.code,
                        "value": v_value.value,
                        "value_id": v_value.id,
                        "variant_id": v_value.variant_id
                    })
                else:
                    variant_values.append(val)

            db.session.add(OrderItemVariants(
                order_item_detail_id=detail.id,
                variant_name=variant.get("variant_name"),
                variant_code=variant.get("variant_code"),
                data_type=variant.get("data_type"),
                lookup_data_type=variant.get("lookup_data_type"),
                attributes=variant.get("attribute_data") or {},
                variant_value=variant_values,
                created_by=user_id
            ))

            if has_new_variant:
                translation_pending = True

    return translation_pending
    
def get_or_create_variant_value_master(
    *,
    variant_id: str,
    value: str,
    created_by=None
):
    """
    Returns (value_id, was_created)
    """

    existing = db.session.query(VariantValueMaster).filter_by(
        variant_id=variant_id,
        value=value,
        is_active=True
    ).first()

    if existing:
        if existing.is_translations == False:
            return existing, True
        return existing, False

    # 🔥 CREATE NEW MASTER VALUE
    new_value = VariantValueMaster(
        variant_id=variant_id,
        code=value.lower().replace(" ", "_"),
        value=value.upper(),
        symbol=None,
        is_active=True,
        is_delete=False,
        created_by=created_by
    )

    db.session.add(new_value)
    db.session.flush()   # 🔑 get ID immediately

    new_info = ExtraCareInstruction(
        variant_id=variant_id,
        variant_value_id=new_value.id,
        instruction_text=value.upper(),
        created_by=created_by
    )
    db.session.add(new_info)
    db.session.flush()

    return new_value, True

@order_api.route("/orders/<string:order_id>", methods=["GET"])
def get_order_detail_api(order_id):
    try:
        result = get_order_detail_service(order_id)

        if not result:
            return jsonify({
                "success": False,
                "message": "Order not found"
            }), 404

        return jsonify({
            "success": True,
            "data": result
        }), 200

    except Exception as e:
        current_app.logger.exception("Failed to fetch order detail")
        return jsonify({
            "success": False,
            "message": "Something went wrong."
        }), 500
    
def get_order_detail_service(order_id: str):
    # -----------------------------------
    # 1️⃣ Order
    # -----------------------------------
    order = Orders.query.filter_by(
        order_id=order_id,
        is_delete=False
    ).first()

    if not order:
        return None

    # -----------------------------------
    # 2️⃣ Order Items (Products)
    # -----------------------------------
    items = OrderItems.query.filter_by(
        order_id=order.id,
        is_delete=False
    ).all()

    product_list = []

    for item in items:

        # -----------------------------------
        # 3️⃣ Order Item Details (Line Items)
        # -----------------------------------
        details = OrderItemsDetails.query.filter_by(
            order_item_id=item.id,
            is_delete=False
        ).all()

        item_details_list = []

        for detail in details:

            # -----------------------------------
            # 4️⃣ Variants (Per Line Item)
            # -----------------------------------
            variants = OrderItemVariants.query.filter_by(
                order_item_detail_id=detail.id,
                is_delete=False
            ).all()

            normal_variants = []
            fibre_parent = None
            grouped_children = {}

            for v in variants:

                # Detect Fibre Content parent
                if v.variant_code == "FIBRE_CONTENT":
                    fibre_parent = v
                    continue

                group_id = (v.attributes or {}).get("group_id")

                # Fibre % / Composition (grouped)
                if group_id:
                    grouped_children.setdefault(group_id, []).append(v)

                # Normal variant (UNCHANGED)
                elif not v.parent_variant_id:
                    normal_variants.append({
                        "variant_name": v.variant_name,
                        "variant_code": v.variant_code,
                        "data_type": v.data_type,
                        "lookup_data_type": v.lookup_data_type,
                        "values": [
                            {
                                "id": vv.get("value_id"),
                                "variant_id": vv.get("variant_id"),
                                "code": vv.get("code"),
                                "value": vv.get("value"),
                                "symbol": build_symbol_url(
                                    request,
                                    v.variant_code,
                                    vv.get("symbol")
                                )
                            }
                            for vv in (v.variant_value or [])
                        ]
                    })

            # -----------------------------------
            # 5️⃣ Build Fibre Content Tree
            # -----------------------------------
            if fibre_parent and grouped_children:

                groups = OrderItemVariantGroup.query.filter(
                    OrderItemVariantGroup.order_item_detail_id == detail.id
                ).all()

                fibre_headers = []

                for g in groups:
                    children = grouped_children.get(g.id, [])

                    fibre_headers.append({
                        "variant_name": "Fibre Header",
                        "header_value": g.header_value,
                        "sub_variants": [
                            {
                                "variant_name": c.variant_name,
                                "variant_code": c.variant_code,
                                "data_type": c.data_type,
                                "lookup_data_type": c.lookup_data_type,
                                "values": [
                                    {
                                        "id": vv.get("value_id"),
                                        "variant_id": vv.get("variant_id"),
                                        "code": vv.get("code"),
                                        "value": vv.get("value"),
                                        "symbol": build_symbol_url(
                                            request,
                                            c.variant_code,
                                            vv.get("symbol")
                                        )
                                    }
                                    for vv in (c.variant_value or [])
                                ]
                            }
                            for c in children
                        ]
                    })

                normal_variants.append({
                    "variant_name": fibre_parent.variant_name,
                    "variant_code": fibre_parent.variant_code,
                    "is_group": True,
                    "sub_variants": fibre_headers
                })

            variant_list = normal_variants

            # -----------------------------------
            # 6️⃣ Line Item Response
            # -----------------------------------
            item_details_list.append({
                "item_id": detail.item_id,
                "item_name": detail.item_name,
                "item_code": detail.item_code,
                "item_sub_value_id": detail.item_sub_value_id,
                "item_sub_value": detail.item_sub_value,
                "quantity": detail.quantity,
                "variants": variant_list
            })

        # -----------------------------------
        # 7️⃣ Product Response
        # -----------------------------------
        product_list.append({
            "product_code": item.product_code,
            "design_code": item.design_code,
            "product_image": item.product_image,
            "product_type": item.product_type,
            "order_items": item_details_list
        })

    # -----------------------------------
    # 8️⃣ Final Response
    # -----------------------------------
    return {
        "order_id": order.order_id,
        "buyer": order.buyer.buyer_name,
        "order_status": order.status,
        "translation_order_status": order.translation_order_status,
        "customer_approval_status": order.customer_approval_status,
        "queue_status": order.queue_status,
        "reject_reason": order.reject_reason,
        "total_product_count": order.total_product_count,
        "success_product_count": order.success_product_count,
        "failed_product_count": order.failed_product_count,

        "customer": {
            "customer_id": order.customer_id,
            "customer_name": order.customer_name,
            "customer_email": order.customer_email_id,
            # "invoice_address": order.customer_invoice_address,
            # "delivery_address": order.customer_delivery_address
        },

        "products": product_list
    }

def build_symbol_url(request, variant_code, symbol):
    if not symbol:
        return None

    base_url = request.host_url.rstrip("/")

    relative_path = (
        f"{variant_code.lower()}/"
        f"{symbol}"
    )

    return f"{base_url}/orders/symbols/{relative_path}"

@order_api.route("/orders/symbols/<path:filename>", methods=["GET"])
def order_symbol_api(filename):
    symbol_base_dir = os.path.join(BASE_DIR, "static", "svg")

    return send_from_directory(
        symbol_base_dir,
        filename,
        mimetype="image/svg+xml"
    )

@order_api.route("/send_mail/<string:order_id>", methods=["GET"])
def send_artwork_approval_mail(order_id):

    try:
        # ----------------------------
        # Check Order Exists
        # ----------------------------
        order_data = Orders.query.filter(
            Orders.order_id == order_id
        ).first()

        if not order_data:
            return jsonify({
                "status": False,
                "message": f"Order '{order_id}' not found"
            }), 404
        
        if order_data.status == 'D':
            return jsonify({
                "status": False,
                "message": f"Order not in valid status for approval mail."
            }), 400

        # ----------------------------
        # Generate Approval Token
        # ----------------------------
        approval_token = str(uuid.uuid4())

        Orders.query.filter(
            Orders.order_id == order_id
        ).update({
            'approval_token': approval_token
        })

        db.session.commit()

        # ----------------------------
        # Email Selection Logic
        # ----------------------------
        cc_email = []
        toMailid = 'subalakshmi.vairaj@indsysholdings.com'

        test_email_data = Test_mode.query.filter_by(id=1).first()
        test_email_data = Test_mode.to_dict(test_email_data) if test_email_data else None

        if test_email_data and test_email_data['test_mode'] == 1:
            to_email = test_email_data['to_emailids'].split(',') if test_email_data['to_emailids'] else []
            cc_email = test_email_data['cc_emailids'].split(',') if test_email_data['cc_emailids'] else []
        else:
            to_email = [toMailid]

        # ----------------------------
        # Config Read
        # ----------------------------
        config = configparser.ConfigParser()
        config.read(os.path.join(os.path.dirname(__file__), '..', 'config.ini'))

        app_ip = config.get('app', 'ipAddress', fallback='localhost')
        app_port = config.get('app', 'port', fallback='5000')
        app_url = f"https://{app_ip}:{app_port}"

        approve_link = f"{app_url}/order/approve/{approval_token}"
        reject_link = f"{app_url}/order/reject/{approval_token}"

        subject = f'Artwork Approval Required - {order_id}'

        message = f"""
                        <html>
            <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #333;">

            <p>Hi,</p>

            <p>
            We have attached the <strong>design artwork PDF</strong> for your order.
            Kindly review the attached document carefully and confirm your approval.
            </p>

            <p>
            To ensure timely processing of your order, please provide your approval or
            feedback within <strong>8 hours</strong>.
            </p>

            <div style="margin: 30px 0; padding: 15px; background-color: #f8f9fa; border-radius: 6px;">
            <p style="margin-bottom: 15px;">
                <strong>Please choose one of the following actions:</strong>
            </p>
            
            <a href="{approve_link}" 
                style="display: inline-block; padding: 12px 30px; background-color: #28a745; color: #ffffff; text-decoration: none; border-radius: 4px; font-weight: bold; margin-right: 10px;">
                ✓ Approve 
            </a>
            
            <a href="{reject_link}" 
                style="display: inline-block; padding: 12px 30px; background-color: #dc3545; color: #ffffff; text-decoration: none; border-radius: 4px; font-weight: bold;">
                ✗ Reject
            </a>
            </div>

            <p style="font-size: 14px; color: #555;">
            <strong>Note:</strong> Once the design is approved, it will be moved to production.
            Any delay in approval may impact the delivery timeline.
            </p>

            <p>
            If you have any questions or require clarification, please reply to this email.
            Our team will be happy to assist you.
            </p>

            <p>Thanks & Regards,</p>

            <p>
            <strong>Design Team</strong><br>
            INDSYS Holdings India Private Limited
            </p>

            </body>
            </html>
        """

        # ----------------------------
        # Fetch PDF Attachments
        # ----------------------------
        pdf_files = []

        file_path = None
        for filename in order_data.low_quality_pdf_files or []:
            file_path = os.path.join(cust_approval_dir, filename)
            if os.path.exists(file_path):
                print(f"Found PDF: {file_path}")
                pdf_files.append(file_path)

        # ----------------------------
        # Send Mail
        # ----------------------------
        mail_res = send_mail(
            subject=subject,
            message=message,
            toMailid=to_email,
            ccMailid=cc_email,
            attachmentPath=pdf_files
        )

        if not mail_res:
            return jsonify({
                "status": False,
                "message": "Mail sending failed"
            }), 500

        # ----------------------------
        # Success Response
        # ----------------------------
        return jsonify({
            "status": True,
            "message": "Mail sent successfully",
            "order_id": order_id,
            "sent_to": to_email,
            "cc": cc_email
        }), 200

    except Exception as e:
        print("Mail sending error:", e)

        return jsonify({
            "status": False,
            "message": "Internal server error",
            "error": str(e)
        }), 500
    

def send_mail(subject='', message='', toMailid=None, ccMailid=None, attachmentPath=None):
    try:
        # Use current_app config instead of DBConfig
        db_uri = current_app.config.get('SQLALCHEMY_DATABASE_URI')
        engine_options = current_app.config.get('SQLALCHEMY_ENGINE_OPTIONS', {})
        
        engine = create_engine(db_uri, **engine_options)

        Session = scoped_session(sessionmaker(bind=engine))
        session = Session()

        sender_email = config['mail']['username']

        cc_emails = []
        if toMailid:
            to_emails = toMailid
        else:
            raise ValueError("No recipient email found")

        if ccMailid:
            cc_emails = ccMailid

        session.close()

        all_recipients = to_emails + cc_emails

        msg = MIMEMultipart()
        msg['From'] = sender_email
        msg['To'] = ', '.join(to_emails)
        msg['Subject'] = subject

        if cc_emails:
            msg['Cc'] = ', '.join(cc_emails)

        # ----------------------------
        # UPDATED ATTACHMENT LOGIC
        # ----------------------------
        if attachmentPath:

            # Convert string → list
            if isinstance(attachmentPath, str):
                attachmentPath = [attachmentPath]

            for path in attachmentPath:

                # Case 1 → If folder path
                if os.path.isdir(path):

                    for pdf_file_path in Path(path).rglob('*.pdf'):

                        with open(pdf_file_path, "rb") as attachment:
                            pdfFilename = os.path.basename(pdf_file_path)

                            part = MIMEApplication(
                                attachment.read(),
                                Name=pdfFilename
                            )

                            part['Content-Disposition'] = f'attachment; filename="{pdfFilename}"'
                            msg.attach(part)

                # Case 2 → If direct file path
                elif os.path.isfile(path):

                    with open(path, "rb") as attachment:
                        pdfFilename = os.path.basename(path)

                        part = MIMEApplication(
                            attachment.read(),
                            Name=pdfFilename
                        )

                        part['Content-Disposition'] = f'attachment; filename="{pdfFilename}"'
                        msg.attach(part)

                else:
                    print(f"Attachment path not found: {path}")

        # ----------------------------
        msg.attach(MIMEText(message, 'html'))

        smtp_server = config['mail']['smtp']
        smtp_port = config['mail']['port']

        server = smtplib.SMTP(smtp_server, smtp_port)
        server.starttls()

        email_password = config['mail']['password']
        server.login(sender_email, email_password)

        print('Mail is sending...')
        server.sendmail(sender_email, all_recipients, msg.as_string())
        print('Sent successfully...')
        server.quit()

        return {"status": "success", "msg": "customer approval mail send successfully"}

    except Exception as e:
        error_message = {
            "status": "failed",
            "msg": "Mail sending failed : " + str(e)
        }
        print(error_message)
        return error_message

    
@order_api.route("/update_draft_order_status/<string:order_id>", methods=["PUT"])
def update_draft_order_status_api(order_id):
    try:
        # ----------------------------
        # Check Order Exists
        # ----------------------------
        order_data = Orders.query.filter(
            Orders.order_id == order_id
        ).first()

        if not order_data:
            return jsonify({
                "status": False,
                "message": f"Order '{order_id}' not found"
            }), 404
        if order_data.status != 'D':
            return jsonify({
                "status": False,
                "message": f"Order not in draft status."
            }), 400
        # ----------------------------
        # Update Status
        Orders.query.filter(
            Orders.order_id == order_id
        ).update({
            'status': 'S',
            'modified_date_time': datetime.datetime.now()
        })
        db.session.commit()
        return jsonify({
            "status": True,
            "message": f"Order successfully moved to customer approval pending."
        }), 200
    except Exception as e:
        return jsonify({
            "status": False,
            "message": str(e)
        }), 500
    
@order_api.route("/remove_product/<string:order_id>/<string:product_code>/<string:design_code>", methods=["DELETE"])
def remove_product_api(order_id, product_code, design_code):
    try:
        order = Orders.query.filter_by(order_id=order_id).first()
        if not order:
            return jsonify({
                "success": False,
                "message": "Order not found"
            }), 404

        item = OrderItems.query.filter_by(
            order_id=order.id,
            product_code=product_code,
            design_code=design_code
        ).first()

        if not item:
            return jsonify({
                "success": False,
                "message": "Product not found in order"
            }), 404

        delete_order_item(item)

        # update product count safely
        order.total_product_count = db.session.query(OrderItems)\
            .filter_by(order_id=order.id)\
            .count()

        db.session.commit()

        return jsonify({
            "success": True,
            "message": "Product removed from order successfully."
        }), 200

    except Exception as e:
        db.session.rollback()
        current_app.logger.exception("Failed to remove product from order")
        return jsonify({
            "success": False,
            "message": "Something went wrong."
        }), 500