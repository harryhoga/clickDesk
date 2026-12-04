import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

Panel {
    id: tile
    required property string title
    required property string detail
    required property string action
    required property string iconName
    signal triggered()
    Layout.preferredWidth: 260
    Layout.fillHeight: true
    RowLayout {
        Layout.fillWidth: true
        Rectangle {
            implicitWidth: 36; implicitHeight: 36; radius: 10; color: "#eeeef0"
            Canvas {
                anchors.centerIn: parent; width: 24; height: 24
                onPaint: {
                    const c = getContext("2d")
                    c.reset(); c.lineWidth = 1.7; c.strokeStyle = "#424248"; c.lineCap = "round"
                    c.beginPath()
                    if (tile.iconName === "keys") {
                        c.roundedRect(2, 5, 20, 14, 3, 3)
                        for (let x of [6,10,14,18]) { c.moveTo(x,10); c.lineTo(x + 0.4,10) }
                        c.moveTo(8,14); c.lineTo(16,14)
                    } else if (tile.iconName === "audio") {
                        for (let i = 0; i < 5; i++) {
                            const h = [3,7,10,6,3][i]
                            c.moveTo(4 + i*4,12-h); c.lineTo(4 + i*4,12+h)
                        }
                    } else {
                        c.roundedRect(9,2,6,13,3,3)
                        c.moveTo(19,11); c.arc(12,11,7,0,Math.PI)
                        c.moveTo(12,18); c.lineTo(12,22); c.moveTo(8,22); c.lineTo(16,22)
                    }
                    c.stroke()
                }
            }
        }
        Item { Layout.fillWidth: true }
        PageButton { quiet: true; text: tile.action; onClicked: tile.triggered() }
    }
    Label { text: tile.title; font.bold: true; font.pixelSize: 17 }
    Label { text: tile.detail; color: "#616167"; Layout.fillWidth: true; wrapMode: Text.Wrap }
    Item { Layout.fillHeight: true }
}
