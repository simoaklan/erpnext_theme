# -*- coding: utf-8 -*-
import frappe, random

# =====================================================
# ������ إرسال رمز التحقق (OTP) عبر البريد الإلكتروني
# =====================================================
@frappe.whitelist(allow_guest=True)
def send_verification_code(email):
    """إرسال رمز تحقق من 6 أرقام إلى البريد"""
    frappe.log_error(f"send_verification_code called for {email}", "OTP DEBUG")

    if not email:
        return {"error": "يرجى إدخال البريد الإلكتروني"}

    try:
        code = str(random.randint(100000, 999999))
        frappe.cache().set_value(f"otp_{email}", code, expires_in_sec=600)

        frappe.sendmail(
            recipients=[email],
            subject="رمز التحقق من متجر كوندال",
            message=f"""
                <p>مرحباً،</p>
                <p>رمز التحقق الخاص بك هو:</p>
                <h2 style='color:#D4AF37'>{code}</h2>
                <p>الرمز صالح لمدة 10 دقائق فقط.</p>
            """
        )
        return {"message": "تم إرسال رمز التحقق إلى بريدك الإلكتروني ✅"}
    except Exception as e:
        frappe.log_error(f"OTP Email Error: {e}", "SEND OTP ERROR")
        return {"error": "تعذر إرسال رمز التحقق، حاول لاحقاً."}


# =====================================================
# ������ التحقق من الرمز قبل إنشاء الحساب
# =====================================================
@frappe.whitelist(allow_guest=True)
def verify_code(email, code):
    """يتحقق من صحة رمز OTP ويصدر session_key مؤقت"""
    stored_code = frappe.cache().get_value(f"otp_{email}")
    if stored_code and stored_code == code:
        session_key = frappe.generate_hash(length=16)
        frappe.cache().set_value(f"session_otp_{session_key}", email, expires_in_sec=600)
        return {"verified": True, "session_key": session_key}
    return {"verified": False}


# =====================================================
# ������ إنشاء Website User + Customer + Address مع الربط التلقائي
# =====================================================
@frappe.whitelist(allow_guest=True)
def create_website_user(full_name=None, email=None, password=None, phone=None, address_text=None, city=None, session_key=None):
    """إنشاء Website User + Customer + Address مع الربط التلقائي"""
    try:
        required_fields = {"full_name": full_name, "email": email, "password": password, "phone": phone}
        missing_fields = [k for k, v in required_fields.items() if not v]
        if missing_fields:
            return {"error": f"الحقول التالية مطلوبة: {', '.join(missing_fields)}"}

        linked_email = frappe.cache().get_value(f"session_otp_{session_key}")
        if not linked_email or linked_email != email:
            return {"error": "رمز التحقق منتهي أو غير صالح."}

        if frappe.db.exists("User", {"email": email}):
            return {"message": "هذا البريد مسجل مسبقاً، يمكنك تسجيل الدخول مباشرة."}

        parts = full_name.strip().split(" ", 1)
        first_name = parts[0]
        last_name = parts[1] if len(parts) > 1 else ""

        user_doc = frappe.get_doc({
            "doctype": "User",
            "email": email,
            "first_name": first_name,
            "last_name": last_name,
            "middle_name": phone,
            "user_type": "Website User",
            "enabled": 1,
            "new_password": password
        })
        user_doc.insert(ignore_permissions=True)

        # ✅ إنشاء العميل
        customer_doc = frappe.get_doc({
            "doctype": "Customer",
            "customer_name": full_name,
            "customer_type": "Individual",
            "email_id": email,
            "mobile_no": phone
        })
        customer_doc.insert(ignore_permissions=True)

        # ✅ إنشاء العنوان فقط إذا كانت بياناته موجودة + ضمان الربط الصحيح
        if address_text:
            address_doc = frappe.get_doc({
                "doctype": "Address",
                "address_title": full_name,
                "address_type": "Billing",
                "address_line1": address_text,
                "city": city or "",
                "phone": phone
            })
            address_doc.insert(ignore_permissions=True)

            # ������ تأكيد وجود الربط مع العميل (Dynamic Link)
            link_exists = frappe.db.exists("Dynamic Link", {"parent": address_doc.name, "link_doctype": "Customer"})
            if not link_exists:
                frappe.get_doc({
                    "doctype": "Dynamic Link",
                    "parent": address_doc.name,
                    "parenttype": "Address",
                    "parentfield": "links",
                    "link_doctype": "Customer",
                    "link_name": customer_doc.name
                }).insert(ignore_permissions=True)

        frappe.db.commit()

        # ✅ تنظيف الكاش
        frappe.clear_cache(user=email)
        frappe.cache().delete_value(f"customer_for_{email}")
        frappe.cache().delete_value(f"otp_{email}")
        frappe.cache().delete_value(f"session_otp_{session_key}")

        return {
            "message": "✅ تم إنشاء الحساب وربط العنوان تلقائياً",
            "user": {
                "full_name": full_name,
                "email": email,
                "phone": phone,
                "address": address_text,
                "city": city
            }
        }

    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(f"Error creating website user: {e}", "CREATE ACCOUNT ERROR")
        frappe.log_error(message=f"TRACEBACK:\n{frappe.get_traceback()}", title="CREATE ACCOUNT ERROR")
        return {"error": f"حدث خطأ أثناء إنشاء الحساب: {str(e)}"}


