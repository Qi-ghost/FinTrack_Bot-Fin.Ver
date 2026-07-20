import asyncio
import logging
import json
from datetime import datetime, date, timedelta
from aiogram import Bot, Dispatcher, types, F
from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import ReplyKeyboardMarkup, KeyboardButton, ReplyKeyboardRemove
from aiogram.utils.keyboard import ReplyKeyboardBuilder
from aiogram.filters import Command
import gspread
from dateutil.parser import parse as parse_date
from oauth2client.service_account import ServiceAccountCredentials
from dateutil.relativedelta import relativedelta

# ========== ВСТАВЬ СВОИ ДАННЫЕ СЮДА ==========
BOT_TOKEN = "ТВОЙ_ТОКЕН_ОТ_BOTFATHER"          # например "123456:ABC..."
ALLOWED_USERS = [8072946004, 5341684705]        # ID пользователей (можно поменять)

GOOGLE_CREDENTIALS_JSON = """
{
  "type": "service_account",
  "project_id": "...",
  "private_key_id": "...",
  "private_key": "-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n",
  "client_email": "...",
  "client_id": "...",
  "auth_uri": "https://accounts.google.com/o/oauth2/auth",
  "token_uri": "https://oauth2.googleapis.com/token",
  "auth_provider_x509_cert_url": "https://www.googleapis.com/oauth2/v1/certs",
  "client_x509_cert_url": "..."
}
"""
# =============================================

SHEET_NAME = "FinTrack"
SHEET_FAMILY = "Семья"
SHEET_WORK = "Работа"
SHEET_SUPPLIERS = "Поставщики"
SHEET_CLIENTS = "Клиенты"

FAMILY_CATEGORIES = ["🍎 Продукты", "🚗 Транспорт", "🏥 Здоровье", "👗 Одежда", "🎉 Развлечения", "💡 Прочее"]
WORK_CATEGORIES = ["🚛 Фура", "👷 Грузчики", "🏠 Аренда", "💰 Зарплата", "📦 Товар", "🔧 Прочее"]
SUPPLIER_TYPES = ["📥 Приход (долг)", "📤 Расход (оплата)"]
CLIENT_TYPES = ["📥 Начислено (долг клиента)", "📤 Оплачено (приход от клиента)"]

MAIN_SHEETS = ["👨‍👩‍👧‍👦 Семья", "💼 Работа", "📦 Поставщики", "🧾 Клиенты"]
TYPE_BUTTONS = ["💸 Расход", "💰 Приход"]

# Авторизация Google Sheets
scope = ["https://spreadsheets.google.com/feeds", "https://www.googleapis.com/auth/drive"]
creds_dict = json.loads(GOOGLE_CREDENTIALS_JSON)
creds = ServiceAccountCredentials.from_json_keyfile_dict(creds_dict, scope)
gs_client = gspread.authorize(creds)
sheet = gs_client.open(SHEET_NAME)
ws_family = sheet.worksheet(SHEET_FAMILY)
ws_work = sheet.worksheet(SHEET_WORK)
ws_suppliers = sheet.worksheet(SHEET_SUPPLIERS)
ws_clients = sheet.worksheet(SHEET_CLIENTS)

# Состояния FSM
class ExpenseForm(StatesGroup):
    waiting_for_sheet = State()
    waiting_for_type = State()
    waiting_for_supplier_name = State()
    waiting_for_supplier_type = State()
    waiting_for_client_name = State()
    waiting_for_client_type = State()
    waiting_for_category = State()
    waiting_for_description = State()
    waiting_for_date = State()
    waiting_for_edit_field = State()
    waiting_for_edit_value = State()

# Клавиатуры
def get_sheet_keyboard():
    builder = ReplyKeyboardBuilder()
    for s in MAIN_SHEETS:
        builder.add(KeyboardButton(text=s))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True, one_time_keyboard=True)

def get_type_keyboard():
    builder = ReplyKeyboardBuilder()
    for t in TYPE_BUTTONS:
        builder.add(KeyboardButton(text=t))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True, one_time_keyboard=True)

def get_category_keyboard(cats):
    builder = ReplyKeyboardBuilder()
    for cat in cats:
        builder.add(KeyboardButton(text=cat))
    builder.add(KeyboardButton(text="➕ Другая (ввести свою)"))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True, one_time_keyboard=True)

