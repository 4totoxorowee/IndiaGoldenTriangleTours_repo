"""Telegram polling process; durable drafts and booking ownership checks."""
import json
import logging
import secrets
import os
import time
from dotenv import load_dotenv
from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters
from .db import ROOT, db, migrate
from .seed import seed
from .services import book, tour, tours, change_status

load_dotenv(ROOT/'.env')
logging.basicConfig(level=logging.WARNING,format='%(asctime)s %(levelname)s %(name)s %(message)s')
logging.getLogger('httpx').setLevel(logging.WARNING)

def draft(uid,data=None):
    with db() as c:
        if data is not None:
            c.execute('INSERT INTO drafts VALUES(?,?,?) ON CONFLICT(tg_id) DO UPDATE SET data=excluded.data,updated=excluded.updated',(uid,json.dumps(data,ensure_ascii=False),int(time.time())))
            return data
        row=c.execute('SELECT data FROM drafts WHERE tg_id=? AND updated>?',(uid,int(time.time())-86400)).fetchone()
    return json.loads(row['data']) if row else None

def own(uid,booking):
    with db() as c:
        row=c.execute('SELECT * FROM bookings WHERE id=? AND tg_id=?',(booking,uid)).fetchone()
    return dict(row) if row else None

async def start(update:Update,ctx:ContextTypes.DEFAULT_TYPE):
    uid=update.effective_user.id
    if ctx.args and ctx.args[0].startswith('admin_'):
        path=ROOT/'data/admin-pairing.json'
        try:
            pairing=json.loads(path.read_text(encoding='utf-8'))
            valid=pairing['expires']>time.time() and secrets.compare_digest(pairing['token'],ctx.args[0])
        except (FileNotFoundError,ValueError,KeyError):valid=False
        if not valid:
            await update.message.reply_text('Ссылка подключения администратора недействительна или уже использована.');return
        from dotenv import set_key
        set_key(str(ROOT/'.env'),'TELEGRAM_ADMIN_ID',str(uid))
        os.environ['TELEGRAM_ADMIN_ID']=str(uid)
        path.unlink(missing_ok=True)
        await update.message.reply_text('Готово! Уведомления о новых заявках будут приходить вам лично в этот чат. Ваш Telegram ID: '+str(uid)+'\nТеперь можно открыть тур на сайте и пройти бронирование.');return
    if not ctx.args:
        listing='\n'.join(t['title']+'\n'+os.getenv('SITE_URL','http://127.0.0.1:8000')+'/tours/'+t['id'] for t in tours())
        await update.message.reply_text('Добро пожаловать в India Golden Triangle Tours! Выберите путешествие на сайте и нажмите «Забронировать тур».\n\n'+listing+'\n\n/id — ваш Telegram ID\n/my — мои заявки\n/cancel — остановить заполнение\n/edit НОМЕР — изменить заявку\n/cancel_booking НОМЕР — отменить заявку')
        return
    with db() as c: link=c.execute('SELECT * FROM links WHERE token=? AND created>?',(ctx.args[0],int(time.time())-7*86400)).fetchone()
    if not link:
        await update.message.reply_text('Ссылка устарела. Откройте программу на сайте и перейдите в бот заново.'); return
    t=tour(link['tour'])
    if not t:
        await update.message.reply_text('Тур сейчас недоступен. Выберите другую программу на сайте.'); return
    data=dict(tour=t['id'],stage='date',source=link['source'],visitor=link['visitor'])
    draft(uid,data)
    dates=t['dates'] or ['Согласовать дату']
    await update.message.reply_text('Ваше путешествие: '+t['title']+'\nВыберите дату. Если даты пока не объявлены, согласуем их лично.',reply_markup=ReplyKeyboardMarkup([[d] for d in dates],one_time_keyboard=True,resize_keyboard=True))

async def identity(update,ctx): await update.message.reply_text('Ваш Telegram ID: '+str(update.effective_user.id))

async def cancel(update,ctx):
    with db() as c: c.execute('DELETE FROM drafts WHERE tg_id=?',(update.effective_user.id,))
    await update.message.reply_text('Заполнение остановлено. Уже созданные заявки сохранены; посмотреть их можно командой /my.',reply_markup=ReplyKeyboardRemove())

async def my(update,ctx):
    with db() as c: rows=c.execute('SELECT * FROM bookings WHERE tg_id=? ORDER BY created DESC LIMIT 20',(update.effective_user.id,)).fetchall()
    labels={'new':'Новая','contacted':'Связались с вами','confirmed':'Подтверждена','cancelled':'Отменена'}
    await update.message.reply_text('\n\n'.join(f"№ {r['id']} · {labels[r['status']]}\n{r['departure']}, {r['people']} чел.\nИзменить: /edit {r['id']}\nОтменить: /cancel_booking {r['id']}" for r in rows) or 'Заявок пока нет.')

async def cancel_booking(update,ctx):
    row=own(update.effective_user.id,ctx.args[0].upper()) if ctx.args else None
    if not row: await update.message.reply_text('Заявка не найдена. /my — ваши заявки.'); return
    change_status(row['id'],'cancelled','telegram:'+str(update.effective_user.id))
    await update.message.reply_text('Заявка № '+row['id']+' отменена.')

