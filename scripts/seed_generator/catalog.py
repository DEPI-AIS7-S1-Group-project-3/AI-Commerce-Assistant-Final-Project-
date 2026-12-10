"""Static catalog data: categories, brands, sellers, customers, products.

All data is synthetic. Brand names are real (nominative use), but model codes
("D140", "L5" ...) and prices are invented/approximate.
"""

from typing import Any

CAT_SLUG = {"mobile": "mobiles", "laptop": "laptops", "audio": "audio"}

# brands exactly as in the team's data/raw/brands.json (slug, name, name_ar)
BRANDS = [
    ("samsung", "Samsung", "سامسونج"),
    ("apple", "Apple", "أبل"),
    ("xiaomi", "Xiaomi", "شاومي"),
    ("oppo", "Oppo", "أوبو"),
    ("realme", "Realme", "ريلمي"),
    ("lenovo", "Lenovo", "لينوفو"),
    ("hp", "HP", "إتش بي"),
    ("dell", "Dell", "ديل"),
    ("asus", "Asus", "أسوس"),
    ("anker", "Anker", "أنكر"),
    ("jbl", "JBL", "جي بي إل"),
    ("baseus", "Baseus", "بيسوس"),
]
BRAND_SLUG = {b[1]: b[0] for b in BRANDS}
BRAND_AR = {b[1]: b[2] for b in BRANDS}
FAST_GOVERNORATES = {"القاهرة", "الجيزة", "الإسكندرية"}  # delivery +2 days, others +4


def seller_email(n):
    return f"seller{n}@example.com"


# ───────────────────────── products ─────────────────────────
# mobile: (brand, model, ram, storage, screen, battery, camera, os, network, price, old, color, warranty, seller, stock, active)
MOBILES = [
    (
        "Samsung",
        "D140",
        4,
        128,
        6.6,
        5000,
        50,
        "android",
        "4g",
        6499,
        6999,
        "أسود",
        12,
        1,
        34,
        True,
    ),
    (
        "Samsung",
        "D350",
        8,
        256,
        6.6,
        5000,
        50,
        "android",
        "5g",
        14999,
        None,
        "أزرق",
        12,
        1,
        21,
        True,
    ),
    (
        "Samsung",
        "D250 Ultra",
        12,
        256,
        6.2,
        4000,
        50,
        "android",
        "5g",
        38999,
        41999,
        "رمادي",
        24,
        1,
        9,
        True,
    ),
    ("Apple", "D12", 4, 128, 6.1, 3200, 12, "ios", "5g", 33999, None, "أبيض", 12, 2, 12, True),
    (
        "Apple",
        "D15 Pro",
        8,
        256,
        6.1,
        3600,
        48,
        "ios",
        "5g",
        62999,
        None,
        "تيتانيوم",
        12,
        2,
        5,
        True,
    ),
    (
        "Xiaomi",
        "D13",
        6,
        128,
        6.67,
        5000,
        108,
        "android",
        "4g",
        7999,
        None,
        "أسود",
        12,
        1,
        40,
        True,
    ),
    (
        "Xiaomi",
        "D14 Plus",
        8,
        256,
        6.67,
        5110,
        200,
        "android",
        "5g",
        12499,
        13499,
        "أخضر",
        12,
        1,
        28,
        True,
    ),
    (
        "Xiaomi",
        "P7 Pro",
        12,
        512,
        6.73,
        5500,
        50,
        "android",
        "5g",
        24999,
        None,
        "أسود",
        12,
        4,
        7,
        True,
    ),
    ("Oppo", "R8", 8, 256, 6.4, 4500, 50, "android", "5g", 15499, None, "ذهبي", 12, 1, 15, True),
    ("Oppo", "A60", 6, 128, 6.67, 5000, 50, "android", "4g", 6999, None, "بنفسجي", 12, 2, 30, True),
    ("Realme", "C5", 4, 64, 6.6, 5000, 13, "android", "4g", 3999, None, "أزرق", 12, 2, 0, True),
    ("Realme", "N6", 8, 256, 6.78, 5000, 50, "android", "4g", 6799, None, "أسود", 12, 4, 22, True),
    ("Realme", "P9", 8, 128, 6.67, 5000, 50, "android", "5g", 8999, 9499, "أخضر", 12, 2, 17, True),
    ("Samsung", "D50", 4, 64, 6.7, 5000, 50, "android", "4g", 3799, None, "أسود", 12, 4, 3, False),
    ("Xiaomi", "R13", 3, 32, 6.5, 5000, 8, "android", "4g", 3299, None, "رمادي", 12, 4, 11, True),
]

