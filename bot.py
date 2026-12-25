import sqlite3
from datetime import datetime
from telegram import Update, ReplyKeyboardRemove, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ConversationHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

BOT_TOKEN = "8989108800:AAEE0ZjlG-K4l7K8GsH-jwWuuRGNPN4h5dg"
DB_FILE = "inventory.db"

(ADD_NAME, ADD_QTY, ADD_PRICE, SELL_PRODUCT, SELL_QTY, DELETE_CONFIRM) = range(6)

def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS products (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            quantity INTEGER NOT NULL DEFAULT 0,
            price REAL NOT NULL DEFAULT 0,
            created_at TEXT,
            updated_at TEXT
        )
    """)
    c.execute("""
        CREATE TABLE IF NOT EXISTS sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            product_id INTEGER,
            product_name TEXT,
            quantity INTEGER,
            price REAL,
            total REAL,
            sold_at TEXT
        )
    """)
    conn.commit()
    conn.close()

def get_connection():
    return sqlite3.connect(DB_FILE)

def add_product(name, quantity, price):
    try:
        conn = get_connection()
        c = conn.cursor()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c.execute(
            "INSERT INTO products (name, quantity, price, created_at, updated_at) VALUES (?, ?, ?, ?, ?)",
            (name.strip(), quantity, price, now, now)
        )
        conn.commit()
        conn.close()
        return True
    except:
        return False

def update_stock(name, qty_change):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, quantity, price FROM products WHERE name = ?", (name.strip(),))
    row = c.fetchone()
    if not row:
        conn.close()
        return False, "Product မရှိပါ"

    product_id, current_qty, price = row
    new_qty = current_qty + qty_change

    if new_qty < 0:
        conn.close()
        return False, f"Stock မလောက်ပါ (လက်ကျန်: {current_qty})"

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute("UPDATE products SET quantity = ?, updated_at = ? WHERE id = ?", (new_qty, now, product_id))

    if qty_change < 0:
        sold_qty = abs(qty_change)
        total = sold_qty * price
        c.execute(
            "INSERT INTO sales (product_id, product_name, quantity, price, total, sold_at) VALUES (?, ?, ?, ?, ?, ?)",
            (product_id, name.strip(), sold_qty, price, total, now)
        )

    conn.commit()
    conn.close()
    return True, f"အောင်မြင်ပါသည်\nလက်ကျန်: {new_qty}"

def get_all_products():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, name, quantity, price FROM products ORDER BY name")
    rows = c.fetchall()
    conn.close()
    return rows

def get_product(name):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, name, quantity, price FROM products WHERE name = ?", (name.strip(),))
    row = c.fetchone()
    conn.close()
    return row

def delete_product(name):
    conn = get_connection()
    c = conn.cursor()
    c.execute("DELETE FROM products WHERE name = ?", (name.strip(),))
    deleted = c.rowcount > 0
    conn.commit()
    conn.close()
    return deleted

def get_recent_sales(limit=10):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT product_name, quantity, price, total, sold_at FROM sales ORDER BY sold_at DESC LIMIT ?", (limit,))
    rows = c.fetchall()
    conn.close()
    return rows

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "မင်္ဂလာပါ!\n\n"
        "Inventory Bot\n\n"
        "/add - Product အသစ်ထည့်\n"
        "/sell - ရောင်းထုတ်\n"
        "/stock - လက်ကျန် Stock ကြည့်\n"
        "/list - Product စာရင်း\n"
        "/sales - ရောင်းချမှု မှတ်တမ်း\n"
        "/delete - Product ဖျက်\n"
        "/cancel - ပယ်ဖျက်"
    )
    await update.message.reply_text(text)

async def add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text("Product အမည် ရိုက်ထည့်ပါ:", reply_markup=ReplyKeyboardRemove())
    return ADD_NAME

async def add_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if not name:
        await update.message.reply_text("အမည် ထည့်ပါ:")
        return ADD_NAME

    existing = get_product(name)
    if existing:
        await update.message.reply_text(f"{name} ရှိပြီးသားပါ။ လက်ကျန်: {existing[2]}\nအမည်အသစ် ရိုက်ပါ သို့မဟုတ် /cancel")
        return ADD_NAME

    context.user_data["add_name"] = name
    await update.message.reply_text(f"အမည်: {name}\n\nအရေအတွက် ရိုက်ထည့်ပါ:")
    return ADD_QTY

async def add_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        qty = int(update.message.text.strip())
        if qty < 0:
            raise ValueError
    except:
        await update.message.reply_text("အရေအတွက် ဂဏန်းနဲ့ ရိုက်ပါ:")
        return ADD_QTY

    context.user_data["add_qty"] = qty
    await update.message.reply_text(f"အရေအတွက်: {qty}\n\nစျေးနှုန်း ရိုက်ထည့်ပါ:")
    return ADD_PRICE

async def add_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        price = float(update.message.text.strip().replace(",", ""))
        if price < 0:
            raise ValueError
    except:
        await update.message.reply_text("စျေးနှုန်း ဂဏန်းနဲ့ ရိုက်ပါ:")
        return ADD_PRICE

    name = context.user_data["add_name"]
    qty = context.user_data["add_qty"]

    if add_product(name, qty, price):
        await update.message.reply_text(f"ထည့်ပြီးပါပြီ\n\n{name}\nအရေအတွက်: {qty}\nစျေး: {price:,.0f} ကျပ်")
    else:
        await update.message.reply_text("ထည့်လို့ မရပါ")

    context.user_data.clear()
    return ConversationHandler.END

async def sell_start(update
