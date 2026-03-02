from sqlalchemy import and_
from app.models import db ,Labels, Label_Variants, ProductsAttributes
from flask import Blueprint, request, jsonify

product_api = Blueprint('product_api', __name__)

@product_api.route("/product/variant/attributes", methods=["POST"])
def create_variant_attributes():
    payload = request.get_json()
    response, status = create_product_variant_attributes(db, payload)
    return jsonify(response), status

def create_product_variant_attributes(db, payload, user_id=None):
    """
    payload = {
        "product_id": 1,
        "variants": [
            {
                "variant_id": 1,
                "is_required": true,
                "is_multi_select": true,
                "is_multiple_select": true,
                "display_as": "image"
            }
        ]
    }
    """

    product_id = payload.get("product_id")
    variants = payload.get("variants", [])

    if not product_id:
        return {"success": False, "message": "product_id is required"}, 400

    if not variants:
        return {"success": False, "message": "variants list cannot be empty"}, 400

    created = []
    updated = []

    for variant in variants:
        variant_id = variant.get("variant_id")

        if not variant_id:
            continue

        # 🔍 Check existing record
        existing = (
            db.session.query(ProductsAttributes)
            .filter(
                and_(
                    ProductsAttributes.product_id == product_id,
                    ProductsAttributes.variant_id == variant_id
                )
            )
            .first()
        )

        if existing:
            # 🔁 UPDATE
            existing.is_required = variant.get("is_required", False)
            existing.is_multi_select = variant.get("is_multi_select", False)
            existing.is_multiple_select = variant.get("is_multiple_select", False)
            existing.display_as = variant.get("display_as")

            updated.append(variant_id)
        else:
            # ➕ CREATE
            record = ProductsAttributes(
                product_id=product_id,
                variant_id=variant_id,
                is_required=variant.get("is_required", False),
                is_multi_select=variant.get("is_multi_select", False),
                is_multiple_select=variant.get("is_multiple_select", False),
                display_as=variant.get("display_as")
            )
            db.session.add(record)
            created.append(variant_id)

    db.session.commit()

    return {
        "success": True,
        "product_id": product_id,
        "created_variants": created,
        "updated_variants": updated,
        "total_processed": len(created) + len(updated)
    }, 200