# laptop: (brand, model, cpu, ram, storage, storage_type, gpu, screen, weight, battery_h, os, price, old, warranty, seller, stock, active)
LAPTOPS = [
    (
        "Lenovo",
        "L3",
        "Core i3 الجيل 12",
        8,
        256,
        "ssd",
        "مدمج",
        15.6,
        1.7,
        7,
        "windows",
        17999,
        19499,
        24,
        1,
        14,
        True,
    ),
    (
        "Lenovo",
        "L5",
        "Core i5 الجيل 13",
        16,
        512,
        "ssd",
        "مدمج",
        15.6,
        1.6,
        8,
        "windows",
        27499,
        None,
        24,
        1,
        18,
        True,
    ),
    (
        "Lenovo",
        "L5R",
        "Ryzen 5",
        8,
        512,
        "ssd",
        "مدمج",
        14.0,
        1.4,
        9,
        "windows",
        23999,
        25499,
        24,
        1,
        10,
        True,
    ),
    (
        "HP",
        "H3",
        "Core i3 الجيل 12",
        8,
        256,
        "ssd",
        "مدمج",
        15.6,
        1.75,
        6,
        "none",
        15999,
        None,
        12,
        3,
        25,
        True,
    ),
    (
        "HP",
        "H5",
        "Core i5 الجيل 13",
        16,
        512,
        "ssd",
        "مدمج",
        15.6,
        1.7,
        8,
        "windows",
        28999,
        None,
        24,
        3,
        12,
        True,
    ),
    (
        "HP",
        "H7R",
        "Ryzen 7",
        16,
        1024,
        "ssd",
        "مدمج",
        15.6,
        1.8,
        9,
        "windows",
        36999,
        None,
        24,
        3,
        8,
        True,
    ),
    (
        "HP",
        "HG5",
        "Core i5 الجيل 13",
        16,
        512,
        "ssd",
        "كارت شاشة مستقل 4 جيجا",
        16.1,
        2.3,
        5,
        "windows",
        38499,
        41000,
        24,
        3,
        2,
        True,
    ),
    (
        "Dell",
        "DL3",
        "Core i3 الجيل 12",
        8,
        256,
        "ssd",
        "مدمج",
        15.6,
        1.8,
        6,
        "windows",
        16999,
        None,
        12,
        3,
        4,
        False,
    ),
    (
        "Dell",
        "DL5",
        "Core i5 الجيل 13",
        16,
        512,
        "ssd",
        "مدمج",
        14.0,
        1.5,
        9,
        "windows",
        29999,
        None,
        24,
        1,
        16,
        True,
    ),
    (
        "Dell",
        "DL7",
        "Core i7 الجيل 13",
        16,
        1024,
        "ssd",
        "مدمج",
        15.6,
        1.7,
        10,
        "windows",
        44999,
        None,
        24,
        1,
        6,
        True,
    ),
    (
        "Dell",
        "DX9",
        "Core i7 الجيل 13",
        32,
        1024,
        "ssd",
        "كارت شاشة مستقل 8 جيجا",
        16.0,
        2.0,
        12,
        "windows",
        78999,
        None,
        24,
        3,
        3,
        True,
    ),
    (
        "Asus",
        "A3",
        "Core i3 الجيل 12",
        8,
        256,
        "ssd",
        "مدمج",
        15.6,
        1.6,
        7,
        "none",
        14999,
        None,
        12,
        1,
        20,
        True,
    ),
    (
        "Asus",
        "A5R",
        "Ryzen 5",
        16,
        512,
        "ssd",
        "مدمج",
        15.6,
        1.7,
        8,
        "windows",
        25999,
        27999,
        24,
        3,
        13,
        True,
    ),
    (
        "Asus",
        "AG7",
        "Ryzen 7",
        16,
        1024,
        "ssd",
        "كارت شاشة مستقل 6 جيجا",
        15.6,
        2.2,
        6,
        "windows",
        52999,
        None,
        24,
        3,
        5,
        True,
    ),
    (
        "Asus",
        "AU7",
        "Core i7 الجيل 13",
        16,
        512,
        "ssd",
        "مدمج",
        14.0,
        1.1,
        14,
        "windows",
        46999,
        None,
        24,
        1,
        7,
        True,
    ),
]

