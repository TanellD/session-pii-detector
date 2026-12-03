"""Build an editable discussion workbook from the current Markdown agenda."""

from pathlib import Path
import re
import shutil
from xml.etree import ElementTree as ET
from zipfile import ZipFile, ZIP_DEFLATED

from openpyxl import Workbook, load_workbook
from openpyxl.comments import Comment
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.worksheet.table import Table, TableStyleInfo
from openpyxl.worksheet.cell_range import CellRange
from openpyxl.worksheet.views import Selection


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "docs/project/team-discussion-2026-11-04.md"
OUTPUT = ROOT / "outputs/team-discussion-priorities-2026-11-04.xlsx"
BASE = "https://github.com/TanellD/session-pii-detector"
NAVY = "17324D"
BLUE = "EAF3FF"
INK = "23374D"
GREY = "61758A"
PRIORITIES = {
    "P0": ("FCE4E4", "9C2533", "До разметки и определения протокола оценки"),
    "P1": ("FFF0CF", "815500", "До реализации соответствующего поведения MVP"),
    "P2": ("E5F2EA", "246440", "После базовой политики, до фиксации интерфейса"),
}
QUESTION_ORDER = [
    ("Какие сочетания", "P0", "Разные правила дадут разный эталон момента."),
    ("Принимаем ли F2", "P0", "Нужно заранее определить оценку всех исходов, включая unknown."),
    ("Включаем ли в MVP", "P0", "Определяет сценарии и состав основной выборки."),
    ("Какие роли", "P0", "Определяет доступный контекст и область анализа."),
    ("Как учитываем публичных", "P1", "Нужно для однозначной разметки пограничных случаев."),
    ("Будем ли в MVP различать", "P1", "Определяет трактовку художественных и учебных примеров."),
    ("Будем ли в MVP учитывать", "P1", "Влияет на активность фактов и сценарии исправления."),
    ("Что означает неполное", "P1", "Нужно согласовать неопределённость результата и восстановление покрытия."),
    ("Поддерживаем ли в MVP", "P1", "Сначала явная принадлежность общего факта; вывод по родству не предполагается."),
    ("Как выбираем формулу", "P1", "На обсуждении выбираем подход; численные веса требуют исследования."),
    ("Подходит ли API", "P2", "Детали согласуем после базовой семантики и до реализации API."),
]
TASK_INFO = {
    21: ("P1", "Политика и область анализа", "Спецификация простого линкера"),
    22: ("P1", "Линковка, unknown и метрики", "Правило для неуверенной принадлежности"),
    23: ("P2", "Базовая линковка и протокол сравнения", "Решение о пользе фильтра допуска"),
    24: ("P1", "Типы признаков и принадлежность людям", "Правила нормализации и повторного учёта"),
    25: ("P0", "Политика алерта и протокол метрик", "Схема и предложения к инструкции разметки"),
    26: ("P0", "Сценарии MVP и схема разметки", "План сценариев, объёма и выборок"),
    27: ("P0", "Метрики, разметка и baseline", "Протокол проверки вклада сессионного слоя"),
    28: ("P1", "Границы замера и доступное железо", "Предложение бюджета и методика измерения"),
    29: ("P1", "Структура состояния и длительная сессия", "Политика хранения, лимитов и TTL"),
}


