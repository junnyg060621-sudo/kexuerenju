"""Local shape check for the five-slot counter. No external OCR engine."""

def looks_like_five(glyph):
    # Normalized 24 x 40 glyph: flat cap, left stem, middle bar, right bowl.
    ink = glyph > 127
    def bar(y1, y2):
        return ink[y1:y2].sum(axis=1).max()
    return (bar(0, 5) >= 13 and ink[:4, 18:].any()
            and ink[7:13, :10].any(axis=1).all()
            and ink[8:12, 15:].mean() < .16
            and bar(12, 22) >= 10
            and ink[23:30, 14:].any(axis=1).all()
            and ink[24:28, :9].mean() < .20
            and bar(32, 40) >= 10)