# audio: (brand, model, type, wireless, battery_h, nc, connector, name_suffix, price, old, warranty, seller, stock, active, returnable)
AUDIO = [
    ("JBL", "E5", "earbuds", True, 24, False, "bluetooth", "", 1899, 2199, 12, 4, 40, True, False),
    (
        "JBL",
        "E7",
        "earbuds",
        True,
        30,
        True,
        "bluetooth",
        "عزل ضوضاء",
        3499,
        None,
        12,
        4,
        18,
        True,
        False,
    ),
    (
        "JBL",
        "H4",
        "headphones",
        True,
        35,
        False,
        "bluetooth",
        "",
        2299,
        None,
        12,
        4,
        26,
        True,
        True,
    ),
    ("JBL", "S2", "speaker", True, 12, False, "bluetooth", "", 2999, None, 12, 3, 19, True, True),
    ("JBL", "S9", "speaker", True, 20, False, "bluetooth", "", 6499, 7200, 12, 3, 6, True, True),
    (
        "Baseus",
        "B9",
        "earbuds",
        True,
        10,
        True,
        "bluetooth",
        "عزل ضوضاء",
        2499,
        None,
        12,
        2,
        9,
        True,
        False,
    ),
    (
        "Baseus",
        "H9",
        "headphones",
        True,
        40,
        True,
        "bluetooth",
        "عزل ضوضاء",
        3299,
        None,
        12,
        2,
        5,
        True,
        True,
    ),
    (
        "Baseus",
        "W3",
        "headphones",
        False,
        None,
        False,
        "3.5mm",
        "سلكية",
        649,
        None,
        12,
        4,
        7,
        False,
        True,
    ),
    (
        "Anker",
        "S3",
        "earbuds",
        True,
        9,
        True,
        "bluetooth",
        "عزل ضوضاء",
        2199,
        None,
        18,
        4,
        33,
        True,
        False,
    ),
    ("Anker", "S1", "earbuds", True, 6, False, "bluetooth", "", 899, None, 18, 4, 0, True, False),
    (
        "Anker",
        "C20",
        "charger",
        False,
        None,
        False,
        "usb_c",
        "شاحن حائط 20 وات",
        450,
        None,
        18,
        1,
        80,
        True,
        True,
    ),
    (
        "Anker",
        "C65",
        "charger",
        False,
        None,
        False,
        "usb_c",
        "شاحن 65 وات GaN",
        1250,
        None,
        18,
        1,
        35,
        True,
        True,
    ),
    (
        "Anker",
        "P10",
        "power_bank",
        False,
        None,
        False,
        "usb_c",
        "باور بانك 10000 مللي أمبير",
        1150,
        None,
        18,
        2,
        48,
        True,
        True,
    ),
    (
        "Anker",
        "P20",
        "power_bank",
        False,
        None,
        False,
        "usb_c",
        "باور بانك 20000 مللي أمبير",
        1990,
        2290,
        18,
        3,
        27,
        True,
        True,
    ),
    (
        "Anker",
        "U1",
        "cable",
        False,
        None,
        False,
        "usb_c",
        "كابل USB-C طول 1.8 متر",
        280,
        None,
        6,
        4,
        120,
        True,
        True,
    ),
]

# product-quality model used by the review generator (by 1-based product id within the catalog order below)
# mean rating, optional complaint theme
QUALITY: dict[int, dict[str, Any]] = {}  # filled by build_products()


def storage_text(gb):
    return (
        "1 تيرابايت"
        if gb == 1024
        else (f"{gb // 1024} تيرابايت" if gb % 1024 == 0 and gb > 1024 else f"{gb} جيجا")
    )


# ───────── English titles (products.title_en) ─────────
def storage_en(gb):
    return (
        "1TB" if gb == 1024 else (f"{gb // 1024}TB" if gb % 1024 == 0 and gb > 1024 else f"{gb}GB")
    )


CPU_EN = {
    "Core i3 الجيل 12": "Core i3 12th Gen",
    "Core i5 الجيل 13": "Core i5 13th Gen",
    "Core i7 الجيل 13": "Core i7 13th Gen",
}
SUFFIX_EN = {
    "عزل ضوضاء": "Noise Cancelling",
    "باور بانك 10000 مللي أمبير": "10000mAh Power Bank",
    "باور بانك 20000 مللي أمبير": "20000mAh Power Bank",
    "شاحن حائط 20 وات": "20W Wall Charger",
    "شاحن 65 وات GaN": "65W GaN Charger",
    "كابل USB-C طول 1.8 متر": "USB-C Cable, 1.8m",
}
TYPE_EN = {
    "earbuds": "Wireless Earbuds",
    "headphones": "Wireless Headphones",
    "speaker": "Bluetooth Speaker",
}


