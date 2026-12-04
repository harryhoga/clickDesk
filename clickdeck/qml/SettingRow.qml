import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    id: row
    property string title
    property string detail
    default property alias actions: buttons.data
    Layout.fillWidth: true
    spacing: 10
    ColumnLayout {
        Layout.fillWidth: true
        spacing: 3
        Label { text: row.title; Layout.fillWidth: true; wrapMode: Text.Wrap; font.bold: true; font.pixelSize: 16 }
        Label { text: row.detail; visible: text.length > 0; Layout.fillWidth: true; wrapMode: Text.Wrap; color: "#64646a" }
    }
    RowLayout { id: buttons; spacing: 4 }
}
