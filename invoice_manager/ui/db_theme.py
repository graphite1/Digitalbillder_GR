"""Shared workspace chrome for CivilCore DB. Keep native controls in other dialogs."""
import tkinter as tk
from tkinter import ttk

NAVY = "#0D203B"
BLUE = "#134D98"
LIGHT = "#9DCFFF"
INK = "#152A43"
FACE = ("Yu Gothic UI", 10)
BOLD = (*FACE, "bold")


def _logo(master):
    from PIL import Image, ImageDraw, ImageTk

    mark = Image.new("RGBA", (240, 240))
    draw = ImageDraw.Draw(mark)
    clear = (0, 0, 0, 0)
    draw.polygon([(5, 37), (80, 37), (125, 120), (80, 203), (5, 203)], "#F0EFED")
    draw.polygon([(39, 71), (60, 71), (87, 120), (60, 169), (39, 169)], clear)
    draw.polygon([(96, 37), (209, 37), (236, 84), (215, 120), (236, 156),
                  (209, 203), (96, 203), (142, 120)], "#52A6FF")
    draw.polygon([(150, 70), (189, 70), (199, 87), (190, 103), (168, 103)], clear)
    draw.polygon([(168, 137), (190, 137), (199, 153), (189, 170), (150, 170)], clear)
    return ImageTk.PhotoImage(mark.resize((40, 40), Image.Resampling.LANCZOS), master=master)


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
    bar.logo = _logo(window)
    window.iconphoto(False, bar.logo)
    tk.Label(bar, image=bar.logo, bg=NAVY, bd=0).pack(side="left")
    tk.Label(bar, text="CivilCore", bg=NAVY, fg="#F0EFED",
             font=("Segoe UI", 12, "bold")).pack(side="left", padx=(6, 0))
    tk.Label(bar, text="DB", bg=NAVY, fg="#52A6FF",
             font=("Segoe UI", 12, "bold")).pack(side="left", padx=(3, 15))
    tk.Frame(bar, width=1, height=21, bg="#49627F").pack(side="left")
    tk.Label(bar, text=title, bg=NAVY, fg=LIGHT,
             font=("Yu Gothic UI", 11, "bold")).pack(side="left", padx=14)
    return bar