def _specs_mobile(m):
    brand, model, ram, st, scr, bat, cam, os_, net, *_, color, wty, seller, stock, active = m
    return dict(
        ram_gb=ram,
        storage_gb=st,
        screen_inch=scr,
        battery_mah=bat,
        camera_mp=cam,
        os=os_,
        network=net,
        color_ar=color,
    )


def build_products():
    prods = []
    pid = 0
    bat: int | None  # mAh for phones, hours for laptops and audio; cables have none
    # mobiles
    for m in MOBILES:
        (
            brand,
            model,
            ram,
            st,
            scr,
            bat,
            cam,
            os_,
            net,
            price,
            old,
            color,
            wty,
            seller,
            stock,
            active,
        ) = m
        pid += 1
        title = f"{BRAND_AR[brand]} {model} هاتف ذكي رام {ram} جيجا تخزين {storage_text(st)}"
        title_en = f"{brand} {model} Smartphone, {ram}GB RAM, {storage_en(st)} Storage"
        net_txt = "الجيل الخامس 5G" if net == "5g" else "الجيل الرابع 4G"
        os_txt = "iOS" if os_ == "ios" else "Android"
        desc = (
            f"هاتف ذكي بشاشة {scr} بوصة، رام {ram} جيجا ومساحة تخزين {storage_text(st)}، "
            f"بطارية {bat} مللي أمبير وكاميرا رئيسية {cam} ميجابكسل. يدعم شبكات {net_txt} ويعمل بنظام {os_txt}. "
            f"اللون: {color}. الضمان {wty} شهر."
        )
        prods.append(
            dict(
                id=pid,
                seller_id=seller,
                category_slug="mobiles",
                brand_slug=BRAND_SLUG[brand],
                sku=f"MOB-{brand[:3].upper()}-{model.replace(' ', '')}-{ram}-{st}",
                title_ar=title,
                title_en=title_en,
                description_ar=desc,
                price_egp=price,
                old_price_egp=old,
                stock_qty=stock,
                warranty_months=wty,
                is_returnable=True,
                is_active=active,
                specs=_specs_mobile(m),
                kind="mobile",
            )
        )
    # laptops
    for l in LAPTOPS:
        (
            brand,
            model,
            cpu,
            ram,
            st,
            st_type,
            gpu,
            scr,
            wt,
            bat,
            os_,
            price,
            old,
            wty,
            seller,
            stock,
            active,
        ) = l
        pid += 1
        title = f"{BRAND_AR[brand]} {model} لابتوب {cpu} رام {ram} جيجا {storage_text(st)} {st_type.upper()} شاشة {scr} بوصة"
        title_en = (
            f"{brand} {model} Laptop, {CPU_EN.get(cpu, cpu)}, {ram}GB RAM, "
            f'{storage_en(st)} {st_type.upper()}, {scr}" Screen'
        )
        os_txt = {"windows": "Windows", "macos": "macOS", "none": "بدون نظام تشغيل (FreeDOS)"}[os_]
        desc = (
            f"لابتوب بشاشة {scr} بوصة ومعالج {cpu}، رام {ram} جيجا، تخزين {st_type.upper()} بسعة {storage_text(st)}، "
            f"وكارت الشاشة: {gpu}. وزنه {wt} كجم وبطاريته تدوم حتى {bat} ساعات تقريبًا. نظام التشغيل: {os_txt}. "
            f"الضمان {wty} شهر."
        )
        prods.append(
            dict(
                id=pid,
                seller_id=seller,
                category_slug="laptops",
                brand_slug=BRAND_SLUG[brand],
                sku=f"LAP-{brand[:3].upper()}-{model}-{ram}-{st}",
                title_ar=title,
                title_en=title_en,
                description_ar=desc,
                price_egp=price,
                old_price_egp=old,
                stock_qty=stock,
                warranty_months=wty,
                is_returnable=True,
                is_active=active,
                specs=dict(
                    ram_gb=ram,
                    storage_gb=st,
                    storage_type=st_type,
                    cpu=cpu,
                    gpu=gpu,
                    screen_inch=scr,
                    weight_kg=wt,
                    battery_hours=bat,
                    os=os_,
                ),
                kind="laptop",
            )
        )
    # audio
    type_ar = {
        "earbuds": "سماعات أذن لاسلكية",
        "headphones": "سماعة رأس",
        "speaker": "مكبر صوت بلوتوث",
        "charger": "شاحن",
        "power_bank": "باور بانك",
        "cable": "كابل",
    }
    for a in AUDIO:
        (
            brand,
            model,
            typ,
            wireless,
            bat,
            nc,
            conn,
            suffix,
            price,
            old,
            wty,
            seller,
            stock,
            active,
            ret,
        ) = a
        pid += 1
        if typ in ("charger", "power_bank", "cable"):
            title = f"{BRAND_AR[brand]} {model} {suffix}"
            title_en = f"{brand} {model} {SUFFIX_EN[suffix]}"
        else:
            base_en = TYPE_EN[typ] if wireless or typ == "speaker" else "Wired Headphones"
            nc_en = f"{SUFFIX_EN[suffix]} " if suffix == "عزل ضوضاء" else ""
            title_en = f"{brand} {model} {nc_en}{base_en}"
            base = type_ar[typ] if wireless or typ == "speaker" else "سماعة رأس سلكية"
            title = f"{BRAND_AR[brand]} {model} {base}" + (
                f" {suffix}" if suffix and suffix != "سلكية" else ""
            )
        parts = []
        if typ in ("earbuds", "headphones", "speaker"):
            parts.append(
                f"{type_ar[typ] if wireless or typ == 'speaker' else 'سماعة رأس سلكية'} من {BRAND_AR[brand]}"
            )
            parts.append("تتصل بالبلوتوث" if conn == "bluetooth" else "توصيل سلكي عبر مدخل 3.5 مم")
            if bat:
                parts.append(f"وتعمل حتى {bat} ساعة تقريبًا بالشحنة")
            parts.append("وتدعم عزل الضوضاء" if nc else "من غير عزل ضوضاء نشط")
        elif typ == "charger":
            parts.append(f"{suffix} بمخرج USB-C من {BRAND_AR[brand]}")
        elif typ == "power_bank":
            parts.append(f"{suffix} بمخرج USB-C من {BRAND_AR[brand]}")
        else:
            parts.append(f"{suffix} من {BRAND_AR[brand]}")
        desc = "، ".join(parts) + f". الضمان {wty} شهر."
        specs = dict(type=typ, wireless=wireless, connector=conn)
        if bat is not None:
            specs["battery_hours"] = bat
        if typ in ("earbuds", "headphones"):
            specs["noise_cancelling"] = nc
        prods.append(
            dict(
                id=pid,
                seller_id=seller,
                category_slug="audio",
                brand_slug=BRAND_SLUG[brand],
                sku=f"AUD-{brand[:3].upper()}-{model}",
                title_ar=title,
                title_en=title_en,
                description_ar=desc,
                price_egp=price,
                old_price_egp=old,
                stock_qty=stock,
                warranty_months=wty,
                is_returnable=ret,
                is_active=active,
                specs=specs,
                kind="audio",
            )
        )
    return prods


def quality_for(products):
    """Mean rating + complaint theme per product (drives review generation)."""
    q: dict[int, dict[str, Any]] = {p["id"]: dict(mean=4.6, theme=None) for p in products}
    by_sku = {p["sku"]: p["id"] for p in products}
    q[by_sku["AUD-ANK-S3"]] = dict(mean=3.0, theme="battery")  # earbuds: battery complaints
    q[by_sku["LAP-HP-HG5-16-512"]] = dict(mean=3.1, theme="heat")  # gaming laptop: heat / fan noise
    q[by_sku["MOB-OPP-A60-6-128"]] = dict(mean=3.3, theme="slow")  # budget phone: slow UI
    for sku, mean in [
        ("MOB-SAM-D350-8-256", 4.7),
        ("LAP-LEN-L5-16-512", 4.7),
        ("LAP-DEL-DL5-16-512", 4.6),
        ("AUD-JBL-H4", 4.6),
        ("AUD-ANK-C65", 4.7),
        ("MOB-XIA-D14Plus-8-256", 4.5),
    ]:
        q[by_sku[sku]] = dict(mean=mean, theme=None)
    return q
