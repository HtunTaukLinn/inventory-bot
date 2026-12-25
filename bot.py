from pathlib import Path
import zipfile, textwrap

out = Path("/mnt/data/render_inventory_bot")
out.mkdir(exist_ok=True)

main_py = r'''import os
import asyncio
import logging
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime

from flask import Flask, jsonify
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.error import TelegramError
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

# -------------------- CONFIGURATION --------------------

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
OWNER_ID = int(os.getenv("OWNER_ID", "1620419787"))
DB_FILE = os.getenv("DB_PATH", "inventory.db")

if not BOT_TOKEN:
    raise RuntimeError("BOT_TOKEN environment variable is missing.")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("inventory_bot")

# Conversation states
(
    ADD_NAME, ADD_QTY, ADD_PRICE, ADD_PHOTO,
    EDIT_PRODUCT, EDIT_QTY, EDIT_PRICE, EDIT_PHOTO,
    SELL_PRODUCT, SELL_QTY,
    DELETE_PRODUCT, DELETE_CONFIRM,
) = range(12)

bot_started = threading.Event()
bot_failed = threading.Event()

# -------------------- DATABASE --------------------

@contextmanager
def db_connection():
    conn = sqlite3.connect(DB_FILE, timeout=30)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA foreign_keys = ON")
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db():
    with db_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS products (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL COLLATE NOCASE UNIQUE,
                quantity INTEGER NOT NULL DEFAULT 0 CHECK(quantity >= 0),
                price REAL NOT NULL DEFAULT 0 CHECK(price >= 0),
                photo_file_id TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER,
                product_name TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                price REAL NOT NULL,
                total REAL NOT NULL,
                sold_at TEXT NOT NULL
            )
        """)
        # Upgrade an older database created by the previous bot version.
        columns = {
            row["name"] for row in conn.execute("PRAGMA table_info(products)").fetchall()
        }
        if "photo_file_id" not in columns:
            conn.execute("ALTER TABLE products ADD COLUMN photo_file_id TEXT")
        if "created_at" not in columns:
            conn.execute("ALTER TABLE products ADD COLUMN created_at TEXT")
        if "updated_at" not in columns:
            conn.execute("ALTER TABLE products ADD COLUMN updated_at TEXT")
        now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        conn.execute(
            "UPDATE products SET created_at = COALESCE(created_at, ?), "
            "updated_at = COALESCE(updated_at, ?)",
            (now, now),
        )


def get_all_products():
    with db_connection() as conn:
        return conn.execute(
            "SELECT id, name, quantity, price, photo_file_id "
            "FROM products ORDER BY name"
        ).fetchall()


def get_product(product_id):
    with db_connection() as conn:
        return conn.execute(
            "SELECT id, name, quantity, price, photo_file_id "
            "FROM products WHERE id = ?",
            (product_id,),
        ).fetchone()


def add_product(name, quantity, price, photo_file_id=None):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    try:
        with db_connection() as conn:
            conn.execute(
                "INSERT INTO products "
                "(name, quantity, price, photo_file_id, created_at, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (name.strip(), quantity, price, photo_file_id, now, now),
            )
        return True
    except sqlite3.IntegrityError:
        return False


def update_product(product_id, quantity, price, photo_file_id=None):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_connection() as conn:
        if photo_file_id:
            cur = conn.execute(
                "UPDATE products SET quantity=?, price=?, photo_file_id=?, "
                "updated_at=? WHERE id=?",
                (quantity, price, photo_file_id, now, product_id),
            )
        else:
            cur = conn.execute(
                "UPDATE products SET quantity=?, price=?, updated_at=? WHERE id=?",
                (quantity, price, now, product_id),
            )
        return cur.rowcount > 0


def change_stock(product_id, change):
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    with db_connection() as conn:
        product = conn.execute(
            "SELECT id, name, quantity, price FROM products WHERE id=?",
            (product_id,),
        ).fetchone()

        if not product:
            return False, "Product မရှိပါ။", None

        new_quantity = product["quantity"] + change
        if new_quantity < 0:
            return False, f"Stock မလောက်ပါ။ လက်ကျန်: {product['quantity']}", None

        conn.execute(
            "UPDATE products SET quantity=?, updated_at=? WHERE id=?",
            (new_quantity, now, product_id),
        )

        if change < 0:
            sold_quantity = abs(change)
            total = sold_quantity * product["price"]
            conn.execute(
                "INSERT INTO sales "
                "(product_id, product_name, quantity, price, total, sold_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (
                    product_id, product["name"], sold_quantity,
                    product["price"], total, now,
                ),
            )
        return True, f"အောင်မြင်ပါသည်။ လက်ကျန်: {new_quantity}", product


def delete_product(product_id):
    with db_connection() as conn:
        cur = conn.execute("DELETE FROM products WHERE id=?", (product_id,))
        return cur.rowcount > 0


def get_recent_sales(limit=15):
    with db_connection() as conn:
        return conn.execute(
            "SELECT product_name, quantity, price, total, sold_at "
            "FROM sales ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()


# -------------------- HELPERS --------------------

def money(value):
    return f"{value:,.0f} ကျပ်"


def product_keyboard(products, prefix):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(
            f"{p['name']} (လက်ကျန်: {p['quantity']})",
            callback_data=f"{prefix}_{p['id']}",
        )]
        for p in products
    ])


async def owner_only_guard(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not user or user.id != OWNER_ID:
        if update.callback_query:
            await update.callback_query.answer(
                "ခွင့်ပြုချက် မရှိပါ။", show_alert=True
            )
        elif update.effective_message:
            await update.effective_message.reply_text("ဒီ Bot ကို ပိုင်ရှင်သာ အသုံးပြုနိုင်ပါသည်။")
        raise ApplicationHandlerStop


async def show_product(update, product, prefix=""):
    text = (
        f"{product['name']}\n"
        f"လက်ကျန်: {product['quantity']}\n"
        f"စျေး: {money(product['price'])}"
    )
    if prefix:
        text += "\n\n" + prefix

    if product["photo_file_id"]:
        await update.effective_message.reply_photo(
            photo=product["photo_file_id"], caption=text
        )
    else:
        await update.effective_message.reply_text(text)


# -------------------- COMMANDS --------------------

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.effective_message.reply_text(
        "မင်္ဂလာပါ။ Inventory Management Bot မှ ကြိုဆိုပါတယ်။\n\n"
        "/add - Product အသစ်ထည့်\n"
        "/edit - Product ပြင်ဆင်\n"
        "/sell - Product ရောင်းထုတ်\n"
        "/stock - လက်ကျန် Stock ကြည့်\n"
        "/list - Product စာရင်းကြည့်\n"
        "/sales - အရောင်းမှတ်တမ်း\n"
        "/delete - Product ဖျက်\n"
        "/cancel - လုပ်ဆောင်မှု ပယ်ဖျက်"
    )


async def stock(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.effective_message.reply_text("Product မရှိသေးပါ။")
        return

    total_items = sum(p["quantity"] for p in products)
    total_value = sum(p["quantity"] * p["price"] for p in products)
    await update.effective_message.reply_text(
        f"📦 STOCK SUMMARY\n\n"
        f"Product အမျိုးအစား: {len(products)} မျိုး\n"
        f"စုစုပေါင်း အရေအတွက်: {total_items}\n"
        f"Stock တန်ဖိုး: {money(total_value)}"
    )

    for product in products:
        await show_product(update, product)


async def list_products(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.effective_message.reply_text("Product မရှိသေးပါ။")
        return
    lines = ["📋 PRODUCT LIST\n"]
    for p in products:
        lines.append(
            f"• {p['name']} | Qty: {p['quantity']} | {money(p['price'])}"
        )
    # Telegram text limit is 4096 characters.
    message = ""
    for line in lines:
        if len(message) + len(line) > 3900:
            await update.effective_message.reply_text(message)
            message = ""
        message += line + "\n"
    if message:
        await update.effective_message.reply_text(message)


async def sales_history(update: Update, context: ContextTypes.DEFAULT_TYPE):
    sales = get_recent_sales(20)
    if not sales:
        await update.effective_message.reply_text("ရောင်းချမှု မှတ်တမ်း မရှိသေးပါ။")
        return
    lines = ["🧾 နောက်ဆုံး ရောင်းချမှုများ\n"]
    total_sales = 0
    for sale in sales:
        total_sales += sale["total"]
        lines.append(
            f"• {sale['product_name']} × {sale['quantity']}\n"
            f"  {money(sale['total'])} | {sale['sold_at']}"
        )
    lines.append(f"\nပြထားသော မှတ်တမ်းများ၏ စုစုပေါင်း: {money(total_sales)}")
    text = "\n".join(lines)
    for start_at in range(0, len(text), 3900):
        await update.effective_message.reply_text(text[start_at:start_at + 3900])


# -------------------- ADD PRODUCT --------------------

async def add_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.effective_message.reply_text("Product အမည် ရိုက်ထည့်ပါ:")
    return ADD_NAME


async def add_name(update: Update, context: ContextTypes.DEFAULT_TYPE):
    name = (update.effective_message.text or "").strip()
    if not name:
        await update.effective_message.reply_text("Product အမည် ထည့်ပါ:")
        return ADD_NAME
    if len(name) > 100:
        await update.effective_message.reply_text("အမည်သည် စာလုံး ၁၀၀ ထက် မကျော်ရပါ။")
        return ADD_NAME

    context.user_data["add_name"] = name
    await update.effective_message.reply_text("အရေအတွက် ရိုက်ထည့်ပါ:")
    return ADD_QTY


async def add_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        qty = int((update.effective_message.text or "").strip())
        if qty < 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("အရေအတွက်ကို 0 သို့မဟုတ် အပေါင်းကိန်းဂဏန်း ထည့်ပါ။")
        return ADD_QTY

    context.user_data["add_qty"] = qty
    await update.effective_message.reply_text("စျေးနှုန်း ရိုက်ထည့်ပါ:")
    return ADD_PRICE


async def add_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        price = float((update.effective_message.text or "").replace(",", "").strip())
        if price < 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("စျေးနှုန်းကို မှန်ကန်သော ဂဏန်းဖြင့် ထည့်ပါ။")
        return ADD_PRICE

    context.user_data["add_price"] = price
    await update.effective_message.reply_text(
        "Product ပုံ ပို့ပါ။\nပုံမထည့်လိုပါက /skip ရိုက်ပါ။"
    )
    return ADD_PHOTO


async def add_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_message.photo:
        await update.effective_message.reply_text("ပုံပို့ပါ သို့မဟုတ် /skip ရိုက်ပါ။")
        return ADD_PHOTO

    photo_id = update.effective_message.photo[-1].file_id
    ok = add_product(
        context.user_data["add_name"],
        context.user_data["add_qty"],
        context.user_data["add_price"],
        photo_id,
    )
    if ok:
        await update.effective_message.reply_photo(
            photo=photo_id,
            caption=(
                "✅ Product ထည့်ပြီးပါပြီ\n\n"
                f"{context.user_data['add_name']}\n"
                f"အရေအတွက်: {context.user_data['add_qty']}\n"
                f"စျေး: {money(context.user_data['add_price'])}"
            ),
        )
    else:
        await update.effective_message.reply_text(
            "ဒီ Product အမည် ရှိပြီးသားဖြစ်နေပါသည်။ /add ဖြင့် ထပ်မံစတင်ပါ။"
        )
    context.user_data.clear()
    return ConversationHandler.END


async def add_photo_skip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    ok = add_product(
        context.user_data["add_name"],
        context.user_data["add_qty"],
        context.user_data["add_price"],
        None,
    )
    if ok:
        await update.effective_message.reply_text(
            "✅ Product ထည့်ပြီးပါပြီ\n\n"
            f"{context.user_data['add_name']}\n"
            f"အရေအတွက်: {context.user_data['add_qty']}\n"
            f"စျေး: {money(context.user_data['add_price'])}"
        )
    else:
        await update.effective_message.reply_text("Product အမည် ရှိပြီးသားဖြစ်နေပါသည်။")
    context.user_data.clear()
    return ConversationHandler.END


# -------------------- EDIT PRODUCT --------------------

async def edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.effective_message.reply_text("ပြင်ဆင်ရန် Product မရှိသေးပါ။")
        return ConversationHandler.END
    await update.effective_message.reply_text(
        "ပြင်ဆင်မည့် Product ကို ရွေးပါ:",
        reply_markup=product_keyboard(products, "edit"),
    )
    return EDIT_PRODUCT


async def edit_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    product_id = int(query.data.split("_", 1)[1])
    product = get_product(product_id)
    if not product:
        await query.edit_message_text("Product မတွေ့ပါ။")
        return ConversationHandler.END

    context.user_data["edit_id"] = product_id
    await query.edit_message_text(
        f"{product['name']}\n"
        f"လက်ရှိ Stock: {product['quantity']}\n"
        f"လက်ရှိ စျေး: {money(product['price'])}\n\n"
        "အရေအတွက် အသစ် ရိုက်ထည့်ပါ:"
    )
    return EDIT_QTY


async def edit_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        qty = int((update.effective_message.text or "").strip())
        if qty < 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("အရေအတွက်ကို 0 သို့မဟုတ် အပေါင်းကိန်းဂဏန်း ထည့်ပါ။")
        return EDIT_QTY

    context.user_data["edit_qty"] = qty
    await update.effective_message.reply_text("စျေးနှုန်း အသစ် ရိုက်ထည့်ပါ:")
    return EDIT_PRICE


async def edit_price(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        price = float((update.effective_message.text or "").replace(",", "").strip())
        if price < 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("စျေးနှုန်းကို မှန်ကန်သော ဂဏန်းဖြင့် ထည့်ပါ။")
        return EDIT_PRICE

    context.user_data["edit_price"] = price
    await update.effective_message.reply_text(
        "ပုံအသစ် ပို့ပါ။ ပုံမပြောင်းလိုပါက /skip ရိုက်ပါ။"
    )
    return EDIT_PHOTO


async def finish_edit(update, context, photo_id=None):
    product_id = context.user_data["edit_id"]
    ok = update_product(
        product_id,
        context.user_data["edit_qty"],
        context.user_data["edit_price"],
        photo_id,
    )
    context.user_data.clear()
    if ok:
        await update.effective_message.reply_text("✅ Product ပြင်ဆင်ပြီးပါပြီ။")
    else:
        await update.effective_message.reply_text("Product ပြင်ဆင်၍ မရပါ။")


async def edit_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not update.effective_message.photo:
        await update.effective_message.reply_text("ပုံပို့ပါ သို့မဟုတ် /skip ရိုက်ပါ။")
        return EDIT_PHOTO
    await finish_edit(
        update, context, update.effective_message.photo[-1].file_id
    )
    return ConversationHandler.END


async def edit_photo_skip(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await finish_edit(update, context, None)
    return ConversationHandler.END


# -------------------- SELL PRODUCT --------------------

async def sell_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.effective_message.reply_text("ရောင်းရန် Product မရှိသေးပါ။")
        return ConversationHandler.END
    await update.effective_message.reply_text(
        "ရောင်းမည့် Product ကို ရွေးပါ:",
        reply_markup=product_keyboard(products, "sell"),
    )
    return SELL_PRODUCT


async def sell_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    product_id = int(query.data.split("_", 1)[1])
    product = get_product(product_id)
    if not product:
        await query.edit_message_text("Product မတွေ့ပါ။")
        return ConversationHandler.END

    context.user_data["sell_id"] = product_id
    await query.edit_message_text(
        f"{product['name']}\n"
        f"လက်ကျန်: {product['quantity']}\n"
        f"စျေး: {money(product['price'])}\n\n"
        "ရောင်းမည့် အရေအတွက် ရိုက်ထည့်ပါ:"
    )
    return SELL_QTY


async def sell_qty(update: Update, context: ContextTypes.DEFAULT_TYPE):
    try:
        qty = int((update.effective_message.text or "").strip())
        if qty <= 0:
            raise ValueError
    except ValueError:
        await update.effective_message.reply_text("ရောင်းမည့် အရေအတွက်ကို 1 နှင့်အထက် ထည့်ပါ။")
        return SELL_QTY

    ok, message, product = change_stock(context.user_data["sell_id"], -qty)
    context.user_data.clear()

    if ok:
        total = qty * product["price"]
        await update.effective_message.reply_text(
            "✅ ရောင်းချပြီးပါပြီ\n\n"
            f"Product: {product['name']}\n"
            f"ရောင်းချ: {qty}\n"
            f"တစ်ခုစျေး: {money(product['price'])}\n"
            f"စုစုပေါင်း: {money(total)}\n"
            f"{message}"
        )
    else:
        await update.effective_message.reply_text(message)
    return ConversationHandler.END


# -------------------- DELETE PRODUCT --------------------

async def delete_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    products = get_all_products()
    if not products:
        await update.effective_message.reply_text("ဖျက်ရန် Product မရှိသေးပါ။")
        return ConversationHandler.END
    await update.effective_message.reply_text(
        "ဖျက်မည့် Product ကို ရွေးပါ:",
        reply_markup=product_keyboard(products, "delete"),
    )
    return DELETE_PRODUCT


async def delete_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    product_id = int(query.data.split("_", 1)[1])
    product = get_product(product_id)
    if not product:
        await query.edit_message_text("Product မတွေ့ပါ။")
        return ConversationHandler.END

    context.user_data["delete_id"] = product_id
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("ဖျက်မည်", callback_data="delete_yes"),
        InlineKeyboardButton("မဖျက်တော့ပါ", callback_data="delete_no"),
    ]])
    await query.edit_message_text(
        f"'{product['name']}' ကို ဖျက်မှာ သေချာပါသလား?",
        reply_markup=keyboard,
    )
    return DELETE_CONFIRM


async def delete_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if query.data == "delete_yes":
        deleted = delete_product(context.user_data.get("delete_id"))
        await query.edit_message_text(
            "✅ Product ဖျက်ပြီးပါပြီ။" if deleted else "ဖျက်၍ မရပါ။"
        )
    else:
        await query.edit_message_text("ဖျက်ခြင်းကို ပယ်ဖျက်လိုက်ပါပြီ။")
    context.user_data.clear()
    return ConversationHandler.END


# -------------------- CANCEL / ERROR --------------------

async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    if update.effective_message:
        await update.effective_message.reply_text("လုပ်ဆောင်မှုကို ပယ်ဖျက်လိုက်ပါပြီ။")
    elif update.callback_query:
        await update.callback_query.answer("ပယ်ဖျက်လိုက်ပါပြီ။")
    return ConversationHandler.END


async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.exception("Telegram update failed", exc_info=context.error)
    if isinstance(update, Update) and update.effective_message:
        try:
            await update.effective_message.reply_text(
                "အမှားတစ်ခု ဖြစ်သွားပါသည်။ ထပ်မံကြိုးစားပါ။"
            )
        except TelegramError:
            logger.exception("Could not send error message")


# -------------------- TELEGRAM APPLICATION --------------------

def build_bot():
    application = Application.builder().token(BOT_TOKEN).build()

    add_conv = ConversationHandler(
        entry_points=[CommandHandler("add", add_start)],
        states={
            ADD_NAME: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_name)],
            ADD_QTY: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_qty)],
            ADD_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, add_price)],
            ADD_PHOTO: [
                MessageHandler(filters.PHOTO, add_photo),
                CommandHandler("skip", add_photo_skip),
                MessageHandler(filters.ALL & ~filters.COMMAND, add_photo),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )

    edit_conv = ConversationHandler(
        entry_points=[CommandHandler("edit", edit_start)],
        states={
            EDIT_PRODUCT: [CallbackQueryHandler(edit_selected, pattern=r"^edit_\d+$")],
            EDIT_QTY: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_qty)],
            EDIT_PRICE: [MessageHandler(filters.TEXT & ~filters.COMMAND, edit_price)],
            EDIT_PHOTO: [
                MessageHandler(filters.PHOTO, edit_photo),
                CommandHandler("skip", edit_photo_skip),
                MessageHandler(filters.ALL & ~filters.COMMAND, edit_photo),
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )

    sell_conv = ConversationHandler(
        entry_points=[CommandHandler("sell", sell_start)],
        states={
            SELL_PRODUCT: [CallbackQueryHandler(sell_selected, pattern=r"^sell_\d+$")],
            SELL_QTY: [MessageHandler(filters.TEXT & ~filters.COMMAND, sell_qty)],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )

    delete_conv = ConversationHandler(
        entry_points=[CommandHandler("delete", delete_start)],
        states={
            DELETE_PRODUCT: [CallbackQueryHandler(delete_selected, pattern=r"^delete_\d+$")],
            DELETE_CONFIRM: [
                CallbackQueryHandler(delete_confirm, pattern=r"^delete_(yes|no)$")
            ],
        },
        fallbacks=[CommandHandler("cancel", cancel)],
        allow_reentry=True,
    )

    application.add_handler(TypeHandler(Update, owner_only_guard), group=-1)
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", start))
    application.add_handler(CommandHandler("stock", stock))
    application.add_handler(CommandHandler("list", list_products))
    application.add_handler(CommandHandler("sales", sales_history))
    application.add_handler(add_conv)
    application.add_handler(edit_conv)
    application.add_handler(sell_conv)
    application.add_handler(delete_conv)
    application.add_handler(CommandHandler("cancel", cancel))
    application.add_error_handler(error_handler)

    return application


async def bot_main():
    init_db()
    application = build_bot()

    await application.initialize()
    await application.start()
    await application.updater.start_polling(drop_pending_updates=True)
    bot_started.set()
    logger.info("Telegram bot polling started.")

    try:
        while True:
            await asyncio.sleep(3600)
    finally:
        if application.updater and application.updater.running:
            await application.updater.stop()
        if application.running:
            await application.stop()
        await application.shutdown()


def run_bot_thread():
    try:
        asyncio.run(bot_main())
    except Exception:
        bot_failed.set()
        logger.exception("Telegram bot stopped because of a startup/runtime error.")


# -------------------- RENDER WEB SERVICE --------------------

web_app = Flask(__name__)


@web_app.get("/")
def home():
    return jsonify({
        "service": "Telegram Inventory Bot",
        "web": "online",
        "bot": "running" if bot_started.is_set() else (
            "error" if bot_failed.is_set() else "starting"
        ),
    }), 200


@web_app.get("/healthz")
def health_check():
    return jsonify({"status": "ok"}), 200


# Start exactly one Gunicorn worker on Render.
bot_thread = threading.Thread(
    target=run_bot_thread,
    name="telegram-bot",
    daemon=True,
)
bot_thread.start()
'''

