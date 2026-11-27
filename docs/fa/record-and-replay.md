# رکورد و Replay

هر مسابقه به‌صورت پیش‌فرض در یک فایل JSON ذخیره می‌شود و بعداً می‌توان آن را بدون اجرای هیچ Agentی دوباره پخش کرد.

---

## ۱. ضبط رکورد

### رفتار پیش‌فرض

با هر اجرا (گرافیکی یا headless) یک فایل با این نام ساخته می‌شود:

```
records/isola_env_record_YYYYMMDD_HHMMSS.json
```

مثال: `records/isola_env_record_20261127_143052.json`. زمان، لحظه‌ی شروع مسابقه است.

* پوشه‌ی `records` اگر نباشد خودکار ساخته می‌شود. این پوشه در `.gitignore` است.
* **هرگز فایلی بازنویسی نمی‌شود:** اگر فایلی با همان نام وجود داشته باشد، پسوند `_1`، `_2` و ... قبل از `.json` اضافه می‌شود. این قانون برای `--record-file` هم برقرار است.
* فایل بعد از **هر نوبت** از نو نوشته می‌شود (نه فقط در پایان)، به‌صورت اتمی: اول یک فایل موقت `.tmp` نوشته می‌شود و بعد جای فایل اصلی را می‌گیرد. پس فایل روی دیسک همیشه یا نسخه‌ی کامل قبلی است یا نسخه‌ی جدید؛ وسط نوشتن خراب نمی‌شود.
* اگر نوشتن رکورد ممکن نباشد (مسیر نامعتبر، دیسک پر، ...)، یک خط `[record] Could not write the record file ...` روی کنسول چاپ می‌شود، ضبط غیرفعال می‌شود و **مسابقه بدون وقفه ادامه پیدا می‌کند**.
* در پایان اجرا مسیر نهایی روی کنسول چاپ می‌شود: `Record saved to: records/isola_env_record_....json`.

### گزینه‌های ضبط

| گزینه | اثر |
|---|---|
| `--no-record` | رکوردی نوشته نمی‌شود |
| `--record-file PATH` | مسیر کامل فایل به‌جای نام خودکار |
| `--records-dir DIR` | پوشه‌ی رکوردهای خودکار (پیش‌فرض `records`) |

* `--record-file` بر `--records-dir` اولویت دارد.
* `--no-record` و `--record-file` با هم در خط فرمان خطا هستند (کد خروج ۲).

```bash
python isola.py                                    # records/isola_env_record_<time>.json
python isola.py --no-record                         # بدون رکورد
python isola.py --record-file my_game.json          # مسیر سفارشی
python isola.py --records-dir matches/week1          # matches/week1/isola_env_record_<time>.json
```

---

## ۲. ساختار فایل رکورد

```json
{
  "format_version": 1,
  "started_at": "2026-11-27T14:30:00",
  "finished_at": "2026-11-27T14:30:41",
  "settings": {
    "rows": 7,
    "cols": 7,
    "time_limit": 3.0,
    "max_no_progress": 30
  },
  "agents": {
    "1": {"file": "agent.py", "class": "MyAgent"},
    "2": {"file": "greedy_agent.py", "class": "GreedyAgent"}
  },
  "initial_state": {"rows": 7, "cols": 7, "p1": "D1", "p2": "D7", "first_player": 1},
  "events": [
    {
      "index": 1,
      "player": 1,
      "type": "move",
      "from": "D1",
      "to": "D2",
      "remove": "A1",
      "raw_decision": {"move_to": [5, 3], "remove": [6, 0]},
      "error": null,
      "decision_time": 0.0123,
      "action": "applied",
      "state_before": null
    },
    {
      "index": 2,
      "player": 2,
      "type": "invalid_move",
      "from": "D7",
      "to": "D3",
      "remove": "G7",
      "raw_decision": {"move_to": [2, 3], "remove": [6, 0]},
      "error": {
        "code": "move_not_adjacent",
        "message": "Destination (1, 3) is not a neighbouring cell of (0, 3)."
      },
      "decision_time": 0.9041,
      "action": "turn_burned",
      "state_before": {"p1": "D2", "p2": "D7", "removed": ["A1"]}
    }
  ],
  "result": {"winner": 2, "loser": 1, "reason": "no_legal_moves", "turns": 40},
  "stats": {
    "1": {
      "turns_total": 20, "valid_moves": 18, "invalid_moves": 1, "timeouts": 0, "agent_errors": 1,
      "invalid_by_type": {"move_not_adjacent": 1}, "status": "loser"
    },
    "2": {
      "turns_total": 20, "valid_moves": 20, "invalid_moves": 0, "timeouts": 0, "agent_errors": 0,
      "invalid_by_type": {}, "status": "winner"
    }
  }
}
```

| فیلد | توضیح |
|---|---|
| `format_version` | نسخه‌ی ساختار؛ فعلاً `1`. رکورد با نسخه‌ی دیگر پخش نمی‌شود |
| `started_at`, `finished_at` | زمان شروع و پایان مسابقه (`finished_at` در رکورد ناقص `null` است) |
| `settings` | اندازه‌ی صفحه، مهلت زمانی و `max_no_progress` |
| `agents` | برای هر بازیکن مسیر فایل و نام کلاس |
| `initial_state` | موقعیت شروع: `p1`، `p2` با نماد دید بازیکن اول و بازیکنی که شروع کرده |
| `events` | فهرست نوبت‌ها به ترتیب وقوع؛ فیلدها در پایین |
| `result` | نتیجه (`winner = 0` یعنی بدون برنده)؛ در رکورد ناقص `null` |
| `stats` | آمار هر بازیکن، مثل جدول پایانی |