def flatten_for_viewers(wb):
    """Put actual headers first and avoid opening in an empty answer pane."""
    for sheet in wb:
        heights = {row - 4: dim.height for row, dim in sheet.row_dimensions.items() if row >= 5}
        for merged in list(sheet.merged_cells.ranges):
            sheet.unmerge_cells(str(merged))
        sheet.delete_rows(1, 4)
        for cells in sheet.iter_rows():
            for cell in cells:
                if cell.hyperlink is not None:
                    cell.hyperlink.ref = cell.coordinate
        sheet.row_dimensions.clear()
        for row, height in heights.items():
            sheet.row_dimensions[row].height = height
        sheet.row_dimensions[1].height = 38
        sheet.freeze_panes = "A2"
        sheet.sheet_view.topLeftCell = "A1"
        sheet.sheet_view.selection = [Selection(pane="bottomLeft", activeCell="A2", sqref="A2")]
        sheet.sheet_view.zoomScale = 85
        sheet.print_title_rows = "1:1"
        sheet.print_area = f"A1:{sheet.cell(1, sheet.max_column).column_letter}{sheet.max_row}"
        for table in sheet.tables.values():
            bounds = CellRange(table.ref)
            bounds.shift(row_shift=-4)
            table.ref = str(bounds)
        for validation in sheet.data_validations.dataValidation:
            ranges = []
            for cell_range in validation.sqref.ranges:
                shifted = CellRange(str(cell_range))
                shifted.shift(row_shift=-4)
                ranges.append(str(shifted))
            validation.sqref = " ".join(ranges)


def use_shared_strings(path):
    """Write an explicit shared-string table for spreadsheet preview clients."""
    main_ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel_ns = "http://schemas.openxmlformats.org/package/2006/relationships"
    types_ns = "http://schemas.openxmlformats.org/package/2006/content-types"
    ET.register_namespace("", main_ns)
    with ZipFile(path) as archive:
        entries = {name: archive.read(name) for name in archive.namelist()}
    values, indexes = [], {}
    count = 0
    for name, data in list(entries.items()):
        if not re.fullmatch(r"xl/worksheets/sheet\d+\.xml", name):
            continue
        root = ET.fromstring(data)
        for cell in root.iter(f"{{{main_ns}}}c"):
            if cell.get("t") != "inlineStr":
                continue
            inline = cell.find(f"{{{main_ns}}}is")
            value = "".join(inline.itertext())
            if value not in indexes:
                indexes[value] = len(values)
                values.append(value)
            cell.remove(inline)
            cell.set("t", "s")
            ET.SubElement(cell, f"{{{main_ns}}}v").text = str(indexes[value])
            count += 1
        entries[name] = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    strings = ET.Element(f"{{{main_ns}}}sst", count=str(count), uniqueCount=str(len(values)))
    for value in values:
        item = ET.SubElement(strings, f"{{{main_ns}}}si")
        text = ET.SubElement(item, f"{{{main_ns}}}t")
        text.set("{http://www.w3.org/XML/1998/namespace}space", "preserve")
        text.text = value
    entries["xl/sharedStrings.xml"] = ET.tostring(strings, encoding="utf-8", xml_declaration=True)
    relations = ET.fromstring(entries["xl/_rels/workbook.xml.rels"])
    ET.SubElement(relations, f"{{{rel_ns}}}Relationship", {
        "Id": "rIdSharedStrings", "Type": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/sharedStrings",
        "Target": "sharedStrings.xml",
    })
    entries["xl/_rels/workbook.xml.rels"] = ET.tostring(relations, encoding="utf-8", xml_declaration=True)
    types = ET.fromstring(entries["[Content_Types].xml"])
    ET.SubElement(types, f"{{{types_ns}}}Override", {
        "PartName": "/xl/sharedStrings.xml",
        "ContentType": "application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml",
    })
    entries["[Content_Types].xml"] = ET.tostring(types, encoding="utf-8", xml_declaration=True)
    temporary = path.with_suffix(".tmp.xlsx")
    with ZipFile(temporary, "w", compression=ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    temporary.replace(path)


def read_agenda():
    text = SOURCE.read_text(encoding="utf-8")
    discussion, remainder = text.split("## Вынесено из повестки", 1)
    rows = []
    for line in discussion.splitlines():
        if not line.startswith("|"):
            continue
        cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if len(cells) == 6 and cells[0] != "Вопрос" and not cells[0].startswith("---"):
            rows.append((cells[0], cells[-1]))
    ordered = []
    used = set()
    for prefix, priority, reason in QUESTION_ORDER:
        matches = [(i, row) for i, row in enumerate(rows) if row[0].startswith(prefix)]
        if len(matches) != 1 or matches[0][0] in used:
            raise ValueError(f"Agenda changed: ambiguous or missing question {prefix!r}")
        index, (question, mentor) = matches[0]
        used.add(index)
        ordered.append((priority, question, mentor, reason))
    if len(used) != len(rows):
        raise ValueError("Agenda contains questions without an assigned priority")
    tasks = []
    for line in remainder.splitlines():
        match = re.match(r"\|\s*(.*?)\s*\|\s*\[#(\d+)\]\((https://[^)]+)\)\s*\|", line)
        if match:
            title, number, url = match.groups()
            tasks.append((int(number), title, url))
    if {item[0] for item in tasks} != set(TASK_INFO):
        raise ValueError("Research issue list changed; update priorities first")
    return ordered, sorted(tasks, key=lambda item: (TASK_INFO[item[0]][0], item[0]))


def setup_sheet(ws, title, subtitle, headers, widths):
    last = len(headers)
    ws.sheet_view.showGridLines = False
    ws.sheet_view.zoomScale = 75
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=last)
    ws.cell(1, 1, title)
    ws.cell(1, 1).font = Font(name="Calibri", size=19, bold=True, color="FFFFFF")
    ws.cell(1, 1).fill = PatternFill("solid", fgColor=NAVY)
    ws.row_dimensions[1].height = 38
    for row, value in [(2, subtitle), (3, "Приоритеты предложены для обсуждения. Решения команды и ответы ментора пока не заполнены.")]:
        ws.merge_cells(start_row=row, start_column=1, end_row=row, end_column=last)
        cell = ws.cell(row, 1, value)
        cell.font = Font(name="Calibri", size=11, color=GREY)
        cell.alignment = Alignment(vertical="center", wrap_text=True)
        ws.row_dimensions[row].height = 30
    for col, header in enumerate(headers, 1):
        cell = ws.cell(5, col, header)
        cell.font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor=NAVY)
        cell.alignment = Alignment(wrap_text=True, vertical="center")
    ws.row_dimensions[5].height = 36
    for letter, width in widths.items():
        ws.column_dimensions[letter].width = width
    ws.freeze_panes = "C6"
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.orientation = "landscape"
    ws.page_setup.paperSize = ws.PAPERSIZE_A3
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0
    ws.print_title_rows = "1:5"
    ws.oddFooter.center.text = "Сессионная детекция ПДн • Вопросы команды"
    ws.oddFooter.right.text = "Страница &P из &N"


