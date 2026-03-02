
from flask import Blueprint, render_template, request, session, redirect, url_for, flash, jsonify
from models import db, Variant, Label_Variants
from app.utils.auth_utils import login_required, user_access_required
from datetime import datetime
from werkzeug.utils import secure_filename
import os
from math import ceil   
from sqlalchemy import desc

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), "..",".."))

variant_route = Blueprint("variant", __name__, template_folder="../templates")


# 🟢 Render Add Variant Page
@variant_route.route("/AddVariant", methods=["GET"])
@login_required
@user_access_required("add_variant")
def add_variant_page(current_user):
    get_label_variants = db.session.query(Label_Variants).all()
    return render_template("add_variant.html", active_page="add_variant", label_variants=get_label_variants, user=current_user)

# 🟢 Handle Add Variant Form POST
@variant_route.route("/SaveVariant", methods=["POST"])
@login_required
def add_variant():
    # get dropdown values
    label_variants_id = request.form.get("label_variants_id")
    label_variant_type = request.form.get("variant_name")
    code = request.form.get("code")
    translation_info = str(request.form.get("translation_info"))

    # handle translations
    languages = request.form.getlist("language[]")
    lang_files = request.files.getlist("lang_file[]")

    check_variant = db.session.query(Variant).filter(Variant.code_type == f'{label_variant_type} ({code})', Variant.translation_info == translation_info, Variant.is_delete == False).first()
    if check_variant is not None:
        flash("Variant already exists.", "success")
        return redirect("/AddVariant")
    
    # make folder safe (replace spaces)
    folder_safe_name = label_variant_type.replace(" ", "_").lower()
    VARIANT_FOLDER = os.path.join(BASE_DIR, 'static', 'svg', folder_safe_name, code.lower())
    
    os.makedirs(VARIANT_FOLDER, exist_ok=True)

    translations = {}

    for i, lang in enumerate(languages):
        if lang.strip():
            file_obj = lang_files[i]
            if file_obj and file_obj.filename:
                filename = secure_filename(file_obj.filename)
                print(filename, '4 - File name')
                path = os.path.join(VARIANT_FOLDER, filename)
                file_obj.save(path)
            translations[lang.strip().upper()] = {
                "symbol": filename
            }

    variant = Variant(
        label_variants_id=label_variants_id,
        variant_code=code,
        code_type=f'{label_variant_type} ({code})',
        translation_info=translation_info,
        translations=translations,
        is_active=True,
        created_by=session.get('id'),
        updated_by=session.get('id'),
        created_at=datetime.now(),
        updated_at=datetime.now()
    )

    db.session.add(variant)
    db.session.commit()
    flash("✅ Variant added successfully!", "success")
    return redirect(url_for("variant.variant_list"))


# 🟢 List Variants
@variant_route.route("/VariantList", methods=["GET"])
@login_required
@user_access_required("variant_list")
def variant_list(current_user):
    page = request.args.get('page', 1, type=int)
    per_page = 10
    offset = (page - 1) * per_page
    variants = Variant.query.options(db.joinedload(Variant.label_variant)).filter_by(is_delete=False)
    total_records = variants.count()
    data = variants.order_by(desc(Variant.updated_at)).limit(per_page).offset(offset).all()
    return render_template(
        "variant_list.html", 
        variants=data, 
        total_pages=ceil(total_records / per_page),
        page=page,
        per_page=per_page,
        active_page="variant_list",
        user=current_user
    )

@variant_route.route("/EditVariant/<int:id>", methods=["GET", "POST"])
@login_required
@user_access_required("edit_variant")
def edit_variant(id, current_user):
    variant = Variant.query.get_or_404(id)

    # Dropdown values
    label_variants = Label_Variants.query.all()

    if request.method == "POST":
        # ✅ Update base fields
        variant.label_variants_id = request.form.get("label_variants_id")
        variant.translation_info = request.form.get("translation_info")

        label_variant_type = variant.label_variant.variants  
        code = request.form.get("code")                 
        variant.code_type = f'{label_variant_type} ({code})'

        # ✅ Handle translations
        languages = request.form.getlist("language[]")
        files = request.files.getlist("lang_file[]")

        # Old translation JSON
        old_translations = variant.translations or {}
        new_translations = {}

        # ✅ Build folder path (same as add)
        folder_safe_name = label_variant_type.replace(" ", "_").lower()
        VARIANT_FOLDER = os.path.join(
            BASE_DIR, 
            "static", "svg", 
            folder_safe_name, 
            variant.variant_code.lower()
        )
        os.makedirs(VARIANT_FOLDER, exist_ok=True)

        # ✅ Process each language row
        for idx, lang in enumerate(languages):
            lang = lang.strip().upper()
            if not lang:
                continue

            file = files[idx]
            old_symbol = old_translations.get(lang, {}).get("symbol")

            # If new file uploaded → replace
            if file and file.filename:
                filename = secure_filename(file.filename)
                file.save(os.path.join(VARIANT_FOLDER, filename))
                new_translations[lang] = {"symbol": filename}

            # Keep old file if no new upload
            elif old_symbol:
                new_translations[lang] = {"symbol": old_symbol}

        # Save into DB
        variant.translations = new_translations
        variant.updated_at = datetime.now()
        variant.updated_by = session.get("id")

        db.session.commit()
        flash("✅ Variant updated successfully!", "success")
        return redirect(url_for("variant.variant_list"))

    return render_template(
        "edit_variant.html",
        variant=variant,
        labels=label_variants,
        active_page="variant_list",
        user=current_user
    )