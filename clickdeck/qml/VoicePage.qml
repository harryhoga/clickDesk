import QtQuick
import QtQuick.Controls
import QtQuick.Layouts

ColumnLayout {
    id: voice
    required property var app
    readonly property bool hasMic: !!app.audio.source && (app.s.sources || []).indexOf(app.audio.source) >= 0
    readonly property bool denoiseEnabled: app.profile.denoise_enabled === true
    readonly property int denoiseStrength: app.profile.denoise_strength ?? 50
    function saveDenoise(enabled, strength) {
        app.act("denoise", {address: app.s.selected, enabled: enabled, strength: Math.round(strength)})
    }
    Layout.fillWidth: true
    spacing: 10
    GridLayout {
        Layout.fillWidth: true
        columns: voice.width < 760 ? 1 : 2
        columnSpacing: 18; rowSpacing: 12
        ColumnLayout {
            Layout.fillWidth: true; Layout.preferredWidth: 340; Layout.alignment: Qt.AlignTop
            spacing: 10
            SectionTitle { text: "音频通路" }
            Panel {
                SettingRow {
                    title: "遥控器麦克风"; detail: voice.hasMic ? app.audio.source : "等待虚拟麦克风连接"
                    Label { visible: voice.hasMic; text: "● 已就绪"; color: "#297346" }
                    PageButton { visible: !app.s.audio_running && !!app.s.selected; text: "启动音频"; enabled: !app.working; onClicked: app.act("start_audio") }
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: "#e5e5e7" }
                SettingRow {
                    title: "系统默认输入"; detail: app.s.default || "尚未获取"
                    PageButton { visible: voice.hasMic && app.audio.source !== app.s.default; text: "使用遥控器"
                        enabled: !app.working
                        onClicked: app.confirm("source", "将系统默认麦克风从 " + app.s.default + " 切换为 " + app.audio.source + "。使用默认输入的其他应用也会切换。") }
                }
                PageButton { visible: !!app.s.canRestoreSource; text: "恢复原麦克风"; enabled: !app.working; onClicked: app.act("undo_source") }
            }
        }
        ColumnLayout {
            Layout.fillWidth: true; Layout.preferredWidth: 340; Layout.alignment: Qt.AlignTop
            spacing: 10
            SectionTitle { text: "助理键" }
            Panel {
                SettingRow {
                    title: "当前输入法"; detail: app.s.engine === "wetypex" ? "WeTypeX" : (app.s.engine || "尚未获取")
                    PageButton { text: "输入法设置"; onClicked: controller.launch("ime") }
                }
                Rectangle { Layout.fillWidth: true; implicitHeight: 1; color: "#e5e5e7" }
                SettingRow { title: "按住说话"; detail: app.profile.shortcut || "录入 WeTypeX 中的按住说话快捷键"
                    PageButton { text: "录入快捷键"; enabled: !!app.s.selected && !app.working; onClicked: app.capture("voice") } }
                PageButton { visible: app.profile.previous !== undefined; text: "恢复上次快捷键"; enabled: !app.working; onClicked: app.act("undo_shortcut") }
            }
        }
    }
    SectionTitle { text: "麦克风降噪" }
    Panel {
        SettingRow {
            title: "遥控器降噪"; detail: "减轻持续的底噪，下次按住助理键时生效。"
            SettingSwitch {
                objectName: "denoiseToggle"; Accessible.name: "遥控器降噪"
                checked: voice.denoiseEnabled
                enabled: !!app.s.selected && !app.working
                onToggled: {
                    checked = Qt.binding(() => voice.denoiseEnabled)
                    voice.saveDenoise(!voice.denoiseEnabled, voice.denoiseStrength)
                }
            }
        }
        RowLayout {
            Layout.fillWidth: true
            enabled: !!app.s.selected && voice.denoiseEnabled && !app.working
            Label { text: "强度" }
            Slider {
                id: strengthSlider
                objectName: "denoiseStrength"; Accessible.name: "降噪强度"
                Layout.fillWidth: true; from: 0; to: 100; stepSize: 5
                snapMode: Slider.SnapAlways
                value: voice.denoiseStrength
                function commit() {
                    if (enabled && Math.round(value) !== voice.denoiseStrength)
                        voice.saveDenoise(true, value)
                }
                onPressedChanged: if (!pressed) commit()
                onMoved: if (!pressed) commit()
            }
            Label { text: Math.round(strengthSlider.value) + "%"; horizontalAlignment: Text.AlignRight; Layout.preferredWidth: 46 }
        }
    }
    SectionTitle { text: "听写测试" }
    Panel {
        SettingRow { title: "试说一句"; detail: "点击下方输入框，按住助理键说话，松开查看文字。" }
        TextArea {
            objectName: "dictationTestField"; Accessible.name: "听写测试输入框"
            Layout.fillWidth: true; implicitHeight: 94; wrapMode: TextEdit.Wrap; padding: 12
            placeholderText: "听写文字会出现在这里"
            background: Rectangle { radius: 9; color: "#f7f7f8"; border.color: parent.activeFocus ? "#58585e" : "#e3e3e6" }
        }
    }
}
