"""Shared workspace chrome for CivilCore DB. Keep native controls in other dialogs."""
import tkinter as tk
from tkinter import ttk

NAVY = "#0D203B"
BLUE = "#134D98"
LIGHT = "#9DCFFF"
INK = "#152A43"
FACE = ("Yu Gothic UI", 10)
BOLD = (*FACE, "bold")


# CivilCore DB, approved B design. Coordinates use the 264 x 160 artwork grid.
def render_mark(size):
    from PIL import Image, ImageDraw

    scale = max(2, (size * 4 + 263) // 264)
    mark = Image.new("RGBA", (264 * scale, 264 * scale))
    draw = ImageDraw.Draw(mark)

    def polygon(points, color):
        draw.polygon([(x * scale, (y + 52) * scale) for x, y in points], color)

    clear = (0, 0, 0, 0)
    polygon([(0, 160), (54, 66), (92, 66), (56, 128), (86, 128), (122, 65),
             (103, 32), (21, 32), (40, 0), (122, 0), (160, 65), (105, 160)], "#F0EFED")
    polygon([(132, 0), (234, 0), (262, 48), (244, 80), (262, 112), (234, 160),
             (115, 160), (170, 65)], "#52A6FF")
    polygon([(187, 31), (206, 64), (216, 64), (226, 47), (217, 31)], clear)
    polygon([(188, 96), (169, 129), (217, 129), (226, 113), (216, 96)], clear)
    return mark.resize((size, size), Image.Resampling.LANCZOS)


def header(window, title):
    style = ttk.Style(window)
    if "DB.border" not in style.element_names():
        style.element_create("DB.border", "from", "clam", "border")
    for name, bg, hover, edge in (
        ("DB.TButton", "#203958", "#305579", "#486481"),
        ("Primary.DB.TButton", BLUE, "#1765BD", "#397BC2"),
        ("Menu.DB.TButton", "#FFFFFF", "#E1EFFF", "#BACADB"),
    ):
        style.layout(name, [("DB.border", {"sticky": "nswe", "children": [
            ("Button.padding", {"sticky": "nswe", "children": [
                ("Button.focus", {"sticky": "nswe", "children": [
                    ("Button.label", {"sticky": "nswe"})]})]})]})])
        style.configure(name, font=FACE, anchor="center", padding=(9, 4), width=0,
                        foreground=INK if bg == "#FFFFFF" else "white", background=bg,
                        bordercolor=edge, lightcolor=bg, darkcolor=bg, borderwidth=1, relief="flat")
        style.map(name, background=[("disabled", "#D9E1EB"), ("pressed", "#5882AE"), ("active", hover)],
                  foreground=[("disabled", "#596B80")])
    style.configure("InvoiceList.Treeview", font=FACE, foreground=INK, rowheight=38)
    style.configure("InvoiceList.Treeview.Heading", font=BOLD, foreground=INK, padding=(3, 4))
    style.map("InvoiceList.Treeview", background=[("selected", BLUE)], foreground=[("selected", "white")])
    style.configure("DB.TLabelframe.Label", foreground=BLUE, font=BOLD)
    style.configure("DB.TNotebook.Tab", font=BOLD, padding=(8, 4))
    style.map("DB.TNotebook.Tab", foreground=[("selected", BLUE)])
    bar = tk.Frame(window, bg=NAVY, padx=12, pady=6)
    bar.pack(fill="x")
    from PIL import ImageTk
    bar.logo = ImageTk.PhotoImage(render_mark(40), master=window)
    window.iconphoto(False, bar.logo, ImageTk.PhotoImage(render_mark(16), master=window),
                     ImageTk.PhotoImage(render_mark(32), master=window))
    tk.Label(bar, image=bar.logo, bg=NAVY, bd=0).pack(side="left")
    tk.Label(bar, text="CivilCore", bg=NAVY, fg="#F0EFED",
             font=("Segoe UI", 12, "bold")).pack(side="left", padx=(6, 0))
    tk.Label(bar, text="DB", bg=NAVY, fg="#52A6FF",
             font=("Segoe UI", 12, "bold")).pack(side="left", padx=(3, 15))
    tk.Frame(bar, width=1, height=21, bg="#49627F").pack(side="left")
    tk.Label(bar, text=title, bg=NAVY, fg=LIGHT,
             font=("Yu Gothic UI", 11, "bold")).pack(side="left", padx=14)
    return bar
