from itertools import product

from flask import Blueprint, jsonify, send_from_directory, request
from app.models import db, Labels, Variants, VariantValueMaster, ProductType, Attributes, ProductsAttributes, ProductDimensions, ProductDimensionValues, ProductDimensionSubValues, LookupDataType
from sqlalchemy import asc
import os
products_router = Blueprint("products", __name__)
master_data_router = Blueprint("LookupData", __name__)

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PRODUCT_FOLDER = os.path.join(BASE_DIR, 'static', 'assets', 'img', 'product_images')

# ==============================================================
# 1️⃣ List All Labels
# ==============================================================
@products_router.route("/products/<int:buyer_id>", methods=["GET"])
def list_products(buyer_id):
    product_type_name = request.args.get("type")

    query = db.session.query(Labels).filter(
        Labels.buyer_id == buyer_id,
        Labels.tag_status == "Active", Labels.is_artwork_approval == True
    )

    # if product_type_name:
    #     type_obj = db.session.query(ProductType).filter_by(name=product_type_name).first()
    #     if type_obj:
    #         query = query.filter(Labels.product_type_id == type_obj.id)

    products = query.all()
    result = []

    for p in products:
        result.append({
            "id": p.id,
            "design_code": p.design_code,
            "product_code": p.product_code,
            "product_image": build_product_image_url(request, p.product_image),
            "variant_ids": p.variant_data or [],
        })

    if len(result) == 0:
        return jsonify({
            "status": False,
            "message": "No products found."
        }), 400
    return jsonify({
        "status": True,
        "count": len(result),
        "data": result
    })

@products_router.route("/products/images/<path:filename>", methods=["GET"])
def product_image_api(filename):
    return send_from_directory(
        PRODUCT_FOLDER,
        filename
    )


def build_product_image_url(request, image_name):
    if not image_name:
        return None
    base_url = request.host_url.rstrip("/")
    return f"{base_url}/products/images/{image_name}"

@products_router.route("/products/<string:product_code>", methods=["GET"])
def get_product_details(product_code):
    data = get_product_details_service(product_code)
    if data is None:
        return jsonify({
            "status": False,
            "message": f"Product '{product_code}' not found"
        }), 404

    return jsonify({
        "status": True,
        **data
    })

