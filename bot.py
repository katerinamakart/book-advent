import os, json, sqlite3, logging
from pathlib import Path
from datetime import datetime, time
from zoneinfo import ZoneInfo
from urllib.parse import quote
from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K, Update, WebAppInfo
from telegram.ext import Application, CommandHandler, CallbackQueryHandler, ContextTypes
logging.basicConfig(level=logging.INFO)
ROOT=Path(__file__).parent
BOOKS=json.loads((ROOT/'books.json').read_text(encoding='utf-8'))
TZ=ZoneInfo('Europe/Moscow')
SITE='https://katerinamakart.github.io/book-advent/start.html'
DB=sqlite3.connect(os.environ.get('DB_PATH',str(ROOT/'progress.sqlite3')))
DB.execute('CREATE TABLE IF NOT EXISTS progress(chat INTEGER PRIMARY KEY, day INTEGER NOT NULL, reminders INTEGER NOT NULL, last_date TEXT NOT NULL, mode TEXT NOT NULL)')
DB.commit()
def now(): return datetime.now(TZ)
def available(): return max(0,min(24,(now().date()-datetime(2026,12,8).date()).days+1))
def get(chat): return DB.execute('SELECT day, reminders, last_date, mode FROM progress WHERE chat=?',(chat,)).fetchone()
def put(chat,day,reminders,mode):
    DB.execute('INSERT OR REPLACE INTO progress VALUES(?,?,?,?,?)',(chat,day,reminders,now().date().isoformat(),mode)); DB.commit()
def keyboard(*rows): return K([list(r) for r in rows])
async def start(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    if update.effective_chat.type!='private': return
    chat=update.effective_chat.id
    row=get(chat)
    if row:
        await update.message.reply_text('🎄 С возвращением! Продолжим чтение?',reply_markup=keyboard((B('📖 Моё окошко',web_app=WebAppInfo(url=SITE+'?day='+str(row[0]))),),(B('➡️ Следующее окошко',callback_data='next:'+str(row[0])),),(B('🔔 Настроить напоминания',callback_data='toggle'),)))
    else:
        await update.message.reply_text('Когда начнём? 🎄\n\n24 книжных окошка с 8 по 31 декабря. Каждый день — новая зимняя история, книга и идея для семейного просмотра.',reply_markup=keyboard((B('🚀 Начать сейчас',callback_data='start:free'),),(B('📅 Вместе со всеми',callback_data='start:calendar'),)))
async def announce(ctx,chat,day,reminders,mode):
    if day<1:
        await ctx.bot.send_message(chat,'Первое окошко откроется 8 декабря. 🎄'); return
    b=BOOKS[day-1]
    await ctx.bot.send_message(chat,f'🎄 Окошко {day} из 24\n\n{b["title"]}\n{b["author"]} · {b["age"]}\n\n{b["story"]}\n\n'+('Следующее напоминание — завтра в 11:00 по Москве.' if reminders and day<24 else 'Приятного семейного чтения!'),reply_markup=keyboard((B(f'📖 Открыть окошко {day}',web_app=WebAppInfo(url=SITE+'?day='+str(day))),),(B('➡️ Следующее окошко',callback_data=f'next:{day}'),),(B('🔕 Не напоминать' if reminders else '🔔 Напоминать',callback_data='toggle'),)))
async def opened(ctx,chat,day):
    if not 1<=day<=24: return
    b=BOOKS[day-1]
    link=b.get('ozon_url') or 'https://www.ozon.ru/search/?text='+quote(b['title']+' '+b['author'])
    msg=f'📚 {b["title"]}\n{b["author"]} · {b["age"]}\n\nЗнакомство с историей (пересказ)\n{b["story"]}\n\n💬 Вопрос ребёнку: {b["question"]}\n\n🎬 Что посмотреть: {b["film"]}'
    rows=[(B('🛒 '+('Купить на Ozon' if b.get('ozon_url') else 'Найти на Ozon'),url=link),)]
    if b.get('film_url'): rows.append((B('🎬 Смотреть',url=b['film_url']),))
    rows.append((B('➡️ Следующее окошко',callback_data=f'next:{day}'),))
    if b.get('cover_url'):
        try:
            await ctx.bot.send_photo(chat,b['cover_url'],caption=msg,reply_markup=keyboard(*rows)); return
        except Exception: logging.warning('Cover unavailable for day %s',day)
    await ctx.bot.send_message(chat,msg,reply_markup=keyboard(*rows))
async def click(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    q=update.callback_query; await q.answer()
    chat=update.effective_chat.id
    if update.effective_chat.type!='private': return
    action=q.data; row=get(chat)
    if action.startswith('start:'):
        if row: await announce(ctx,chat,row[0],row[1],row[3]); return
        mode=action.split(':')[1]; day=1 if mode=='free' else min(1,available())
        put(chat,day,1,mode); await announce(ctx,chat,day,1,mode); return
    if not row:
        await q.message.reply_text('Начните с команды /start.'); return
    day,reminders,last,mode=row
    if action=='toggle':
        DB.execute('UPDATE progress SET reminders=? WHERE chat=?',(1-reminders,chat)); DB.commit()
        await q.message.reply_text('🔔 Напоминания включены.' if not reminders else '🔕 Напоминания выключены.'); return
    if action.startswith('open:'):
        requested=int(action.split(':')[1])
        if requested<=day: await opened(ctx,chat,requested)
        return
    if action.startswith('next:'):
        old=int(action.split(':')[1])
        if old<day: await announce(ctx,chat,day,reminders,mode); return
        if day>=24: await q.message.reply_text('🎉 Все 24 окошка открыты! С Новым годом!'); return
        if mode=='calendar' and day+1>available():
            await q.message.reply_text('Следующее окошко откроется завтра. ❄️'); return
        put(chat,day+1,reminders,mode); await announce(ctx,chat,day+1,reminders,mode)
async def remind(ctx):
    for chat,day,reminders,last,mode in DB.execute('SELECT * FROM progress WHERE reminders=1 AND day<24').fetchall():
        if last>=now().date().isoformat() or (mode=='calendar' and day+1>available()): continue
        try:
            await announce(ctx,chat,day+1,reminders,mode); put(chat,day+1,reminders,mode)
        except Exception: logging.exception('Reminder failed for %s',chat)
def main():
    app=Application.builder().token(os.environ['BOT_TOKEN']).build()
    app.add_handler(CommandHandler('start',start))
    app.add_handler(CallbackQueryHandler(click,pattern=r'^(start:(free|calendar)|toggle|open:\d+|next:\d+)$'))
    app.job_queue.run_daily(remind,time(11,0,tzinfo=TZ))
    app.run_polling()
if __name__=='__main__': main()
