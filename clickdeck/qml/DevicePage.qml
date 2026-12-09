import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: device
    required property var app
    readonly property var state: app.s
    readonly property bool compact: width < 760
    Layout.fillWidth: true
    spacing: 12

    Rectangle {
        Layout.fillWidth: true
        implicitHeight: device.compact ? 182 : 170
        radius: 19
        gradient: Gradient {
            orientation: Gradient.Horizontal
            GradientStop { position: 0; color: "#363639" }
            GradientStop { position: 0.68; color: "#161617" }
            GradientStop { position: 1; color: "#111112" }
        }
        Item {
            id: illustration
            anchors.left: parent.left; anchors.leftMargin: 25
            anchors.top: parent.top; anchors.topMargin: 22
            anchors.bottom: parent.bottom; anchors.bottomMargin: 1
            width: device.compact ? 84 : 112
            clip: true
            Remote {
                x: 0; y: 4; width: 180; height: 350
                scale: illustration.width / 143
                transformOrigin: Item.TopLeft
                enabled: false; visible: true
                Accessible.ignored: true
            }
        }
        ColumnLayout {
            anchors.left: illustration.right; anchors.leftMargin: 23
            anchors.right: parent.right; anchors.rightMargin: 22
            anchors.top: parent.top; anchors.topMargin: 23
            spacing: 7
            RowLayout {
                spacing: 10
                Label { text: "当前设备"; color: "#cdcdce" }
                Rectangle {
                    color: app.current.connected ? "#284b39" : "#444447"
                    radius: 12; implicitHeight: 24; implicitWidth: badge.implicitWidth + 18
                    Label { id: badge; anchors.centerIn: parent; font.pixelSize: 12
                        color: app.current.connected ? "#9ce2ae" : "#e2e2e4"
                        text: app.current.connected ? "●  已连接" : (app.current.id ? "未连接" : "未选择") }
                }
            }
            Label { text: app.current.name || "选择遥控器"; color: "#ffffff"; font.bold: true
                font.pixelSize: device.compact ? 23 : 30; Layout.fillWidth: true; elide: Text.ElideRight }
        }
        RowLayout {
            anchors.right: parent.right; anchors.bottom: parent.bottom; anchors.margins: 17
            spacing: 6
            ToolButton { text: "蓝牙设置 ↗"; palette.buttonText: "#ffffff"; onClicked: controller.launch("bluetooth") }
            PageButton {
                id: pick
                text: "选择设备"; enabled: app.devices.length > 0 && !app.working
                onClicked: choices.open()
                Menu {
                    id: choices; y: pick.height
                    Repeater {
                        model: app.devices
                        MenuItem {
                            required property var modelData
                            text: modelData.name; checkable: true; checked: modelData.id === device.state.selected
                            onTriggered: app.act("select", {address: modelData.id})
                        }
                    }
                }
            }
        }
    }
    Label {
        visible: !app.devices.length; Layout.fillWidth: true; wrapMode: Text.Wrap
        text: device.state.bluez_ok === false ? "无法读取系统蓝牙服务，请打开蓝牙设置后重新检查。" :
              "按住遥控器的返回键和主页键，等指示灯闪烁后，在蓝牙设置中配对。"
    }
    Panel {
        objectName: "pairingWarning"
        visible: !!app.current.id && device.state.pairingStatus === "key_missing"
        heading: "配对密钥缺失，请重新配对"
        Label {
            Layout.fillWidth: true; wrapMode: Text.Wrap
            text: "蓝牙多次报告这只遥控器缺少配对密钥。在蓝牙设置中移除「" + (app.current.name || "遥控器") +
                  "」，然后同时按住返回键和主页键，等指示灯慢闪后重新配对。咔嗒会保留你的按键方案。"
        }
        PageButton { text: "打开蓝牙设置"; onClicked: controller.launch("bluetooth") }
    }
    Label {
        visible: !!app.current.id && !app.current.connected && device.state.pairingStatus === "unavailable"
        Layout.fillWidth: true; wrapMode: Text.Wrap
        text: "暂时无法读取蓝牙加密状态，无法判断断连原因。可以先在蓝牙设置中尝试连接。"
    }
    GridLayout {
        Layout.fillWidth: true; columns: device.compact ? 1 : 3; columnSpacing: 12; rowSpacing: 8
        DeviceTile { title: "按键映射"; iconName: "keys"; action: "配置按键"; detail: app.mappingStatus
            onTriggered: app.navigate(1) }
        DeviceTile { title: "遥控器音频"; iconName: "audio"; action: "音频设置"
            detail: ({"connected":"音频服务已连接", "streaming":"正在传输语音", "opening":"麦克风开启中", "disconnected":app.current.connected ? "蓝牙已连接，音频等待重连" : "遥控器已断开"})[app.audio.state] || "尚未连接音频服务"
            onTriggered: app.navigate(2) }
        DeviceTile { title: "助理键听写"; iconName: "voice"; action: "配置语音"
            detail: device.state.armed ? "按住说话，松开上屏" : "听写已关闭"
            onTriggered: app.navigate(2) }
    }
    SectionTitle { text: "通用设置" }
    Panel {
        GridLayout {
            Layout.fillWidth: true; columns: device.compact ? 1 : 2; columnSpacing: 28; rowSpacing: 16
            SettingRow {
                Layout.preferredWidth: 320; title: "登录时启动咔嗒后台"; detail: "进入桌面后自动连接遥控器"
                SettingSwitch { Accessible.name: "登录时启动咔嗒后台"; checked: !!device.state.autostart; enabled: !app.working
                    onToggled: { checked = Qt.binding(() => !!device.state.autostart); app.act("autostart", {enabled: !device.state.autostart}) } }
            }
            SettingRow {
                Layout.preferredWidth: 320; title: "启用助理键听写"; detail: app.profile.shortcut || "先到语音页录入快捷键"
                SettingSwitch {
                    objectName: "dictationToggle"; Accessible.name: "启用助理键听写"
                    checked: !!device.state.armed
                    enabled: !app.working && (checked || (!!app.profile.shortcut && device.state.session === "x11"))
                    onToggled: { checked = Qt.binding(() => !!device.state.armed); app.act(device.state.armed ? "pause" : "resume") }
                }
            }
        }
    }
    Label { visible: !!device.state.session && device.state.session !== "x11"; text: "当前会话仅支持环境检查，按键映射和听写需要 X11。"; wrapMode: Text.Wrap; Layout.fillWidth: true }
}
