"""Small paginated result models and a virtual page list."""
from PyQt6.QtCore import QAbstractTableModel, QModelIndex, Qt

EMPTY_INDEX = QModelIndex()


class Rows(QAbstractTableModel):
    def __init__(self, columns, parent=None):
        super().__init__(parent)
        self.columns, self.rows = columns, []

    def replace(self, rows):
        self.beginResetModel()
        self.rows = rows
        self.endResetModel()

    def append(self, row):
        index = len(self.rows)
        self.beginInsertRows(EMPTY_INDEX, index, index)
        self.rows.append(row)
        self.endInsertRows()

    def update_rows(self, start, rows):
        if not rows:
            return
        end = start + len(rows)
        self.rows[start:end] = rows
        self.dataChanged.emit(self.index(start, 0), self.index(end - 1, len(self.columns) - 1))

    def rowCount(self, parent=EMPTY_INDEX):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=EMPTY_INDEX):
        return len(self.columns)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or role not in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.ToolTipRole):
            return None
        value = self.rows[index.row()]
        for key in self.columns[index.column()][1].split("."):
            value = value.get(key) if isinstance(value, dict) else None
        return "Not Available" if value is None else str(value)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            return self.columns[section][0]
        return super().headerData(section, orientation, role)


class Pages(QAbstractTableModel):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.count = 0

    def set_count(self, count):
        self.beginResetModel()
        self.count = count
        self.endResetModel()

    def rowCount(self, parent=EMPTY_INDEX):
        return 0 if parent.isValid() else self.count

    def columnCount(self, parent=EMPTY_INDEX):
        return 1

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role == Qt.ItemDataRole.DisplayRole:
            return f"Page {index.row() + 1:,}"
        return None
