import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Frame {
    id: panel
    property string heading
    default property alias items: column.data
    Layout.fillWidth: true
    padding: 18
    background: Rectangle {
        color: panel.palette.base
        border.color: Qt.alpha(panel.palette.text, 0.12)
        radius: 16
    }
    contentItem: ColumnLayout {
        id: column
        spacing: 10
        Label {
            text: panel.heading
            font.pixelSize: 15
            font.bold: true
            visible: text !== ""
            Layout.bottomMargin: 4
        }
    }
}