def style_row(ws, row, priority, height):
    ws.row_dimensions[row].height = height
    for cell in ws[row]:
        cell.font = Font(name="Calibri", size=11, color=INK)
        cell.alignment = Alignment(wrap_text=True, vertical="top")
        cell.border = Border(bottom=Side(style="hair", color="D8E1EB"))
    background, foreground, explanation = PRIORITIES[priority]
    ws.cell(row, 1).fill = PatternFill("solid", fgColor=background)
    ws.cell(row, 1).font = Font(name="Calibri", size=12, bold=True, color=foreground)
    ws.cell(row, 1).comment = Comment(explanation, "Редакционная заметка")


def finish_table(ws, name, last_col, last_row):
    table = Table(displayName=name, ref=f"A5:{last_col}{last_row}")
    table.tableStyleInfo = TableStyleInfo(name="TableStyleMedium2", showRowStripes=True)
    ws.add_table(table)
    ws.print_options.horizontalCentered = True
    ws.print_area = f"A1:{last_col}{last_row}"


def build():
    questions, tasks = read_agenda()
    wb = Workbook()
    wb.properties.title = "Вопросы команды — приоритеты обсуждения"
    wb.properties.subject = "Сессионная детекция ПДн"
    wb.properties.creator = "Команда проекта"
    wb.properties.description = "Повестка, позиции участников и связанные исследовательские задачи"
    ws = wb.active
    ws.title = "Вопросы команды"
    setup_sheet(ws, "Вопросы команды • 04.11.2026", "Заполняйте позиции участников; столбец «Ментору» содержит рекомендацию, а не статус отправки.",
                ["Приоритет", "Вопрос", "Андрей", "Вова", "Данил", "Олеся", "Отправить ли ментору на ответ"],
                {"A": 13, "B": 76, "C": 20, "D": 20, "E": 20, "F": 20, "G": 43})
    for row, (priority, question, mentor, reason) in enumerate(questions, 6):
        ws.append([priority, question, None, None, None, None, mentor])
        # append() starts after the header on row 5.
        style_row(ws, row, priority, max(105, 19 * ((len(question) + 61) // 62) + 24))
        ws.cell(row, 2).comment = Comment(f"Почему этот приоритет: {reason}\nИсточник: {SOURCE.relative_to(ROOT).as_posix()}", "Редакционная заметка")
        for col in range(3, 7):
            ws.cell(row, col).fill = PatternFill("solid", fgColor=BLUE)
    priority_validation = DataValidation(type="list", formula1='"P0,P1,P2"')
    priority_validation.error = "Выберите P0, P1 или P2."
    priority_validation.errorTitle = "Неизвестный приоритет"
    priority_validation.showErrorMessage = True
    ws.add_data_validation(priority_validation)
    priority_validation.add(f"A6:A{5 + len(questions)}")
    finish_table(ws, "TeamQuestions", "G", 5 + len(questions))

    task_ws = wb.create_sheet("Исследования")
    setup_sheet(task_ws, "Исследования • отдельные issues", "Вынесены из повестки вопросов. Нажмите на номер задачи, чтобы открыть её в GitHub.",
                ["Приоритет", "Тема", "Issue", "Зависимости", "Ожидаемый результат"],
                {"A": 13, "B": 58, "C": 14, "D": 47, "E": 57})
    for row, (number, title, url) in enumerate(tasks, 6):
        priority, dependencies, outcome = TASK_INFO[number]
        task_ws.append([priority, title, f"#{number}", dependencies, outcome])
        style_row(task_ws, row, priority, 65)
        task_ws.cell(row, 3).hyperlink = url
        task_ws.cell(row, 3).font = Font(name="Calibri", size=11, underline="single", color="0563C1")
    finish_table(task_ws, "ResearchTasks", "E", 5 + len(tasks))

    guide = wb.create_sheet("Как работать")
    setup_sheet(guide, "Как работать с повесткой", "Приоритет — порядок обсуждения, а не утверждённый дедлайн или назначение исполнителя.",
                ["Раздел", "Пояснение"], {"A": 29, "B": 120})
    notes = [
        ("P0 — сначала", "Решения, определяющие политику алерта, границы данных и протокол оценки. Обсудить до основной разметки."),
        ("P1 — далее", "Пограничные случаи и поведение накопления. Нужны до реализации и разметки соответствующих сценариев; если они входят в первую выборку, обсуждаем их вместе с P0."),
        ("P2 — после основы", "Детали интерфейса и дополнительные механизмы после выбора базовой политики. Согласовать до соответствующей реализации."),
        ("Позиции участников", "Голубые ячейки оставлены пустыми для позиций Андрея, Вовы, Данила и Олеси. Заполнять можно свободным текстом."),
        ("Почему такой порядок", "Наведите указатель на ячейку вопроса: примечание объясняет его приоритет. Для совместного обсуждения можно менять приоритет через выпадающий список."),
        ("Столбец «Ментору»", "Это рекомендация о необходимости ответа. Перед повторной отправкой проверяйте, не включён ли вопрос в уже отправленный список."),
        ("Классы ПДн", "Список классов уже отправлен ментору по подтверждению автора PR #16. Вопрос исключён из повторной отправки; это не означает получение согласования."),
        ("Текущий / исторический алерт", "Вынесен в комментарий к PR Андрея и не повторяется в повестке. Вопрос о включении исправлений в MVP оставлен."),
        ("Общий факт", "Обсуждаем явную принадлежность одного факта нескольким людям. Родство само по себе не доказывает общие адрес, фамилию или отчество."),
        ("Вымышленные примеры", "Речь о различении личных сведений и просьбы придумать персонажа в анализируемом диалоге. Собственные данные проекта остаются только синтетическими."),
        ("Исходная повестка", SOURCE.relative_to(ROOT).as_posix()),
        ("Воспроизведение", "Из корня проекта: python tools/build_discussion_workbook.py (требуется openpyxl). Изменения ответов в Excel не переносятся в исходную Markdown-повестку автоматически; повторная генерация заменяет файл."),
        ("Комментарий о вердикте", f"{BASE}/pull/20#issuecomment-6634934425"),
        ("Ответ на ревью", f"{BASE}/pull/16#issuecomment-6635505994"),
    ]
    for row, (section, description) in enumerate(notes, 6):
        guide.append([section, description])
        guide.row_dimensions[row].height = 52
        for cell in guide[row]:
            cell.font = Font(name="Calibri", size=11, color=INK)
            cell.alignment = Alignment(wrap_text=True, vertical="top")
        guide.cell(row, 1).font = Font(name="Calibri", size=11, bold=True, color=INK)
        if description.startswith("https://"):
            guide.cell(row, 2).hyperlink = description
            guide.cell(row, 2).font = Font(name="Calibri", size=11, underline="single", color="0563C1")
    guide.freeze_panes = "B6"
    guide.print_area = f"A1:B{5 + len(notes)}"
    # The deliverable is deliberately a single discussion sheet.
    wb.remove(task_ws)
    wb.remove(guide)
    wb.properties.description = "Приоритизированные вопросы с конкретными вариантами для сравнения и позициями участников"
    flatten_for_viewers(wb)
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    draft_copy = ROOT / "_drafts/voprosy-komandy-prioritety.xlsx"
    for existing_path in (OUTPUT, draft_copy):
        if not existing_path.exists():
            continue
        existing = load_workbook(existing_path)
        existing_agenda = existing.worksheets[0]
        start_row = 6 if existing_agenda.cell(5, 2).value == "Вопрос" else 2
        if any(existing_agenda.cell(row, col).value not in (None, "")
               for row in range(start_row, existing_agenda.max_row + 1)
               for col in range(3, 7)):
            raise ValueError("Participant responses found; preserve the existing workbook before regenerating")
    wb.save(OUTPUT)
    use_shared_strings(OUTPUT)

    verified = load_workbook(OUTPUT)
    agenda = verified["Вопросы команды"]
    if agenda.max_row != len(questions) + 1:
        raise ValueError("Unexpected question row count")
    for row, (priority, question, mentor, _) in enumerate(questions, 2):
        if [agenda.cell(row, col).value for col in (1, 2, 7)] != [priority, question, mentor]:
            raise ValueError("Workbook does not match the source agenda")
        if any(agenda.cell(row, col).value is not None for col in range(3, 7)):
            raise ValueError("Participant answer cells must be blank")
    if verified.sheetnames != ["Вопросы команды"]:
        raise ValueError("Only the discussion sheet should be included")
    if any("PR #16" in agenda.cell(row, 2).value or "PR #19" in agenda.cell(row, 2).value
           for row in range(2, agenda.max_row + 1)):
        raise ValueError("Questions must describe choices rather than PR conflicts")
    draft_copy.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(OUTPUT, draft_copy)
    print(f"Created and verified: {OUTPUT}")
    print(f"Questions: {len(questions)}; sheets: {len(verified.sheetnames)}")


if __name__ == "__main__":
    build()