# =====================================================
# لوحة حسابي (المستخدم + العميل + العناوين + الطلبات)
# =====================================================
@frappe.whitelist()
def get_customer_dashboard():
    user = frappe.session.user
    if user == "Guest":
        frappe.throw("Not logged in", title="Unauthorized")

    try:
        user_doc = frappe.get_doc("User", user)
        dashboard = {
            "user": {
                "full_name": f"{user_doc.first_name or ''} {user_doc.last_name or ''}".strip(),
                "email": user_doc.email,
                "phone": user_doc.middle_name,
            }
        }

        customer = frappe.get_value("Customer", {"email_id": user_doc.email}, ["name", "customer_name", "mobile_no"], as_dict=True)
        if customer:
            dashboard["customer"] = customer

            addresses = frappe.db.sql("""
                SELECT DISTINCT a.name, a.address_title, a.address_line1, a.city, a.phone
                FROM `tabAddress` a
                JOIN `tabDynamic Link` d ON d.parent = a.name
                WHERE d.link_doctype = 'Customer'
                  AND (d.link_name = %s OR a.address_title LIKE %s)
                  AND a.address_line1 IS NOT NULL
                  AND a.address_line1 != ''
            """, (customer.name, f"%{customer.customer_name}%"), as_dict=True)
            dashboard["addresses"] = addresses

            orders = frappe.get_all(
                "Sales Order",
                filters={"customer": customer.name},
                fields=["name", "transaction_date", "grand_total", "status", "currency"],
                order_by="creation desc",
                limit_page_length=10
            )
            dashboard["orders"] = orders
        else:
            dashboard.update({"customer": {}, "addresses": [], "orders": []})

        return dashboard

    except Exception as e:
        frappe.log_error(f"Dashboard Error: {e}", "CUSTOMER DASHBOARD")
        return {"error": str(e)}


# =====================================================
# تحديث بيانات المستخدم (الاسم + الهاتف)
# =====================================================
@frappe.whitelist()
def update_user_profile(full_name=None, phone=None):
    user = frappe.session.user
    if user == "Guest":
        frappe.throw("Not logged in", title="Unauthorized")

    try:
        doc = frappe.get_doc("User", user)
        name_parts = full_name.split(" ", 1) if full_name else [doc.first_name, doc.last_name]
        doc.first_name = name_parts[0]
        doc.last_name = name_parts[1] if len(name_parts) > 1 else ""
        doc.middle_name = phone
        doc.save(ignore_permissions=True)

        frappe.db.sql("""
            UPDATE tabCustomer
            SET mobile_no = %s, customer_name = %s
            WHERE email_id = %s
        """, (phone, full_name, doc.email))
        frappe.db.commit()
        return {"message": "تم تحديث بيانات الحساب بنجاح"}

    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(f"Profile update error: {e}", "UPDATE USER PROFILE")
        frappe.throw("حدث خطأ أثناء تحديث البيانات.")


# =====================================================
# تغيير كلمة المرور
# =====================================================
@frappe.whitelist()
def update_user_password(current_password, new_password):
    user = frappe.session.user
    if user == "Guest":
        frappe.throw("Not logged in", title="Unauthorized")

    try:
        from frappe.utils.password import update_password
        if not frappe.local.login_manager.check_password(user, current_password):
            frappe.throw("كلمة المرور الحالية غير صحيحة")

        update_password(user, new_password)
        frappe.db.commit()
        return {"message": "تم تحديث كلمة المرور بنجاح"}
    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(f"Password update error: {e}", "UPDATE PASSWORD")
        frappe.throw("حدث خطأ أثناء تحديث كلمة المرور.")


# =====================================================
# ������ تحديث عنوان المستخدم
# =====================================================
@frappe.whitelist()
def update_address(name, address_line1=None, city=None, phone=None):
    """تعديل عنوان المستخدم (Address) بدون تكرار الرابط مع العميل"""
    try:
        if not name:
            frappe.throw("رقم العنوان غير معروف")

        address_doc = frappe.get_doc("Address", name)
        if address_line1:
            address_doc.address_line1 = address_line1
        if city:
            address_doc.city = city
        if phone:
            address_doc.phone = phone

        # ������ التحقق إن كان العنوان مربوط فعلاً بالعميل
        link_exists = frappe.db.exists("Dynamic Link", {
            "parent": name,
            "parenttype": "Address",
            "link_doctype": "Customer"
        })

        if not link_exists:
            # نحاول الحصول على العميل بناءً على العنوان
            customer = frappe.db.get_value("Customer", {"customer_name": address_doc.address_title}, "name")
            if not customer:
                customer = frappe.db.get_value("Customer", {"mobile_no": address_doc.phone}, "name")

            if customer:
                address_doc.append("links", {
                    "link_doctype": "Customer",
                    "link_name": customer
                })

        address_doc.save(ignore_permissions=True)
        frappe.db.commit()

        return {"message": "تم تحديث العنوان بنجاح بدون تكرار ✅"}

    except Exception as e:
        frappe.db.rollback()
        frappe.log_error(f"Address update error: {e}", "UPDATE ADDRESS FIXED NO DUPLICATE")
        frappe.throw("حدث خطأ أثناء تحديث العنوان ❌")


