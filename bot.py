import os
import sqlite3
from datetime import datetime
from telegram import Update, ReplyKeyboardRemove, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application,
    ApplicationHandlerStop,
    CommandHandler,
    MessageHandler,
    ConversationHandler,
    CallbackQueryHandler,
    TypeHandler,
    ContextTypes,
    filters,
)

BOT_TOKEN = os.getenv("BOT_TOKEN")
OWNER_ID = int(os.getenv("OWNER_ID", "1620419787"))
DB_FILE = "inventory.db"

(
    ADD_NAME, ADD_QTY, ADD_PRICE, ADD_PHOTO,
    SELL_PRODUCT, SELL_QTY,
    EDIT_PRODUCT, EDIT_QTY, EDIT_PRICE, EDIT_PHOTO,
    DELETE_CONFIRM,
) = range(11)


async def owner_only_guard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or user.id != OWNER_ID:
        if update.callback_query:
            await update.callback_query.answer("ခွင့်ပြုချက် မရှိပါ။", show_alert=False)
        raise ApplicationHandlerStop()


def init_db():
    conn = sqlite3.connect(DB_FILE)
    c = conn.cursor()
    c.execute(
        "CREATE TABLE IF NOT EXISTS products ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "name TEXT UNIQUE NOT NULL, "
        "quantity INTEGER NOT NULL DEFAULT 0, "
        "price REAL NOT NULL DEFAULT 0, "
        "photo_file_id TEXT, created_at TEXT, updated_at TEXT)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS sales ("
        "id INTEGER PRIMARY KEY AUTOINCREMENT, "
        "product_id INTEGER, product_name TEXT, quantity INTEGER, "
        "price REAL, total REAL, sold_at TEXT)"
    )
    try:
        c.execute("ALTER TABLE products ADD COLUMN photo_file_id TEXT")
    except Exception:
        pass
    conn.commit()
    conn.close()


def get_connection():
    return sqlite3.connect(DB_FILE)


def add_product(name, quantity, price, photo_file_id=None):
    try:
        conn = get_connection()
        c = conn.cursor()
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        c.execute(
            "INSERT INTO products (name, quantity, price, photo_file_id, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (name.strip(), quantity, price, photo_file_id, now, now),
        )
        conn.commit()
        conn.close()
        return True
    except Exception:
        return False


def update_product(name, quantity, price, photo_file_id=None):
    conn = get_connection()
    c = conn.cursor()
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if photo_file_id is not None:
        c.execute(
            "UPDATE products SET quantity = ?, price = ?, photo_file_id = ?, updated_at = ? WHERE name = ?",
            (quantity, price, photo_file_id, now, name.strip()),
        )
    else:
        c.execute(
            "UPDATE products SET quantity = ?, price = ?, updated_at = ? WHERE name = ?",
            (quantity, price, now, name.strip()),
        )
    success = c.rowcount > 0
    conn.commit()
    conn.close()
    return success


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
            (product_id, name.strip(), sold_qty, price, total, now),
        )
    conn.commit()
    conn.close()
    return True, f"အောင်မြင်ပါသည်\nလက်ကျန်: {new_qty}"


def get_all_products():
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, name, quantity, price, photo_file_id FROM products ORDER BY name")
    rows = c.fetchall()
    conn.close()
    return rows


def get_product(name):
    conn = get_connection()
    c = conn.cursor()
    c.execute("SELECT id, name, quantity, price, photo_file_id FROM products WHERE name = ?", (name.strip(),))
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
        "မင်္ဂလာပါ!\n\nInventory Bot\n\n"
        "/add - Product အသစ်ထည့်\n"
        "/edit - Product ပြင်ဆင်\n"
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
    if get_product(name):
        await update.message.reply_text(f"{name} ရှိပြီးသားပါ။ အမည်အသစ် ရိုက်ပါ သို့မဟုတ် /cancel")
        return ADD_NAME
    context.user_data["add_name"] = name
    await update.message.reply_text(f"အမည်: {name}\n\nအရေအတွက် ရိုက်ထည့်ပါ:")
    return ADD_QTY


async def add_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        qty = int(update.message.text.strip())
        if qty < 0:
            raise ValueError
    except Exception:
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
    except Exception:
        await update.message.reply_text("စျေးနှုန်း ဂဏန်းနဲ့ ရိုက်ပါ:")
        return ADD_PRICE
    context.user_data["add_price"] = price
    await update.message.reply_text("ပုံ ပို့ပါ\n(ပုံမထည့်ချင်ရင် /skip ရိုက်ပါ)")
    return ADD_PHOTO


async def add_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    photo_file_id = update.message.photo[-1].file_id if update.message.photo else None
    name = context.user_data["add_name"]
    qty = context.user_data["add_qty"]
    price = context.user_data["add_price"]
    if add_product(name, qty, price, photo_file_id):
        text = f"ထည့်ပြီးပါပြီ\n\n{name}\nအရေအတွက်: {qty}\nစျေး: {price:,.0f} ကျပ်"
        if photo_file_id:
            await update.message.reply_photo(photo=photo_file_id, caption=text)
        else:
            await update.message.reply_text(text)
    else:
        await update.message.reply_text("ထည့်လို့ မရပါ")
    context.user_data.clear()
    return ConversationHandler.END


