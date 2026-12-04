import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    property alias text: label.text
    Layout.fillWidth: true
    Layout.topMargin: 8
    spacing: 12
    Label { id: label; font.bold: true; color: "#636369"; font.pixelSize: 15 }
    Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: "#e1e1e4" }
}
