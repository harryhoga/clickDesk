import QtQuick
import QtQuick.Controls

Switch {
    id: control
    implicitWidth: 46
    implicitHeight: 34
    indicator: Rectangle {
        width: 43; height: 25; radius: 13
        anchors.centerIn: parent
        color: control.checked ? "#202022" : "#ceced2"
        opacity: control.enabled ? 1 : 0.5
        border.color: control.visualFocus ? "#527ba2" : color
        border.width: control.visualFocus ? 2 : 1
        Rectangle {
            x: control.checked ? parent.width - width - 3 : 3
            anchors.verticalCenter: parent.verticalCenter
            width: 19; height: 19; radius: 10; color: "white"
        }
    }
}