(out / "main.py").write_text(main_py, encoding="utf-8")
(out / "requirements.txt").write_text(
    "python-telegram-bot==22.8\nFlask==3.1.2\ngunicorn==23.0.0\n",
    encoding="utf-8",
)
(out / ".gitignore").write_text(
    "__pycache__/\n*.py[cod]\n.venv/\n.env\ninventory.db\n",
    encoding="utf-8",
)
(out / "README.txt").write_text(
    """RENDER TELEGRAM INVENTORY BOT

GitHub files:
- main.py
- requirements.txt
- .gitignore

Render Web Service settings:
- Runtime: Python 3
- Build Command: pip install -r requirements.txt
- Start Command: gunicorn --workers 1 --threads 4 --bind 0.0.0.0:$PORT main:web_app

Environment Variables:
- BOT_TOKEN = your Telegram BotFather token
- OWNER_ID = 1620419787
- DB_PATH = /var/data/inventory.db  (ONLY if you attach a Render Persistent Disk mounted at /var/data)
  If you do not have a persistent disk, remove DB_PATH or set DB_PATH=inventory.db.

IMPORTANT:
1. This version is for Render Web Service and exposes /healthz.
2. Use exactly ONE Render instance and Gunicorn workers=1 to avoid starting duplicate Telegram polling processes.
3. SQLite data on the default filesystem can be lost when Render redeploys/restarts.
   For persistent inventory data, attach a persistent disk mounted at /var/data and set DB_PATH=/var/data/inventory.db.
4. Do not put your BOT_TOKEN in GitHub or share it publicly.
5. Existing inventory.db from the old deployment is not automatically copied to this new service.
""",
    encoding="utf-8",
)

zip_path = Path("/mnt/data/render_inventory_bot_files.zip")
with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
    for p in out.iterdir():
        z.write(p, arcname=p.name)

print("Created files:")
for p in sorted(out.iterdir()):
    print(p.name, p.stat().st_size, "bytes")
print("ZIP:", zip_path, zip_path.stat().st_size, "bytes")
