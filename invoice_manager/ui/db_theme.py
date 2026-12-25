"""Shared workspace chrome for デジビルGR. Keep native controls in other dialogs."""
import tkinter as tk
from tkinter import ttk

NAVY = "#0D203B"
BLUE = "#134D98"
LIGHT = "#9DCFFF"
INK = "#152A43"
FACE = ("Yu Gothic UI", 10)
BOLD = (*FACE, "bold")


def _logo(master):
    # Custom DB monogram, with a folded document corner.
    image = tk.PhotoImage(master=master, width=36, height=36)
    image.put(BLUE, to=(0, 0, 36, 36))
    for y in range(8):
        image.put(LIGHT, to=(28 + y, 0, 36, y + 1))
    for x, glyph in ((4, ("111110", "110011", "110011", "110011", "110011", "110011", "111110")),
                     (19, ("111110", "110011", "110011", "111110", "110011", "110011", "111110"))):
        for y, line in enumerate(glyph):
            for j, pixel in enumerate(line):
                if pixel == "1":
                    image.put("white", to=(x+j*2, 8+y*3, x+j*2+2, 11+y*3))
    return image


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
    tk.Label(bar, text="デジビルGR", bg=NAVY, fg="white",
             font=("Yu Gothic UI", 13, "bold")).pack(side="left", padx=(9, 15))
    tk.Frame(bar, width=1, height=21, bg="#49627F").pack(side="left")
    tk.Label(bar, text=title, bg=NAVY, fg=LIGHT,
             font=("Yu Gothic UI", 11, "bold")).pack(side="left", padx=14)
    return bar