فیلدهای هر رویداد:

| فیلد | توضیح |
|---|---|
| `index` | شماره‌ی نوبت از ۱ |
| `player` | ۱ یا ۲ |
| `type` | `move`، `invalid_move`، `timeout` یا `agent_error` |
| `action` | `applied` (حرکت اعمال شد) یا `turn_burned` (نوبت سوخت، صفحه تغییر نکرد) |
| `from`, `to`, `remove` | نماد دید بازیکن اول. مقدارهایی که بیرون صفحه یا ناخوانا هستند به صورت متن خام می‌آیند؛ اگر آن بخش اصلاً داده نشده باشد `null` |
| `raw_decision` | تصمیم دقیقاً همان‌طور که Agent داده، **در دستگاه مختصات خودش**. مقادیر غیرقابل سریال‌سازی به متن تبدیل می‌شوند |
| `error` | برای `invalid_move`: `{code, message}`؛ برای `timeout`: `{code: "timeout", message}`؛ برای `agent_error`: `{code: agent_error یا agent_crashed, error_type, message}`؛ برای `move`: `null` |
| `decision_time` | فاصله‌ی بین درخواست تصمیم و رسیدن آخرین تصمیم، به ثانیه |
| `state_before` | موقعیت مهره‌ها و خانه‌های حذف‌شده **قبل از** نوبت‌های سوخته (`null` برای حرکت‌های اعمال‌شده). Replay با آن هم‌خوانی رکورد را بررسی می‌کند |

در رویداد `agent_error` ناشی از استثنا، فیلد `message` شامل traceback است.

---

## ۳. Replay

```bash
python isola.py --replay records/isola_env_record_20261127_143052.json
python isola.py --replay my_game.json --replay-delay 0.3
python isola.py --headless --replay my_game.json     # چاپ روی کنسول به‌جای پنجره
```

* هیچ Agent اجرا نمی‌شود و فایل رکورد اصلی دست نمی‌خورد. `--agent1/--agent2` و `--time-limit` در این حالت نادیده گرفته می‌شوند.
* موقعیت‌ها با `rules.py` (همان ماژول قوانین بازی) از حرکت‌های ثبت‌شده بازسازی می‌شوند؛ پس Replay دقیقاً همان بازیِ انجام‌شده است و به رابط گرافیکی وابسته نیست.

### کنترل‌های پنجره

| کار | دکمه | کلید |
|---|---|---|
| پخش / توقف | `Play/Pause` | `Space` |
| یک نوبت جلو | `Next >` | `→` |
| یک نوبت عقب | `< Prev` | `←` |
| موقعیت شروع | `|< Start` | `Home` |
| آخرین موقعیت | `End >|` | `End` |
| بستن پنجره | | `Esc` |

* سرعت پخش را `--replay-delay` (پیش‌فرض `0.8` ثانیه) تعیین می‌کند. وقتی پخش به انتها برسد متوقف می‌شود؛ فشردن دوباره‌ی `Play` از ابتدا شروع می‌کند.
* هر حرکتی در ابتدای یا انتهای رکورد بی‌خطاست و فقط درجا می‌ماند.
* پنل سمت راست توضیح موقعیت فعلی را نشان می‌دهد. روی یک نوبت سوخته: کد خطا، پیام آن و تصمیم خام Agent در دستگاه خودش. روی `timeout` و `agent_error` هم پیام مربوط نمایش داده می‌شود.
* تاریخچه‌ی نوبت‌های قبل از موقعیت فعلی با چرخ ماوس یا کلیدهای بالا/پایین اسکرول می‌شود.
* در آخرین موقعیت یک رکورد کامل، جدول آمار نهایی نمایش داده می‌شود.

### رکورد ناقص در برابر رکورد خراب

| حالت | تشخیص | رفتار |
|---|---|---|
| **ناقص**: JSON سالم ولی بدون `result` | برنامه وسط مسابقه قطع شده است | با یک هشدار (`The record has no result ...`) تا آخرین نوبت ضبط‌شده پخش می‌شود و خروجی `Unfinished record` است. کد خروج ۰ |
| **خراب**: فایل نیست یا خوانده نمی‌شود، JSON نامعتبر، نسخه‌ی ناسازگار، فیلدهای پایه گم شده | خطای رکورد | پیام خطا و کد خروج ۱؛ چیزی پخش نمی‌شود |
| **ناسازگار**: رویدادها با هم یا با صفحه نمی‌خوانند | خطای رکورد | مثل خراب |

ناسازگاری‌هایی که بررسی می‌شوند: ترتیب نوبت‌ها (بازیکن رویداد باید همان بازیکنی باشد که نوبتش بوده)، شماره‌ی رویدادها، خوانا بودن خانه‌های حرکت‌های ثبت‌شده، قانونی بودن حرکت ثبت‌شده نسبت به صفحه‌ی بازسازی‌شده، هم‌خوانی `state_before` با صفحه‌ی بازسازی‌شده و برابر بودن `result.turns` با تعداد رویدادها.

نکته: یک رکورد `aborted` (بسته‌شدن پنجره) کامل است و `result` دارد؛ فقط برنده ندارد.

### خروجی headless

```text
Board 7x7 | time limit 3.0 s
P1 MyAgent (agent.py)  vs  P2 GreedyAgent (greedy_agent.py)
Player 2 wins: player 1 has no legal move.

#1 P1: D1 -> D2 | Remove: A1
#2 P2: Move D7 -> D3 | Remove: G7 | Invalid: move_not_adjacent
...

End of record: Player 2 wins: player 1 has no legal move.
```

جدول آمار در حالت headless چاپ نمی‌شود؛ آمار در فایل رکورد (`stats`) موجود است.