async def edit(update,ctx):
    row=own(update.effective_user.id,ctx.args[0].upper()) if ctx.args else None
    if not row or row['status']=='cancelled': await update.message.reply_text('Доступная для изменения заявка не найдена.'); return
    draft(update.effective_user.id,dict(tour=row['tour'],stage='date',source=row['source'],visitor=row['visitor'],edit_id=row['id']))
    t=tour(row['tour'])
    if not t: await update.message.reply_text('Программа сейчас недоступна. Свяжитесь с организатором.'); return
    await update.message.reply_text('Укажите новую дату:',reply_markup=ReplyKeyboardMarkup([[d] for d in (t['dates'] or ['Согласовать дату'])],resize_keyboard=True))

async def message(update,ctx):
    uid=update.effective_user.id; data=draft(uid)
    if not data: await update.message.reply_text('Выберите тур на сайте или отправьте /start.'); return
    text=(update.message.text or '').strip(); stage=data['stage']; t=tour(data['tour'])
    if not t: await cancel(update,ctx); return
    if stage=='date':
        allowed=t['dates'] or ['Согласовать дату']
        if text not in allowed: await update.message.reply_text('Пожалуйста, выберите дату с клавиатуры.'); return
        data.update(departure=text,stage='people'); await update.message.reply_text('Сколько туристов? От 1 до '+str(t['group_size'])+'.',reply_markup=ReplyKeyboardRemove())
    elif stage=='people':
        if not text.isdigit() or not 1<=int(text)<=t['group_size']: await update.message.reply_text('Введите допустимое число туристов.'); return
        data.update(people=int(text),stage='name'); await update.message.reply_text('Как к вам обращаться?')
    elif stage=='name':
        if not 2<=len(text)<=120: await update.message.reply_text('Введите имя от 2 до 120 символов.'); return
        data.update(name=text,stage='contact'); await update.message.reply_text('Укажите телефон с кодом страны или Telegram username для связи.')
    elif stage=='contact':
        if not 5<=len(text)<=200: await update.message.reply_text('Проверьте контакт для связи.'); return
        data.update(contact=text,stage='confirm')
        await update.message.reply_text(f"Проверьте заявку:\n{t['title']}\nДата: {data['departure']}\nТуристов: {data['people']}\nИмя: {data['name']}\nКонтакт: {text}\n\nЭто заявка без списания денег. Наличие мест и итоговая стоимость подтверждаются организатором. Нажимая «Подтверждаю и согласен», вы соглашаетесь на обработку имени, контакта и параметров поездки для ответа на заявку. Срок хранения — {os.getenv('RETENTION_DAYS','90')} дней после завершения. Политика: {os.getenv('SITE_URL','http://127.0.0.1:8000')}/privacy\nДля исправлений — /edit_draft, для отказа — /cancel.",reply_markup=ReplyKeyboardMarkup([['Подтверждаю и согласен']],resize_keyboard=True))
    elif stage=='confirm':
        if text!='Подтверждаю и согласен': await update.message.reply_text('Подтвердите заявку кнопкой или отправьте /edit_draft.'); return
        data['consent']=True
        try:
            if data.get('edit_id'):
                booking=data['edit_id']
                row=own(uid,booking)
                if not row or row['status']=='cancelled': raise ValueError('Заявка уже отменена.')
                if t.get('seats') is not None and data['people']>t['seats']+(row['people'] if row['status']=='confirmed' else 0): raise ValueError('Недостаточно мест.')
                change_status(booking,'new','telegram:'+str(uid))
                with db() as c:
                    c.execute('UPDATE bookings SET departure=?,people=?,name=?,contact=?,updated=CURRENT_TIMESTAMP WHERE id=? AND tg_id=?',(data['departure'],data['people'],data['name'],data['contact'],booking,uid))
                    c.execute('DELETE FROM drafts WHERE tg_id=?',(uid,))
            else: booking=book(uid,data)
        except ValueError as e: await update.message.reply_text(str(e)+' /edit_draft — изменить данные.'); return
        await update.message.reply_text('Заявка № '+booking+' принята. Статус: новая. Организатор свяжется с вами для уточнения деталей. /my — посмотреть статус.',reply_markup=ReplyKeyboardRemove())
        admin=os.getenv('TELEGRAM_ADMIN_ID')
        if admin:
            try: await ctx.bot.send_message(int(admin),f"Заявка № {booking}\n{t['title']}\n{data['departure']} · {data['people']} чел.\n{data['name']}\n{data['contact']}\nОткройте административную панель для обработки.")
            except Exception: logging.warning('Administrator notification failed for booking %s; booking is saved.',booking)
        return
    draft(uid,data)

async def edit_draft(update,ctx):
    data=draft(update.effective_user.id)
    if not data: await update.message.reply_text('Нет незавершённой заявки.'); return
    data['stage']='date'; draft(update.effective_user.id,data)
    t=tour(data['tour'])
    await update.message.reply_text('Выберите дату заново:',reply_markup=ReplyKeyboardMarkup([[d] for d in (t['dates'] or ['Согласовать дату'])],resize_keyboard=True))

def run():
    migrate(); seed()
    token=os.getenv('TELEGRAM_BOT_TOKEN')
    if not token:
        print('Telegram token is not configured; website can run independently.'); return
    async def ready(application):
        print('Bot connected: @'+application.bot.username,flush=True)
    app=Application.builder().token(token).concurrent_updates(False).post_init(ready).build()
    for name,handler in [('start',start),('id',identity),('my',my),('cancel',cancel),('edit',edit),('edit_draft',edit_draft),('cancel_booking',cancel_booking)]: app.add_handler(CommandHandler(name,handler))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND,message))
    app.run_polling(drop_pending_updates=False)

if __name__=='__main__': run()