def get_supplier_type_keyboard():
    builder = ReplyKeyboardBuilder()
    for t in SUPPLIER_TYPES:
        builder.add(KeyboardButton(text=t))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True, one_time_keyboard=True)

def get_client_type_keyboard():
    builder = ReplyKeyboardBuilder()
    for t in CLIENT_TYPES:
        builder.add(KeyboardButton(text=t))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True, one_time_keyboard=True)

def get_skip_keyboard():
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="Пропустить"))
    return builder.as_markup(resize_keyboard=True, one_time_keyboard=True)

def get_yes_no_keyboard():
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="Да, сегодня"), KeyboardButton(text="Нет, изменить дату"))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True, one_time_keyboard=True)

def get_edit_field_keyboard():
    builder = ReplyKeyboardBuilder()
    builder.add(KeyboardButton(text="Сумма"), KeyboardButton(text="Категория"), KeyboardButton(text="Описание"))
    builder.adjust(2)
    return builder.as_markup(resize_keyboard=True, one_time_keyboard=True)

def auth_check(message):
    return message.from_user.id in ALLOWED_USERS

LAST_RECORD = {}
dp = Dispatcher(storage=MemoryStorage())

# ---------- Обработчики ----------
@dp.message(Command("start"))
async def cmd_start(message, state):
    if not auth_check(message):
        await message.answer("⛔ Доступ запрещён.")
        return
    await state.clear()
    await message.answer(
        "Привет! Я бот для учёта финансов.\n"
        "Просто отправь сумму, чтобы начать запись.\n\n"
        "Команды:\n"
        "/today – итоги за сегодня\n"
        "/month ММ.ГГГГ – итоги за месяц\n"
        "/debts – долги поставщиков и клиентов\n"
        "/undo – удалить последнюю запись\n"
        "/edit – изменить последнюю запись",
        reply_markup=ReplyKeyboardRemove()
    )

@dp.message(lambda msg: msg.text and msg.text.replace('.', '', 1).isdigit())
async def amount_received(message, state):
    if not auth_check(message): return
    await state.update_data(amount=float(message.text))
    await state.set_state(ExpenseForm.waiting_for_sheet)
    await message.answer("Куда записать?", reply_markup=get_sheet_keyboard())

@dp.message(ExpenseForm.waiting_for_sheet, F.text.in_(MAIN_SHEETS))
async def sheet_chosen(message, state):
    choice = message.text
    await state.update_data(sheet=choice)

    if choice == "📦 Поставщики":
        await state.set_state(ExpenseForm.waiting_for_supplier_name)
        await message.answer("Имя поставщика:", reply_markup=ReplyKeyboardRemove())
    elif choice == "🧾 Клиенты":
        await state.set_state(ExpenseForm.waiting_for_client_name)
        await message.answer("Имя клиента:", reply_markup=ReplyKeyboardRemove())
    elif choice == "👨‍👩‍👧‍👦 Семья":
        await state.update_data(expense_type="💸 Расход")
        await state.set_state(ExpenseForm.waiting_for_category)
        await message.answer("Категория расхода:", reply_markup=get_category_keyboard(FAMILY_CATEGORIES))
    else:  # Работа
        await state.set_state(ExpenseForm.waiting_for_type)
        await message.answer("Это приход или расход?", reply_markup=get_type_keyboard())

@dp.message(ExpenseForm.waiting_for_type, F.text.in_(TYPE_BUTTONS))
async def type_chosen(message, state):
    etype = message.text
    await state.update_data(expense_type=etype)
    if etype == "💰 Приход":
        await state.update_data(category="💰 Приход")
        await state.set_state(ExpenseForm.waiting_for_description)
        await message.answer("Описание (можно пропустить):", reply_markup=get_skip_keyboard())
    else:
        await state.set_state(ExpenseForm.waiting_for_category)
        await message.answer("Категория расхода:", reply_markup=get_category_keyboard(WORK_CATEGORIES))

@dp.message(ExpenseForm.waiting_for_supplier_name)
async def supplier_name_entered(message, state):
    await state.update_data(supplier=message.text.strip())
    await state.set_state(ExpenseForm.waiting_for_supplier_type)
    await message.answer("Тип операции:", reply_markup=get_supplier_type_keyboard())

@dp.message(ExpenseForm.waiting_for_supplier_type, F.text.in_(SUPPLIER_TYPES))
async def supplier_type_chosen(message, state):
    await state.update_data(supplier_type=message.text)
    await state.set_state(ExpenseForm.waiting_for_description)
    await message.answer("Описание (можно пропустить):", reply_markup=get_skip_keyboard())

