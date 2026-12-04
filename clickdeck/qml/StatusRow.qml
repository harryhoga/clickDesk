import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

RowLayout {
    property string title
    property string value
    Layout.fillWidth: true
    spacing: 12
    Label { text: title; Layout.preferredWidth: 108; font.bold: true }
    Label { text: value; wrapMode: Text.WrapAnywhere; Layout.fillWidth: true; opacity: 0.82 }
}