async def add_photo_skip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = context.user_data["add_name"]
    qty = context.user_data["add_qty"]
    price = context.user_data["add_price"]
    if add_product(name, qty, price, None):
        await update.message.reply_text(f"ထည့်ပြီးပါပြီ\n\n{name}\nအရေအတွက်: {qty}\nစျေး: {price:,.0f} ကျပ်")
    else:
        await update.message.reply_text("ထည့်လို့ မရပါ")
    context.user_data.clear()
    return ConversationHandler.END


async def edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.message.reply_text("Product မရှိသေးပါ။")
        return ConversationHandler.END
    keyboard = [[InlineKeyboardButton(f"{p[1]} (လက်ကျန်: {p[2]})", callback_data=f"edit_{p[1]}")] for p in products]
    await update.message.reply_text("ပြင်မယ့် Product ကို ရွေးပါ:", reply_markup=InlineKeyboardMarkup(keyboard))
    return EDIT_PRODUCT


async def edit_product_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    name = query.data.replace("edit_", "", 1)
    product = get_product(name)
    if not product:
        await query.edit_message_text("Product မတွေ့ပါ")
        return ConversationHandler.END
    context.user_data["edit_name"] = name
    text = f"{name}\nလက်ရှိ အရေအတွက်: {product[2]}\nလက်ရှိ စျေး: {product[3]:,.0f} ကျပ်\n\nအရေအတွက် အသစ် ရိုက်ထည့်ပါ:"
    if product[4]:
        await query.message.reply_photo(photo=product[4], caption=text)
        await query.delete_message()
    else:
        await query.edit_message_text(text)
    return EDIT_QTY


async def edit_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        qty = int(update.message.text.strip())
        if qty < 0:
            raise ValueError
    except Exception:
        await update.message.reply_text("အရေအတွက် ဂဏန်းနဲ့ ရိုက်ပါ:")
        return EDIT_QTY
    context.user_data["edit_qty"] = qty
    await update.message.reply_text(f"အရေအတွက် အသစ်: {qty}\n\nစျေးနှုန်း အသစ် ရိုက်ထည့်ပါ:")
    return EDIT_PRICE


async def edit_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        price = float(update.message.text.strip().replace(",", ""))
        if price < 0:
            raise ValueError
    except Exception:
        await update.message.reply_text("စျေးနှုန်း ဂဏန်းနဲ့ ရိုက်ပါ:")
        return EDIT_PRICE
    context.user_data["edit_price"] = price
    await update.message.reply_text("ပုံ အသစ် ပို့ပါ\n(ပုံမပြောင်းချင်ရင် /skip ရိုက်ပါ)")
    return EDIT_PHOTO


async def edit_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    photo_file_id = update.message.photo[-1].file_id if update.message.photo else None
    name = context.user_data["edit_name"]
    qty = context.user_data["edit_qty"]
    price = context.user_data["edit_price"]
    if update_product(name, qty, price, photo_file_id):
        text = f"ပြင်ပြီးပါပြီ\n\n{name}\nအရေအတွက်: {qty}\nစျေး: {price:,.0f} ကျပ်"
        if photo_file_id:
            await update.message.reply_photo(photo=photo_file_id, caption=text)
        else:
            await update.message.reply_text(text)
    else:
        await update.message.reply_text("ပြင်လို့ မရပါ")
    context.user_data.clear()
    return ConversationHandler.END


async def edit_photo_skip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = context.user_data["edit_name"]
    qty = context.user_data["edit_qty"]
    price = context.user_data["edit_price"]
    if update_product(name, qty, price, None):
        await update.message.reply_text(f"ပြင်ပြီးပါပြီ\n\n{name}\nအရေအတွက်: {qty}\nစျေး: {price:,.0f} ကျပ်")
    else:
        await update.message.reply_text("ပြင်လို့ မရပါ")
    context.user_data.clear()
    return ConversationHandler.END


async def sell_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.message.reply_text("Product မရှိသေးပါ။")
        return ConversationHandler.END
    keyboard = [[InlineKeyboardButton(f"{p[1]} (လက်ကျန်: {p[2]})", callback_data=f"sell_{p[1]}")] for p in products]
    await update.message.reply_text("ရောင်းမယ့် Product ကို ရွေးပါ:", reply_markup=InlineKeyboardMarkup(keyboard))
    return SELL_PRODUCT