@dp.message(ExpenseForm.waiting_for_client_name)
async def client_name_entered(message, state):
    await state.update_data(client=message.text.strip())
    await state.set_state(ExpenseForm.waiting_for_client_type)
    await message.answer("Тип операции:", reply_markup=get_client_type_keyboard())

@dp.message(ExpenseForm.waiting_for_client_type, F.text.in_(CLIENT_TYPES))
async def client_type_chosen(message, state):
    await state.update_data(client_type=message.text)
    await state.set_state(ExpenseForm.waiting_for_description)
    await message.answer("Описание (можно пропустить):", reply_markup=get_skip_keyboard())

@dp.message(ExpenseForm.waiting_for_category)
async def category_chosen(message, state):
    cat = message.text
    if cat == "➕ Другая (ввести свою)":
        await message.answer("Введите свою категорию:", reply_markup=ReplyKeyboardRemove())
        return
    await state.update_data(category=cat)
    await state.set_state(ExpenseForm.waiting_for_description)
    await message.answer("Описание (можно пропустить):", reply_markup=get_skip_keyboard())

@dp.message(ExpenseForm.waiting_for_description)
async def description_entered(message, state):
    if message.text == "Пропустить":
        desc = ""
    else:
        desc = message.text.strip()
    await state.update_data(description=desc)
    await state.set_state(ExpenseForm.waiting_for_date)
    await message.answer("Записать сегодняшним числом или изменить?", reply_markup=get_yes_no_keyboard())

@dp.message(ExpenseForm.waiting_for_date, F.text == "Да, сегодня")
async def date_today(message, state):
    await save_record(state, date.today().strftime("%d.%m.%Y"), message.from_user.id)
    await state.clear()
    await message.answer("✅ Запись сохранена!", reply_markup=ReplyKeyboardRemove())

@dp.message(ExpenseForm.waiting_for_date, F.text == "Нет, изменить дату")
async def date_change_request(message, state):
    await message.answer("Введите дату в формате ДД.ММ.ГГГГ:", reply_markup=ReplyKeyboardRemove())

@dp.message(ExpenseForm.waiting_for_date)
async def custom_date_entered(message, state):
    try:
        dt = parse_date(message.text, dayfirst=True)
    except:
        await message.answer("Неверный формат даты.")
        return
    await save_record(state, dt.strftime("%d.%m.%Y"), message.from_user.id)
    await state.clear()
    await message.answer("✅ Запись сохранена!", reply_markup=ReplyKeyboardRemove())

# ---------- Сохранение ----------
async def save_record(state, date_str, user_id):
    data = await state.get_data()
    choice = data['sheet']
    amount = data['amount']
    saved_row = None

    if choice == "📦 Поставщики":
        supplier = data['supplier']
        stype = data['supplier_type']
        desc = data.get('description', '')
        row = [date_str, supplier, str(amount), stype, desc, ""]
        ws_suppliers.append_row(row)
        saved_row = len(ws_suppliers.col_values(1))
        recalc_supplier_debt(supplier)

    elif choice == "🧾 Клиенты":
        client = data['client']
        ctype = data['client_type']
        desc = data.get('description', '')
        row = [date_str, client, str(amount), ctype, desc, ""]
        ws_clients.append_row(row)
        saved_row = len(ws_clients.col_values(1))
        recalc_client_debt(client)

    elif choice == "👨‍👩‍👧‍👦 Семья":
        exp_type = data.get('expense_type', '💸 Расход')
        cat = data['category']
        desc = data.get('description', '')
        row = [date_str, str(amount), exp_type, cat, desc]
        ws_family.append_row(row)
        saved_row = len(ws_family.col_values(1))

    elif choice == "💼 Работа":
        etype = data['expense_type']
        cat = data['category']
        desc = data.get('description', '')
        if etype == "💰 Приход":
            col_a = ws_work.col_values(1)
            first_empty = len(col_a) + 1
            for j, val in enumerate([date_str, str(amount), cat, desc]):
                ws_work.update_cell(first_empty, j+1, val)
            saved_row = first_empty
        else:
            col_f = ws_work.col_values(6)
            first_empty = len(col_f) + 1
            for j, val in enumerate([date_str, str(amount), cat, desc]):
                ws_work.update_cell(first_empty, j+6, val)
            saved_row = first_empty

    if saved_row:
        LAST_RECORD[user_id] = {
            "sheet": choice,
            "row": saved_row,
            "amount": amount,
            "date": date_str,
            "data": data
        }