def get_product_details_service(product_code):

    # 1️⃣ Fetch product
    product = db.session.query(Labels).filter_by(
        product_code=product_code,
        tag_status="Active",
        is_artwork_approval=True
    ).first()

    if not product:
        return jsonify({"status": False, "message": f"Product '{product_code}' not found"}), 404

    variant_ids = product.variant_data or []
    variant_details = []

    # 2️⃣ Loop through product variants
    for vid in variant_ids:
        variant = db.session.query(Variants).filter_by(id=vid, is_active=True, is_delete=False).first()
        if not variant:
            continue

        # 🚫 Skip child variants (they will be handled under their parent group)
        if variant.parent_id:
            continue

        # ===============================================================
        # 🧩 CASE 1: GROUP VARIANT (like Fibre Content)
        # ===============================================================
        if variant.is_group:
            sub_variants = []

            # Get all child variants (where parent_id = current variant.id)
            children = db.session.query(Variants).filter_by(
                parent_id=variant.id,
                is_active=True,
                is_delete=False
            ).all()

            for child in children:
                # --- Fetch attributes ---
                attributes = db.session.query(ProductsAttributes).filter_by(
                    variant_id=child.id,
                    is_active=True,
                    is_delete=False
                ).first()

                # --- Fetch lookup type name if applicable ---
                lookup_name = None
                if child.lookup_data_type_id:
                    lookup = db.session.query(LookupDataType).filter_by(id=child.lookup_data_type_id).first()
                    lookup_name = lookup.lookup_data_type_name if lookup else None

                # --- Fetch variant values ---
                values = db.session.query(VariantValueMaster).filter_by(
                    variant_id=child.id,
                    is_active=True,
                    is_delete=False
                ).all()

                value_list = []
                for v in values:
                    value_list.append({
                        "value_id": v.id,
                        "value": v.value,
                        "code": v.code,
                        "symbol": v.symbol,
                    })

                sub_variant_obj = {
                    "variant_id": child.id,
                    "variant_name": child.name,
                    "variant_code": child.code,
                    "data_type": child.data_type_code,
                    "data_type_id": child.data_type.id if child.data_type else None,
                    "data_type_name": child.data_type.name if child.data_type else None,
                    "is_translations": child.is_translations,
                    "is_symbol": child.is_symbol,
                    "parent_id": child.parent_id,
                    "created_at": str(child.created_at) if getattr(child, "created_at", None) else None,
                    "updated_at": str(child.updated_at) if getattr(child, "updated_at", None) else None,
                    # "values": value_list,
                    "is_group": child.is_group or False,
                }

                # Include lookup info if present
                if child.lookup_data_type_id:
                    sub_variant_obj["lookup_data_type_id"] = child.lookup_data_type_id
                    sub_variant_obj["lookup_data_type_name"] = lookup_name

                # Include attributes if available
                if attributes:
                    sub_variant_obj.update({
                        "is_multi_select": attributes.is_multi_select,
                        "is_multiple_select": attributes.is_multiple_select,
                        "is_required": attributes.is_required,
                        "display_as": attributes.display_as
                    })
                else:
                    # Default flags if no attributes
                    sub_variant_obj.update({
                        "is_multi_select": False,
                        "is_multiple_select": False,
                        "is_required": False,
                        "display_as": None
                    })

                sub_variants.append(sub_variant_obj)

            # --- Group Variant Object ---
            group_variant_obj = {
                "variant_id": variant.id,
                "variant_name": variant.name,
                "variant_code": variant.code,
                "data_type": variant.data_type_code,
                "data_type_id": variant.data_type.id if variant.data_type else None,
                "data_type_name": variant.data_type.name if variant.data_type else None,
                "is_translations": variant.is_translations,
                "parent_id": variant.parent_id,
                "is_group": variant.is_group,
                "is_symbol": variant.is_symbol,
                # "values": [],  # parent group doesn't have values
                "sub_variants": sub_variants,
                "created_at": str(variant.created_at) if getattr(variant, "created_at", None) else None,
                "updated_at": str(variant.updated_at) if getattr(variant, "updated_at", None) else None
            }

            variant_details.append(group_variant_obj)
            continue  # skip normal flow for group variant

        # ===============================================================
        # 🧩 CASE 2: NORMAL VARIANT
        # ===============================================================
        values = db.session.query(VariantValueMaster).filter_by(
            variant_id=vid, is_active=True, is_delete=False
        ).all()

        value_list = []
        for v in values:
            value_list.append({
                "value_id": v.id,
                "value": v.value,
                "code": v.code,
                "symbol": v.symbol,
            })

        attributes = db.session.query(ProductsAttributes).filter_by(
            variant_id=variant.id,
            is_active=True,
            is_delete=False
        ).first()

        variant_obj = {
            "variant_id": variant.id,
            "variant_name": variant.name,
            "variant_code": variant.code,
            "data_type": variant.data_type_code,
            "data_type_id": variant.data_type.id if variant.data_type else None,
            "data_type_name": variant.data_type.name if variant.data_type else None,
            "lookup_data_type_id": variant.lookup_data_type_id,
            "lookup_data_type_name": variant.lookup_data_type.lookup_data_type_name if variant.lookup_data_type else None,
            "is_translations": variant.is_translations,
            "is_symbol": variant.is_symbol,
            "parent_id": variant.parent_id,
            "created_at": str(variant.created_at) if getattr(variant, "created_at", None) else None,
            "updated_at": str(variant.updated_at) if getattr(variant, "updated_at", None) else None,
            # "values": value_list,
            "is_group": False
        }

        if attributes:
            variant_obj.update({
                "is_multi_select": attributes.is_multi_select,
                "is_multiple_select": attributes.is_multiple_select,
                "is_required": attributes.is_required,
                "display_as": attributes.display_as
            })
        else:
            variant_obj.update({
                "is_multi_select": False,
                "is_multiple_select": False,
                "is_required": False,
                "display_as": None
            })

        variant_details.append(variant_obj)

    # 3️⃣ Final response
    return ({
        "id": product.id,
        "design_code": product.design_code,
        "product_code": product.product_code,
        "product_image": product.product_image,
        # "product_type_name": product.product_type.name if product.product_type else None,
        "variants": variant_details
    })

