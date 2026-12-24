import os
import sqlite3
from datetime import datetime
from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ConversationHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ==================== CONFIG ====================
BOT_TOKEN = "8989108800:AAEE0ZjlG-K4l7K8GsH-jwWuuRGNPN4h5dg"

# Database file
DB_FILE = "inventory.db"

# Conversation states
(ADD_NAME, ADD_QTY, ADD_PRICE,
 SELL_PRODUCT, SELL_QTY,
 DELETE_CONFIRM) = range(6)

# ==================== DATABASE ====================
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
            sold_at TEXT,
            FOREIGN KEY (product_id) REFERENCES products (id)
        )
    """)
    conn.commit()
    conn.close()


def get_connection():
    return sqlite3.connect(DB_FILE)


def add_product(name: str, quantity: int, price: float) -> bool:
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
    except sqlite3.IntegrityError:
        return False


def update_stock(name: str, qty_change: int) -> tuple[bool, str]:
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, quantity, price FROM products WHERE name = ?", (name.strip(),))
    row = c.fetchone()
    if not row:
        conn.close()
        return False, "❌ Product မရှိပါ"

    product_id, current_qty, price = row
    new_qty = current_qty + qty_change

    if new_qty < 0:
        conn.close()
        return False, f"❌ Stock မလောက်ပါ (လက်ကျန်: {current_qty})"

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    c.execute(
        "UPDATE products SET quantity = ?, updated_at = ? WHERE id = ?",
        (new_qty, now, product_id)
    )

    if qty_change < 0:
        sold_qty = abs(qty_change)
        total = sold_qty * price
        c.execute(
            "INSERT INTO sales (product_id, product_name, quantity, price, total, sold_at) VALUES (?, ?, ?, ?, ?, ?)",
            (product_id, name.strip(), sold_qty, price, total, now)
        )

    conn.commit()
    conn.close()
    return True, f"✅ အောင်မြင်ပါသည်\nလက်ကျန်: {new_qty}"


def get_all_products():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, name, quantity, price FROM products ORDER BY name")
    rows = c.fetchall()
    conn.close()
    return rows


def get_product(name: str):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, name, quantity, price FROM products WHERE name = ?", (name.strip(),))
    row = c.fetchone()
    conn.close()
    return row


def delete_product(name: str) -> bool:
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
    c.execute(
        "SELECT product_name, quantity, price, total, sold_at FROM sales ORDER BY sold_at DESC LIMIT ?",
        (limit,)
    )
    rows = c.fetchall()
    conn.close()
    return rows


# ==================== HANDLERS ====================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (
        "👋 မင်္ဂလာပါ!\n\n"
        "📦 *Inventory Bot*\n\n"
        "အောက်က command တွေ သုံးနိုင်ပါတယ်:\n\n"
        "/add - Product အသစ်ထည့်\n"
        "/sell - ရောင်းထုတ်\n"
        "/stock - လက်ကျန် Stock ကြည့်\n"
        "/list - Product စာရင်း\n"
        "/sales - နောက်ဆုံး ရောင်းချမှုများ\n"
        "/delete - Product ဖျက်\n"
        "/cancel - ပယ်ဖျက်"
    )
    await update.message.reply_text(text, parse_mode="Markdown")


async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await start(update, context)


async def add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📦 Product အမည် ရိုက်ထည့်ပါ:\n(ဥပမာ: ကော်ဖီ)",
        reply_markup=ReplyKeyboardRemove()
    )
    return ADD_NAME


async def add_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = update.message.text.strip()
    if not name:
        await update.message.reply_text("အမည် ထည့်ပါ:")
        return ADD_NAME

    existing = get_product(name)
    if existing:
        await update.message.reply_text(
            f"⚠️ `{name}` ရှိပြီးသားပါ။\n"
            f"လက်ကျန်: {existing[2]}\n"
            f"စျေး: {existing[3]:,.0f} ကျပ်\n\n"
            "အမည်အသစ် ရိုက်ပါ သို့မဟုတ် /cancel",
            parse_mode="Markdown"
        )
        return ADD_NAME

    context.user_data["add_name"] = name
    await update.message.reply_text(f"✅ အမည်: *{name}*\n\nအရေအတွက် ရိုက်ထည့်ပါ:", parse_mode="Markdown")
    return ADD_QTY


async def add_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        qty = int(update.message.text.strip())
        if qty < 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("အရေအတွက် ဂဏန်းနဲ့ ရိုက်ပါ (ဥပမာ: 50):")
        return ADD_QTY

    context.user_data["add_qty"] = qty
    await update.message.reply_text(f"✅ အရေအတွက်: {qty}\n\nစျေးနှုန်း ရိုက်ထည့်ပါ (ကျပ်):")
    return ADD_PRICE


async def add_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        price = float(update.message.text.strip().replace(",", ""))
        if price < 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("စျေးနှုန်း ဂဏန်းနဲ့ ရိုက်ပါ (ဥပမာ: 1500):")
        return ADD_PRICE

    name = context.user_data["add_name"]
    qty = context.user_data["add_qty"]

    success = add_product(name, qty, price)
    if success:
        await update.message.reply_text(
            f"✅ *ထည့်ပြီးပါပြီ*\n\n"
            f"📦 {name}\n"
            f"🔢 အရေအတွက်: {qty}\n"
            f"💰 စျေး: {price:,.0f} ကျပ်",
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text("❌ ထည့်လို့ မရပါ (အမည်ရှိပြီးသား ဖြစ်နိုင်သည်)")

    context.user_data.clear()
    return ConversationHandler.END


async def sell_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.message.reply_text("📭 Product မရှိသေးပါ။ /add နဲ့ အရင်ထည့်ပါ။")
        return ConversationHandler.END

    keyboard = []
    for p in products:
        btn_text = f"{p[1]} (လက်ကျန်: {p[2]})"
        keyboard.append([InlineKeyboardButton(btn_text, callback_data=f"sell_{p[1]}")])

    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("🛒 ရောင်းမယ့် Product ကို ရွေးပါ:", reply_markup=reply_markup)
    return SELL_PRODUCT


async def sell_product_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    name = query.data.replace("sell_", "", 1)
    product = get_product(name)
    if not product:
        await query.edit_message_text("❌ Product မတွေ့ပါ")
        return ConversationHandler.END

    context.user_data["sell_name"] = name
    context.user_data["sell_stock"] = product[2]
    context.user_data["sell_price"] = product[3]

    await query.edit_message_text(
        f"📦 *{name}*\n"
        f"လက်ကျန်: {product[2]}\n"
        f"စျေး: {product[3]:,.0f} ကျပ်\n\n"
        f"ရောင်းမယ့် အရေအတွက် ရိုက်ထည့်ပါ:",
        parse_mode="Markdown"
    )
    return SELL_QTY


async def sell_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        qty = int(update.message.text.strip())
        if qty <= 0:
            raise ValueError
    except ValueError:
        await update.message.reply_text("အရေအတွက် ဂဏန်းနဲ့ ရိုက်ပါ (ဥပမာ: 2):")
        return SELL_QTY

    name = context.user_data["sell_name"]
    success, msg = update_stock(name, -qty)

    if success:
        total = qty * context.user_data["sell_price"]
        await update.message.reply_text(
            f"✅ *ရောင်းပြီးပါပြီ*\n\n"
            f"📦 {name}\n"
            f"🔢 ရောင်း: {qty}\n"
            f"💰 စုစုပေါင်း: {total:,.0f} ကျပ်\n\n"
            f"{msg}",
            parse_mode="Markdown"
        )
    else:
        await update.message.reply_text(msg)

    context.user_data.clear()
    return ConversationHandler.END


async def stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.message.reply_text("📭 Product မရှိသေးပါ။")
        return

    text = "📊 *လက်ကျန် Stock*\n\n"
    total_value = 0
    for p in products:
        value = p[2] * p[3]
        total_value += value
        text += f"• *{p[1]}*\n  လက်ကျန်: `{p[2]}` | စျေး: `{p[3]:,.0f}` ကျပ်\n  တန်ဖိုး: `{value:,.0f}` ကျပ်\n\n"

    text += f"────────────────\n💰 စုစုပေါင်း တန်ဖိုး: *{total_value:,.0f}* ကျပ်"
    await update.message.reply_text(text, parse_mode="Markdown")


async def list_products(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await stock(update, context)


async def sales_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sales = get_recent_sales(15)
    if not sales:
        await update.message.reply_text("📭 ရောင်းချမှု မှတ်တမ်း မရှိသေးပါ။")
        return

    text = "🧾 *နောက်ဆုံး ရောင်းချမှုများ*\n\n"
    for s in sales:
        text += f"• {s[0]} × {s[1]} = `{s[3]:,.0f}` ကျပ်\n  🕒 {s[4]}\n\n"

    await update.message.reply_text(text, parse_mode="Markdown")


async def delete_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.message.reply_text("📭 Product မရှိသေးပါ။")
        return ConversationHandler.END

    keyboard = []
    for p in products:
        keyboard.append([InlineKeyboardButton(f"🗑️ {p[1]}", callback_data=f"del_{p[1]}")])

    reply_markup = InlineKeyboardMarkup(keyboard)
    await update.message.reply_text("ဖျက်မယ့် Product ကို ရွေးပါ:", reply_markup=reply_markup)
    return DELETE_CONFIRM


async def delete_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    name = query.data.replace("del_", "", 1)
    if delete_product(name):
        await query.edit_message_text(f"✅ `{name}` ကို ဖျက်ပြီးပါပြီ။", parse_mode="Markdown")
    else:
        await query.edit_message_text("❌ ဖျက်လို့ မရပါ")

    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("❌ ပယ်ဖျက်လိုက်ပါပြီ။", reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END


# ==================== MAIN ====================
def main():
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    add_conv = ConversationHandler(
        entry_points=[CommandHandler("add", add_start)],
        states={
            ADD_NAME: [MessageHandler(filters.TEXT & \~filters.COMMAND, add_name)],
            ADD_QTY: [MessageHandler(filters.TEXT & \~filters.COMMAND, add_qty)],
            ADD_PRICE: [MessageHandler(filters.TEXT & \~filters.COMMAND, add_price)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    sell_conv = ConversationHandler(
        entry_points=[CommandHandler("sell", sell_start)],
        states={
            SELL_PRODUCT: [CallbackQueryHandler(sell_product_selected, pattern="^sell_")],
            SELL_QTY: [MessageHandler(filters.TEXT & \~filters.COMMAND, sell_qty)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    delete_conv = ConversationHandler(
        entry_points=[CommandHandler("delete", delete_start)],
        states={
            DELETE_CONFIRM: [CallbackQueryHandler(delete_confirm, pattern="^del_")],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("stock", stock))
    app.add_handler(CommandHandler("list", list_products))
    app.add_handler(CommandHandler("sales", sales_history))
    app.add_handler(add_conv)
    app.add_handler(sell_conv)
    app.add_handler(delete_conv)
    app.add_handler(CommandHandler("cancel", cancel))

    print("✅ Bot စတင်နေပါပြီ...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
SyntaxError: unexpected character after line continuation character