async def sell_product_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    name = query.data.replace("sell_", "", 1)
    product = get_product(name)
    if not product:
        await query.edit_message_text("Product မတွေ့ပါ")
        return ConversationHandler.END
    context.user_data["sell_name"] = name
    context.user_data["sell_price"] = product[3]
    text = f"{name}\nလက်ကျန်: {product[2]}\nစျေး: {product[3]:,.0f} ကျပ်\n\nရောင်းမယ့် အရေအတွက် ရိုက်ထည့်ပါ:"
    if product[4]:
        await query.message.reply_photo(photo=product[4], caption=text)
        await query.delete_message()
    else:
        await query.edit_message_text(text)
    return SELL_QTY


async def sell_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        qty = int(update.message.text.strip())
        if qty <= 0:
            raise ValueError
    except Exception:
        await update.message.reply_text("အရေအတွက် ဂဏန်းနဲ့ ရိုက်ပါ:")
        return SELL_QTY
    name = context.user_data["sell_name"]
    success, msg = update_stock(name, -qty)
    if success:
        total = qty * context.user_data["sell_price"]
        await update.message.reply_text(f"ရောင်းပြီးပါပြီ\n\n{name}\nရောင်း: {qty}\nစုစုပေါင်း: {total:,.0f} ကျပ်\n\n{msg}")
    else:
        await update.message.reply_text(msg)
    context.user_data.clear()
    return ConversationHandler.END


async def stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.message.reply_text("Product မရှိသေးပါ။")
        return
    for p in products:
        text = f"{p[1]}\nလက်ကျန်: {p[2]}\nစျေး: {p[3]:,.0f} ကျပ်\nတန်ဖိုး: {p[2]*p[3]:,.0f} ကျပ်"
        if p[4]:
            await update.message.reply_photo(photo=p[4], caption=text)
        else:
            await update.message.reply_text(text)


async def list_products(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await stock(update, context)


async def sales_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sales = get_recent_sales(15)
    if not sales:
        await update.message.reply_text("ရောင်းချမှု မှတ်တမ်း မရှိသေးပါ။")
        return
    text = "နောက်ဆုံး ရောင်းချမှုများ\n\n"
    for s in sales:
        text += f"• {s[0]} × {s[1]} = {s[3]:,.0f} ကျပ်\n  {s[4]}\n\n"
    await update.message.reply_text(text)


async def delete_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.message.reply_text("Product မရှိသေးပါ။")
        return ConversationHandler.END
    keyboard = [[InlineKeyboardButton(f"ဖျက်မည်: {p[1]}", callback_data=f"del_{p[1]}")] for p in products]
    await update.message.reply_text("ဖျက်မယ့် Product ကို ရွေးပါ:", reply_markup=InlineKeyboardMarkup(keyboard))
    return DELETE_CONFIRM


async def delete_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    name = query.data.replace("del_", "", 1)
    if delete_product(name):
        await query.edit_message_text(f"{name} ကို ဖျက်ပြီးပါပြီ။")
    else:
        await query.edit_message_text("ဖျက်လို့ မရပါ")
    return ConversationHandler.END


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.message.reply_text("ပယ်ဖျက်လိုက်ပါပြီ။", reply_markup=ReplyKeyboardRemove())
    return ConversationHandler.END


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable မရှိပါ။")
    init_db()
    app = Application.builder().token(BOT_TOKEN).build()

    app.add_handler(TypeHandler(Update, owner_only_guard), group=-1)

    add_conv = ConversationHandler(
        entry_points=[CommandHandler("add", add_start)],
        states={
            ADD_NAME: [MessageHandler(filters.TEXT, add_name)],
            ADD_QTY: [MessageHandler(filters.TEXT, add_qty)],
            ADD_PRICE: [MessageHandler(filters.TEXT, add_price)],
            ADD_PHOTO: [
                MessageHandler(filters.PHOTO, add_photo),
                CommandHandler("skip", add_photo_skip),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    edit_conv = ConversationHandler(
        entry_points=[CommandHandler("edit", edit_start)],
        states={
            EDIT_PRODUCT: [CallbackQueryHandler(edit_product_selected, pattern="^edit_")],
            EDIT_QTY: [MessageHandler(filters.TEXT, edit_qty)],
            EDIT_PRICE: [MessageHandler(filters.TEXT, edit_price)],
            EDIT_PHOTO: [
                MessageHandler(filters.PHOTO, edit_photo),
                CommandHandler("skip", edit_photo_skip),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
    )

    sell_conv = ConversationHandler(
        entry_points=[CommandHandler("sell", sell_start)],
        states={
            SELL_PRODUCT: [CallbackQueryHandler(sell_product_selected, pattern="^sell_")],
            SELL_QTY: [MessageHandler(filters.TEXT, sell_qty)],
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
    app.add_handler(CommandHandler("help", start))
    app.add_handler(CommandHandler("stock", stock))
    app.add_handler(CommandHandler("list", list_products))
    app.add_handler(CommandHandler("sales", sales_history))
    app.add_handler(add_conv)
    app.add_handler(edit_conv)
    app.add_handler(sell_conv)
    app.add_handler(delete_conv)
    app.add_handler(CommandHandler("cancel", cancel))

    print("Bot started...")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
