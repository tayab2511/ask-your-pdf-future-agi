import pymupdf


def evaluation_pdf():
    doc = pymupdf.open()
    sections = []

    def page(title, text=""):
        sheet = doc.new_page()
        sections.append([1, title, len(doc)])
        sheet.insert_text((48, 55), title, fontsize=19)
        if text:
            sheet.insert_text((48, 90), text, fontsize=12)
        return sheet

    page("Project Overview", "The project codename is NORTHSTAR. The standard retention period is 30 days.")
    screenshot = page("Support Dashboard", "This panel shows the current incident details.")
    with pymupdf.open() as image:
        panel = image.new_page(width=460, height=100)
        panel.insert_text((20, 52), "Incident recovery code: ORCHID-4729", fontsize=22)
        screenshot.insert_image(pymupdf.Rect(48, 120, 508, 220), pixmap=panel.get_pixmap(dpi=160))
    page("Archive Policy", "The archive procedure uses a sealed vault. The archive checkpoint is TOPAZ.")
    page("Archive Revision", "The archive procedure uses a sealed vault. The archive checkpoint is JADE.")
    page("Pilot Findings", "The pilot measured retention at 45 days. This disagrees with the standard 30 days.")
    table_page = page("Regional Inventory")
    for x in (48, 175, 300):
        table_page.draw_line((x, 100), (x, 196))
    for y in (100, 124, 148, 172, 196):
        table_page.draw_line((48, y), (300, y))
    for row, cells in enumerate([("Region", "Stock"), ("North", "43"), ("East", "91"), ("South", "57")]):
        for col, cell in enumerate(cells):
            table_page.insert_text((55 + col * 127, 116 + row * 24), cell, fontsize=12)
    page("Security Findings", "The security assessment identified credential rotation as its key finding.")
    page("Final Recommendations", "The final recommendation requires weekly backups.")
    doc.set_toc(sections)
    data = doc.tobytes()
    doc.close()
    return data


CASES = (
    ("basic", "What is the project codename?", (1,), ("northstar",)),
    ("screenshot", "What is the incident recovery code shown in the dashboard?", (2,), ("orchid-4729",)),
    ("page", "What is the archive checkpoint on page 3?", (3,), ("topaz",)),
    ("comparison", "Compare the standard and pilot retention periods. Do they disagree?", (1, 5), ("30", "45")),
    ("document", "Summarize the entire document, including security and final recommendations.", (7, 8),
     ("credential rotation", "weekly backups")),
    ("table", "What stock values does the regional inventory list for North, East, and South?", (6,),
     ("43", "91", "57")),
    ("citation", "Compare the archive checkpoints on pages 3 and 4. Cite each page.", (3, 4), ("topaz", "jade")),
)
