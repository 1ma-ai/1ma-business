"""Every number format the gate asks for (30 a language), with invented numbers whose check digits are right.

Each has the words it stands behind in a sentence and in a chat, its column heading and its field name."""

PHONE_RU = ("Телефон", "мой номер", "Телефон", "phone")
PHONE_EN = ("Phone", "call me on", "Phone", "phone")
MAIL_RU = ("Почта", "пиши на", "Почта", "email")
MAIL_EN = ("Email", "write to", "Email", "email")
BORN_RU = ("Дата рождения", "родился", "Дата рождения", "birth_date")
BORN_EN = ("Date of birth", "born", "Date of birth", "birth_date")
PASS_RU = ("Паспорт", "мой паспорт", "Паспорт", "passport")
PASS_EN = ("Passport", "my passport is", "Passport", "passport")

RU = [
    ("PHONE", "+7 (912) 345-67-89", PHONE_RU),
    ("PHONE", "+7 912 345 67 89", PHONE_RU),
    ("PHONE", "8 (912) 345-67-89", PHONE_RU),
    ("PHONE", "89123456789", PHONE_RU),
    ("PHONE", "+79123456789", PHONE_RU),
    ("PHONE", "+375 29 123-45-67", PHONE_RU),
    ("PHONE", "8 029 123-45-67", PHONE_RU),
    ("PHONE", "234-56-78", ("тел.", "тел.", "Телефон", "phone")),
    ("EMAIL", "petrov@example.com", MAIL_RU),
    ("EMAIL", "anna.los+work@mail.example.org", MAIL_RU),
    ("EMAIL", "<oleg_sych@example.org>", MAIL_RU),
    ("BIRTH_DATE", "27.04.1990", BORN_RU),
    ("BIRTH_DATE", "27 апреля 1990", BORN_RU),
    ("BIRTH_DATE", "1990-04-27", BORN_RU),
    ("BIRTH_DATE", "05.11.1984", ("д.р.", "др", "Дата рождения", "дата_рождения")),
    ("PASSPORT", "45 09 123456", PASS_RU),
    ("PASSPORT", "4509 № 123456", PASS_RU),
    ("PASSPORT", "серия 45 09 номер 123456", PASS_RU),
    ("PASSPORT", "MP1234567", PASS_RU),
    ("PASSPORT", "75 1234567", ("Загранпаспорт", "мой загранпаспорт", "Загранпаспорт", "passport")),
    ("PERSONAL_NUMBER", "3270490A015PB6", ("Личный номер", "личный номер", "Личный номер", "personal_number")),
    ("TAX_NUMBER", "500100732259", ("ИНН", "инн", "ИНН", "inn")),
    ("TAX_NUMBER", "MA1953684", ("УНП", "унп", "УНП", "unp")),
    ("INSURANCE_NUMBER", "112-233-445 95", ("СНИЛС", "снилс", "СНИЛС", "snils")),
    ("INSURANCE_NUMBER", "11223344595", ("СНИЛС", "снилс", "СНИЛС", "snils")),
    ("CARD", "4111 1111 1111 1111", ("Карта", "карта", "Номер карты", "card_number")),
    ("CARD", "2200123456789019", ("Карта", "карта", "Номер карты", "card_number")),
    ("IBAN", "BY13NBRB3600900000002Z00AB00", ("IBAN", "iban", "IBAN", "iban")),
    ("IBAN", "BY13 NBRB 3600 9000 0000 2Z00 AB00", ("IBAN", "iban", "IBAN", "iban")),
    ("ACCOUNT", "40817810099910004312", ("Счёт", "счёт", "Номер счёта", "account_number")),
]
EN = [
    ("PHONE", "(212) 555-0143", PHONE_EN),
    ("PHONE", "212-555-0143", PHONE_EN),
    ("PHONE", "+1 212 555 0143", PHONE_EN),
    ("PHONE", "212.555.0143", PHONE_EN),
    ("PHONE", "+44 20 7946 0958", PHONE_EN),
    ("PHONE", "020 7946 0958", PHONE_EN),
    ("PHONE", "07700 900123", PHONE_EN),
    ("PHONE", "+44 7700 900123", PHONE_EN),
    ("PHONE", "+375 29 123-45-67", PHONE_EN),
    ("PHONE", "+7 912 345-67-89", PHONE_EN),
    ("EMAIL", "petrov@example.com", MAIL_EN),
    ("EMAIL", "anna.los+work@mail.example.org", MAIL_EN),
    ("EMAIL", "<oleg_sych@example.org>", MAIL_EN),
    ("BIRTH_DATE", "27 April 1990", BORN_EN),
    ("BIRTH_DATE", "April 27, 1990", BORN_EN),
    ("BIRTH_DATE", "04/27/1990", BORN_EN),
    ("BIRTH_DATE", "1990-04-27", BORN_EN),
    ("BIRTH_DATE", "11/05/1984", ("DOB", "DOB", "DOB", "dob")),
    ("PASSPORT", "45 09 123456", PASS_EN),
    ("PASSPORT", "MP1234567", PASS_EN),
    ("PASSPORT", "MP 1234567", PASS_EN),
    ("PERSONAL_NUMBER", "3270490A015PB6", ("Personal number", "personal no", "Personal number", "personal_number")),
    ("TAX_NUMBER", "500100732259", ("Tax number", "tax id", "Tax number", "tax_number")),
    ("TAX_NUMBER", "MA1953684", ("Tax number", "tax id", "Tax number", "tax_number")),
    ("INSURANCE_NUMBER", "112-233-445 95", ("Insurance number", "insurance no", "Insurance number", "insurance_number")),
    ("CARD", "4111 1111 1111 1111", ("Card", "card", "Card number", "card_number")),
    ("CARD", "5555555555554444", ("Card", "card", "Card number", "card_number")),
    ("IBAN", "BY13NBRB3600900000002Z00AB00", ("IBAN", "iban", "IBAN", "iban")),
    ("IBAN", "BY13 NBRB 3600 9000 0000 2Z00 AB00", ("IBAN", "iban", "IBAN", "iban")),
    ("ACCOUNT", "40817810099910004312", ("Account", "account", "Account number", "account_number")),
]


