# Drawing (com.github.maoschanz.drawing), GTK3

Verified 2026-12-24, version from Ubuntu 26.04 archive.

- Launch: `gtk-launch com.github.maoschanz.drawing`; window title is "Unsaved file" until saved. A first-run dialog asks about the help manual: dismiss with `desk tree -w DIALOG_ID` + `desk act` on "No".
- Tools are `list item`s down the left edge, named by tooltip: Pencil, Eraser, Highlighter, Text, Rectangle selection, Free selection, Line, Curve, Shape, Crop, Scale, Rotate, Skew, Filters. Select with `desk click N`.
- Canvas: white area top-left of the window; when maximized at 100% zoom it was 1000x600 starting at screen 107,80. Draw with `desk drag X1,Y1 X2,Y2` in screen coordinates.
- Shape tool: the bottom-bar button "Shape options" opens a popover with radio buttons Rectangle, Rounded rectangle, Oval, Polygon, Free shape, Circle; outline Solid/Dashed/No outline; filling Empty shape, Main color, Secondary color and gradients. Choose with `desk act N`, close with Escape.
  - Rectangle and Oval: drag corner to opposite corner.
  - **Circle: drag from the centre outwards; the drag length is the radius.**
  - Polygon and Free shape: not tried.
- Line tool: each drag is one straight segment; chain drags for triangles, stars.
- Outline uses the main colour, filling the secondary.
- Colours: the first bottom-left swatch (`toggle button "Menu"` at the far left of the bottom bar) opens the main-colour palette, a popover of `radio button`s named "Blue", "Dark Purple", "Very Light Orange", "Black" and so on (9 hues x 5 shades). Pick with `desk act N` (action is `select`), then Escape. The third swatch button is the secondary colour (not tried).
- Pencil tool: freehand with `desk stroke -w "Unsaved file" X,Y X,Y ...`, or `-` with points on stdin and a blank line between strokes. Default 5 px brush; about 250 points per second drew smoothly, 4,600 points in under a minute. Each stroke is one undo step.
- Whole-picture recipe that worked: generate points per colour with a script, then per colour: open palette, `act` the colour, Escape, `desk stroke -`.
- Undo `ctrl+z` (one shape, segment or stroke per press), redo `ctrl+shift+z`. Repeating undo back to the start is the quickest way to wipe the canvas.
- Tool size spin button in the bottom bar: not tried.
- Verified 2026-12-25: the Pencil smooths its path, so long straight runs drawn with `desk stroke` come out slightly bowed. Use the Line tool with `desk drag` for straight edges (a five-drag pentagram came out clean) and keep the Pencil for curves such as a circle.
