"""Insert console fragments without losing explicit paragraph alignment."""

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QTextBlockFormat, QTextCursor


CENTER_FIRST = "<!-- oscam:center-first -->"


def append_system_check_fragment(cursor, fragment):
    """Append trusted worker HTML, keeping earlier console output unchanged."""
    document = cursor.document()
    cursor.movePosition(QTextCursor.MoveOperation.End)
    if document.characterCount() > 1:
        cursor.insertBlock()

    centered = fragment.lstrip().startswith(CENTER_FIRST)
    start = cursor.position()
    if centered:
        # insertHtml can merge its first paragraph into the current block.
        fmt = cursor.blockFormat()
        fmt.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        cursor.setBlockFormat(fmt)

    cursor.insertHtml(fragment)

    if not centered:
        return

    # Apply the alignment to the actual inserted block as well. Depending on
    # the HTML wrapper, Qt can create a new block instead of merging it.
    end = cursor.position()
    block = document.findBlock(start)
    while (block.isValid() and block.position() < end
           and not block.text().strip()):
        block = block.next()
    if not block.isValid() or block.position() >= end:
        return

    paragraph = QTextCursor(block)
    fmt = paragraph.blockFormat()
    fmt.setAlignment(Qt.AlignmentFlag.AlignHCenter)
    paragraph.setBlockFormat(fmt)

    # A centered footer must not also center subsequent ordinary log lines
    # (append_info uses HTML line breaks in the current paragraph).
    if cursor.block().position() == block.position():
        cursor.insertBlock(QTextBlockFormat())
    elif not cursor.block().text().strip():
        fmt = cursor.blockFormat()
        fmt.setAlignment(Qt.AlignmentFlag.AlignLeft)
        cursor.setBlockFormat(fmt)
