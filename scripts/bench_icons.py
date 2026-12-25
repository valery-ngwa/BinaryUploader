"""Small antialiased line icons for the navigation rail."""
from PIL import Image, ImageDraw, ImageTk


def icon(master, name, color, size):
    scale = 5
    img = Image.new("RGBA", (24*scale, 24*scale))
    draw = ImageDraw.Draw(img)

    def coords(points):
        return tuple(round(v*scale) for v in points)

    def line(*points):
        draw.line(coords(points), color, width=2*scale, joint="curve")

    def box(*points):
        draw.rounded_rectangle(coords(points), radius=2*scale, outline=color, width=2*scale)

    def circle(x, y, radius, filled=False):
        draw.ellipse(coords((x-radius, y-radius, x+radius, y+radius)),
                     outline=color, fill=color if filled else None, width=2*scale)

    if name == "Refresh":
        draw.arc(coords((3, 3, 21, 21)), 45, 320, color, 2*scale)
        line(14, 7, 20, 7, 20, 1)
    elif name == "Copy":
        box(8, 8, 21, 21)
        line(5, 16, 3, 16, 3, 3, 16, 3, 16, 5)
    elif name == "Clear":
        line(3, 6, 21, 6)
        line(9, 3, 15, 3)
        line(6, 6, 7, 21, 17, 21, 18, 6)
        line(10, 10, 10, 17)
        line(14, 10, 14, 17)
    elif name == "Run":
        draw.polygon(coords((6, 3, 21, 12, 6, 21)), fill=color)
    elif name == "New":
        line(5, 21, 5, 3, 14, 3, 19, 8, 19, 21, 5, 21)
        line(14, 3, 14, 8, 19, 8)
        line(8, 14, 16, 14)
        line(12, 10, 12, 18)
    elif name == "Save":
        line(3, 21, 3, 3, 16, 3, 21, 8, 21, 21, 3, 21)
        line(8, 3, 8, 9, 15, 9, 15, 3)
        line(7, 21, 7, 14, 17, 14, 17, 21)
    elif name in ("Undo", "Redo"):
        def turn(x):
            return x if name == "Undo" else 24-x
        line(turn(9), 3, turn(3), 9, turn(9), 15)
        line(turn(4), 9, turn(13), 9, turn(17), 10, turn(20), 13, turn(20), 17, turn(18), 21)
    elif name == "Validate":
        circle(12, 12, 9)
        line(7, 12, 11, 16, 17, 9)
    elif name == "Code":
        line(7, 6, 2, 12, 7, 18)
        line(17, 6, 22, 12, 17, 18)
        line(14, 3, 10, 21)
    elif name == "Generate":
        line(3, 19, 14, 8, 17, 11, 6, 22, 3, 19)
        line(11, 11, 14, 14)
        for x, y, r in ((6, 6, 3), (19, 4, 2), (19, 18, 3)):
            line(x-r, y, x+r, y)
            line(x, y-r, x, y+r)
    elif name == "Export":
        line(12, 3, 12, 16)
        line(6, 10, 12, 16, 18, 10)
        line(3, 15, 3, 21, 21, 21, 21, 15)
    elif name == "Cancel":
        box(5, 5, 19, 19)
    elif name == "Report":
        box(4, 3, 20, 21)
        for x, y in ((8, 13), (12, 7), (16, 10)):
            line(x, 17, x, y)
    elif name in ("Saved projects", "Open"):
        line(3, 19, 3, 5, 10, 5, 12, 8, 21, 8, 21, 19, 3, 19)
        line(3, 11, 21, 11)
    elif name == "Build & Upload":
        line(12, 16, 12, 3)
        line(6, 9, 12, 3, 18, 9)
        line(3, 14, 3, 20, 21, 20, 21, 14)
    elif name == "Firmware library":
        box(3, 4, 8, 20)
        box(10, 4, 15, 20)
        line(17, 5, 21, 20)
    elif name in ("Flash from Files", "Flash"):
        line(13, 2, 4, 14, 11, 14, 10, 22, 20, 9, 13, 9, 13, 2)
    elif name == "Wi-Fi OTA":
        for radius in (14, 9, 5):
            draw.arc(coords((12-radius, 19-radius, 12+radius, 19+radius)), 225, 315, color, 2*scale)
        circle(12, 19, 1.5, True)
    elif name == "Batch Flash":
        for x in (3, 13):
            for y in (3, 13):
                box(x, y, x+8, y+8)
    elif name in ("Serial Monitor", "Monitor"):
        box(2, 3, 22, 17)
        line(12, 17, 12, 21)
        line(7, 21, 17, 21)
        line(5, 11, 9, 11, 11, 7, 14, 13, 16, 10, 19, 10)
    elif name == "Live Graph":
        line(3, 3, 3, 20, 22, 20)
        line(6, 15, 11, 9, 15, 13, 21, 5)
    elif name == "Bench Tests":
        box(4, 4, 20, 22)
        box(8, 2, 16, 7)
        line(8, 14, 11, 17, 16, 11)
    elif name == "Board Config":
        for x, y in ((9, 5), (16, 12), (7, 19)):
            line(2, y, x-2, y)
            line(x+2, y, 22, y)
            circle(x, y, 2.5)
    elif name == "Device details":
        box(5, 5, 19, 19)
        box(9, 9, 15, 15)
        for i in (8, 12, 16):
            line(i, 2, i, 5)
            line(i, 19, i, 22)
            line(2, i, 5, i)
            line(19, i, 22, i)
    elif name == "MCU Configurator":
        box(3, 3, 21, 21)
        for x in (7, 12, 17):
            circle(x, 7, 1.3, True)
            circle(x, 17, 1.3, True)
        line(7, 7, 7, 12, 17, 12, 17, 17)
    elif name == "PowerShell":
        box(2, 4, 22, 20)
        line(6, 8, 10, 12, 6, 16)
        line(12, 16, 18, 16)
    elif name in ("Programming tools", "Build"):
        line(13, 4, 11, 7, 11, 11, 3, 18, 6, 21, 14, 13, 18, 13, 21, 10,
             21, 7, 17, 10, 14, 7, 17, 3, 13, 4)
    elif name == "Controllers and OTA packages":
        line(12, 2, 3, 7, 3, 17, 12, 22, 21, 17, 21, 7, 12, 2)
        line(3, 7, 12, 12, 21, 7)
        line(12, 12, 12, 22)
    elif name in ("Collapse sidebar", "Expand sidebar"):
        box(2, 3, 22, 21)
        line(9, 4, 9, 20)
        a, b = (18, 14) if name.startswith("Collapse") else (13, 17)
        line(a, 8, b, 12, a, 16)
    else:
        raise ValueError(name)
    return ImageTk.PhotoImage(img.resize((size, size), Image.Resampling.LANCZOS), master=master)

def decorate(button, name, color="#1767ad"):
    """Keep the image alive for the lifetime of its control."""
    size = max(15, button.winfo_pixels("12p"))
    normal = icon(button, name, color, size)
    disabled = icon(button, name, "#8796a8", size)
    button._action_images = (normal, disabled)
    button.configure(image=[normal, "disabled", disabled], compound="left")
    return button
