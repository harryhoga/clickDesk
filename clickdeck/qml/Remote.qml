import QtQuick
import QtQuick.Controls
import "Keys.js" as LayoutData

Item {
    id: remote
    property string selected
    signal picked(string key)
    implicitWidth: 180
    implicitHeight: 350
    Rectangle {
        x: 12; y: 4; width: 122; height: 334; radius: 60; border.color: "#b8c2d0"
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "#cdd0d2" }
            GradientStop { position: 0.18; color: "#f3f3ee" }
            GradientStop { position: 0.8; color: "#edede9" }
            GradientStop { position: 1; color: "#c9c9c5" }
        }
        Rectangle { x: 8; y: 7; width: 106; height: 106; radius: 53; color: "#d9dcd8"; border.color: "#c1c4c4" }
        Rectangle { x: 59; y: 277; width: 4; height: 4; radius: 2; color: "#a6a8a6" }
    }
    Rectangle { x: 145; y: 46; width: 28; height: 105; radius: 14; color: "#d3d6d4"; border.color: "#a6b0ba" }
    Repeater {
        model: LayoutData.layout
        delegate: AbstractButton {
            required property var modelData
            readonly property bool direction: ["up","left","right","down"].indexOf(modelData.key) >= 0
            width: modelData.key === "ok" ? 42 : (modelData.x === 159 ? 22 : 32)
            height: width; x: modelData.x - width/2; y: modelData.y - height/2
            Accessible.name: modelData.name
            background: Rectangle {
                radius: width / 2
                color: remote.selected === modelData.key ? "#232325" : (direction ? "transparent" : "#fafaf6")
                border.width: direction ? 0 : 1; border.color: "#c8cbca"
            }
            contentItem: Text {
                text: modelData.glyph; color: remote.selected === modelData.key ? "white" : "#4b5664"
                horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            }
            onClicked: remote.picked(modelData.key)
        }
    }
}
