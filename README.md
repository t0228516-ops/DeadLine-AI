# 🥪 SnackHub Aktau — Telegram Боты мен Mini App

**SnackHub Aktau** сэндвич дәмханасына арналған толық жұмыс істейтін Telegram боты (aiogram 3) және мобильді WebApp / Mini App (aiohttp + SQLite + фреймворксіз HTML/CSS/JS).

---

## 📁 Файлдар құрылымы

```text
snackhub_aktau/
├── main.py            # Бот пен aiohttp серверді бірге іске қосу нүктесі
├── config.py          # .env файлынан баптауларды оқу және тексеру
├── database.py        # SQLite дерекқоры (orders, order_items)
├── security.py        # Telegram initData HMAC-SHA256 тексеру, серверлік баға есептеу
├── menu_loader.py     # menu.json файлын оқу (өзгерісті автоматты жаңартады)
├── bot.py             # /start, /orders және әкімші статус батырмалары
├── webapp_api.py      # Mini App REST API (/api/menu, /api/orders, /api/orders/my)
├── menu.json          # Дәмхана деректері, мәзір, бағалар, мекенжай, телефон
├── .env.example       # Құпия баптаулар үлгісі
├── requirements.txt   # Python кітапханалары
├── start_termux.sh    # Termux-та cloudflared + ботты 1 командамен қосу скрипті
├── tests/
│   └── test_app.py    # Қауіпсіздік пен API автоматты тесттері
└── webapp/
    ├── index.html     # Mini App HTML (қазақ тілінде)
    ├── styles.css     # Қызыл-сары-ақ мобильді дизайн
    ├── app.js         # Себет, валидация, тапсырыстар логикасы
    └── images/        # Тағамдардың суреттері (.svg немесе өз .jpg/.png фотоларыңыз)
```

---

## 📱 Android Termux-та іске қосу нұсқаулығы

### 1-қадам. Пакеттерді орнату
Termux-та төмендегі командаларды орындаңыз:
```bash
pkg update && pkg upgrade -y
pkg install python cloudflared -y
```

### 2-қадам. Жоба папкасына өтіп, Python кітапханаларын орнату
```bash
cd ~/snackhub_aktau
pip install -r requirements.txt
```

### 3-қадам. `.env` файлын жасау және толтыру
```bash
cp .env.example .env
nano .env
```
Ішіндегі міндетті өрістерді өз деректеріңізбен ауыстырыңыз:
- `BOT_TOKEN` — Telegram-да `@BotFather` арқылы жасалған бот токені
- `ADMIN_ID` — Әкімшінің Telegram ID нөмірі (`@userinfobot` ботынан алуға болады; бірнеше әкімші болса үтір арқылы: `123456789,987654321`)
- `WEBAPP_URL` — Cloudflared берген `https://....trycloudflare.com` сілтемесі

Сақтау үшін `nano` ішінде: `Ctrl + O`, `Enter`, содан кейін `Ctrl + X`.

---

### 4-қадам. Іске қосу

#### А) Ең оңай тәсіл (1 командамен — автоматты туннель)
```bash
chmod +x ~/snackhub_aktau/start_termux.sh
~/snackhub_aktau/start_termux.sh
```
Бұл скрипт:
1. `cloudflared tunnel` іске қосады;
2. Алынған `https://....trycloudflare.com` сілтемесін `.env` ішіндегі `WEBAPP_URL`-ға автоматты жазады;
3. `python3 main.py` арқылы Mini App сервері мен Telegram ботын қосады.

#### Ә) Қолмен іске қосу (2 Termux терезесінде)
**1-терезеде** HTTPS туннельді ашыңыз:
```bash
cloudflared tunnel --url http://127.0.0.1:8080
```
Экранда шыққан `https://xxxxx.trycloudflare.com` сілтемесін көшіріп, `.env` файлындағы `WEBAPP_URL=` жолына қойыңыз.

**2-терезеде** бот пен серверді іске қосыңыз:
```bash
cd ~/snackhub_aktau
python3 main.py
```

> 💡 **Кеңес:** Termux фондық режимде ұйықтап қалмауы үшін `termux-wake-lock` командасын іске қосып қойыңыз.

---

## ✏️ Мәзір, баға, мекенжай мен телефонды қайдан ауыстырамын?

Барлық дәмхана деректері **бір ғана файлда** — `~/snackhub_aktau/menu.json` файлында орналасқан!
Файлды өңдеп сақтасаңыз, **ботты қайта қосудың да қажеті жоқ** — сервер өзгерісті автоматты түрде оқиды.

```bash
nano ~/snackhub_aktau/menu.json
```

### 1. Мекенжай, телефон, жұмыс уақыты және жеткізу бағасы (`cafe` бөлімі)
`menu.json` файлының басындағы `"cafe"` нысанында ауыстырыңыз:
- `"address"` — Дәмхана мекенжайы
- `"landmark"` — Бағдар (жақын маңдағы нысан)
- `"work_hours"` — Жұмыс уақыты
- `"delivery_time"` — Орташа жеткізу уақыты
- `"delivery_zone"` — Жеткізу аймағы
- `"delivery_fee"` — Жеткізу бағасы (теңгемен, бүтін сан)
- `"free_delivery_from"` — Тегін жеткізу шегі (мысалы `5000`)
- `"min_order_amount"` — Ең төменгі тапсырыс сомасы
- `"phone"` және `"phone_raw"` — Телефон нөмірі (`+7 (7XX) ...` және `+77XXXXXXXXX`)
- `"whatsapp"`, `"instagram"`, `"telegram_support"`, `"map_2gis_url"`, `"map_google_url"` — Сілтемелер

### 2. Мәзір тағамдары мен бағалары (`items` бөлімі)
`menu.json` ішіндегі `"items"` тізімінде әр тағам келесі түрде жазылған:
```json
{
  "id": "club-chicken",
  "category": "sandwiches",
  "name": "Клаб Сэндвич тауықпен",
  "ingredients": "Қытырлақ тост наны, грильде піскен тауық төс еті...",
  "price": 1850,
  "weight": "260 г",
  "badge": "Хит",
  "image": "/images/club-chicken.svg",
  "available": true
}
```
- Бағаны өзгерту үшін `"price"` санын өзгертіңіз (бүтін сан, теңгемен).
- Тағамды уақытша жасыру үшін `"available": false` деп қойыңыз.
- **Шынайы фото қою үшін:** суретіңізді `webapp/images/` папкасына салыңыз (мысалы `club-chicken.jpg`), сосын `menu.json` ішінде `"image": "/images/club-chicken.jpg"` деп көрсетіңіз.

---

## 🔒 Қауіпсіздік шаралары

1. **Telegram `initData` тексеру:** Әрбір `POST /api/orders` және `GET /api/orders/my` сұранысында `X-Telegram-Init-Data` тақырыбы серверде `BOT_TOKEN` арқылы HMAC-SHA256 қолтаңбасымен және `auth_date` уақытымен тексеріледі.
2. **Серверлік баға есептеу:** Клиент серверге тек тағам `id` мен санын (`qty`) жібереді. Барлық баға, жеткізу ақысы және жалпы сома тек серверде `menu.json` бойынша есептеледі.
3. **Әкімші қорғауы:** `/orders` командасы және тапсырыс статусын өзгерту батырмалары тек `.env` файлындағы `ADMIN_ID` иелеріне ғана ашық.