@products_router.route("/products_dimension/<string:product_code>", methods=["GET"])
def get_product_dimension_details(product_code):
    # 1️⃣ Get Product
    product = db.session.query(Labels).filter_by(
        product_code=product_code,
        # is_active=True,
        # is_delete=False
    ).first()

    if not product:
        return jsonify({
            "status": False,
            "message": f"Product '{product_code}' not found"
        }), 404

    # 🚫 Product has no dimension
    if not product.is_dimension:
        return jsonify({
            "status": False,
            "product_code": product.product_code,
            "message": "Product doesn't have dimension"
        })

    # 2️⃣ Get Dimension
    dimension = db.session.query(ProductDimensions).filter_by(
        product_id=product.id,
        is_active=True,
        is_delete=False
    ).first()

    if not dimension:
        return jsonify({
            "status": False,
            "product_code": product.product_code,
            "message": "Product doesn't have dimension"
        })

    # 3️⃣ Get Dimension Values (ONLY values)
    values = db.session.query(ProductDimensionValues).filter_by(
        product_dimension_id=dimension.id,
        is_active=True,
        is_delete=False
    ).order_by(asc(ProductDimensionValues.value)).all()

    dimension_values = [{"id": val.id, "value": val.value} for val in values]

    # 4️⃣ Final Response
    return jsonify({
        "status": True,
        "product_code": product.product_code,
        "data": {
            "parent_label": dimension.parent_label_name,
            "sub_label": dimension.sub_label_name,
            "values": dimension_values
        }
    })

@products_router.route("/products_dimension/<int:product_dimension_value_id>", methods=["GET"])
def get_product_dimension_full_details(product_dimension_value_id):
    # 1️⃣ Get Dimension Value
    dimension_value = db.session.query(ProductDimensionValues).filter_by(
        id=product_dimension_value_id,
        is_active=True,
        is_delete=False
    ).first()

    if not dimension_value:
        return jsonify({
            "status": False,
            "message": f"Product Dimension Value ID '{product_dimension_value_id}' not found"
        }), 404

    # 2️⃣ Get Sub Values
    sub_values = db.session.query(ProductDimensionSubValues).filter_by(
        product_dimension_value_id=dimension_value.id,
        is_active=True,
        is_delete=False
    ).order_by(asc(ProductDimensionSubValues.sub_value)).all()

    sub_value_list = [
        {
            "id": sv.id,
            "sub_value": sv.sub_value,
            "sub_value_code": sv.sub_value_code
        }
        for sv in sub_values
    ]

    # 3️⃣ Final Response
    return jsonify({
        "status": True,
        "data": {
            "id": dimension_value.id,
            "value": dimension_value.value,
            "sub_values": sub_value_list
        }
    })

# @master_data_router.route("/get_master_data_value/<int:variant_id>", methods=["GET"])
# def master_data_lookup(variant_id):
#     values = (
#         db.session.query(
#             VariantValueMaster.id.label("value_id"),
#             VariantValueMaster.variant_id,
#             VariantValueMaster.value
#         )
#         .join(Variants)
#         .filter(
#             VariantValueMaster.variant_id == variant_id,
#             VariantValueMaster.is_active.is_(True),
#             VariantValueMaster.is_delete.is_(False),
#             VariantValueMaster.is_translations.is_(True),
#             Variants.is_active.is_(True),
#             Variants.is_delete.is_(False)
#         )
#         .order_by(VariantValueMaster.value.asc())
#         .all()
#     )

#     if not values:
#         return jsonify({
#             "status": False,
#             "message": f"No translation values found for Variant ID '{variant_id}'."
#         }), 400

#     return jsonify({
#         "status": True,
#         "data": [dict(row._mapping) for row in values]
#     })

@master_data_router.route("/get_master_data_value/<int:variant_id>", methods=["GET"])
def master_data_lookup(variant_id):

    # 1️⃣ Fetch variant
    variant = Variants.query.filter(
        Variants.id == variant_id,
        Variants.is_active.is_(True),
        Variants.is_delete.is_(False)
    ).first()

    if not variant:
        return jsonify({"status": False, "message": "Variant not found"}), 400

    # 2️⃣ Base query
    query = db.session.query(
        VariantValueMaster.id.label("value_id"),
        VariantValueMaster.value,
        VariantValueMaster.variant_id,
    ).filter(
        VariantValueMaster.variant_id == variant_id,
        VariantValueMaster.is_active.is_(True),
        VariantValueMaster.is_delete.is_(False)
    )

    # 3️⃣ If translation required → return only translated values
    if variant.is_translations:
        query = query.filter(VariantValueMaster.is_translations.is_(True))

    values = query.order_by(VariantValueMaster.value.asc()).all()

    if not values:
        return jsonify({
            "status": False,
            "message": "No values found"
        }), 404

    return jsonify({
        "status": True,
        "translation_required": variant.is_translations,
        "data": [dict(row._mapping) for row in values]
    })