# ---------- Пересчёт долгов ----------
def recalc_supplier_debt(supplier):
    records = ws_suppliers.get_all_records()
    total_in = total_out = 0.0
    for i, r in enumerate(records, start=2):
        if r['Поставщик'].strip().lower() == supplier.strip().lower():
            if 'Приход' in r['Тип']:
                total_in += float(r['Сумма операции'])
            else:
                total_out += float(r['Сумма операции'])
            ws_suppliers.update_cell(i, 6, total_in - total_out)

def recalc_client_debt(client):
    records = ws_clients.get_all_records()
    total_in = total_out = 0.0
    for i, r in enumerate(records, start=2):
        if r['Клиент'].strip().lower() == client.strip().lower():
            if 'Начислено' in r['Тип']:
                total_in += float(r['Сумма операции'])
            else:
                total_out += float(r['Сумма операции'])
            ws_clients.update_cell(i, 6, total_in - total_out)

# ---------- Статистика ----------
async def get_day_summary(day_str):
    day_dt = datetime.strptime(day_str, "%d.%m.%Y").date()
    fam_exp = sum(float(r['Сумма']) for r in ws_family.get_all_records()
                  if parse_date(r['Дата'], dayfirst=True).date() == day_dt and r['Тип'] == '💸 Расход')
    work_inc = sum(float(s) for d, s in zip(ws_work.col_values(1)[1:], ws_work.col_values(2)[1:])
                   if d and s and parse_date(d, dayfirst=True).date() == day_dt)
    work_exp = sum(float(s) for d, s in zip(ws_work.col_values(6)[1:], ws_work.col_values(7)[1:])
                   if d and s and parse_date(d, dayfirst=True).date() == day_dt)
    msg = f"📅 Итоги за {day_str}:\n"
    if fam_exp: msg += f"👨‍👩‍👧‍👦 Семья (расходы): {fam_exp:.2f} руб.\n"
    if work_inc: msg += f"💼 Работа (приходы): {work_inc:.2f} руб.\n"
    if work_exp: msg += f"💼 Работа (расходы): {work_exp:.2f} руб.\n"
    return msg or "Сегодня записей нет."

async def get_month_summary(start_date, end_date):
    fam_exp = sum(float(r['Сумма']) for r in ws_family.get_all_records()
                  if start_date <= parse_date(r['Дата'], dayfirst=True).date() <= end_date and r['Тип'] == '💸 Расход')
    work_inc = sum(float(s) for d, s in zip(ws_work.col_values(1)[1:], ws_work.col_values(2)[1:])
                   if d and s and start_date <= parse_date(d, dayfirst=True).date() <= end_date)
    work_exp = sum(float(s) for d, s in zip(ws_work.col_values(6)[1:], ws_work.col_values(7)[1:])
                   if d and s and start_date <= parse_date(d, dayfirst=True).date() <= end_date)
    msg = f"📅 Итоги за {start_date.strftime('%m.%Y')}:\n"
    if fam_exp: msg += f"👨‍👩‍👧‍👦 Семья (расходы): {fam_exp:.2f} руб.\n"
    if work_inc: msg += f"💼 Работа (приходы): {work_inc:.2f} руб.\n"
    if work_exp: msg += f"💼 Работа (расходы): {work_exp:.2f} руб.\n"
    return msg or "За данный месяц записей нет."

# ---------- Команды ----------
@dp.message(Command("debts"))
async def show_debts(message, state):
    await state.clear()
    if not auth_check(message): return
    sup = {}
    for r in ws_suppliers.get_all_records():
        n = r['Поставщик'].strip()
        amt = float(r['Сумма операции'])
        sup[n] = sup.get(n, 0) + (amt if 'Приход' in r['Тип'] else -amt)
    cli = {}
    for r in ws_clients.get_all_records():
        n = r['Клиент'].strip()
        amt = float(r['Сумма операции'])
        cli[n] = cli.get(n, 0) + (amt if 'Начислено' in r['Тип'] else -amt)
    msg = "📊 Поставщики:\n" + "\n".join(f"{k}: {v} руб." for k,v in sup.items()) or "📊 Поставщики: нет данных"
    msg += "\n\n📊 Клиенты:\n" + "\n".join(f"{k}: {v} руб." for k,v in cli.items()) or "📊 Клиенты: нет данных"
    await message.answer(msg)

