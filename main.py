"""Калькулятор стоимости ИИ-озвучки и локализации видео.

Десктопная оболочка на pywebview (HTML/CSS/JS + js_api).
Вся бизнес-логика чтения прайса и расчёта стоимости остаётся на Python.
"""

from __future__ import annotations

import datetime as dt
import os
import sys
import tempfile
import threading
from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path
from typing import Optional

import openpyxl
import requests
import webview

# --- Константы -------------------------------------------------------------

APP_TITLE = "Отзвук · Расчёт — калькулятор стоимости ИИ-озвучки"
YANDEX_API = "https://cloud-api.yandex.net/v1/disk/public/resources/download"
PRICE_FILENAME = "price_dubbing_public.xlsx"
DEFAULT_MINUTES = 30
MIN_MINUTES = 1
MAX_MINUTES = 180
URGENCY_FALLBACK = Decimal("1.30")

# --- Пути ------------------------------------------------------------------


def app_dir() -> Path:
    """Папка, где лежит скрипт или исполняемый файл сборки."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def resource_path(relative: str) -> Path:
    """Ресурсы внутри PyInstaller-сборки и при запуске из исходников."""
    base = getattr(sys, "_MEIPASS", None)
    if base:
        candidate = Path(base) / relative
        if candidate.exists():
            return candidate
    return app_dir() / relative


# --- Утилиты ---------------------------------------------------------------


def norm(value: object) -> str:
    return str(value or "").strip().lower().replace("_", "").replace(" ", "")


def to_decimal(value: object) -> Decimal:
    if value is None:
        return Decimal("0")
    if isinstance(value, Decimal):
        return value
    if isinstance(value, (int, float)):
        return Decimal(str(value))
    text = str(value).strip()
    for marker in ("₽", "%", "руб.", "руб", "×", "x", "\u00a0", " "):
        text = text.replace(marker, "")
    text = text.replace(",", ".")
    try:
        return Decimal(text)
    except Exception:
        return Decimal("0")


def money(value: object, decimals: int = 0) -> str:
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    text = f"{number:,.{decimals}f}".replace(",", "\u00a0").replace(".", ",")
    return f"{text} ₽"


def smart_money(value: object) -> str:
    number = value if isinstance(value, Decimal) else Decimal(str(value))
    return money(number, 0 if number == number.to_integral_value() else 2)


def factor(value: Decimal, fallback: Decimal = Decimal("1")) -> Decimal:
    return value if value > 0 else fallback


def multiplier_for(item: "PriceItem", fallback: Decimal = Decimal("1")) -> Decimal:
    coef = to_decimal(item.coefficient)
    if coef > 0:
        return coef
    price = to_decimal(item.price)
    if price > 0:
        return Decimal("1") + price / Decimal("100")
    return fallback


def factor_text(value: Decimal) -> str:
    return str(value.normalize()).replace(".", ",")


def round_to_10(value: Decimal) -> Decimal:
    return (value / Decimal("10")).quantize(Decimal("1"), rounding=ROUND_HALF_UP) * Decimal("10")


def now_text() -> str:
    return dt.datetime.now().strftime("%d.%m.%Y %H:%M:%S")


def clamp_minutes(value: object) -> int:
    try:
        number = int(round(float(str(value).strip().replace(",", "."))))
    except (TypeError, ValueError):
        return DEFAULT_MINUTES
    return max(MIN_MINUTES, min(MAX_MINUTES, number))


# --- Модель прайса ---------------------------------------------------------


@dataclass(frozen=True)
class PriceItem:
    id: str
    category: str
    name: str
    calc_type: str
    unit: str
    price: Decimal
    coefficient: Decimal
    description: str
    row: int

    @property
    def rate(self) -> Decimal:
        """Эффективная цена за единицу с учётом коэффициента строки."""
        return self.price * factor(self.coefficient)

    @property
    def multiplier(self) -> Decimal:
        return multiplier_for(self, Decimal("1"))


@dataclass
class PriceBook:
    items: list[PriceItem]
    source: Path
    loaded_at: dt.datetime

    @property
    def base_items(self) -> list[PriceItem]:
        result = [
            i for i in self.items
            if norm(i.category) == "базовыйтариф"
            and norm(i.calc_type) in ("perminute", "")
        ]
        return result or [i for i in self.items if norm(i.category) == "базовыйтариф"]

    @property
    def theme_items(self) -> list[PriceItem]:
        result = [
            i for i in self.items
            if norm(i.category) == "тематика"
            and norm(i.calc_type) in ("multiplier", "")
        ]
        return result or [i for i in self.items if norm(i.category) == "тематика"]

    @property
    def fixed_items(self) -> list[PriceItem]:
        return [i for i in self.items if norm(i.calc_type) == "fixed"]

    @property
    def surcharge_items(self) -> list[PriceItem]:
        return [i for i in self.items if norm(i.calc_type) in ("surcharge", "percent")]

    @property
    def urgency_multiplier(self) -> Decimal:
        result = Decimal("1")
        for item in self.surcharge_items:
            result *= multiplier_for(item, URGENCY_FALLBACK)
        if not self.surcharge_items:
            result = URGENCY_FALLBACK
        return result

    @property
    def urgency_percent_text(self) -> str:
        percent = (self.urgency_multiplier - Decimal("1")) * Decimal("100")
        return f"{percent.quantize(Decimal('1'), rounding=ROUND_HALF_UP):f}".replace(".", ",")


REQUIRED_HEADERS = (
    "id", "категория", "наименование", "типрасчета",
    "единица", "ценаруб", "коэффициент", "описание",
)


def load_price_book(path: Path) -> PriceBook:
    """Читает прайс, устойчиво находя строку с заголовками."""
    if not path.is_file():
        raise FileNotFoundError(f"Файл прайса не найден: {path}")

    workbook = openpyxl.load_workbook(path, data_only=True, read_only=True)
    try:
        rows = list(workbook.active.iter_rows(values_only=True))
    finally:
        workbook.close()

    header_index: Optional[int] = None
    for index, row in enumerate(rows[:15]):
        cells = {norm(cell) for cell in row}
        if {"id", "категория", "наименование"}.issubset(cells):
            header_index = index
            break
    if header_index is None:
        raise ValueError("В файле не найдена строка заголовков (ID, Категория, Наименование, ...).")

    headers = [str(cell or "").strip() for cell in rows[header_index]]
    positions = {norm(header): i for i, header in enumerate(headers)}
    missing = [header for header in REQUIRED_HEADERS if header not in positions]
    if missing:
        raise ValueError("Отсутствуют столбцы: " + ", ".join(missing))

    def cell(row: tuple, key: str) -> object:
        index = positions[key]
        return row[index] if index < len(row) else None

    items: list[PriceItem] = []
    for offset, row in enumerate(rows[header_index + 1:], start=header_index + 2):
        if not any(value not in (None, "") for value in row):
            continue
        name = str(cell(row, "наименование") or "").strip()
        category = str(cell(row, "категория") or "").strip()
        item_id = str(cell(row, "id") or "").strip()
        if not name and not category:
            continue
        items.append(
            PriceItem(
                id=item_id or f"ROW-{offset}",
                category=category,
                name=name or "(без наименования)",
                calc_type=str(cell(row, "типрасчета") or "").strip(),
                unit=str(cell(row, "единица") or "").strip(),
                price=to_decimal(cell(row, "ценаруб")),
                coefficient=to_decimal(cell(row, "коэффициент")),
                description=str(cell(row, "описание") or "").strip(),
                row=offset,
            )
        )

    if not items:
        raise ValueError("В прайсе нет ни одной строки с тарифами.")
    return PriceBook(items=items, source=path.resolve(), loaded_at=dt.datetime.now())


# --- Расчёт ----------------------------------------------------------------


@dataclass
class Calculation:
    minutes: int
    base: PriceItem
    theme: Optional[PriceItem]
    theme_factor: Decimal
    options: list[PriceItem]
    options_total: Decimal
    urgency: bool
    urgency_multiplier: Decimal
    base_cost: Decimal
    after_theme: Decimal
    subtotal: Decimal
    surcharge_amount: Decimal
    raw_total: Decimal
    total: Decimal
    avg_per_minute: Decimal
    formula: str


def build_formula(calc: Calculation, urgency_note: str = "") -> str:
    lines: list[str] = []
    base_rate = calc.base.rate

    lines.append("БАЗА")
    lines.append(f"Тариф: {calc.base.name}")
    lines.append(f"Ставка {smart_money(base_rate)}/мин × {calc.minutes} мин = {money(calc.base_cost, 2)}")
    lines.append("")

    lines.append("ТЕМАТИКА И СЛОЖНОСТЬ")
    if calc.theme:
        lines.append(f"{calc.theme.name}: коэффициент ×{factor_text(calc.theme_factor)}")
        lines.append(f"{money(calc.base_cost, 2)} × {factor_text(calc.theme_factor)} = {money(calc.after_theme, 2)}")
    else:
        lines.append("Не выбрана (коэффициент ×1)")
    lines.append("")

    lines.append("ДОПОЛНИТЕЛЬНЫЕ ОПЦИИ")
    if calc.options:
        for option in calc.options:
            lines.append(f"+ {option.name} — {money(option.rate, 2)}")
        lines.append(f"Итого опции: {money(calc.options_total, 2)}")
    else:
        lines.append("Не выбраны")
    lines.append("")

    lines.append("ПРОМЕЖУТОЧНАЯ СУММА")
    lines.append(f"{money(calc.after_theme, 2)} + {money(calc.options_total, 2)} = {money(calc.subtotal, 2)}")
    lines.append("")

    lines.append("СРОЧНОСТЬ")
    if calc.urgency:
        percent = (calc.urgency_multiplier - Decimal("1")) * Decimal("100")
        lines.append(f"Надбавка +{percent.quantize(Decimal('1'))}% ({factor_text(calc.urgency_multiplier)} к сумме)")
        lines.append(f"{money(calc.subtotal, 2)} × {factor_text(calc.urgency_multiplier)} = {money(calc.raw_total, 2)}")
        lines.append(f"Сумма надбавки: {money(calc.surcharge_amount, 2)}")
    else:
        lines.append("Не применялась")
        lines.append(f"Сумма до округления: {money(calc.raw_total, 2)}")
    if urgency_note:
        lines.append(urgency_note)
    lines.append("")

    lines.append("ИТОГО")
    lines.append(f"Округление до 10 ₽: {money(calc.total, 0)}")
    lines.append(f"Средняя стоимость 1 мин видео: {money(calc.avg_per_minute, 2)}/мин")
    return "\n".join(lines)


def compute(
    book: PriceBook,
    base_id: str,
    theme_id: Optional[str],
    option_ids: set[str],
    urgency: bool,
    minutes: int,
) -> Calculation:
    base_list = book.base_items
    if not base_list:
        raise ValueError("В прайсе нет базовых тарифов.")
    base = next((item for item in base_list if item.id == base_id), base_list[0])

    theme = next((item for item in book.theme_items if item.id == theme_id), None)
    theme_factor = theme.multiplier if theme else Decimal("1")

    options = [item for item in book.fixed_items if item.id in option_ids]
    options_total = sum((item.rate for item in options), Decimal("0"))

    urgency_multiplier = book.urgency_multiplier
    base_cost = base.rate * Decimal(minutes)
    after_theme = base_cost * theme_factor
    subtotal = after_theme + options_total
    raw_total = subtotal * (urgency_multiplier if urgency else Decimal("1"))
    surcharge_amount = raw_total - subtotal
    total = round_to_10(raw_total)
    avg = total / Decimal(minutes)

    note = ""
    if urgency and not book.surcharge_items:
        note = "В прайсе нет срочности — применено резервное значение +30%."

    calc = Calculation(
        minutes=minutes,
        base=base,
        theme=theme,
        theme_factor=theme_factor,
        options=options,
        options_total=options_total,
        urgency=urgency,
        urgency_multiplier=urgency_multiplier,
        base_cost=base_cost,
        after_theme=after_theme,
        subtotal=subtotal,
        surcharge_amount=surcharge_amount,
        raw_total=raw_total,
        total=total,
        avg_per_minute=avg,
        formula="",
    )
    calc.formula = build_formula(calc, note)
    return calc


def export_text(calc: Calculation, source: Path) -> str:
    options = ", ".join(item.name for item in calc.options) or "не выбраны"
    return (
        f"{APP_TITLE}\n"
        f"Дата и время: {now_text()}\n"
        f"Источник прайса: {source.name}\n"
        f"{'=' * 72}\n"
        f"Базовый тариф: {calc.base.name}\n"
        f"Длительность: {calc.minutes} мин\n"
        f"Тематика: {calc.theme.name if calc.theme else 'не выбрана'}\n"
        f"Дополнительные опции: {options}\n"
        f"Срочность: {'да' if calc.urgency else 'нет'}\n"
        f"{'=' * 72}\n\n"
        f"{calc.formula}\n\n"
        f"ИТОГОВАЯ СТОИМОСТЬ: {money(calc.total, 0)}\n"
    )


def output_directory() -> Path:
    preferred = app_dir() / "Расчёты"
    for candidate in (preferred, Path.home() / "Documents" / "Расчёты ИИ-озвучки"):
        try:
            candidate.mkdir(parents=True, exist_ok=True)
            return candidate
        except OSError:
            continue
    return Path.home()


# --- js_api ----------------------------------------------------------------


class Api:
    """Методы, доступные из JavaScript как window.pywebview.api.*."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._window: Optional[webview.Window] = None
        self._book: Optional[PriceBook] = None
        self._calc: Optional[Calculation] = None
        self._current_source: Optional[Path] = None
        self._temp_files: list[Path] = []

        self.minutes = DEFAULT_MINUTES
        self.base_id: Optional[str] = None
        self.theme_id: Optional[str] = None
        self.option_ids: set[str] = set()
        self.urgency = False
        self.yandex_link = ""
        self.status_text = "Инициализация…"
        self.status_kind = "info"

    # -- Внутренние helpers --

    def _status(self, text: str, kind: str = "info") -> None:
        self.status_text = text
        self.status_kind = kind

    def _ok(self) -> dict:
        return {"ok": True, "error": None, "data": self.snapshot()}

    def _fail(self, error: str) -> dict:
        with self._lock:
            return {"ok": False, "error": error, "data": self.snapshot()}

    def _set_book_locked(self, book: PriceBook, source: Path, status: str) -> None:
        old_temp = self._current_source
        if old_temp and old_temp in self._temp_files and old_temp != source:
            self._safe_unlink(old_temp)
            self._temp_files = [p for p in self._temp_files if p != old_temp]

        self._book = book
        self._current_source = source

        valid_base = {item.id for item in book.base_items}
        valid_theme = {item.id for item in book.theme_items}
        valid_options = {item.id for item in book.fixed_items}

        if not self.base_id or self.base_id not in valid_base:
            self.base_id = book.base_items[0].id if book.base_items else None
        if not self.theme_id or self.theme_id not in valid_theme:
            self.theme_id = book.theme_items[0].id if book.theme_items else None
        self.option_ids = {i for i in self.option_ids if i in valid_options}
        self._recalculate_locked()
        self._status(status, "ok")

    def _recalculate_locked(self) -> None:
        if not self._book or not self.base_id:
            self._calc = None
            return
        self._calc = compute(
            self._book,
            base_id=self.base_id,
            theme_id=self.theme_id,
            option_ids=self.option_ids,
            urgency=self.urgency,
            minutes=self.minutes,
        )

    @staticmethod
    def _safe_unlink(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    # -- Сериализация --

    def snapshot(self) -> dict:
        with self._lock:
            price = None
            if self._book:
                surcharge = self._book.surcharge_items[0] if self._book.surcharge_items else None
                price = {
                    "source": self._book.source.name,
                    "sourcePath": str(self._book.source),
                    "loadedAt": self._book.loaded_at.strftime("%d.%m.%Y %H:%M:%S"),
                    "count": len(self._book.items),
                    "isTemp": self._current_source in self._temp_files if self._current_source else False,
                    "base": [
                        {
                            "id": item.id,
                            "name": item.name,
                            "description": item.description or "Описание не указано",
                            "priceLabel": smart_money(item.rate),
                            "pricePerMinute": smart_money(item.rate),
                        }
                        for item in self._book.base_items
                    ],
                    "themes": [
                        {
                            "id": item.id,
                            "name": item.name,
                            "description": item.description or "",
                            "factorLabel": f"×{factor_text(item.multiplier)}",
                        }
                        for item in self._book.theme_items
                    ],
                    "options": [
                        {
                            "id": item.id,
                            "name": item.name,
                            "description": item.description or "",
                            "priceLabel": smart_money(item.rate),
                        }
                        for item in self._book.fixed_items
                    ],
                    "urgency": {
                        "label": f"+{self._book.urgency_percent_text}%",
                        "description": surcharge.description if surcharge else "Приоритетная обработка заказа",
                    },
                }

            calculation = None
            if self._calc:
                calc = self._calc
                theme_suffix = f" ×{factor_text(calc.theme_factor)}" if calc.theme else ""
                urgency_suffix = f" +{factor_text(calc.urgency_multiplier * Decimal('100') - Decimal('100'))}%" if calc.urgency else ""
                calculation = {
                    "total": money(calc.total, 0),
                    "totalRaw": money(calc.raw_total, 2),
                    "avg": money(calc.avg_per_minute, 2),
                    "formula": calc.formula,
                    "breakdown": [
                        {"label": "Базовый тариф", "value": money(calc.base_cost, 2),
                         "hint": f"{smart_money(calc.base.rate)}/мин × {calc.minutes} мин"},
                        {"label": f"Тематика{theme_suffix}", "value": money(calc.after_theme, 2),
                         "hint": calc.theme.name if calc.theme else "без множителя"},
                        {"label": "Дополнительные опции", "value": money(calc.options_total, 2),
                         "hint": f"{len(calc.options)} шт."},
                        {"label": f"Срочность{urgency_suffix}", "value": "+" + money(calc.surcharge_amount, 2)
                         if calc.urgency else money(calc.surcharge_amount, 2),
                         "hint": "к промежуточной сумме" if calc.urgency else "не применена"},
                        {"label": "До округления", "value": money(calc.raw_total, 2), "hint": "округляем до 10 ₽"},
                    ],
                }

            state = {
                "minutes": self.minutes,
                "baseId": self.base_id,
                "themeId": self.theme_id,
                "options": {
                    item.id: item.id in self.option_ids
                    for item in (self._book.fixed_items if self._book else [])
                },
                "urgency": self.urgency,
                "yandexLink": self.yandex_link,
                "statusText": self.status_text,
                "statusKind": self.status_kind,
            }

        return {"price": price, "calculation": calculation, "state": state}

    # -- Публичные методы API --

    def bootstrap(self) -> dict:
        return self._ok()

    def initial_load(self) -> None:
        candidates = [app_dir() / PRICE_FILENAME, Path.cwd() / PRICE_FILENAME]
        with self._lock:
            for candidate in candidates:
                if candidate.is_file():
                    try:
                        self._set_book_locked(
                            load_price_book(candidate), candidate, "Прайс загружен автоматически"
                        )
                        return
                    except Exception as exc:
                        self._status(f"Ошибка чтения прайса: {exc}", "err")
                        return
            self._status("Прайс не найден — загрузите .xlsx вручную", "warn")

    def set_minutes(self, value: object) -> dict:
        minutes = clamp_minutes(value)
        with self._lock:
            self.minutes = minutes
            self._recalculate_locked()
        return self._ok()

    def set_base(self, base_id: str) -> dict:
        with self._lock:
            if self._book and any(item.id == base_id for item in self._book.base_items):
                self.base_id = base_id
                self._recalculate_locked()
        return self._ok()

    def set_theme(self, theme_id: str) -> dict:
        with self._lock:
            if self._book and any(item.id == theme_id for item in self._book.theme_items):
                self.theme_id = theme_id
                self._recalculate_locked()
        return self._ok()

    def set_option(self, option_id: str, enabled: bool) -> dict:
        with self._lock:
            if self._book and any(item.id == option_id for item in self._book.fixed_items):
                if enabled:
                    self.option_ids.add(option_id)
                else:
                    self.option_ids.discard(option_id)
                self._recalculate_locked()
        return self._ok()

    def set_urgency(self, enabled: bool) -> dict:
        with self._lock:
            self.urgency = bool(enabled)
            self._recalculate_locked()
        return self._ok()

    def reset_params(self) -> dict:
        with self._lock:
            self.minutes = DEFAULT_MINUTES
            self.option_ids.clear()
            self.urgency = False
            if self._book:
                self.base_id = self._book.base_items[0].id if self._book.base_items else None
                self.theme_id = self._book.theme_items[0].id if self._book.theme_items else None
            self._recalculate_locked()
            self._status(f"Параметры заказа сброшены: {now_text()}", "info")
        return self._ok()

    def load_price_path(self, path: str) -> dict:
        raw = str(path or "").strip().strip('"')
        if not raw:
            return self._fail("Укажите путь к файлу прайса.")
        candidate = Path(raw).expanduser()
        if not candidate.is_absolute():
            candidate = app_dir() / candidate
        try:
            book = load_price_book(candidate)
        except Exception as exc:
            with self._lock:
                self._status(f"Ошибка загрузки прайса: {exc}", "err")
            return self._fail(f"Не удалось загрузить прайс: {exc}")
        with self._lock:
            self._set_book_locked(book, candidate, f"Прайс загружен: {now_text()}")
        return self._ok()

    def open_price_dialog(self) -> dict:
        if not self._window:
            return self._fail("Окно приложения ещё не готово.")
        try:
            paths = self._window.create_file_dialog(
                webview.OPEN_DIALOG,
                directory=str(app_dir()),
                allow_multiple=False,
                file_types=("Excel (*.xlsx;*.xlsm)", "Все файлы (*.*)"),
            )
        except Exception as exc:
            return self._fail(f"Не удалось открыть диалог выбора файла: {exc}. Укажите путь вручную.")
        if not paths:
            return self._ok()
        return self.load_price_path(paths[0])

    def update_price(self, link: str) -> dict:
        key = str(link or "").strip()
        if not key:
            return self._fail("Вставьте публичную ссылку на Яндекс.Диск.")
        with self._lock:
            self.yandex_link = key
            self._status("Запрашиваем прайс с Яндекс.Диска…", "info")

        try:
            response = requests.get(YANDEX_API, params={"public_key": key}, timeout=20)
            response.raise_for_status()
            href = response.json().get("href")
            if not href:
                raise RuntimeError("API Яндекс.Диска не вернул ссылку на скачивание (href).")

            descriptor, temp_name = tempfile.mkstemp(prefix="dubbing_price_", suffix=".xlsx")
            os.close(descriptor)
            temp_path = Path(temp_name)
            try:
                with requests.get(href, stream=True, timeout=45) as download:
                    download.raise_for_status()
                    with open(temp_path, "wb") as target:
                        for chunk in download.iter_content(chunk_size=64 * 1024):
                            if chunk:
                                target.write(chunk)
                book = load_price_book(temp_path)
            except Exception:
                self._safe_unlink(temp_path)
                raise
        except Exception as exc:
            with self._lock:
                self._status(f"Ошибка обновления прайса: {exc}", "err")
            return self._fail(f"Не удалось обновить прайс: {exc}")

        with self._lock:
            self._temp_files.append(temp_path)
            self._set_book_locked(book, temp_path, f"Прайс обновлён с Яндекс.Диска: {now_text()}")
        return self._ok()

    def export_estimate(self) -> dict:
        with self._lock:
            if not self._calc or not self._current_source:
                return self._fail("Сначала загрузите прайс и выполните расчёт.")
            filename = f"Расчёт_ИИ-озвучка_{dt.datetime.now():%Y-%m-%d_%H-%M-%S}.txt"
            target = output_directory() / filename
            try:
                target.write_text(export_text(self._calc, self._current_source), encoding="utf-8-sig")
            except Exception as exc:
                return self._fail(f"Не удалось сохранить расчёт: {exc}")
        return {"ok": True, "error": None, "path": str(target), "name": target.name}

    def on_close(self) -> None:
        for path in self._temp_files:
            self._safe_unlink(path)


# --- Точка входа -----------------------------------------------------------


def main() -> None:
    api = Api()
    api.initial_load()

    window = webview.create_window(
        title=APP_TITLE,
        url=str(resource_path("web/index.html")),
        js_api=api,
        width=1280,
        height=820,
        min_size=(1024, 680),
        resizable=True,
        background_color="#0B0F17",
        text_select=True,
        confirm_close=False,
    )
    api._window = window
    if window is not None:
        window.events.closing += api.on_close
    webview.start()


if __name__ == "__main__":
    main()