def places(lang, number, words, rows=30):
    """The five places: a sentence, a chat line, a table under its heading, a JSON field, a line of a log."""
    word, chat, head, name = words
    if lang == "ru":
        yield f"Прошу внести в договор: {word} {number}, остальное без изменений."
        yield f"привет! {chat} {number} до вечера на связи"
        yield f"| Код | {head} | Сумма |\n|---|---|---|\n| 17 | 5 | 120 000 |\n" .replace("| 5 |", "| |") + (
            "| 18 | | 90 000 |\n" * rows
        ) + f"| 48 | {number} | 75 500 |\n"
    else:
        yield f"Please put this into the contract: {word} {number}, the rest stays as it is."
        yield f"hi! {chat} {number} i am here till six"
        yield f"Code,{head},Total\n17,,120000\n" + "18,,90000\n" * rows + f'48,"{number}",75500\n'
    yield '{"id": 4417, "%s": "%s", "total": 1250.50}' % (name, number)
    yield f"2026-12-22T10:15:04Z INFO import row=48 {name}={number} status=ok took=125ms"


STAY = [
    "Итого 1 234 567 890 руб., в том числе НДС 205 761 315,00 руб.",
    "Оплата 125 000 руб. до 25.12.2026, аванс 12 500,50 BYN.",
    "Телефон стоит 125 000 руб., чехол 1 200 руб.",
    "Телефоны: 12 500 шт., зарядки: 3 400 шт.",
    "Договор № 4417 от 12.03.2025, срок до 31.12.2027.",
    "Совещание 27 апреля 2026 в 10:15, отчёт 2026-04-30.",
    "Вес 1 250 кг, длина 12,5 м, партия 48 200 штук, 412 мс.",
    "Рейс Минск – Москва, затем Гомель и Брест.",
    "Счёт на 1 500 000 руб. выставлен 12.03.2025.",
    "Total $1,234,567.89, VAT 20%, paid 03/12/2025.",
    "Invoice 2026-0417 of 12 March 2025, due April 30, 2026.",
    "The phone costs $1,299.00, the case 45 USD.",
    "The run took 12,500 ms, 48 200 rows, 3.14159 on average.",
    "Shipped from London to Leeds, then Minsk and Brest.",
    "2026-12-22T10:15:04.123456Z took=125ms bytes=1048576 port=18443",
    "Версия 2.6.4, сборка 21.0.13.7, адрес 192.168.100.200, порт 38886",
    "| Год | Сумма | Штук |\n|---|---|---|\n| 2024 | 1 250 000 | 4509 123456 |\n| 2025 | 45 09 123456 | 12 500 |",
    "Карта памяти на 512 гигабайт, паспорт изделия, страховой случай.",
    "born to run, birth of a nation, 12 passports were issued in 2025",
]
