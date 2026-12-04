import QtQuick
import QtQuick.Controls

Button {
    id: button
    property bool quiet: false
    implicitHeight: 36
    leftPadding: 13
    rightPadding: 13
    opacity: enabled ? 1 : 0.45
    contentItem: Text {
        text: button.text
        font: button.font
        color: "#252528"
        horizontalAlignment: Text.AlignHCenter
        verticalAlignment: Text.AlignVCenter
    }
    background: Rectangle {
        radius: 9
        color: button.down ? "#dedee1" : button.hovered ? "#efeff1" : button.quiet ? "transparent" : "#ffffff"
        border.width: button.visualFocus || !button.quiet ? 1 : 0
        border.color: button.visualFocus ? "#303035" : "#d3d3d6"
    }
}