@dp.message(Command("today"))
async def today_stats(message, state):
    await state.clear()
    if not auth_check(message): return
    await message.answer(await get_day_summary(date.today().strftime("%d.%m.%Y")))

@dp.message(Command("month"))
async def month_stats(message, state):
    await state.clear()
    if not auth_check(message): return
    args = message.text.split()
    if len(args) < 2:
        now = date.today()
        start = now.replace(day=1)
        end = start + relativedelta(months=1) - timedelta(days=1)
    else:
        try:
            m, y = map(int, args[1].split('.'))
            start = date(y, m, 1)
            end = start + relativedelta(months=1) - timedelta(days=1)
        except:
            await message.answer("Формат: /month ММ.ГГГГ")
            return
    await message.answer(await get_month_summary(start, end))

@dp.message(Command("undo"))
async def undo_last(message, state):
    await state.clear()
    if not auth_check(message): return
    uid = message.from_user.id
    if uid not in LAST_RECORD:
        await message.answer("Нет последней записи для удаления.")
        return
    rec = LAST_RECORD.pop(uid)
    try:
        if rec['sheet'] == "📦 Поставщики": ws_suppliers.delete_rows(rec['row'])
        elif rec['sheet'] == "🧾 Клиенты": ws_clients.delete_rows(rec['row'])
        elif rec['sheet'] == "👨‍👩‍👧‍👦 Семья": ws_family.delete_rows(rec['row'])
        elif rec['sheet'] == "💼 Работа": ws_work.delete_rows(rec['row'])
        await message.answer(f"🗑️ Удалено: {rec['date']}, {rec['amount']} руб.")
    except Exception as e:
        await message.answer(f"Ошибка при удалении: {e}")

@dp.message(Command("edit"))
async def edit_last(message, state):
    await state.clear()
    if not auth_check(message): return
    uid = message.from_user.id
    if uid not in LAST_RECORD:
        await message.answer("Нет последней записи для редактирования.")
        return
    await state.set_state(ExpenseForm.waiting_for_edit_field)
    await message.answer("Что будем менять?", reply_markup=get_edit_field_keyboard())

@dp.message(ExpenseForm.waiting_for_edit_field, F.text.in_(["Сумма", "Категория", "Описание"]))
async def edit_field_chosen(message, state):
    await state.update_data(edit_field=message.text)
    await state.set_state(ExpenseForm.waiting_for_edit_value)
    await message.answer(f"Введите новое значение для «{message.text}»:", reply_markup=ReplyKeyboardRemove())

@dp.message(ExpenseForm.waiting_for_edit_value)
async def edit_value_entered(message, state):
    uid = message.from_user.id
    if uid not in LAST_RECORD:
        await state.clear()
        await message.answer("Запись устарела, редактирование невозможно.")
        return
    field = (await state.get_data())['edit_field']
    new_val = message.text.strip()
    rec = LAST_RECORD[uid]
    sheet_name = rec['sheet']
    row = rec['row']
    try:
        if sheet_name == "📦 Поставщики":
            ws = ws_suppliers
            col = {"Сумма":3, "Категория":4, "Описание":5}.get(field)
        elif sheet_name == "🧾 Клиенты":
            ws = ws_clients
            col = {"Сумма":3, "Категория":4, "Описание":5}.get(field)
        elif sheet_name == "👨‍👩‍👧‍👦 Семья":
            ws = ws_family
            col = {"Сумма":2, "Категория":4, "Описание":5}.get(field)
        elif sheet_name == "💼 Работа":
            ws = ws_work
            if rec['data'].get('expense_type') == "💰 Приход":
                col = {"Сумма":2, "Описание":4}.get(field)
            else:
                col = {"Сумма":7, "Описание":9}.get(field)
        if col:
            ws.update_cell(row, col, new_val)
            await message.answer("✅ Запись обновлена.")
        else:
            await message.answer("⚠️ Редактирование этого поля не поддерживается для данной записи.")
    except Exception as e:
        await message.answer(f"Ошибка: {e}")
    await state.clear()

# ---------- Запуск ----------
async def main():
    logging.basicConfig(level=logging.INFO)
    bot = Bot(token=BOT_TOKEN)
    await dp.start_polling(bot)

if __name__ == "__main__":
    asyncio.run(main())