# =====================================================
# ������ جلب بيانات العميل لتعبئة صفحة إتمام الطلب
# =====================================================
@frappe.whitelist()
def get_customer_for_logged_in_user():
    """ترجع بيانات العميل الحالي (الاسم، الهاتف، العنوان، المدينة)"""
    user = frappe.session.user
    if user == "Guest":
        frappe.throw("Not logged in", title="Unauthorized")

    try:
        user_doc = frappe.get_doc("User", user)
        customer = frappe.get_value(
            "Customer",
            {"email_id": user_doc.email},
            ["name", "customer_name", "mobile_no"],
            as_dict=True
        )

        if not customer:
            return None

        # ✅ التصحيح: استخدام backticks حول الاسم الكامل "tabDynamic Link"
        address = frappe.db.sql("""
            SELECT a.address_line1, a.city, a.phone
            FROM `tabAddress` a
            JOIN `tabDynamic Link` d ON d.parent = a.name
            WHERE d.link_doctype = 'Customer'
              AND (d.link_name = %(cust)s OR a.address_title LIKE %(cust_like)s)
              AND a.address_line1 IS NOT NULL
              AND a.address_line1 != ''
            ORDER BY a.creation DESC
            LIMIT 1
        """, {"cust": customer.name, "cust_like": f"%{customer.customer_name}%"}, as_dict=True)

        addr = address[0] if address else {}
        return {
            "customer_id": customer.name,
            "customer_name": customer.customer_name,
            "phone": addr.get("phone") or customer.mobile_no or user_doc.middle_name,
            "customer_address": addr.get("address_line1") or "",
            "city": addr.get("city") or "",
        }

    except Exception as e:
        frappe.log_error(f"Get Customer Error: {e}", "GET CUSTOMER FOR LOGGED USER FIXED")
        return None



# =====================================================
# ������ جلب جميع العناوين المرتبطة بالعميل (Billing / Shipping)
# =====================================================
@frappe.whitelist()
def get_addresses_by_customer(customer_name):
    """جلب كل العناوين المرتبطة بأي عميل بالاسم"""
    try:
        # ✅ تم تعديل أسماء الجداول هنا أيضًا
        addresses = frappe.db.sql("""
            SELECT 
                a.name,
                a.address_title,
                a.address_line1,
                a.city,
                a.phone,
                a.address_type
            FROM `tabAddress` a
            JOIN `tabDynamic Link` d ON d.parent = a.name
            WHERE d.link_doctype = 'Customer'
              AND (d.link_name = %(cust)s OR a.address_title LIKE %(cust_like)s)
            ORDER BY a.creation DESC
        """, {"cust": customer_name, "cust_like": f"%{customer_name}%"}, as_dict=True)

        return addresses

    except Exception as e:
        frappe.log_error(f"Get Addresses Error: {e}", "GET ADDRESSES API FIXED")
        return []








# =====================================================
# ������ دمج سلة ومفضلة المستخدم (User Cart & Wishlist)
# =====================================================
import json
import frappe

@frappe.whitelist()
def merge_local_cart(cart_items=None, wishlist_items=None):
    """دمج السلة والمفضلة من localStorage إلى حساب المستخدم"""
    user = frappe.session.user
    if user == "Guest":
        return {"error": "يجب تسجيل الدخول أولاً"}

    try:
        cart_items = json.loads(cart_items or "[]")
        wishlist_items = json.loads(wishlist_items or "[]")

        # ������ حذف السجلات القديمة قبل الإضافة
        frappe.db.delete("User Cart Item", {"user": user})
        frappe.db.delete("User Wishlist Item", {"user": user})

        # ������️ إدخال عناصر السلة
        for item in cart_items:
            item_code = item.get("item_code")
            qty = item.get("qty", 1)
            if not item_code:
                continue
            doc = frappe.new_doc("User Cart Item")
            doc.user = user
            doc.item_code = item_code
            doc.qty = qty
            doc.insert(ignore_permissions=True)

        # ❤️ إدخال عناصر المفضلة
        for item in wishlist_items:
            item_code = item.get("item_code")
            if not item_code:
                continue
            doc = frappe.new_doc("User Wishlist Item")
            doc.user = user
            doc.item_code = item_code
            doc.insert(ignore_permissions=True)

        frappe.db.commit()
        return {"message": "✅ تم حفظ السلة والمفضلة بنجاح"}

    except Exception as e:
        frappe.log_error(f"merge_local_cart error: {e}", "Cart Sync Error")
        return {"error": str(e)}
